// Cadena de efectos de canal (micro/línea) en C++: puerta de ruido, chorus,
// flanger, delay estéreo y reverb principal + reverb de monitor, con el estado
// y los parámetros viviendo aquí en vez de en objetos Python.
//
// Replica exactamente la secuencia del hilo de entrada de main_app.py
// (_process_worker): gate -> chorus -> flanger = base; delay(base) = delayed;
// reverb_monitor(base) y reverb_principal(delayed); salidas wet + variantes
// (none=delay base, delay, reverb). Los cómputos llaman a los mismos kernels
// de mixer.cpp que ya usaba el camino Python, así que el resultado es
// bit a bit el mismo que la cadena nativa anterior.
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstring>
#include <vector>

#ifdef _WIN32
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

// Kernels de mixer.cpp (misma biblioteca).
extern "C" int srb_noise_gate(
    float* dst, const float* src, std::size_t frames, double sample_rate,
    double threshold_db, double attack_ms, double hold_ms, double release_ms,
    double reduction_db, double* gain, double* hold_samples);
extern "C" void srb_stereo_delay(float* dst, const float* src, std::size_t frames,
    std::size_t channels, float* left, float* right, std::size_t capacity,
    std::size_t pos, std::size_t dl, std::size_t dr, float fb, float dry, float wet);
extern "C" void srb_modulated_delay_ring(float* dst, const float* src,
    float* ring, std::size_t history, std::size_t frames, std::size_t* cursor,
    double sr, double phase, double rate, double depth, double delay,
    double width, double mix);

// Misma disposición que en mixer.cpp (POD, definición idéntica).
struct ReverbFilterState {
    float* buffer;
    std::size_t delay;
    std::size_t position;
    double history;
    float feedback;
};
extern "C" void srb_reverb_process(
    float* dst, const float* src, std::size_t frames,
    float* predelay, std::size_t capacity, std::size_t position, std::size_t delay,
    ReverbFilterState* input_diffusers, ReverbFilterState* combs,
    ReverbFilterState* output_diffusers,
    float* diff0, float* diff1, float* left, float* right,
    float feedback, double damping, float normalization,
    float w1, float w2, float dry, float wet);

namespace {

constexpr double kPi = 3.14159265358979323846;

// Chorus o flanger: retardo modulado con anillo propio (mirror de
// StereoChorusEffect / StereoFlangerEffect de main_app.py).
struct ModFx {
    explicit ModFx(double seconds) : seconds_(seconds) {}
    double seconds_;
    double phase = 0.0;
    std::vector<float> ring;
    std::size_t cursor = 0;

    void run(const float* in, std::size_t frames, float* out, int sr,
             double rate, double depth, double delay, double width, double mix) {
        const std::size_t size = static_cast<std::size_t>(std::max(1, sr) * seconds_) + 4;
        if (ring.size() != size * 2) {  // anillo estéreo: size filas x 2 canales
            ring.assign(size * 2, 0.0f);
            cursor = 0;
        }
        srb_modulated_delay_ring(out, in, ring.data(), size, frames, &cursor,
                                 sr, phase, rate, depth, delay, width, mix);
        phase = std::fmod(phase + frames * 2.0 * kPi * rate / sr, 2.0 * kPi);
    }
};

// Delay estéreo con realimentación (mirror de StereoDelayEffect de delay.py;
// la capacidad inicial es la del constructor Python: 1500 ms a 44100 Hz).
struct DelayFx {
    std::vector<float> left, right;
    std::size_t max_samples = 0;
    std::size_t pos = 0;

    void reset() {
        std::fill(left.begin(), left.end(), 0.0f);
        std::fill(right.begin(), right.end(), 0.0f);
        pos = 0;
    }

    void run(const float* in, std::size_t frames, float* out, int sr,
             double left_ms, double right_ms, double feedback, double mix) {
        std::size_t dl = std::max<std::size_t>(1, static_cast<std::size_t>(left_ms / 1000.0 * sr));
        std::size_t dr = std::max<std::size_t>(1, static_cast<std::size_t>(right_ms / 1000.0 * sr));
        if (max_samples == 0)
            max_samples = static_cast<std::size_t>(1.5 * 44100) + 4096;
        const std::size_t req = std::max(dl, dr) + 1;
        if (left.empty() || req >= max_samples) {
            max_samples = std::max(max_samples, req + 4096);
            left.assign(max_samples, 0.0f);
            right.assign(max_samples, 0.0f);
            pos = 0;
        }
        dl = std::min(dl, max_samples - 1);
        dr = std::min(dr, max_samples - 1);
        const float fb = static_cast<float>(std::min(0.95, std::max(0.0, feedback)));
        const float mx = static_cast<float>(std::min(1.0, std::max(0.0, mix)));
        srb_stereo_delay(out, in, frames, 2, left.data(), right.data(),
                         max_samples, pos, dl, dr, fb, 1.0f - mx, mx);
        pos = (pos + frames) % max_samples;
    }
};

// Reverb de ultra-alta densidad (mirror de StereoReverbEffect de rever.py;
// el sample rate queda fijado en la construcción, como en el camino actual).
struct ReverbCore {
    explicit ReverbCore(int sr) { build(sr); }

    static constexpr std::size_t kInDiff = 4, kCombs = 16, kOutDiff = 4;
    std::size_t max_predelay = 0, predelay_pos = 0;
    std::vector<float> predelay_buf;
    ReverbFilterState in_diff[kInDiff] = {};
    ReverbFilterState combs[kCombs] = {};
    ReverbFilterState out_diff[kOutDiff] = {};
    std::vector<std::vector<float>> storage;
    std::vector<float> diff0, diff1, acc_l, acc_r;
    bool was_enabled = false;

    void build(int sr) {
        sr = std::max(8000, sr);
        const double f = sr / 44100.0;
        max_predelay = static_cast<std::size_t>(0.500 * sr) + 4096;
        predelay_buf.assign(max_predelay, 0.0f);
        predelay_pos = 0;
        const int in_taps[kInDiff] = {353, 587, 821, 1117};
        const int comb_l[8] = {2251, 2411, 2617, 2791, 2969, 3163, 3343, 3527};
        const int comb_r[8] = {2281, 2437, 2633, 2819, 2999, 3187, 3371, 3559};
        const int out_taps[kOutDiff] = {1259, 443, 1289, 461};
        storage.clear();
        auto make = [&](ReverbFilterState& st, int tap, float fb) {
            st.delay = static_cast<std::size_t>(std::max(1, static_cast<int>(tap * f)));
            st.position = 0;
            st.history = 0.0;
            st.feedback = fb;
            storage.emplace_back(st.delay, 0.0f);
            st.buffer = storage.back().data();
        };
        for (std::size_t i = 0; i < kInDiff; ++i) make(in_diff[i], in_taps[i], 0.55f);
        for (std::size_t i = 0; i < 8; ++i) make(combs[i], comb_l[i], 0.0f);
        for (std::size_t i = 0; i < 8; ++i) make(combs[8 + i], comb_r[i], 0.0f);
        for (std::size_t i = 0; i < kOutDiff; ++i) make(out_diff[i], out_taps[i], 0.5f);
        was_enabled = false;
    }

    void reset() {
        std::fill(predelay_buf.begin(), predelay_buf.end(), 0.0f);
        predelay_pos = 0;
        for (auto& buf : storage) std::fill(buf.begin(), buf.end(), 0.0f);
        for (auto* set : {in_diff, combs, out_diff})
            for (std::size_t i = 0; i < (set == combs ? kCombs : kInDiff); ++i) {
                set[i].position = 0;
                set[i].history = 0.0;
            }
    }

    void process(const float* in, std::size_t frames, float* out,
                 double predelay_ms, double decay, double damping,
                 double width, double mix, int sr) {
        if (!was_enabled) {
            reset();
            was_enabled = true;
        }
        const double fb_d = std::min(0.97, std::max(0.40, 0.65 + (decay / 24.0) * 0.32));
        const double damp = std::min(0.75, std::max(0.01, damping * 0.45));
        const float norm = static_cast<float>(std::sqrt(std::max(0.05, 1.0 - fb_d * fb_d)) * 0.34);
        const std::size_t max_p = static_cast<std::size_t>(0.500 * sr);
        const std::size_t p_samples = std::min(max_p,
            static_cast<std::size_t>(std::max(0.0, predelay_ms) / 1000.0 * sr));
        const float w1 = static_cast<float>((1.0 + width) * 0.5);
        const float w2 = static_cast<float>((1.0 - width) * 0.5);
        const double mix_c = std::min(1.0, std::max(0.0, mix));
        const float dry = static_cast<float>(1.0 - mix_c * 0.35);
        const float wet = static_cast<float>(mix_c * 1.45);
        const std::size_t max_chunk = std::min<std::size_t>(2048, max_predelay - max_p);
        if (diff0.size() < max_chunk) {
            diff0.assign(max_chunk, 0.0f);
            diff1.assign(max_chunk, 0.0f);
            acc_l.assign(max_chunk, 0.0f);
            acc_r.assign(max_chunk, 0.0f);
        }
        for (std::size_t start = 0; start < frames; start += max_chunk) {
            const std::size_t m = std::min(max_chunk, frames - start);
            srb_reverb_process(out + 2 * start, in + 2 * start, m,
                               predelay_buf.data(), max_predelay, predelay_pos, p_samples,
                               in_diff, combs, out_diff,
                               diff0.data(), diff1.data(), acc_l.data(), acc_r.data(),
                               static_cast<float>(fb_d), damp, norm, w1, w2, dry, wet);
            predelay_pos = (predelay_pos + m) % max_predelay;
        }
        for (std::size_t i = 0; i < frames * 2; ++i)
            out[i] = std::min(1.0f, std::max(-1.0f, out[i]));
    }
};

struct ChannelChain {
    int sample_rate = 44100;

    bool gate_on = false;
    double gate_threshold = -42.0, gate_attack = 10.0, gate_hold = 40.0;
    double gate_release = 180.0, gate_reduction = -80.0;
    double gate_gain = 0.0, gate_hold_samples = 0.0;

    bool chorus_on = false;
    double chorus_rate = 0.8, chorus_depth = 3.0, chorus_delay = 15.0;
    double chorus_width = 100.0, chorus_mix = 30.0;
    ModFx chorus{0.065};

    bool flanger_on = false;
    double flanger_rate = 0.3, flanger_depth = 2.0, flanger_delay = 3.0;
    double flanger_width = 100.0, flanger_mix = 35.0;
    ModFx flanger{0.025};

    bool delay_on = false;
    double delay_left = 180.0, delay_right = 320.0, delay_feedback = 0.35, delay_mix = 0.30;
    DelayFx delay;

    bool reverb_on = false;
    double rev_predelay = 40.0, rev_decay = 20.0, rev_damping = 0.25;
    double rev_width = 0.95, rev_mix = 0.45;
    ReverbCore reverb_main{44100};
    ReverbCore reverb_solo{44100};

    std::vector<float> tmp_a, tmp_b, tmp_d;

    ChannelChain() {
        const std::size_t initial = 8192;
        tmp_a.assign(initial, 0.0f);
        tmp_b.assign(initial, 0.0f);
        tmp_d.assign(initial, 0.0f);
    }

    void ensure(std::size_t frames) {
        if (tmp_a.size() < frames * 2) {
            tmp_a.assign(frames * 2, 0.0f);
            tmp_b.assign(frames * 2, 0.0f);
            tmp_d.assign(frames * 2, 0.0f);
        }
    }

    void process(const float* in, std::size_t frames,
                 float* wet, float* v_none, float* v_delay, float* v_reverb) {
        ensure(frames);
        const std::size_t n = frames * 2;
        const float* base = in;
        if (gate_on) {
            const int changed = srb_noise_gate(tmp_a.data(), in, frames, sample_rate,
                gate_threshold, gate_attack, gate_hold, gate_release, gate_reduction,
                &gate_gain, &gate_hold_samples);
            if (changed) base = tmp_a.data();
        }
        if (chorus_on) {
            chorus.run(base, frames, tmp_b.data(), sample_rate,
                       chorus_rate, chorus_depth, chorus_delay, chorus_width, chorus_mix / 100.0);
            base = tmp_b.data();
        }
        if (flanger_on) {
            flanger.run(base, frames, tmp_a.data(), sample_rate,
                        flanger_rate, flanger_depth, flanger_delay, flanger_width, flanger_mix / 100.0);
            base = tmp_a.data();
        }
        std::memcpy(v_none, base, n * sizeof(float));

        const float* delayed = base;
        if (delay_on) {
            delay.run(base, frames, tmp_d.data(), sample_rate,
                      delay_left, delay_right, delay_feedback, delay_mix);
            delayed = tmp_d.data();
        }
        std::memcpy(v_delay, delayed, n * sizeof(float));

        if (reverb_on) {
            reverb_solo.process(base, frames, v_reverb,
                                rev_predelay, rev_decay, rev_damping, rev_width, rev_mix, 44100);
            reverb_main.process(delayed, frames, wet,
                                rev_predelay, rev_decay, rev_damping, rev_width, rev_mix, 44100);
        } else {
            // En el camino Python el worker no llama process() con la reverb
            // desactivada, así que _was_enabled queda True y la cola persiste
            // al reactivar. Se replica: no tocar was_enabled aquí.
            std::memcpy(v_reverb, base, n * sizeof(float));
            std::memcpy(wet, delayed, n * sizeof(float));
        }
    }
};

ChannelChain* chain(void* h) { return static_cast<ChannelChain*>(h); }

}  // namespace

extern "C" SRB_EXPORT void* srb_chan_create(int sample_rate) {
    auto* c = new ChannelChain();
    c->sample_rate = std::max(8000, sample_rate);
    return c;
}

extern "C" SRB_EXPORT void srb_chan_destroy(void* h) { delete chain(h); }

extern "C" SRB_EXPORT void srb_chan_set_sample_rate(void* h, int sample_rate) {
    ChannelChain* c = chain(h);
    if (c) c->sample_rate = std::max(8000, sample_rate);
}

extern "C" SRB_EXPORT void srb_chan_set_gate(void* h, int enabled, double threshold_db,
    double attack_ms, double hold_ms, double release_ms, double reduction_db) {
    ChannelChain* c = chain(h);
    if (!c) return;
    c->gate_on = enabled != 0;
    c->gate_threshold = threshold_db;
    c->gate_attack = attack_ms;
    c->gate_hold = hold_ms;
    c->gate_release = release_ms;
    c->gate_reduction = reduction_db;
}

extern "C" SRB_EXPORT void srb_chan_set_mod(void* h, int which, int enabled, double rate,
    double depth, double delay, double width, double mix) {
    ChannelChain* c = chain(h);
    if (!c) return;
    bool& on = which == 0 ? c->chorus_on : c->flanger_on;
    on = enabled != 0;
    double* dst = which == 0 ? &c->chorus_rate : &c->flanger_rate;
    dst[0] = rate; dst[1] = depth; dst[2] = delay; dst[3] = width; dst[4] = mix;
}

extern "C" SRB_EXPORT void srb_chan_set_delay(void* h, int enabled, double left_ms,
    double right_ms, double feedback, double mix) {
    ChannelChain* c = chain(h);
    if (!c) return;
    const bool now = enabled != 0;
    if (c->delay_on && !now) c->delay.reset();  // como el diálogo de delay.py
    c->delay_on = now;
    c->delay_left = left_ms;
    c->delay_right = right_ms;
    c->delay_feedback = feedback;
    c->delay_mix = mix;
}

extern "C" SRB_EXPORT void srb_chan_set_reverb(void* h, int enabled, double predelay_ms,
    double decay, double damping, double width, double mix) {
    ChannelChain* c = chain(h);
    if (!c) return;
    c->reverb_on = enabled != 0;
    c->rev_predelay = predelay_ms;
    c->rev_decay = decay;
    c->rev_damping = damping;
    c->rev_width = width;
    c->rev_mix = mix;
}

extern "C" SRB_EXPORT void srb_chan_process(void* h, const float* in, std::size_t frames,
    float* wet, float* v_none, float* v_delay, float* v_reverb) {
    ChannelChain* c = chain(h);
    if (!c || !in || !frames) return;
    c->process(in, frames, wet, v_none, v_delay, v_reverb);
}
