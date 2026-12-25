// Motor C++, hito H3b: mezcla remota — ruteo a destinos, monitor, mezcla del servidor
// y bloque remoto con jitter. Equivale al tramo remoto del bucle de mezcla de main_app.py
// y a route_received / monitor / mix_for_server de remote_audio.py. Los destinos llegan
// como índices 0..63; quien llama mantiene la tabla nombre↔índice.
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <vector>
#if defined(_WIN32)
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

// Kernels ya existentes en mixer.cpp.
extern "C" void srb_mix_add(float*, const float*, std::size_t, float);
extern "C" void srb_mix_envelope(float*, const float*, const float*, std::size_t);
extern "C" void srb_scale_float(float*, const float*, std::size_t, float);
extern "C" void srb_scale_envelope(float*, const float*, const float*, std::size_t);
extern "C" void srb_transition(float*, std::size_t, double, double, double, int);
extern "C" void srb_sanitize_clip(float*, std::size_t);
extern "C" void srb_remote_fade(float*, const float*, std::size_t, int);
extern "C" int srb_remote_jitter_plan(std::size_t, std::size_t, std::size_t, int, std::size_t*);
extern "C" void srb_resample_stereo(float*, const float*, std::size_t, std::size_t);

// Configuración por receptor para un bloque de mezcla.
struct SrbRmReceiverCfg {
    int32_t enabled;
    int32_t muted;
    int32_t automatic_active;   // enrutar a los destinos automáticos
    double volume;              // sin acotar: el ruteo la acota a 0..1, el monitor no
    uint64_t monitor_mask;      // destinos de monitor (bits 0..63)
    int32_t has_envelope;       // hay transición de evento en curso
    double env_elapsed;
    double env_duration;
    int32_t env_entering;
};

// Estado por fuente remota para el jitter (antes _remote_primed / _remote_last_sample).
struct SrbRmSource {
    int32_t primed;
    int32_t has_last;
    float last[2];
};

namespace {
struct RemoteMix {
    std::size_t frames;
    int ndest;
    std::vector<float> scratch_a;    // frames*2: volumen de ruteo / escalado de monitor
    std::vector<float> scratch_b;    // frames*2: toks
    std::vector<float> scratch_c;    // frames*2: envolvente escalada
    std::vector<float> env;          // frames
    std::vector<unsigned char> touched;
};
}  // namespace

extern "C" SRB_EXPORT int srb_rm_abi() { return 1; }

extern "C" SRB_EXPORT void* srb_rm_create(std::size_t frames, int ndest) {
    auto* s = new RemoteMix();
    s->frames = frames; s->ndest = ndest;
    s->scratch_a.resize(frames * 2); s->scratch_b.resize(frames * 2); s->scratch_c.resize(frames * 2);
    s->env.resize(frames); s->touched.resize(static_cast<std::size_t>(std::max(0, ndest)));
    return s;
}
extern "C" SRB_EXPORT void srb_rm_destroy(void* h) { delete static_cast<RemoteMix*>(h); }

// Ruteo por receptor a destinos, con ganancia toks y envolvente de evento.
// dest_acc[d] llega a cero; el primer bloque se copia y los siguientes se suman,
// como hace el bucle Python (0 + x es exactamente x en flotante).
extern "C" SRB_EXPORT void srb_rm_route_monitor_priority(
    void* h, const SrbRmReceiverCfg* cfg, int nrcv,
    const float* const* blocks, std::uint64_t auto_mask,
    double toks_gain, double rate,
    std::uint64_t* routed_masks, float* const* dest_acc, int ndest,
    const std::uint64_t* prefer_monitor_masks) {
    auto* s = static_cast<RemoteMix*>(h);
    if (!s || !cfg || !blocks || !routed_masks || !dest_acc || ndest < 0) return;
    const std::size_t frames = s->frames;
    const std::uint64_t valid_dest = ndest >= 64 ? ~std::uint64_t(0) : (std::uint64_t(1) << ndest) - 1;
    std::fill(s->touched.begin(), s->touched.end(), 0);
    for (int i = 0; i < nrcv; ++i) {
        routed_masks[i] = 0;
        const float* block = blocks[i];
        if (!block) continue;
        const SrbRmReceiverCfg& c = cfg[i];
        if (!c.enabled || c.muted) continue;
        std::uint64_t mask = c.automatic_active ? auto_mask : 0;
        if (!mask) continue;
        // Keep programme presence even if its audio copy is replaced in headphones.
        routed_masks[i] = mask & valid_dest;
        if (prefer_monitor_masks) mask &= ~prefer_monitor_masks[i];
        if (!mask) continue;
        const double volume = std::clamp(c.volume, 0.0, 1.0);
        const float* env = nullptr;
        if (c.has_envelope) {
            srb_transition(s->env.data(), frames, c.env_elapsed, c.env_duration, rate, c.env_entering);
            env = s->env.data();
        }
        float* scaled = s->scratch_a.data();
        if (volume == 1.0) std::memcpy(scaled, block, frames * 2 * sizeof(float));
        else srb_scale_float(scaled, block, frames * 2, static_cast<float>(volume));
        for (int d = 0; d < ndest && d < 64; ++d) {
            if (!(mask & (std::uint64_t(1) << d))) continue;
            const float* routed = scaled;
            if (toks_gain != 1.0) {
                srb_scale_float(s->scratch_b.data(), scaled, frames * 2, static_cast<float>(toks_gain));
                routed = s->scratch_b.data();
            }
            if (env) {
                if (s->touched[d]) {
                    srb_mix_envelope(dest_acc[d], routed, env, frames);
                } else {
                    srb_scale_envelope(s->scratch_c.data(), routed, env, frames);
                    std::memcpy(dest_acc[d], s->scratch_c.data(), frames * 2 * sizeof(float));
                }
            } else if (s->touched[d]) {
                srb_mix_add(dest_acc[d], routed, frames, 1.0f);
            } else {
                std::memcpy(dest_acc[d], routed, frames * 2 * sizeof(float));
            }
            s->touched[d] = 1;
        }
    }
}

extern "C" SRB_EXPORT void srb_rm_route(
    void* h, const SrbRmReceiverCfg* cfg, int nrcv,
    const float* const* blocks, std::uint64_t auto_mask, double toks_gain, double rate,
    std::uint64_t* routed_masks, float* const* dest_acc, int ndest) {
    srb_rm_route_monitor_priority(h, cfg, nrcv, blocks, auto_mask, toks_gain, rate,
                                  routed_masks, dest_acc, ndest, nullptr);
}

// Monitor manual: siempre conserva el bloque previo al fundido y su propio volumen.
extern "C" SRB_EXPORT void srb_rm_monitor(
    void* h, const SrbRmReceiverCfg* cfg,
    const float* const* blocks, const int* slot_order, int nslots,
    const std::uint64_t* routed_masks, int event_active,
    float* const* mon_acc, int ndest) {
    auto* s = static_cast<RemoteMix*>(h);
    if (!s || !cfg || !blocks || !slot_order || !routed_masks || !mon_acc) return;
    (void)routed_masks;
    (void)event_active;
    const std::size_t frames = s->frames;
    std::fill(s->touched.begin(), s->touched.end(), 0);
    for (int k = 0; k < nslots; ++k) {
        const int i = slot_order[k];
        const float* block = blocks[i];
        if (!block) continue;
        const SrbRmReceiverCfg& c = cfg[i];
        if (!c.enabled) continue;
        const std::uint64_t mask = c.monitor_mask;
        if (!mask) continue;
        srb_scale_float(s->scratch_a.data(), block, frames * 2, static_cast<float>(c.volume));
        for (int d = 0; d < ndest && d < 64; ++d) {
            if (!(mask & (std::uint64_t(1) << d))) continue;
            if (s->touched[d]) srb_mix_add(mon_acc[d], s->scratch_a.data(), frames, 1.0f);
            else std::memcpy(mon_acc[d], s->scratch_a.data(), frames * 2 * sizeof(float));
            s->touched[d] = 1;
        }
    }
}

// Mezcla del servidor: suma de las fuentes seleccionadas (ganancia escalar o envolvente)
// y saneado final, como mix_for_server + sanitize_clip_inplace.
extern "C" SRB_EXPORT void srb_rm_server(
    float* out, const float* const* blocks, const float* const* envelopes,
    const float* gains, int count, std::size_t frames) {
    if (!out || !blocks) return;
    std::memset(out, 0, frames * 2 * sizeof(float));
    for (int i = 0; i < count; ++i) {
        if (!blocks[i]) continue;
        if (envelopes && envelopes[i]) srb_mix_envelope(out, blocks[i], envelopes[i], frames);
        else srb_mix_add(out, blocks[i], frames, gains ? gains[i] : 1.0f);
    }
    srb_sanitize_clip(out, frames * 2);
}

// Jitter: decisión de lectura (reutiliza srb_remote_jitter_plan) y estado primed.
// status: 0 esperar, 1 leer count muestras, -1 hueco (usar srb_rm_remote_gap).
extern "C" SRB_EXPORT int srb_rm_remote_plan(
    SrbRmSource* st, std::size_t available, std::size_t target, std::size_t block, std::size_t* count) {
    if (!st) return 0;
    const int status = srb_remote_jitter_plan(available, target, block, st->primed, count);
    if (status > 0) st->primed = 1;
    else if (status < 0) st->primed = 0;
    return status;
}

// Bloque remoto leído: remuestrea si hace falta, fundido de entrada la primera vez
// y guarda la última muestra para un posible hueco.
extern "C" SRB_EXPORT void srb_rm_remote_block(
    SrbRmSource* st, const float* raw, std::size_t count,
    float* out, std::size_t block, double rate) {
    if (!st || !out || !raw || !block) return;
    if (count != block) srb_resample_stereo(out, raw, count, block);
    else std::memcpy(out, raw, block * 2 * sizeof(float));
    if (!st->has_last) {
        std::size_t n = static_cast<std::size_t>(rate / 200);
        if (n < 1) n = 1;
        if (n > block) n = block;
        srb_remote_fade(out, nullptr, n, 1);
    }
    st->last[0] = out[(block - 1) * 2];
    st->last[1] = out[(block - 1) * 2 + 1];
    st->has_last = 1;
}

// Hueco de jitter: fundido de salida desde la última muestra. 0 si no hay muestra previa
// (quien llama entonces no emite bloque, como el None de _pop_remote_frames).
extern "C" SRB_EXPORT int srb_rm_remote_gap(SrbRmSource* st, float* out, std::size_t block, double rate) {
    if (!st || !st->has_last) return 0;
    std::memset(out, 0, block * 2 * sizeof(float));
    std::size_t n = static_cast<std::size_t>(rate / 200);
    if (n < 1) n = 1;
    if (n > block) n = block;
    srb_remote_fade(out, st->last, n, 0);
    st->primed = 0;
    st->has_last = 0;
    return 1;
}
