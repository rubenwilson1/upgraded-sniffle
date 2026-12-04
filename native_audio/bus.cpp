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


// ---------------------------------------------------------------------------
// H2: Bus con hilo propio. API plana; Python empuja audio y lee salidas (sin callbacks).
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
#include <memory>

namespace {
struct BusOutput {
    float volume = 1.0f;
    bool has_routes = false;
    std::unordered_map<std::string, bool> routes;
    bool preview_output = false;
    std::deque<std::vector<float>> queue;
    unsigned long long produced = 0, dropped = 0;
};

unsigned role_flags(const std::string& id) {
    unsigned f = 0;
    if (id == "relay") f |= bus_relay | bus_replaced | bus_uses_previous | bus_uses_duck | bus_uses_toks;
    if (id == "preview") f |= bus_preview;
    if (id == "deck_1_Principal" || id == "deck_5_Principal B" || id == "deck_2_Sinton\xc3\xad" "as")
        f |= bus_replaced | bus_uses_pad | bus_uses_previous | bus_uses_duck;
    if (id == "deck_3_Auxiliar") f |= bus_uses_duck;
    return f;
}

struct Bus {
    std::size_t block;
    int rate;
    std::mutex mutex;
    std::map<std::string, std::deque<float>> sources;   // estereo entrelazado
    std::vector<BusOutput> outputs;
    std::map<std::string, unsigned> extra_flags;         // toks, evento (se fijan desde fuera)
    BusOutputParams params{};
    std::thread worker;
    std::atomic<bool> stop{false};
    std::atomic<unsigned long long> ticks{0};
    std::size_t max_queue = 3;
};

void bus_tick(Bus& b) {
    std::lock_guard<std::mutex> lock(b.mutex);
    std::vector<std::vector<float>> blocks;
    std::vector<std::string> ids;
    for (auto& kv : b.sources) {
        std::vector<float> blk(b.block * 2, 0.0f);
        auto& q = kv.second;
        std::size_t n = std::min(q.size(), blk.size());
        for (std::size_t i = 0; i < n; ++i) { blk[i] = q.front(); q.pop_front(); }
        ids.push_back(kv.first);
        blocks.push_back(std::move(blk));
    }
    for (auto& out : b.outputs) {
        std::vector<BusSource> srcs;
        for (std::size_t i = 0; i < ids.size(); ++i) {
            unsigned f = role_flags(ids[i]);
            auto ex = b.extra_flags.find(ids[i]);
            if (ex != b.extra_flags.end()) f |= ex->second;
            bool allowed;
            if (!out.has_routes) allowed = true;
            else {
                auto r = out.routes.find(ids[i]);
                bool hardware = ids[i].rfind("mic_", 0) == 0 || ids[i].rfind("line_", 0) == 0;
                allowed = r != out.routes.end() ? r->second : !hardware;
            }
            if (allowed) f |= bus_allowed;
            srcs.push_back({blocks[i].data(), f});
        }
        BusOutputParams p = b.params;
        p.volume = out.volume;
        p.preview = out.preview_output ? 1 : p.preview;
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

// threaded != 0: el hilo mezcla un bloque cada block/rate segundos. 0: solo srb_bus_step (pruebas).
extern "C" SRB_EXPORT int srb_bus_start(void* h) {
    auto* b = static_cast<Bus*>(h);
    if (!b || b->worker.joinable()) return 0;
    b->stop = false;
    b->worker = std::thread([b] {
        const auto interval = std::chrono::duration<double>(double(b->block) / b->rate);
        auto next = std::chrono::steady_clock::now() + std::chrono::duration_cast<std::chrono::steady_clock::duration>(interval);
        while (!b->stop) {
            std::this_thread::sleep_until(next);
            if (b->stop) break;
            bus_tick(*b);
            next += std::chrono::duration_cast<std::chrono::steady_clock::duration>(interval);
            auto now = std::chrono::steady_clock::now();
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

extern "C" SRB_EXPORT void srb_bus_submit(void* h, const char* id, const float* stereo, std::size_t frames) {
    auto* b = static_cast<Bus*>(h);
    if (!b || !id || !stereo) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    auto& q = b->sources[id];
    q.insert(q.end(), stereo, stereo + frames * 2);
    const std::size_t cap = b->block * 2 * 64;           // tope de seguridad: ~64 bloques
    while (q.size() > cap) q.pop_front();
}

extern "C" SRB_EXPORT void srb_bus_clear_source(void* h, const char* id) {
    auto* b = static_cast<Bus*>(h);
    if (!b || !id) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    b->sources.erase(id);
}

extern "C" SRB_EXPORT void srb_bus_set_params(void* h, int exclusive_hourly, int preview, int remote,
    float pad, float previous, float toks, float duck) {
    auto* b = static_cast<Bus*>(h);
    if (!b) return;
    std::lock_guard<std::mutex> lock(b->mutex);
    b->params.exclusive_hourly = exclusive_hourly; b->params.preview = preview; b->params.remote = remote;
    b->params.pad = pad; b->params.previous = previous; b->params.toks = toks; b->params.duck_scalar = duck;
    b->params.duck_envelope = nullptr;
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

// route: allowed 0/1 para una fuente en una salida. clear=1 borra las rutas (todo permitido).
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

// Devuelve 1 y copia un bloque si hay uno listo; 0 si no.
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
