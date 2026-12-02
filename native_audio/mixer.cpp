#include <cstddef>
#if defined(_WIN32)
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif
extern "C" {
SRB_EXPORT int srb_audio_abi() { return 1; }
SRB_EXPORT void srb_mix_add(float* dst, const float* src, std::size_t frames, float gain) {
    for (std::size_t i = 0; i < frames * 2; ++i) dst[i] += src[i] * gain;
}
SRB_EXPORT void srb_mix_envelope(float* dst, const float* src, const float* gain, std::size_t frames) {
    for (std::size_t i = 0; i < frames; ++i) {
        dst[2*i] += src[2*i] * gain[i];
        dst[2*i+1] += src[2*i+1] * gain[i];
    }
}
}

extern "C" SRB_EXPORT void srb_resample_stereo(float* dst, const float* src, std::size_t in_frames, std::size_t out_frames) {
    if (!in_frames || !out_frames) return;
    const double step = out_frames > 1 ? double(in_frames - 1) / double(out_frames - 1) : 0.0;
    for (std::size_t i = 0; i < out_frames; ++i) {
        const double pos = i == out_frames - 1 && out_frames > 1 ? double(in_frames - 1) : i * step;
        const auto lo = static_cast<std::size_t>(pos);
        const auto hi = lo + 1 < in_frames ? lo + 1 : lo;
        const double frac = pos - lo;
        for (std::size_t ch = 0; ch < 2; ++ch) {
            const double a = src[2*lo+ch], b = src[2*hi+ch];
            dst[2*i+ch] = static_cast<float>(a + (b-a)*frac);
        }
    }
}
