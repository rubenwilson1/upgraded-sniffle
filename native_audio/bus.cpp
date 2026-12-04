// Motor C++ del bus maestro, hito H1: calculo de una salida completa.
// Equivale a mix_sources + volumen de salida + recorte del bucle Python (BroadcastMasterBus).
#include <cstddef>
#include <algorithm>
#if defined(_WIN32)
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

enum BusSourceFlag : unsigned {
    bus_relay = 1, bus_preview = 2, bus_replaced = 4, bus_event = 8, bus_allowed = 16,
    bus_uses_duck = 32, bus_uses_previous = 64, bus_uses_toks = 128, bus_uses_pad = 256,
};

struct BusSource {
    const float* samples;   // frames*2 float32
    unsigned flags;
};

struct BusOutputParams {
    int exclusive_hourly;
    int preview;
    int remote;
    float pad;
    float previous;
    float toks;
    float duck_scalar;      // usado si duck_envelope es nulo
    const float* duck_envelope;  // frames float32 o nulo
    float volume;           // 0..n, ya con mute aplicado
    int clip_programme;     // recorta antes del volumen (cadena sin VST)
};

extern "C" SRB_EXPORT int srb_bus_abi() { return 1; }

extern "C" SRB_EXPORT void srb_bus_mix_output(
    float* out, std::size_t frames, const BusSource* sources, std::size_t count,
    const BusOutputParams* p) {
    std::fill(out, out + frames * 2, 0.0f);
    for (std::size_t s = 0; s < count; ++s) {
        const unsigned f = sources[s].flags;
        const bool selected = (f & bus_allowed)
            && !(p->exclusive_hourly && (f & bus_relay))
            && !(!p->preview && (f & bus_preview))
            && !(p->remote && (f & bus_replaced) && !(f & bus_event));
        if (!selected) continue;
        const float pad = (f & bus_uses_pad) ? p->pad : 1.0f;
        const float prev = (f & bus_uses_previous) ? p->previous : 1.0f;
        const float toks = (f & bus_uses_toks) ? p->toks : 1.0f;
        const bool duck_on = f & bus_uses_duck;
        const float* x = sources[s].samples;
        for (std::size_t i = 0; i < frames; ++i) {
            const float duck = duck_on ? (p->duck_envelope ? p->duck_envelope[i] : p->duck_scalar) : 1.0f;
            const float g = pad * duck * prev * toks;
            out[2*i] += x[2*i] * g;
            out[2*i+1] += x[2*i+1] * g;
        }
    }
    if (p->clip_programme)
        for (std::size_t i = 0; i < frames * 2; ++i) out[i] = std::min(1.0f, std::max(-1.0f, out[i]));
    for (std::size_t i = 0; i < frames * 2; ++i)
        out[i] = std::min(1.0f, std::max(-1.0f, out[i] * p->volume));
}
