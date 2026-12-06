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
    std::thread worker;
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

void run(Deck* d, void* out, double volume, bool null_sink) {
    std::vector<float> block(kBlock * 2, 0.0f);
    std::int64_t total;
    {
        std::lock_guard<std::mutex> lock(d->mutex);
        total = static_cast<std::int64_t>(d->pcm.size() / 2);
    }
    std::int64_t pos = 0;
    while (!d->stop_requested.load()) {
        const std::int64_t left = total - pos;
        if (left <= 0) break;
        const unsigned long n = static_cast<unsigned long>(
            std::min<std::int64_t>(left, static_cast<std::int64_t>(kBlock)));
        {
            std::lock_guard<std::mutex> lock(d->mutex);
            for (unsigned long i = 0; i < n * 2; ++i) {
                const double s = static_cast<double>(d->pcm[pos * 2 + i]) * volume;
                block[i] = static_cast<float>(s < -1.0 ? -1.0 : (s > 1.0 ? 1.0 : s));
            }
            if (n < kBlock) {
                std::fill(block.begin() + n * 2, block.end(), 0.0f);
            }
        }
        if (!null_sink) {
            // paOutputUnderflowed (-9981) lo contaba la app actual; aquí se
            // ignora porque no hay bucle de emisión que lo registre.
            (void)srb_audio_output_write(out, block.data(), kBlock);
        }
        pos += n;
        d->position.store(pos);
    }
    if (out) srb_audio_output_close(out, d->stop_requested.load() ? 1 : 0);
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

// device: índice PortAudio; -1 o -2 = predeterminado del sistema (-2 es el
// bus de emisión en la app actual; el shell aún no tiene bus y usa el
// predeterminado); -3 = sumidero nulo para pruebas (consume sin sonido).
extern "C" SRB_EXPORT int srb_deck_play(void* h, int device, double volume,
                                        char* err, std::size_t err_size) {
    Deck* d = deck(h);
    if (!d) return -1;
    d->join();
    d->position.store(0);
    d->stop_requested.store(false);
    if (volume < 0.0) volume = 0.0;
    const bool null_sink = device == -3;
    void* out = nullptr;
    if (!null_sink) {
        if (device < 0) device = srb_audio_default_output();
        char open_err[256] = {0};
        out = srb_audio_output_open(device, kRate, 2, kBlock, 0.05, 1,
                                    open_err, sizeof(open_err));
        if (!out || srb_audio_output_start(out, open_err, sizeof(open_err)) != 0) {
            {
                std::lock_guard<std::mutex> lock(d->mutex);
                d->error = open_err[0] ? open_err
                                       : "no se pudo abrir el dispositivo";
            }
            if (out) srb_audio_output_close(out, 1);
            d->state.store(3);
            if (err && err_size) {
                std::snprintf(err, err_size, "%s", d->error.c_str());
            }
            return -2;
        }
    }
    d->state.store(1);
    try {
        d->worker = std::thread(run, d, out, volume, null_sink);
    } catch (...) {
        if (out) srb_audio_output_close(out, 1);
        d->state.store(3);
        std::lock_guard<std::mutex> lock(d->mutex);
        d->error = "no se pudo crear el hilo de reproducción";
        if (err && err_size) std::snprintf(err, err_size, "%s", d->error.c_str());
        return -3;
    }
    return 0;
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
