// Motor C++, hito H3a: estado por receptor remoto (silencio y fundidos) de RemoteAudioRouter.
// Equivale a advance_missing_audio, detect_silence y apply_fade de remote_audio.py.
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstring>
#include <mutex>
#include <vector>
#if defined(_WIN32)
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

extern "C" int srb_receiver_state(std::size_t*, double*, std::size_t, int, int, double, double, double, double);
extern "C" float srb_peak(const float*, std::size_t);
extern "C" float srb_remote_gain_ramp(float*, const float*, std::size_t, std::size_t, double, double);

namespace {
constexpr int kReceivers = 10;
struct Receiver {
    int enabled = 0, muted = 1, automatic_active = 0, silence_enabled = 0;
    double volume = 1.0, silence_db = -55.0, silence_seconds = 2.0, fade_in = 0.0, fade_out = 0.0;
    std::size_t silence_frames = 0;
    int silent = 0;
    double fade_gain = 0.0;
};
struct Router {
    std::mutex m;
    Receiver r[kReceivers];
};
}  // namespace

extern "C" SRB_EXPORT int srb_rr_abi() { return 1; }
extern "C" SRB_EXPORT void* srb_rr_create() { return new Router(); }
extern "C" SRB_EXPORT void srb_rr_destroy(void* h) { delete static_cast<Router*>(h); }

extern "C" SRB_EXPORT void srb_rr_config(void* h, int i, int enabled, int muted, int automatic_active,
    double volume, int silence_enabled, double silence_db, double silence_seconds,
    double fade_in, double fade_out) {
    auto* s = static_cast<Router*>(h);
    if (!s || i < 0 || i >= kReceivers) return;
    std::lock_guard<std::mutex> lock(s->m);
    Receiver& r = s->r[i];
    r.enabled = enabled; r.muted = muted; r.automatic_active = automatic_active; r.volume = volume;
    if (r.silence_enabled != silence_enabled || r.silence_db != silence_db || r.silence_seconds != silence_seconds) {
        r.silence_frames = 0;
        r.silent = 0;
    }
    r.silence_enabled = silence_enabled; r.silence_db = silence_db; r.silence_seconds = silence_seconds;
    r.fade_in = fade_in; r.fade_out = fade_out;
}

extern "C" SRB_EXPORT void srb_rr_reset(void* h, int i) {
    auto* s = static_cast<Router*>(h);
    if (!s || i < 0 || i >= kReceivers) return;
    std::lock_guard<std::mutex> lock(s->m);
    s->r[i].silence_frames = 0; s->r[i].silent = 0; s->r[i].fade_gain = 0.0;
}

extern "C" SRB_EXPORT int srb_rr_advance_missing(void* h, int i, std::size_t frames, double rate) {
    auto* s = static_cast<Router*>(h);
    if (!s || i < 0 || i >= kReceivers) return 0;
    std::lock_guard<std::mutex> lock(s->m);
    Receiver& r = s->r[i];
    const double fade_frames = r.fade_out > 0 ? std::max(1.0, r.fade_out * rate) : 0.0;
    r.silent = srb_receiver_state(&r.silence_frames, &r.fade_gain, frames, r.enabled && r.silence_enabled, 1,
                                  0.0, 0.0, rate * r.silence_seconds, fade_frames);
    return r.silent;
}

extern "C" SRB_EXPORT int srb_rr_detect_silence(void* h, int i, const float* pcm, std::size_t frames, double rate) {
    auto* s = static_cast<Router*>(h);
    if (!s || i < 0 || i >= kReceivers) return 0;
    std::lock_guard<std::mutex> lock(s->m);
    Receiver& r = s->r[i];
    if (!r.enabled || !r.silence_enabled) { r.silence_frames = 0; r.silent = 0; return 0; }
    const double peak = frames ? srb_peak(pcm, frames * 2) : 0.0;
    const double threshold = std::pow(10.0, r.silence_db / 20.0);
    double unused = r.fade_gain;
    r.silent = srb_receiver_state(&r.silence_frames, &unused, frames, 1, 0, peak, threshold, rate * r.silence_seconds, 0.0);
    return r.silent;
}

// Escribe en out (frames*2 floats) el bloque con fundido; actualiza el estado.
extern "C" SRB_EXPORT void srb_rr_apply_fade(void* h, int i, const float* pcm, float* out, std::size_t frames,
                                             double rate, int audible) {
    auto* s = static_cast<Router*>(h);
    if (!s || i < 0 || i >= kReceivers) { if (out && pcm) std::memcpy(out, pcm, frames * 8); return; }
    std::lock_guard<std::mutex> lock(s->m);
    Receiver& r = s->r[i];
    const double target = (audible && r.enabled && !r.muted) ? 1.0 : 0.0;
    const double start = r.fade_gain;
    const double duration = target > start ? r.fade_in : r.fade_out;
    if (duration <= 0 || start == target) {
        r.fade_gain = target;
        if (target == 1.0) std::memcpy(out, pcm, frames * 2 * sizeof(float));
        else for (std::size_t k = 0; k < frames * 2; ++k) out[k] = pcm[k] * float(target);
        return;
    }
    const double step = 1.0 / std::max(1.0, duration * rate);
    const double direction = target > start ? 1.0 : -1.0;
    r.fade_gain = srb_remote_gain_ramp(out, pcm, frames, 2, start, direction * step);
}

// Ganancia de ruteo (volumen acotado a 0..1) o -1 si el receptor no emite (apagado o silenciado).
extern "C" SRB_EXPORT double srb_rr_route_gain(void* h, int i) {
    auto* s = static_cast<Router*>(h);
    if (!s || i < 0 || i >= kReceivers) return -1.0;
    std::lock_guard<std::mutex> lock(s->m);
    const Receiver& r = s->r[i];
    if (!r.enabled || r.muted) return -1.0;
    return std::max(0.0, std::min(1.0, r.volume));
}

extern "C" SRB_EXPORT void srb_rr_state(void* h, int i, std::size_t* silence_frames, int* silent, double* fade_gain) {
    auto* s = static_cast<Router*>(h);
    if (!s || i < 0 || i >= kReceivers) return;
    std::lock_guard<std::mutex> lock(s->m);
    if (silence_frames) *silence_frames = s->r[i].silence_frames;
    if (silent) *silent = s->r[i].silent;
    if (fade_gain) *fade_gain = s->r[i].fade_gain;
}
