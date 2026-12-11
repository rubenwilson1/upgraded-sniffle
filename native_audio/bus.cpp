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

extern "C" SRB_EXPORT int srb_bus_abi() { return 2; }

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


// ---------------------------------------------------------------------------
// H2: Bus con hilo propio. API plana; Python empuja audio y lee salidas (sin callbacks).
// Capas de fuente: 0 mojada (wet), 1 seca (dry), 2 variante delay, 3 variante reverb, 4 sin delay ni reverb.
// ---------------------------------------------------------------------------
#include <string>
#include <vector>
#include <deque>
#include <map>
#include <unordered_map>
#include <mutex>
#include <thread>
#include <atomic>
#include <chrono>
#include <cstring>
#include <cmath>
#include <memory>

struct DuckState { double manual_gain, auto_gain, voice_until; };
extern "C" int srb_duck_control(float*, std::size_t, double, DuckState*, double, int, int, double,
                                double, int, double, double, double, double, double);
extern "C" float srb_voice_rms(const float*, std::size_t);

namespace {
using Clock = std::chrono::steady_clock;
double now_s() { return std::chrono::duration<double>(Clock::now().time_since_epoch()).count(); }

struct BusOutput {
    float volume = 1.0f;
    bool has_routes = false;
    std::unordered_map<std::string, bool> routes;
    bool preview_output = false;
    bool remote = false;
    bool processed = true;
    int variant = 0;               // 0 ambas, 1 solo delay, 2 solo reverb, 3 ninguna
    std::deque<std::vector<float>> queue;
    unsigned long long produced = 0, dropped = 0;
};

struct Fade { double end = 0.0, duration = 5.0; bool on = false; };
float fade_gain(const Fade& f, double now) {
    if (!f.on || f.duration <= 0) return 1.0f;
    return float(std::max(0.0, std::min(1.0, (f.end - now) / f.duration)));
}

unsigned role_flags(const std::string& id) {
    unsigned f = 0;
    if (id == "relay") f |= bus_relay | bus_replaced | bus_uses_previous | bus_uses_duck | bus_uses_toks;
    if (id == "preview" || id.rfind("monitor_fx:", 0) == 0) f |= bus_preview;
    if (id == "deck_1_Principal" || id == "deck_5_Principal B" || id == "deck_2_Sinton\xc3\xad" "as")
        f |= bus_replaced | bus_uses_pad | bus_uses_previous | bus_uses_duck;
    if (id == "deck_3_Auxiliar") f |= bus_uses_duck;
    return f;
}

struct Bus {
    std::size_t block;
    int rate;
    std::mutex mutex;
    std::map<std::string, std::deque<float>> layers[5];
    std::vector<BusOutput> outputs;
    std::map<std::string, unsigned> extra_flags;
    BusOutputParams params{};
    // ducking
    bool duck_voice_enabled = false; double duck_threshold = 0.0, duck_hold_ms = 0.0;
    double manual_floor = 1.0, manual_down = 0.0, manual_up = 0.0;
    double auto_floor = 1.0, auto_down = 0.0, auto_up = 0.0;
    bool manual_active = false;
    DuckState duck{1.0, 1.0, 0.0};
    std::map<std::string, bool> voice_sources;   // id -> activo
    // pisador (atenuacion de musica mientras suena) y fundidos
    bool pisador_playing = false; float pisador_target = 1.0f; float pisador_duck = 1.0f;
    Fade toks, previous;
    std::thread worker;
    std::atomic<bool> stop{false};
    std::atomic<unsigned long long> ticks{0};
    std::size_t max_queue = 3;
};

std::vector<float> pop_block(std::deque<float>& q, std::size_t block) {
    std::vector<float> blk(block * 2, 0.0f);
    std::size_t n = std::min(q.size(), blk.size());
    for (std::size_t i = 0; i < n; ++i) { blk[i] = q.front(); q.pop_front(); }
    return blk;
}

void bus_tick(Bus& b) {
    std::lock_guard<std::mutex> lock(b.mutex);
    const double now = now_s();
    std::map<std::string, std::vector<float>> got[5];
    for (int l = 0; l < 5; ++l)
        for (auto& kv : b.layers[l]) got[l][kv.first] = pop_block(kv.second, b.block);

    // ducking: voz sobre las entradas secas configuradas
    int voice = 0;
    if (b.duck_voice_enabled)
        for (auto& vs : b.voice_sources) {
            auto it = got[1].find(vs.first);
            if (vs.second && it != got[1].end() && srb_voice_rms(it->second.data(), b.block) >= b.duck_threshold) { voice = 1; break; }
        }
    std::vector<float> envelope(b.block);
    const int varies = srb_duck_control(envelope.data(), b.block, b.rate, &b.duck, now,
        b.duck_voice_enabled ? 1 : 0, voice, b.duck_hold_ms, b.manual_floor, b.manual_active ? 1 : 0,
        b.manual_down, b.manual_up, b.auto_floor, b.auto_down, b.auto_up);
    const float duck_scalar = float(std::min(b.duck.manual_gain, b.duck.auto_gain));
    b.pisador_duck += (b.pisador_target - b.pisador_duck) * 0.35f;
    if (!b.pisador_playing) b.pisador_target = 1.0f;

    for (auto& out : b.outputs) {
        std::vector<std::pair<std::string, const std::vector<float>*>> chosen;
        if (!out.processed) {
            for (auto& kv : got[1]) chosen.push_back({kv.first, &kv.second});
        } else {
            std::map<std::string, const std::vector<float>*> pick;
            for (auto& kv : got[0]) pick[kv.first] = &kv.second;
            if (out.variant >= 1 && out.variant <= 3)
                for (auto& kv : got[out.variant + 1]) pick[kv.first] = &kv.second;
            for (auto& kv : pick) chosen.push_back(kv);
        }
        std::vector<BusSource> srcs;
        for (auto& c : chosen) {
            unsigned f = role_flags(c.first);
            auto ex = b.extra_flags.find(c.first);
            if (ex != b.extra_flags.end()) f |= ex->second;
            bool allowed;
            if (!out.has_routes) allowed = true;
            else {
                auto r = out.routes.find(c.first);
                bool hardware = c.first.rfind("mic_", 0) == 0 || c.first.rfind("line_", 0) == 0
                    || c.first.rfind("monitor_fx:", 0) == 0;
                allowed = r != out.routes.end() ? r->second : !hardware;
            }
            if (allowed) f |= bus_allowed;
            srcs.push_back({c.second->data(), f});
        }
        BusOutputParams p = b.params;
        p.pad = b.pisador_duck;
        p.previous = fade_gain(b.previous, now);
        p.toks = fade_gain(b.toks, now);
        p.volume = out.volume;
        p.preview = out.preview_output ? 1 : 0;
        p.remote = out.remote ? 1 : 0;
        if (varies) { p.duck_envelope = envelope.data(); } else { p.duck_envelope = nullptr; p.duck_scalar = duck_scalar; }
        std::vector<float> mixed(b.block * 2);
        srb_bus_mix_output(mixed.data(), b.block, srcs.data(), srcs.size(), &p);
        if (out.queue.size() >= b.max_queue) { out.queue.pop_front(); ++out.dropped; }
        out.queue.push_back(std::move(mixed));
        ++out.produced;
    }
    ++b.ticks;
}
}  // namespace

extern "C" SRB_EXPORT void* srb_bus_create(std::size_t block, int rate, std::size_t outputs) {
    if (!block || rate <= 0 || !outputs) return nullptr;
    auto* b = new Bus();
    b->block = block; b->rate = rate; b->outputs.resize(outputs);
    b->params.duck_scalar = 1.0f; b->params.pad = b->params.previous = b->params.toks = 1.0f;
    return b;
}

extern "C" SRB_EXPORT int srb_bus_start(void* h) {
    auto* b = static_cast<Bus*>(h);
    if (!b || b->worker.joinable()) return 0;
    b->stop = false;
    b->worker = std::thread([b] {
        const auto interval = std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(double(b->block) / b->rate));
        auto next = Clock::now() + interval;
        while (!b->stop) {
            std::this_thread::sleep_until(next);
            if (b->stop) break;
            bus_tick(*b);
            next += interval;
            auto now = Clock::now();
            if (next < now - std::chrono::milliseconds(200)) next = now;   // no acumular retraso
        }
    });
    return 1;
}

extern "C" SRB_EXPORT void srb_bus_step(void* h) { if (h) bus_tick(*static_cast<Bus*>(h)); }

extern "C" SRB_EXPORT void srb_bus_destroy(void* h) {
    auto* b = static_cast<Bus*>(h);
    if (!b) return;
    b->stop = true;
    if (b->worker.joinable()) b->worker.join();
    delete b;
}

extern "C" SRB_EXPORT void srb_bus_submit_layer(void* h, int layer, const char* id, const float* stereo, std::size_t frames) {
    auto* b = static_cast<Bus*>(h);
    if (!b || !id || !stereo || layer < 0 || layer > 4) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    auto& q = b->layers[layer][id];
    q.insert(q.end(), stereo, stereo + frames * 2);
    const std::size_t cap = std::max<std::size_t>(b->block, std::size_t(b->rate / 2)) * 2;  // medio segundo, como el bus Python
    while (q.size() > cap) q.pop_front();
}

extern "C" SRB_EXPORT void srb_bus_submit(void* h, const char* id, const float* stereo, std::size_t frames) {
    srb_bus_submit_layer(h, 0, id, stereo, frames);
}

extern "C" SRB_EXPORT void srb_bus_clear_source(void* h, const char* id) {
    auto* b = static_cast<Bus*>(h);
    if (!b || !id) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    for (auto& layer : b->layers) layer.erase(id);
}

extern "C" SRB_EXPORT void srb_bus_set_params(void* h, int exclusive_hourly, int preview, int remote,
    float pad, float previous, float toks, float duck) {
    auto* b = static_cast<Bus*>(h);
    if (!b) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    b->params.exclusive_hourly = exclusive_hourly;
    b->params.duck_scalar = duck; b->params.duck_envelope = nullptr;
    b->pisador_duck = pad;
    b->previous = Fade{}; b->toks = Fade{};
    (void)preview; (void)remote; (void)previous; (void)toks;
}

extern "C" SRB_EXPORT void srb_bus_set_exclusive_hourly(void* h, int on) {
    auto* b = static_cast<Bus*>(h);
    if (!b) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    b->params.exclusive_hourly = on;
}

extern "C" SRB_EXPORT void srb_bus_set_pisador(void* h, int playing, float target) {
    auto* b = static_cast<Bus*>(h);
    if (!b) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    b->pisador_playing = playing != 0; b->pisador_target = playing ? target : 1.0f;
}

// kind 0: fundido TOKS, 1: transicion anterior. remaining_s <= 0 desactiva.
extern "C" SRB_EXPORT void srb_bus_set_fade(void* h, int kind, double remaining_s, double duration_s) {
    auto* b = static_cast<Bus*>(h);
    if (!b) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    Fade& f = kind == 0 ? b->toks : b->previous;
    f.on = remaining_s > 0; f.end = now_s() + remaining_s; f.duration = duration_s;
}

extern "C" SRB_EXPORT void srb_bus_set_ducking(void* h, int voice_enabled, double threshold, double hold_ms,
    double manual_floor, int manual_active, double manual_down, double manual_up,
    double auto_floor, double auto_down, double auto_up) {
    auto* b = static_cast<Bus*>(h);
    if (!b) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    b->duck_voice_enabled = voice_enabled != 0; b->duck_threshold = threshold; b->duck_hold_ms = hold_ms;
    b->manual_floor = manual_floor; b->manual_active = manual_active != 0; b->manual_down = manual_down; b->manual_up = manual_up;
    b->auto_floor = auto_floor; b->auto_down = auto_down; b->auto_up = auto_up;
}

extern "C" SRB_EXPORT void srb_bus_set_voice_source(void* h, const char* id, int active) {
    auto* b = static_cast<Bus*>(h);
    if (!b || !id) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    b->voice_sources[id] = active != 0;
}

extern "C" SRB_EXPORT void srb_bus_set_source_flags(void* h, const char* id, unsigned flags) {
    auto* b = static_cast<Bus*>(h);
    if (!b || !id) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    b->extra_flags[id] = flags & (bus_event | bus_uses_toks);
}

extern "C" SRB_EXPORT void srb_bus_set_output(void* h, std::size_t index, float volume, int preview_output) {
    auto* b = static_cast<Bus*>(h);
    if (!b) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    if (index >= b->outputs.size()) return;
    b->outputs[index].volume = volume; b->outputs[index].preview_output = preview_output != 0;
}

extern "C" SRB_EXPORT void srb_bus_set_output_mode(void* h, std::size_t index, int processed, int variant, int remote) {
    auto* b = static_cast<Bus*>(h);
    if (!b) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    if (index >= b->outputs.size()) return;
    auto& o = b->outputs[index];
    o.processed = processed != 0; o.variant = variant; o.remote = remote != 0;
}

extern "C" SRB_EXPORT void srb_bus_set_route(void* h, std::size_t index, const char* id, int allowed, int clear) {
    auto* b = static_cast<Bus*>(h);
    if (!b) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    if (index >= b->outputs.size()) return;
    auto& o = b->outputs[index];
    if (clear) { o.routes.clear(); o.has_routes = false; return; }
    if (!id) return;
    o.routes[id] = allowed != 0; o.has_routes = true;
}

extern "C" SRB_EXPORT int srb_bus_pull(void* h, std::size_t index, float* out, std::size_t frames) {
    auto* b = static_cast<Bus*>(h);
    if (!b || !out) return 0;
    std::lock_guard<std::mutex> lock(b->mutex);
    if (index >= b->outputs.size() || frames != b->block) return 0;
    auto& q = b->outputs[index].queue;
    if (q.empty()) return 0;
    std::memcpy(out, q.front().data(), frames * 2 * sizeof(float));
    q.pop_front();
    return 1;
}

extern "C" SRB_EXPORT void srb_bus_stats(void* h, std::size_t index, unsigned long long* produced,
                                         unsigned long long* dropped, unsigned long long* ticks) {
    auto* b = static_cast<Bus*>(h);
    if (!b) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    if (index >= b->outputs.size()) return;
    if (produced) *produced = b->outputs[index].produced;
    if (dropped) *dropped = b->outputs[index].dropped;
    if (ticks) *ticks = b->ticks;
}
