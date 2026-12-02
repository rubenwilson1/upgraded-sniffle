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
