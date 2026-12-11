// Reproductor de deck para el shell Qt: un buffer PCM estéreo a 44100 Hz en
// RAM, salida bloqueante por PortAudio (audio_io.cpp) en un hilo, con volumen,
// parada y posición. Lleva los fundidos de la app actual: envolvente por
// pista (entrada/salida con la misma forma que srb_player_fade de mixer.cpp),
// parada con fundido (fade_on_stop) y fundido solapado interno: la pista
// siguiente suena mezclada durante el solape y el deck continúa con ella sin
// cortar (la generación avisa del cambio de pista). La app actual abre el
// stream a la tasa nativa del dispositivo; aquí se abre a 44100 con
// autoconversión WASAPI.
#include "deck_stream_buffer.h"
#include <algorithm>
#include <array>
#include <chrono>
#include <condition_variable>
#include <memory>
#include <atomic>
#include <cmath>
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

struct DeckStream {
    DeckStreamBuffer input{44100 * 2};
    DeckStreamBuffer emission{1024 * 6};
    std::condition_variable changed;
    std::int64_t hint = 0;
    std::int64_t received = 0;
    bool eof = false;
    bool failed = false;
};

struct Deck {
    std::mutex mutex;                // protege pcm y error
    std::vector<float> pcm;          // estéreo entrelazado a kRate
    std::unique_ptr<DeckStream> stream;  // se cambia después de unir el worker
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
    // Fundido por pista, en segundos (curva 0..4 como srb_player_fade).
    // Protegidos por mutex.
    double fade_in_s = 0.0;
    double fade_out_s = 0.0;
    int fade_curve = 0;
    // Parada con fundido: de fade_stop_start durante fade_stop_frames la
    // ganancia cae a 0 y la pista termina como parada (estado 0).
    bool fade_stop_active = false;
    std::int64_t fade_stop_start = 0;
    std::int64_t fade_stop_frames = 0;
    int fade_stop_curve = 0;
    // Pista siguiente armada para el fundido solapado interno: suena mezclada
    // desde total-next_overlap y al terminar la actual el deck sigue con ella.
    std::vector<float> next_pcm;
    std::int64_t next_overlap = 0;  // frames de solape
    double next_fade_in_s = 0.0;
    double next_fade_out_s = 0.0;
    int next_curve = 0;
    bool next_armed = false;
    // Crece cada vez que el deck pasa a la pista siguiente sin cortar.
    std::atomic<std::uint64_t> generation{0};
    std::thread worker;
    void* outs[4] = {nullptr, nullptr, nullptr, nullptr};
    double vols[4] = {0, 0, 0, 0};
    std::string error;

    ~Deck() { join(); }
    void join() {
        if (worker.joinable()) {
            {
                std::lock_guard<std::mutex> lock(mutex);
                stop_requested.store(true);
                if (stream) stream->changed.notify_all();
            }
            worker.join();
        }
    }
};

Deck* deck(void* h) { return static_cast<Deck*>(h); }

// Hasta kMaxSinks destinos (Master 1, Master 2, Monitor 1, Monitor 2): el
// mismo audio con el volumen de cada uno y la atenuación (ducking) viva.
constexpr int kMaxSinks = 4;

// Forma de la curva de fundido, igual que srb_player_fade de mixer.cpp:
// 0 lineal, 1 potencia constante, 2 logarítmica, 3 caída rápida, 4 curva S.
double fade_shape(double g, int curve) {
    if (g < 0.0) g = 0.0;
    if (g > 1.0) g = 1.0;
    switch (curve) {
        case 1: g = std::sin(g * 1.5707963267948966); break;
        case 2: g = std::log10(1.0 + 9.0 * g); break;
        case 3: g = g * g; break;
        case 4: g = g * g * (3.0 - 2.0 * g); break;
    }
    return g;
}

// Envolvente del frame i de una pista de total frames con fundido de
// entrada/salida en segundos, como srb_player_fade de mixer.cpp.
double envelope(std::int64_t i, std::int64_t total, double in_s, double out_s,
                int curve) {
    double g = 1.0;
    const double in_f = in_s * kRate;
    const double out_f = out_s * kRate;
    if (in_f > 0.0) g = std::min(g, static_cast<double>(i) / in_f);
    if (out_f > 0.0) {
        g = std::min(g, static_cast<double>(total - 1 - i) / out_f);
    }
    return fade_shape(g, curve);
}

// Reproducción secuencial de un episodio. El productor espera en su
// propio hilo si el búfer está lleno. El mixer consume una copia aparte
// de lo ya procesado, con los mismos fundidos/ducking que las salidas.
void run_stream(Deck* d, void* const* outs, const double* vols, int nsinks,
                bool null_sink, DeckStream& stream) {
    std::array<float, kBlock * 2> pcm{}, output{};
    std::int64_t pos = 0;
    double duck = d->duck_target.load();
    bool stopped_with_fade = false;
    bool failed = false;
    auto tick = std::chrono::steady_clock::now();
    while (!d->stop_requested.load()) {
        std::size_t n = 0;
        {
            std::unique_lock<std::mutex> lock(d->mutex);
            const bool woke = stream.changed.wait_for(lock, std::chrono::seconds(16), [&] {
                return d->stop_requested.load() || stream.eof || stream.input.size() >= kBlock ||
                    d->fade_stop_active;
            });
            if (d->stop_requested.load()) break;
            if (d->fade_stop_active && stream.input.size() == 0) {
                stopped_with_fade = true;
                break;
            }
            if (!woke || (stream.eof && stream.input.size() == 0)) {
                failed = !woke || stream.failed || pos == 0;
                if (failed) d->error = "no se pudo completar la reproducción del podcast";
                break;
            }
            n = stream.input.read(pcm.data(), kBlock);
            stream.changed.notify_all();
            const auto total = stream.eof ? stream.received : stream.hint;
            const double target = d->duck_target.load();
            const double ms = target < duck ? d->duck_down_ms.load() : d->duck_up_ms.load();
            const double step = ms <= 0.0 ? 1.0 : 1000.0 / (ms * kRate);
            for (std::size_t f = 0; f < n; ++f) {
                const auto i = pos + static_cast<std::int64_t>(f);
                // A hint supplies an end fade until exceeded. Actual EOF,
                // not a duration estimate, determines when playback ends.
                const double out_s = total > i ? d->fade_out_s : 0.0;
                double g = envelope(i, total, d->fade_in_s, out_s, d->fade_curve);
                if (duck < target) duck = std::min(target, duck + step);
                else if (duck > target) duck = std::max(target, duck - step);
                if (d->fade_stop_active) {
                    const double k = static_cast<double>(i - d->fade_stop_start) /
                                     static_cast<double>(d->fade_stop_frames);
                    g *= fade_shape(1.0 - k, d->fade_stop_curve);
                    if (k >= 1.0) { n = f + 1; stopped_with_fade = true; }
                }
                pcm[f * 2] *= static_cast<float>(g * duck);
                pcm[f * 2 + 1] *= static_cast<float>(g * duck);
            }
            for (std::size_t i = 0; i < n * 2; ++i) {
                output[i] = pcm[i] * static_cast<float>(vols[0]);
            }
            const auto room = stream.emission.capacity() - stream.emission.size();
            if (room < n) stream.emission.discard(n - room);
            stream.emission.write(output.data(), n);
        }
        if (null_sink) {
            tick = std::max(tick, std::chrono::steady_clock::now());
            tick += std::chrono::microseconds(1000000LL * n / 44100);
            std::this_thread::sleep_until(tick);
        } else {
            for (int k = 0; k < nsinks; ++k) {
                if (!outs[k]) continue;
                const double gain = vols[k] * d->out_gain[k].load();
                for (std::size_t i = 0; i < n * 2; ++i) {
                    output[i] = static_cast<float>(std::clamp(pcm[i] * gain, -1.0, 1.0));
                }
                std::fill(output.begin() + n * 2, output.end(), 0.0f);
                (void)srb_audio_output_write(outs[k], output.data(), kBlock);
            }
        }
        pos += static_cast<std::int64_t>(n);
        d->position.store(pos);
        d->duck_live.store(duck);
        if (stopped_with_fade) break;
    }
    for (int k = 0; k < nsinks; ++k) {
        if (outs[k]) srb_audio_output_close(outs[k], d->stop_requested.load() ? 1 : 0);
    }
    {
        std::lock_guard<std::mutex> lock(d->mutex);
        if (stopped_with_fade || d->stop_requested.load()) {
            stream.emission.discard(stream.emission.size());
        }
        d->fade_stop_active = false;
        d->state.store(d->stop_requested.load() || stopped_with_fade ? 0 : failed ? 3 : 2);
        stream.changed.notify_all();
    }
}

void run(Deck* d, void* const* outs, const double* vols, int nsinks, bool null_sink) {
    if (d->stream) {
        run_stream(d, outs, vols, nsinks, null_sink, *d->stream);
        return;
    }
    std::vector<float> src(kBlock * 2, 0.0f);
    std::vector<float> block(kBlock * 2, 0.0f);
    std::int64_t total;
    {
        std::lock_guard<std::mutex> lock(d->mutex);
        total = static_cast<std::int64_t>(d->pcm.size() / 2);
    }
    std::int64_t pos = 0;
    double duck = d->duck_target.load();
    bool faded_stop = false;
    while (!d->stop_requested.load()) {
        std::int64_t left = total - pos;
        if (left <= 0) {
            // Fin natural: con una pista siguiente armada el deck pasa a ella
            // sin cortar (su cabeza ya sonó mezclada durante el solape).
            std::lock_guard<std::mutex> lock(d->mutex);
            if (!d->next_armed) break;
            total = static_cast<std::int64_t>(d->next_pcm.size() / 2);
            pos = std::min(d->next_overlap, total);
            d->pcm.swap(d->next_pcm);
            d->next_pcm.clear();
            d->fade_in_s = d->next_fade_in_s;
            d->fade_out_s = d->next_fade_out_s;
            d->fade_curve = d->next_curve;
            d->next_armed = false;
            d->next_overlap = 0;
            d->generation.fetch_add(1);
            d->position.store(pos);
            continue;
        }
        const unsigned long n = static_cast<unsigned long>(
            std::min<std::int64_t>(left, static_cast<std::int64_t>(kBlock)));
        // Rampa lineal hacia el objetivo: 1.0 de excursión en down_ms (baja)
        // o up_ms (sube), por muestra.
        const double target = d->duck_target.load();
        const double ms = target < duck ? d->duck_down_ms.load() : d->duck_up_ms.load();
        const double step = ms <= 0.0 ? 1.0 : 1000.0 / (ms * kRate);
        unsigned long actual = n;
        bool stop_now = false;
        {
            std::lock_guard<std::mutex> lock(d->mutex);
            const std::int64_t next_total =
                static_cast<std::int64_t>(d->next_pcm.size() / 2);
            const std::int64_t xf_from = total - d->next_overlap;
            for (unsigned long f = 0; f < n; ++f) {
                if (duck < target) duck = std::min(target, duck + step);
                else if (duck > target) duck = std::max(target, duck - step);
                const std::int64_t i = pos + static_cast<std::int64_t>(f);
                double g = envelope(i, total, d->fade_in_s, d->fade_out_s,
                                    d->fade_curve);
                if (d->fade_stop_active) {
                    const double k = d->fade_stop_frames > 0
                        ? static_cast<double>(i - d->fade_stop_start) /
                              static_cast<double>(d->fade_stop_frames)
                        : 1.0;
                    g *= fade_shape(1.0 - k, d->fade_stop_curve);
                    if (k >= 1.0) stop_now = true;
                }
                double l = static_cast<double>(d->pcm[i * 2]) * g;
                double r = static_cast<double>(d->pcm[i * 2 + 1]) * g;
                if (d->next_armed && i >= xf_from) {
                    const std::int64_t j = i - xf_from;
                    if (j >= 0 && j < next_total) {
                        const double g2 = envelope(j, next_total,
                                                   d->next_fade_in_s,
                                                   d->next_fade_out_s,
                                                   d->next_curve);
                        l += static_cast<double>(d->next_pcm[j * 2]) * g2;
                        r += static_cast<double>(d->next_pcm[j * 2 + 1]) * g2;
                    }
                }
                src[f * 2] = static_cast<float>(l * duck);
                src[f * 2 + 1] = static_cast<float>(r * duck);
                if (stop_now) {
                    actual = f + 1;
                    break;
                }
            }
        }
        if (!null_sink) {
            for (int k = 0; k < nsinks; ++k) {
                if (!outs[k]) continue;
                const double og = d->out_gain[k].load();
                for (unsigned long i = 0; i < actual * 2; ++i) {
                    const double v = static_cast<double>(src[i]) * vols[k] * og;
                    block[i] = static_cast<float>(v < -1.0 ? -1.0 : (v > 1.0 ? 1.0 : v));
                }
                if (actual < kBlock) std::fill(block.begin() + actual * 2, block.end(), 0.0f);
                // paOutputUnderflowed lo contaba la app actual; aquí se ignora.
                (void)srb_audio_output_write(outs[k], block.data(), kBlock);
            }
        }
        d->duck_live.store(duck);
        pos += actual;
        d->position.store(pos);
        if (stop_now) {
            faded_stop = true;
            break;
        }
    }
    for (int k = 0; k < nsinks; ++k) {
        if (outs[k]) srb_audio_output_close(outs[k], d->stop_requested.load() ? 1 : 0);
    }
    if (d->stop_requested.load() || faded_stop) {
        if (faded_stop) {
            std::lock_guard<std::mutex> lock(d->mutex);
            d->fade_stop_active = false;
            d->next_armed = false;
            d->next_pcm.clear();
        }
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
        d->stream.reset();
        d->pcm.assign(pcm, pcm + static_cast<std::size_t>(frames) * 2);
        d->error.clear();
        // La pista nueva arranca sin fundidos ni pista siguiente: la shell
        // fija la envolvente de cada pista con srb_deck_set_fade tras cargar.
        d->fade_in_s = 0.0;
        d->fade_out_s = 0.0;
        d->fade_curve = 0;
        d->fade_stop_active = false;
        d->next_pcm.clear();
        d->next_armed = false;
        d->next_overlap = 0;
    }
    d->position.store(0);
    d->state.store(0);
    d->stop_requested.store(false);
    return frames;
}

extern "C" SRB_EXPORT int srb_deck_stream_load(void* h, std::int64_t hint) {
    Deck* d = deck(h);
    if (!d || hint < 0) return -1;
    try {
        auto stream = std::make_unique<DeckStream>();
        stream->hint = hint;
        d->join();
        std::lock_guard<std::mutex> lock(d->mutex);
        d->stream = std::move(stream);
        d->pcm.clear();
        d->next_pcm.clear();
        d->next_armed = false;
        d->next_overlap = 0;
        d->fade_stop_active = false;
        d->fade_in_s = d->fade_out_s = 0;
        d->position.store(0);
        d->stop_requested.store(false);
        d->state.store(0);
        d->error.clear();
        return 0;
    } catch (...) { return -1; }
}

// Non-blocking producer write. A short return is backpressure; the producer
// retains the unwritten frames. A negative result means the source is gone.
extern "C" SRB_EXPORT std::int64_t srb_deck_stream_write(void* h, const float* pcm,
                                                          std::int64_t frames) {
    Deck* d = deck(h);
    if (!d || !pcm || frames < 0) return -1;
    std::lock_guard<std::mutex> lock(d->mutex);
    auto* s = d->stream.get();
    if (!s || s->eof || d->stop_requested.load() || d->state.load() >= 2) return -1;
    const auto wrote = s->input.write(pcm, static_cast<std::size_t>(frames));
    s->received += static_cast<std::int64_t>(wrote);
    if (wrote) s->changed.notify_all();
    return static_cast<std::int64_t>(wrote);
}

extern "C" SRB_EXPORT void srb_deck_stream_finish(void* h, int error) {
    Deck* d = deck(h);
    if (!d) return;
    std::lock_guard<std::mutex> lock(d->mutex);
    if (auto* s = d->stream.get()) {
        s->eof = true;
        s->failed = error != 0;
        s->changed.notify_all();
    }
}

extern "C" SRB_EXPORT std::int64_t srb_deck_frames(void* h) {
    Deck* d = deck(h);
    if (!d) return 0;
    std::lock_guard<std::mutex> lock(d->mutex);
    if (d->stream) {
        return d->stream->eof ? d->stream->received :
            std::max(d->stream->hint, d->stream->received);
    }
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
    {
        std::lock_guard<std::mutex> lock(d->mutex);
        d->fade_stop_active = false;
        d->next_armed = false;
        d->next_pcm.clear();
        d->next_overlap = 0;
        d->stream.reset();
    }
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
    std::lock_guard<std::mutex> lock(d->mutex);
    if (d->stream) {
        if (!add) std::fill(dst, dst + frames * 2, 0.0f);
        return static_cast<std::int64_t>(d->stream->emission.read(
            dst, static_cast<std::size_t>(frames), add != 0));
    }
    if (d->state.load() != 1) return 0;
    const std::int64_t pos = d->position.load();
    const double duck = d->duck_live.load();
    const std::int64_t total = static_cast<std::int64_t>(d->pcm.size() / 2);
    if (pos >= total) return 0;
    const std::int64_t n = std::min(frames, total - pos);
    // Misma envolvente y solape que la salida a dispositivos: la emisión
    // (encoders, grabación, servidor) oye los fundidos como el aire.
    const std::int64_t next_total = static_cast<std::int64_t>(d->next_pcm.size() / 2);
    const std::int64_t xf_from = total - d->next_overlap;
    const double gain = duck * d->vols[0];
    for (std::int64_t i = 0; i < n; ++i) {
        const std::int64_t gi = pos + i;
        double g = envelope(gi, total, d->fade_in_s, d->fade_out_s, d->fade_curve);
        if (d->fade_stop_active) {
            const double k = d->fade_stop_frames > 0
                ? static_cast<double>(gi - d->fade_stop_start) /
                      static_cast<double>(d->fade_stop_frames)
                : 1.0;
            g *= fade_shape(1.0 - k, d->fade_stop_curve);
        }
        double l = static_cast<double>(d->pcm[gi * 2]) * g;
        double r = static_cast<double>(d->pcm[gi * 2 + 1]) * g;
        if (d->next_armed && gi >= xf_from) {
            const std::int64_t j = gi - xf_from;
            if (j >= 0 && j < next_total) {
                const double g2 = envelope(j, next_total, d->next_fade_in_s,
                                           d->next_fade_out_s, d->next_curve);
                l += static_cast<double>(d->next_pcm[j * 2]) * g2;
                r += static_cast<double>(d->next_pcm[j * 2 + 1]) * g2;
            }
        }
        const float fl = static_cast<float>(l * gain);
        const float fr = static_cast<float>(r * gain);
        if (add) {
            dst[i * 2] += fl;
            dst[i * 2 + 1] += fr;
        } else {
            dst[i * 2] = fl;
            dst[i * 2 + 1] = fr;
        }
    }
    return n;
}

// Fundido de la pista en curso, en segundos (curva 0..4, como
// srb_player_fade). Llamar tras srb_deck_load y antes de reproducir; la
// envolvente se aplica por frame en la salida y en la mezcla de emisión.
extern "C" SRB_EXPORT void srb_deck_set_fade(void* h, double in_s,
                                             double out_s, int curve) {
    Deck* d = deck(h);
    if (!d) return;
    std::lock_guard<std::mutex> lock(d->mutex);
    d->fade_in_s = in_s > 0.0 ? in_s : 0.0;
    d->fade_out_s = out_s > 0.0 ? out_s : 0.0;
    d->fade_curve = (curve >= 0 && curve <= 4) ? curve : 0;
}

// Arma la pista siguiente para el fundido solapado interno: suena mezclada
// durante los últimos overlap_s segundos de la actual (con su propio fundido
// de entrada) y al terminar la actual el deck continúa con ella sin cortar;
// srb_deck_generation avisa del cambio. Devuelve 1 si quedó armada, 0 si el
// deck no está sonando (el llamante encadena la pista por la vía normal).
extern "C" SRB_EXPORT int srb_deck_queue_next(void* h, const float* pcm,
                                              std::int64_t frames,
                                              double overlap_s,
                                              double fade_in_s,
                                              double fade_out_s, int curve) {
    Deck* d = deck(h);
    if (!d || !pcm || frames <= 0) return -1;
    if (d->state.load() != 1) return 0;
    std::lock_guard<std::mutex> lock(d->mutex);
    if (d->state.load() != 1 || d->stream) return 0;
    try {
        d->next_pcm.assign(pcm, pcm + static_cast<std::size_t>(frames) * 2);
    } catch (...) {
        d->next_pcm.clear();
        return -1;
    }
    const std::int64_t total = static_cast<std::int64_t>(d->pcm.size() / 2);
    std::int64_t overlap = static_cast<std::int64_t>(overlap_s * kRate);
    if (overlap < 0) overlap = 0;
    const std::int64_t cap = std::min(total, frames);
    if (overlap > cap) overlap = cap;
    d->next_overlap = overlap;
    d->next_fade_in_s = fade_in_s > 0.0 ? fade_in_s : 0.0;
    d->next_fade_out_s = fade_out_s > 0.0 ? fade_out_s : 0.0;
    d->next_curve = (curve >= 0 && curve <= 4) ? curve : 0;
    d->next_armed = true;
    return 1;
}

// 1 si hay una pista siguiente armada para el fundido solapado.
extern "C" SRB_EXPORT int srb_deck_next_armed(void* h) {
    Deck* d = deck(h);
    if (!d) return 0;
    std::lock_guard<std::mutex> lock(d->mutex);
    return d->next_armed ? 1 : 0;
}

// Crece cada vez que el deck pasa a la pista siguiente sin cortar.
extern "C" SRB_EXPORT std::uint64_t srb_deck_generation(void* h) {
    Deck* d = deck(h);
    return d ? d->generation.load() : 0;
}

// Parada con fundido (fade_on_stop de la app actual, y la regla de Rubén de
// que un evento nunca corta la música en seco): baja la ganancia a 0 en
// `seconds` con la curva dada y la pista termina como parada (estado 0, sin
// avance automático). Cancela un solape armado. Devuelve 0 si el deck no
// suena o quedaba menos de un frame (el llamante para en seco).
extern "C" SRB_EXPORT int srb_deck_fade_stop(void* h, double seconds,
                                             int curve) {
    Deck* d = deck(h);
    if (!d || d->state.load() != 1) return 0;
    std::lock_guard<std::mutex> lock(d->mutex);
    if (d->state.load() != 1) return 0;
    const std::int64_t total = static_cast<std::int64_t>(d->pcm.size() / 2);
    const std::int64_t pos = d->position.load();
    std::int64_t frames = static_cast<std::int64_t>(seconds * kRate);
    const std::int64_t left = total - pos;
    if (!d->stream && left < 1) return 0;
    if (frames < 1) frames = 1;
    if (!d->stream && frames > left) frames = left;
    d->fade_stop_start = pos;
    d->fade_stop_frames = frames;
    d->fade_stop_curve = (curve >= 0 && curve <= 4) ? curve : 0;
    d->fade_stop_active = true;
    if (d->stream) d->stream->changed.notify_all();
    d->next_armed = false;
    d->next_pcm.clear();
    return 1;
}

// Recorte de silencios al estilo de la app actual (player.py): ventanas de
// 10 ms con pico >= 10^(db/20), conservando 30 ms de margen antes de la
// primera ventana audible y ventana + 30 ms tras la última. Devuelve la
// longitud recortada y deja el intervalo en [out_start, out_end) en frames;
// si todo es silencio no recorta (devuelve la pista entera, como la app).
extern "C" SRB_EXPORT std::int64_t srb_trim_silence(const float* pcm,
                                                    std::int64_t frames,
                                                    double threshold_db,
                                                    std::int64_t* out_start,
                                                    std::int64_t* out_end) {
    if (!pcm || frames <= 0 || !out_start || !out_end) return -1;
    const std::int64_t window = 441;   // 10 ms a 44100 Hz
    const std::int64_t margin = 1323;  // 30 ms a 44100 Hz
    const double threshold = std::pow(10.0, threshold_db / 20.0);
    auto audible = [&](std::int64_t start) {
        float peak = 0.0f;
        const std::int64_t end = std::min(frames, start + window);
        for (std::int64_t i = start * 2; i < end * 2; ++i) {
            const float a = std::fabs(pcm[i]);
            if (a > peak) peak = a;
        }
        return static_cast<double>(peak) >= threshold;
    };
    std::int64_t first = 0;
    while (first < frames && !audible(first)) first += window;
    if (first >= frames) {
        *out_start = 0;
        *out_end = frames;
        return frames;
    }
    std::int64_t last = ((frames - 1) / window) * window;
    while (last > first && !audible(last)) last -= window;
    *out_start = std::max<std::int64_t>(0, first - margin);
    *out_end = std::min(frames, last + window + margin);
    return *out_end - *out_start;
}
