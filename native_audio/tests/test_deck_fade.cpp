// Pruebas de los fundidos del deck: envolvente por pista (misma forma que
// srb_player_fade), recorte de silencios, fundido solapado interno con
// generación y parada con fundido. Todo local, con un sumidero PortAudio
// falso que marca el paso del tiempo como un dispositivo real.
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <thread>
#include <vector>

// Sumidero PortAudio falso: abre siempre y "escribe" en tiempo real, como un
// dispositivo bloqueante (1024 frames a 44100 Hz ≈ 23 ms por bloque).
extern "C" {
int srb_audio_default_output() { return 0; }
void* srb_audio_output_open(int device, double rate, int channels,
                            unsigned long blocksize, double latency_s,
                            int wasapi_autoconvert, char* err,
                            std::size_t err_size) {
    (void)rate; (void)channels; (void)blocksize; (void)latency_s;
    (void)wasapi_autoconvert; (void)err; (void)err_size;
    return device >= 0 ? reinterpret_cast<void*>(uintptr_t(1)) : nullptr;
}
int srb_audio_output_start(void* ptr, char* err, std::size_t err_size) {
    (void)ptr; (void)err; (void)err_size;
    return 0;
}
int srb_audio_output_write(void* ptr, const float* interleaved,
                           unsigned long frames) {
    (void)ptr; (void)interleaved;
    std::this_thread::sleep_for(
        std::chrono::microseconds((long long)(frames * 1000000.0 / 44100.0)));
    return 0;
}
void srb_audio_output_close(void* ptr, int abort) { (void)ptr; (void)abort; }
}

#include "../deck_player.cpp"

namespace {

constexpr double kEps = 1e-6;

std::vector<float> constant_pcm(std::int64_t frames, float value) {
    return std::vector<float>(std::size_t(frames) * 2, value);
}

// La envolvente coincide con srb_player_fade de mixer.cpp en las 5 curvas.
void test_envelope() {
    const std::int64_t total = 44100;
    // Sin fundidos: 1 en toda la pista.
    assert(std::fabs(envelope(0, total, 0.0, 0.0, 0) - 1.0) < kEps);
    assert(std::fabs(envelope(44099, total, 0.0, 0.0, 0) - 1.0) < kEps);
    // Entrada lineal de 0.5 s: 0 al principio, 0.5 a la mitad, 1 al final.
    assert(std::fabs(envelope(0, total, 0.5, 0.0, 0) - 0.0) < kEps);
    assert(std::fabs(envelope(11025, total, 0.5, 0.0, 0) - 0.5) < kEps);
    assert(std::fabs(envelope(22050, total, 0.5, 0.0, 0) - 1.0) < kEps);
    // Salida lineal de 0.5 s: 1 fuera de la cola, 0.5 a mitad, 0 en el último.
    assert(std::fabs(envelope(22049, total, 0.0, 0.5, 0) - 1.0) < kEps);
    assert(std::fabs(envelope(33074, total, 0.0, 0.5, 0) - 0.5) < kEps);
    assert(std::fabs(envelope(44099, total, 0.0, 0.5, 0) - 0.0) < kEps);
    // Curvas en el punto medio (0.5), como srb_player_fade.
    assert(std::fabs(envelope(11025, total, 0.5, 0.0, 1) -
                     std::sin(0.5 * 1.5707963267948966)) < kEps);
    assert(std::fabs(envelope(11025, total, 0.5, 0.0, 2) -
                     std::log10(1.0 + 9.0 * 0.5)) < kEps);
    assert(std::fabs(envelope(11025, total, 0.5, 0.0, 3) - 0.25) < kEps);
    assert(std::fabs(envelope(11025, total, 0.5, 0.0, 4) - 0.5) < kEps);
}

// Recorte de silencios con la regla de la app actual (ventanas de 10 ms,
// margen de 30 ms).
void test_trim() {
    const std::int64_t frames = 44100;
    std::vector<float> pcm(std::size_t(frames) * 2, 0.0f);
    // Señal audible de 0.2 s a 0.7 s.
    for (std::int64_t i = 8820 * 2; i < 30870 * 2; ++i) pcm[std::size_t(i)] = 0.5f;
    std::int64_t start = -1, end = -1;
    const std::int64_t len = srb_trim_silence(pcm.data(), frames, -50.0,
                                              &start, &end);
    // Primera ventana audible: la 20 (8820); última: la 69 (30429..30870).
    assert(start == 8820 - 1323);
    assert(end == 30429 + 441 + 1323);
    assert(len == end - start);
    // Todo silencio: no recorta, como la app actual.
    std::vector<float> silent = constant_pcm(frames, 0.0f);
    assert(srb_trim_silence(silent.data(), frames, -50.0, &start, &end) == frames);
    assert(start == 0 && end == frames);
    // Por debajo del umbral no hay audio audible; por encima, sí.
    std::vector<float> quiet = constant_pcm(frames, 0.002f);
    assert(srb_trim_silence(quiet.data(), frames, -50.0, &start, &end) == frames);
    assert(srb_trim_silence(quiet.data(), frames, -60.0, &start, &end) == frames - 0);
    assert(start == 0 && end == frames);  // audible de punta a punta
}

// La mezcla de emisión aplica la envolvente: los encoders oyen el fundido.
void test_mix_read_envelope() {
    Deck d;
    d.pcm = constant_pcm(44100, 1.0f);
    d.state.store(1);
    d.duck_live.store(1.0);
    d.vols[0] = 1.0;
    d.fade_in_s = 0.5;
    d.fade_out_s = 0.5;
    d.fade_curve = 0;
    float dst[8] = {-1, -1, -1, -1, -1, -1, -1, -1};
    d.position.store(0);
    assert(srb_deck_mix_read(&d, dst, 4, 0) == 4);
    assert(std::fabs(dst[0]) < kEps);  // principio del fundido de entrada
    d.position.store(11025);
    assert(srb_deck_mix_read(&d, dst, 4, 0) == 4);
    assert(std::fabs(dst[0] - 0.5f) < 1e-5);
    d.position.store(33074);
    assert(srb_deck_mix_read(&d, dst, 4, 0) == 4);
    assert(std::fabs(dst[0] - 0.5f) < 1e-5);
    d.position.store(44099);
    assert(srb_deck_mix_read(&d, dst, 1, 0) == 1);
    assert(std::fabs(dst[0]) < kEps);  // último frame del fundido de salida
    // Un deck parado no mezcla.
    d.state.store(0);
    assert(srb_deck_mix_read(&d, dst, 4, 0) == 0);
}

// La mezcla de emisión suma la pista siguiente durante el solape.
void test_mix_read_crossfade() {
    Deck d;
    d.pcm = constant_pcm(1000, 1.0f);
    d.next_pcm = constant_pcm(1000, 0.5f);
    d.next_overlap = 200;
    d.next_armed = true;
    d.state.store(1);
    d.duck_live.store(1.0);
    d.vols[0] = 1.0;
    float dst[8] = {0};
    d.position.store(700);  // antes del solape (800)
    assert(srb_deck_mix_read(&d, dst, 4, 0) == 4);
    assert(std::fabs(dst[0] - 1.0f) < 1e-5);
    d.position.store(900);  // en el solape: 1.0 de la actual + 0.5 de la nueva
    assert(srb_deck_mix_read(&d, dst, 4, 0) == 4);
    assert(std::fabs(dst[0] - 1.5f) < 1e-5);
}

// Fundido solapado interno de punta a punta: el deck pasa a la pista
// siguiente sin cortar y la generación avisa.
void test_queue_next_end_to_end() {
    void* h = srb_deck_create();
    assert(h);
    std::vector<float> a = constant_pcm(17640, 0.25f);  // 0.4 s
    std::vector<float> b = constant_pcm(17640, 0.25f);
    assert(srb_deck_load(h, a.data(), 17640) == 17640);
    // Sin reproducción no arma: la shell encadena por la vía normal.
    assert(srb_deck_queue_next(h, b.data(), 17640, 0.15, 0.0, 0.0, 0) == 0);
    char err[256] = {0};
    assert(srb_deck_play(h, 0, 1.0, err, sizeof(err)) == 0);
    assert(srb_deck_queue_next(h, b.data(), 17640, 0.15, 0.1, 0.2, 0) == 1);
    assert(srb_deck_next_armed(h) == 1);
    const std::uint64_t gen0 = srb_deck_generation(h);
    // La generación crece al pasar a la pista siguiente (~0.4 s sonando).
    bool advanced = false;
    for (int i = 0; i < 100; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
        if (srb_deck_generation(h) > gen0) { advanced = true; break; }
    }
    assert(advanced);
    assert(srb_deck_state(h) == 1);  // sigue sonando la pista nueva
    assert(srb_deck_next_armed(h) == 0);
    // Y termina sola al acabar la pista siguiente.
    bool finished = false;
    for (int i = 0; i < 100; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
        if (srb_deck_state(h) == 2) { finished = true; break; }
    }
    assert(finished);
    srb_deck_destroy(h);
}

// Parada con fundido: la pista termina como parada (estado 0, sin avance).
void test_fade_stop() {
    void* h = srb_deck_create();
    assert(h);
    std::vector<float> a = constant_pcm(44100, 0.25f);  // 1 s
    assert(srb_deck_load(h, a.data(), 44100) == 44100);
    char err[256] = {0};
    assert(srb_deck_play(h, 0, 1.0, err, sizeof(err)) == 0);
    std::this_thread::sleep_for(std::chrono::milliseconds(100));
    assert(srb_deck_fade_stop(h, 0.15, 0) == 1);
    bool stopped = false;
    for (int i = 0; i < 100; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
        if (srb_deck_state(h) == 0) { stopped = true; break; }
    }
    assert(stopped);
    assert(srb_deck_position(h) < 44100);  // no llegó al final
    // Un deck parado no acepta parada con fundido.
    assert(srb_deck_fade_stop(h, 0.15, 0) == 0);
    srb_deck_destroy(h);
}

// Una pista puede sonar antes de EOF; el bus oye los mismos bloques y el
// último fragmento no se pierde si el tamaño no es múltiplo de 1024.
void test_stream_eof_and_mix() {
    void* h = srb_deck_create();
    assert(h && srb_deck_stream_load(h, 44100) == 0);
    auto pcm = constant_pcm(44100 * 3, 0.25f);
    assert(srb_deck_stream_write(h, pcm.data(), 44100 * 3) == 88200);
    char err[256] = {};
    assert(srb_deck_play(h, -3, 0.8, err, sizeof(err)) == 0);
    std::array<float, 2048> mix{};
    for (int i = 0; i < 100 && srb_deck_position(h) == 0; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    assert(srb_deck_state(h) == 1 && srb_deck_position(h) > 0);
    assert(srb_deck_mix_read(h, mix.data(), 1024, 0) == 1024);
    assert(std::abs(mix[0] - 0.2f) < 1e-6f);
    srb_deck_stop(h);
    assert(srb_deck_state(h) == 0 && srb_deck_stream_write(h, pcm.data(), 10) < 0);

    assert(srb_deck_stream_load(h, 0) == 0);
    assert(srb_deck_stream_write(h, pcm.data(), 1029) == 1029);
    srb_deck_stream_finish(h, 0);
    assert(srb_deck_play(h, -3, 1.0, err, sizeof(err)) == 0);
    for (int i = 0; i < 100 && srb_deck_state(h) == 1; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    assert(srb_deck_state(h) == 2 && srb_deck_position(h) == 1029);
    assert(srb_deck_mix_read(h, mix.data(), 1024, 0) == 1024);
    assert(srb_deck_mix_read(h, mix.data(), 1024, 0) == 5);
    assert(mix[0] == 0.25f && mix[10] == 0);
    srb_deck_destroy(h);
}

}  // namespace

int main() {
    test_envelope();
    test_trim();
    test_mix_read_envelope();
    test_mix_read_crossfade();
    test_queue_next_end_to_end();
    test_fade_stop();
    test_stream_eof_and_mix();
    std::puts("test_deck_fade: ok");
    return 0;
}
