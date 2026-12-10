// Reproductor de deck simple para el shell Qt (F6a): un buffer PCM estéreo a
// 44100 Hz en RAM, salida bloqueante por PortAudio (audio_io.cpp) en un hilo,
// con volumen, parada y posición. Primer paso de reproducción de la interfaz
// nueva: sin fundidos, sin bus de emisión ni mezcla entre decks (eso llega en
// pasos posteriores de F6). La app actual abre el stream a la tasa nativa del
// dispositivo; aquí se abre a 44100 con autoconversión WASAPI.
#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <new>
#include <string>
#include <thread>
#include <vector>

#if defined(_WIN32)
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

// API de audio_io.cpp (misma biblioteca).
extern "C" {
int srb_audio_default_output();
void* srb_audio_output_open(int device, double rate, int channels,
                            unsigned long blocksize, double latency_s,
                            int wasapi_autoconvert, char* err,
                            std::size_t err_size);
int srb_audio_output_start(void* ptr, char* err, std::size_t err_size);
int srb_audio_output_write(void* ptr, const float* interleaved,
                           unsigned long frames);
void srb_audio_output_close(void* ptr, int abort);
}

namespace {

constexpr double kRate = 44100.0;
constexpr unsigned long kBlock = 1024;

struct Deck {
    std::mutex mutex;                // protege pcm y error
    std::vector<float> pcm;          // estéreo entrelazado a kRate
    std::atomic<std::int64_t> position{0};
    // 0 = parado/cargado, 1 = sonando, 2 = terminado, 3 = error
    std::atomic<int> state{0};
    std::atomic<bool> stop_requested{false};
    // Atenuación viva (ducking): ganancia objetivo y rampas en ms.
    std::atomic<double> duck_target{1.0};
    std::atomic<double> duck_down_ms{80.0};
    std::atomic<double> duck_up_ms{150.0};
    // Atenuación suavizada viva: la escribe run() cada bloque y la lee el
    // mezclador de emisión del shell (srb_deck_mix_read).
    std::atomic<double> duck_live{1.0};
    // Ganancia viva por destino (0 = silencia esa salida): la usa la shell
    // para "silenciar al abrir el micrófono" sin reconstruir los streams.
    std::atomic<double> out_gain[4] = {1.0, 1.0, 1.0, 1.0};
    std::thread worker;
    void* outs[4] = {nullptr, nullptr, nullptr, nullptr};
    double vols[4] = {0, 0, 0, 0};
    std::string error;

    ~Deck() { join(); }
    void join() {
        if (worker.joinable()) {
            stop_requested.store(true);
            worker.join();
        }
    }
};

Deck* deck(void* h) { return static_cast<Deck*>(h); }

// Hasta kMaxSinks destinos (Master 1, Master 2, Monitor 1, Monitor 2): el
// mismo audio con el volumen de cada uno y la atenuación (ducking) viva.
constexpr int kMaxSinks = 4;

void run(Deck* d, void* const* outs, const double* vols, int nsinks, bool null_sink) {
    std::vector<float> src(kBlock * 2, 0.0f);
    std::vector<float> block(kBlock * 2, 0.0f);
    std::int64_t total;
    {
        std::lock_guard<std::mutex> lock(d->mutex);
        total = static_cast<std::int64_t>(d->pcm.size() / 2);
    }
    std::int64_t pos = 0;
    double duck = d->duck_target.load();
    while (!d->stop_requested.load()) {
        const std::int64_t left = total - pos;
        if (left <= 0) break;
        const unsigned long n = static_cast<unsigned long>(
            std::min<std::int64_t>(left, static_cast<std::int64_t>(kBlock)));
        // Rampa lineal hacia el objetivo: 1.0 de excursión en down_ms (baja)
        // o up_ms (sube), por muestra.
        const double target = d->duck_target.load();
        const double ms = target < duck ? d->duck_down_ms.load() : d->duck_up_ms.load();
        const double step = ms <= 0.0 ? 1.0 : 1000.0 / (ms * kRate);
        {
            std::lock_guard<std::mutex> lock(d->mutex);
            for (unsigned long f = 0; f < n; ++f) {
                if (duck < target) duck = std::min(target, duck + step);
                else if (duck > target) duck = std::max(target, duck - step);
                src[f * 2] = static_cast<float>(d->pcm[(pos + f) * 2] * duck);
                src[f * 2 + 1] = static_cast<float>(d->pcm[(pos + f) * 2 + 1] * duck);
            }
        }
        if (!null_sink) {
            for (int k = 0; k < nsinks; ++k) {
                if (!outs[k]) continue;
                const double og = d->out_gain[k].load();
                for (unsigned long i = 0; i < n * 2; ++i) {
                    const double v = static_cast<double>(src[i]) * vols[k] * og;
                    block[i] = static_cast<float>(v < -1.0 ? -1.0 : (v > 1.0 ? 1.0 : v));
                }
                if (n < kBlock) std::fill(block.begin() + n * 2, block.end(), 0.0f);
                // paOutputUnderflowed lo contaba la app actual; aquí se ignora.
                (void)srb_audio_output_write(outs[k], block.data(), kBlock);
            }
        }
        d->duck_live.store(duck);
        pos += n;
        d->position.store(pos);
    }
    for (int k = 0; k < nsinks; ++k) {
        if (outs[k]) srb_audio_output_close(outs[k], d->stop_requested.load() ? 1 : 0);
    }
    if (d->stop_requested.load()) {
        d->state.store(0);
    } else {
        d->state.store(2);
    }
}

}  // namespace

extern "C" SRB_EXPORT void* srb_deck_create() { return new (std::nothrow) Deck(); }

extern "C" SRB_EXPORT void srb_deck_destroy(void* h) { delete deck(h); }

// Copia el PCM (frames estéreo) y deja el deck cargado y parado.
extern "C" SRB_EXPORT std::int64_t srb_deck_load(void* h, const float* pcm,
                                                 std::int64_t frames) {
    Deck* d = deck(h);
    if (!d || frames < 0 || (frames > 0 && !pcm)) return -1;
    d->join();
    {
        std::lock_guard<std::mutex> lock(d->mutex);
        d->pcm.assign(pcm, pcm + static_cast<std::size_t>(frames) * 2);
        d->error.clear();
    }
    d->position.store(0);
    d->state.store(0);
    d->stop_requested.store(false);
    return frames;
}

extern "C" SRB_EXPORT std::int64_t srb_deck_frames(void* h) {
    Deck* d = deck(h);
    if (!d) return 0;
    std::lock_guard<std::mutex> lock(d->mutex);
    return static_cast<std::int64_t>(d->pcm.size() / 2);
}

extern "C" SRB_EXPORT std::int64_t srb_deck_position(void* h) {
    Deck* d = deck(h);
    return d ? d->position.load() : 0;
}

extern "C" SRB_EXPORT int srb_deck_state(void* h) {
    Deck* d = deck(h);
    return d ? d->state.load() : 0;
}

// device: índice PortAudio; -1 o -2 = predeterminado del sistema; -3 =
// sumidero nulo para pruebas; -4 = sin destino (solo para los opcionales).
// El destino 0 (Master 1) es obligatorio. Los demás son opcionales: si no
// abren o repiten un dispositivo ya abierto se omiten (un Master 2 o un
// monitor caído no debe cortar la emisión).
extern "C" SRB_EXPORT int srb_deck_playn(void* h, const int* devices,
                                         const double* volumes, int count,
                                         char* err, std::size_t err_size) {
    Deck* d = deck(h);
    if (!d || !devices || !volumes || count < 1) return -1;
    if (count > kMaxSinks) count = kMaxSinks;
    d->join();
    d->position.store(0);
    d->stop_requested.store(false);
    const bool null_sink = devices[0] == -3;
    for (int k = 0; k < kMaxSinks; ++k) { d->outs[k] = nullptr; d->vols[k] = 0.0; }
    int opened_dev[kMaxSinks] = {-100, -100, -100, -100};
    int nopen = 0;
    if (!null_sink) {
        for (int k = 0; k < count; ++k) {
            int dev = devices[k];
            if (k > 0 && dev == -4) continue;
            if (dev < 0) dev = srb_audio_default_output();
            bool dup = false;
            for (int j = 0; j < nopen; ++j) if (opened_dev[j] == dev) dup = true;
            if (dup) continue;
            char open_err[256] = {0};
            void* out = srb_audio_output_open(dev, kRate, 2, kBlock, 0.05, 1,
                                              open_err, sizeof(open_err));
            if (out && srb_audio_output_start(out, open_err, sizeof(open_err)) != 0) {
                srb_audio_output_close(out, 1);
                out = nullptr;
            }
            if (!out) {
                if (k == 0) {
                    {
                        std::lock_guard<std::mutex> lock(d->mutex);
                        d->error = open_err[0] ? open_err
                                               : "no se pudo abrir el dispositivo";
                    }
                    for (int j = 0; j < kMaxSinks; ++j) {
                        if (d->outs[j]) srb_audio_output_close(d->outs[j], 1);
                        d->outs[j] = nullptr;
                    }
                    d->state.store(3);
                    if (err && err_size) std::snprintf(err, err_size, "%s", d->error.c_str());
                    return -2;
                }
                continue;
            }
            d->outs[nopen] = out;
            d->vols[nopen] = volumes[k] < 0.0 ? 0.0 : volumes[k];
            opened_dev[nopen] = dev;
            ++nopen;
        }
    } else {
        d->vols[0] = volumes[0] < 0.0 ? 0.0 : volumes[0];
        nopen = 1;
    }
    d->duck_live.store(d->duck_target.load());
    d->state.store(1);
    try {
        d->worker = std::thread(run, d, d->outs, d->vols, nopen, null_sink);
    } catch (...) {
        for (int j = 0; j < kMaxSinks; ++j) {
            if (d->outs[j]) srb_audio_output_close(d->outs[j], 1);
            d->outs[j] = nullptr;
        }
        d->state.store(3);
        std::lock_guard<std::mutex> lock(d->mutex);
        d->error = "no se pudo crear el hilo de reproducción";
        if (err && err_size) std::snprintf(err, err_size, "%s", d->error.c_str());
        return -3;
    }
    return 0;
}

extern "C" SRB_EXPORT int srb_deck_play2(void* h, int device, double volume,
                                         int device2, double volume2,
                                         char* err, std::size_t err_size) {
    const int devs[2] = {device, device2};
    const double vols[2] = {volume, volume2};
    return srb_deck_playn(h, devs, vols, 2, err, err_size);
}

extern "C" SRB_EXPORT int srb_deck_play(void* h, int device, double volume,
                                        char* err, std::size_t err_size) {
    return srb_deck_play2(h, device, volume, -4, 0.0, err, err_size);
}

// Atenuación viva (ducking): ganancia objetivo 0..1 con rampas de bajada y
// subida en ms. Vale también antes de reproducir (el deck arranca ya en el
// objetivo) y se mantiene entre reproducciones.
extern "C" SRB_EXPORT void srb_deck_set_duck(void* h, double target,
                                             double down_ms, double up_ms) {
    Deck* d = deck(h);
    if (!d) return;
    d->duck_down_ms.store(down_ms < 0 ? 0 : down_ms);
    d->duck_up_ms.store(up_ms < 0 ? 0 : up_ms);
    d->duck_target.store(target < 0 ? 0 : (target > 1 ? 1 : target));
}

// Silencia o recupera un destino concreto en vivo (sin reconstruir el
// stream, como pide la regla de no reabrir dispositivos en cambios vivos).
extern "C" SRB_EXPORT void srb_deck_set_output_gain(void* h, int sink,
                                                    double gain) {
    Deck* d = deck(h);
    if (!d || sink < 0 || sink >= 4) return;
    d->out_gain[sink].store(gain < 0.0 ? 0.0 : gain);
}

extern "C" SRB_EXPORT void srb_deck_stop(void* h) {
    Deck* d = deck(h);
    if (!d) return;
    d->join();
    d->state.store(0);
}

extern "C" SRB_EXPORT std::int64_t srb_deck_error(void* h, char* out,
                                                  std::int64_t capacity) {
    Deck* d = deck(h);
    if (!d || !out || capacity <= 0) return 0;
    std::lock_guard<std::mutex> lock(d->mutex);
    const std::size_t n = std::min<std::size_t>(d->error.size(),
                                                static_cast<std::size_t>(capacity - 1));
    std::memcpy(out, d->error.data(), n);
    out[n] = '\0';
    return static_cast<std::int64_t>(d->error.size());
}

// Mezcla de emisión (F6c): copia hasta n frames estéreo desde la posición
// actual del deck aplicando la atenuación viva y el volumen de Master 1
// (vols[0]), sumando sobre dst si add != 0 o reemplazando si no. Devuelve
// los frames copiados (0 si el deck no está sonando). El mezclador del
// shell suma los decks que salen al aire y alimenta los encoders.
extern "C" SRB_EXPORT std::int64_t srb_deck_mix_read(void* h, float* dst,
                                                     std::int64_t frames,
                                                     int add) {
    Deck* d = deck(h);
    if (!d || !dst || frames <= 0) return -1;
    if (d->state.load() != 1) return 0;
    const std::int64_t pos = d->position.load();
    const double duck = d->duck_live.load();
    std::lock_guard<std::mutex> lock(d->mutex);
    const std::int64_t total = static_cast<std::int64_t>(d->pcm.size() / 2);
    if (pos >= total) return 0;
    const std::int64_t n = std::min(frames, total - pos);
    const float* src = d->pcm.data() + pos * 2;
    const float gain = static_cast<float>(duck * d->vols[0]);
    if (add) {
        for (std::int64_t i = 0; i < n * 2; ++i) dst[i] += src[i] * gain;
    } else {
        for (std::int64_t i = 0; i < n * 2; ++i) dst[i] = src[i] * gain;
    }
    return n;
}
