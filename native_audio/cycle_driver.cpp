// Motor del ciclo completo (H6b): un solo artefacto C++ que ejecuta el ciclo
// entero desde las colas: extraccion por fuente (ausencia si la cola esta
// vacia), estado de receptores (silencio y fundidos via srb_rr), ruteo y
// monitor remotos (srb_rm) y composicion de destinos (srb_eng). Sin E/S ni
// reloj y SIN enganchar a produccion: lo valida test_cycle_driver.py contra la
// cadena NativeRemoteMix + NativeEngine, a su vez validada contra el bucle
// Python en el soak H6a. Los VST siguen fuera, como ganchos por destino.
// Mezcla del servidor (srb_rm_server) y la E/S de dispositivos quedan para
// fases siguientes.
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <deque>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

#if defined(_WIN32)
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

// Piezas ya existentes en la biblioteca (ABI extern "C").
typedef void (*SrbEngHook)(void* user, float* stereo, std::size_t frames);
extern "C" void* srb_rr_create();
extern "C" void srb_rr_destroy(void*);
extern "C" void srb_rr_config(void*, int, int, int, int, double, int, double, double, double, double);
extern "C" void srb_rr_reset(void*, int);
extern "C" int srb_rr_advance_missing(void*, int, std::size_t, double);
extern "C" int srb_rr_detect_silence(void*, int, const float*, std::size_t, double);
extern "C" void srb_rr_apply_fade(void*, int, const float*, float*, std::size_t, double, int);
extern "C" void srb_rr_state(void*, int, std::size_t*, int*, double*);
// Identica a la de remote_mix.cpp (ABI).
struct SrbRmReceiverCfg {
    int32_t enabled;
    int32_t muted;
    int32_t automatic_active;
    double volume;
    uint64_t monitor_mask;
    int32_t has_envelope;
    double env_elapsed;
    double env_duration;
    int32_t env_entering;
};

extern "C" void* srb_rm_create(std::size_t, int);
extern "C" void srb_rm_route(void*, const SrbRmReceiverCfg*, int, const float* const*, uint64_t,
                             double, double, uint64_t*, float* const*, int);
extern "C" void srb_rm_monitor(void*, const SrbRmReceiverCfg*, const float* const*, const int*,
                               int, const uint64_t*, int, float* const*, int);
extern "C" void srb_rm_server(float*, const float* const*, const float* const*, const float*, int, std::size_t);
// Jitter por receptor (identico a SrbRmSource de remote_mix.cpp).
struct SrbRmSource {
    int32_t primed;
    int32_t has_last;
    float last[2];
};
extern "C" int srb_rm_remote_plan(SrbRmSource*, std::size_t, std::size_t, std::size_t, std::size_t*);
extern "C" void srb_rm_remote_block(SrbRmSource*, const float*, std::size_t, float*, std::size_t, double);
extern "C" int srb_rm_remote_gap(SrbRmSource*, float*, std::size_t, double);
extern "C" void srb_scale_float(float*, const float*, std::size_t, float);
extern "C" void srb_scale_envelope(float*, const float*, const float*, std::size_t);
extern "C" void srb_rm_destroy(void*);
extern "C" std::size_t srb_queue_read(void*, float*, std::size_t);
extern "C" void* srb_eng_create(std::size_t);
extern "C" void srb_eng_destroy(void*);
extern "C" int srb_eng_add_source(void*, const char*, unsigned);
extern "C" int srb_eng_add_dest(void*, const char*, int, double, int, int, int, int, int);
extern "C" void srb_eng_set_route(void*, int, int, int);
extern "C" void srb_eng_begin(void*, int, int, int, int, int, double, double, double, const float*, double);
extern "C" void srb_eng_put(void*, int, int, const float*);
extern "C" void srb_eng_put_remote(void*, int, const float*);
extern "C" void srb_eng_put_monitor(void*, int, const float*);
extern "C" void srb_eng_set_hook(void*, int, SrbEngHook, void*);
extern "C" void srb_eng_finalize(void*, int, int);
extern "C" int srb_eng_pull(void*, int, float*, std::size_t);

namespace {
constexpr int kReceivers = 10;
constexpr int kLayers = 5;  // 0 wet, 1 dry, 2 var delay, 3 var reverb, 4 var none

struct CycSource {
    std::string id;
    unsigned flags = 0;
    std::deque<std::vector<float>> q[kLayers];
    // Cola nativa acoplada por capa (H11a): si no hay bloque entregado con
    // submit, el ciclo lee de la cola y rellena con ceros, igual que
    // main_app._pop_frames. El puntero es prestado: su dueño es la app.
    void* aq[kLayers] = {};
    std::vector<float> aq_buf[kLayers];
};

struct CycDest {
    std::string name;
    int kind = 0;  // 0 fisica, 1 maestra, 2 grabacion, 3 codificador
    double volume = 1.0;
    int mute_on_mic = 0, preview = 0, variant = 0, minus2 = 0, routes_null = 1;
    int encoder_mode = 0;
    std::vector<std::pair<int, int>> routes;  // (slot de fuente, permitida)
    SrbEngHook hook = nullptr;
    void* hook_user = nullptr;
};

struct CycleDriver {
    // flags de fuente: bit 1 (1<<1) = miembro de duck_sources, mismo convenio que srb_eng.
    std::size_t frames;
    double rate;
    std::mutex m;
    void* rr;
    void* rm;
    std::vector<CycSource> sources;
    std::vector<CycDest> dests;
    SrbRmReceiverCfg rcfg[kReceivers] = {};
    std::deque<float> recv_buf[kReceivers];  // muestras L/R consecutivas (jitter, no bloques)
    void* raq[kReceivers] = {};              // cola nativa acoplada por receptor (H11b), prestada
    SrbRmSource rsrc[kReceivers] = {};
    int stopping[kReceivers] = {};           // fundido de salida pedido por la UI
    std::vector<float> raw_in;               // borrador de lectura (hasta frames+16)*2
    std::vector<float> gap_buf;              // borrador de hueco
    // Mezcla del servidor (H6c).
    int server_enabled = 0;
    std::vector<std::string> server_sources;  // ids de fuentes locales seleccionadas
    uint64_t server_remote_mask = 0;          // bit i = receptor i+1 seleccionado
    // Borrador del ciclo (solo lo toca srb_cyc_run).
    std::vector<float> fade[kReceivers];
    std::vector<float> prefade[kReceivers];
    bool has_prefade[kReceivers] = {};
    bool has_block[kReceivers] = {};
    std::vector<const float*> blocks;
    std::vector<const float*> prefade_ptr;
    std::vector<uint64_t> masks;
    std::vector<std::vector<float>> route_acc, mon_acc;
    std::vector<float*> route_ptr, mon_ptr;
    std::vector<float> scratch;

    CycleDriver(std::size_t f, double r) : frames(f), rate(r) {
        rr = srb_rr_create();
        rm = srb_rm_create(f, 64);
        for (int i = 0; i < kReceivers; ++i) {
            fade[i].assign(f * 2, 0.0f);
            prefade[i].assign(f * 2, 0.0f);  // srb_rm_remote_block escribe aqui
        }
        raw_in.assign((f + 16) * 2, 0.0f);
        gap_buf.assign(f * 2, 0.0f);
        blocks.assign(kReceivers, nullptr);
        prefade_ptr.assign(kReceivers, nullptr);
        masks.assign(kReceivers, 0);
        scratch.assign(f * 2, 0.0f);
    }
    ~CycleDriver() {
        if (rr) srb_rr_destroy(rr);
        if (rm) srb_rm_destroy(rm);
    }
};

CycleDriver* drv(void* h) { return static_cast<CycleDriver*>(h); }
}  // namespace

extern "C" SRB_EXPORT int srb_cyc_abi() { return 1; }

extern "C" SRB_EXPORT void* srb_cyc_create(std::size_t frames, double rate) {
    if (!frames || rate <= 0) return nullptr;
    auto* d = new (std::nothrow) CycleDriver(frames, rate);
    if (d && (!d->rr || !d->rm)) { delete d; return nullptr; }
    return d;
}
extern "C" SRB_EXPORT void srb_cyc_destroy(void* h) { delete drv(h); }

extern "C" SRB_EXPORT int srb_cyc_add_source(void* h, const char* id, unsigned flags) {
    auto* d = drv(h);
    if (!d || !id) return -1;
    std::lock_guard<std::mutex> lock(d->m);
    CycSource s; s.id = id; s.flags = flags;
    d->sources.push_back(std::move(s));
    return static_cast<int>(d->sources.size()) - 1;
}
extern "C" SRB_EXPORT void srb_cyc_set_source_flags(void* h, int src, unsigned flags) {
    auto* d = drv(h);
    if (!d || src < 0 || src >= (int)d->sources.size()) return;
    std::lock_guard<std::mutex> lock(d->m);
    d->sources[src].flags = flags;
}
extern "C" SRB_EXPORT int srb_cyc_submit(void* h, int src, int layer, const float* block) {
    auto* d = drv(h);
    if (!d || !block || src < 0 || src >= (int)d->sources.size() || layer < 0 || layer >= kLayers) return 0;
    std::vector<float> copy(block, block + d->frames * 2);
    std::lock_guard<std::mutex> lock(d->m);
    d->sources[src].q[layer].push_back(std::move(copy));
    return 1;
}
extern "C" SRB_EXPORT int srb_cyc_attach_queue(void* h, int src, int layer, void* queue) {
    auto* d = drv(h);
    if (!d || src < 0 || src >= (int)d->sources.size() || layer < 0 || layer >= kLayers) return 0;
    std::lock_guard<std::mutex> lock(d->m);
    auto& s = d->sources[src];
    s.aq[layer] = queue;
    if (queue && s.aq_buf[layer].size() != d->frames * 2)
        s.aq_buf[layer].assign(d->frames * 2, 0.0f);
    return 1;
}
extern "C" SRB_EXPORT void srb_cyc_clear_source(void* h, int src) {
    auto* d = drv(h);
    if (!d || src < 0 || src >= (int)d->sources.size()) return;
    std::lock_guard<std::mutex> lock(d->m);
    for (int l = 0; l < kLayers; ++l) d->sources[src].q[l].clear();
}
extern "C" SRB_EXPORT std::size_t srb_cyc_source_queued(void* h, int src, int layer) {
    auto* d = drv(h);
    if (!d || src < 0 || src >= (int)d->sources.size() || layer < 0 || layer >= kLayers) return 0;
    std::lock_guard<std::mutex> lock(d->m);
    return d->sources[src].q[layer].size();
}

extern "C" SRB_EXPORT int srb_cyc_add_dest(void* h, const char* name, int kind, double volume,
                                           int mute_on_mic, int preview, int variant, int minus2,
                                           int routes_null, int encoder_mode) {
    auto* d = drv(h);
    if (!d || !name || d->dests.size() >= 64) return -1;
    CycDest t; t.name = name; t.kind = kind; t.volume = volume; t.mute_on_mic = mute_on_mic;
    t.preview = preview; t.variant = variant; t.minus2 = minus2; t.routes_null = routes_null;
    t.encoder_mode = encoder_mode;
    d->dests.push_back(std::move(t));
    const int idx = static_cast<int>(d->dests.size()) - 1;
    d->route_acc.emplace_back(d->frames * 2, 0.0f);
    d->mon_acc.emplace_back(d->frames * 2, 0.0f);
    d->route_ptr.push_back(d->route_acc.back().data());
    d->mon_ptr.push_back(d->mon_acc.back().data());
    return idx;
}
extern "C" SRB_EXPORT int srb_cyc_dest_index(void* h, const char* name) {
    auto* d = drv(h);
    if (!d || !name) return -1;
    for (std::size_t i = 0; i < d->dests.size(); ++i)
        if (d->dests[i].name == name) return static_cast<int>(i);
    return -1;
}
extern "C" SRB_EXPORT void srb_cyc_set_route(void* h, int dest, int src, int allowed) {
    auto* d = drv(h);
    if (!d || dest < 0 || dest >= (int)d->dests.size() || src < 0 || src >= (int)d->sources.size()) return;
    d->dests[dest].routes.emplace_back(src, allowed);
}
extern "C" SRB_EXPORT void srb_cyc_set_hook(void* h, int dest, SrbEngHook fn, void* user) {
    auto* d = drv(h);
    if (!d || dest < 0 || dest >= (int)d->dests.size()) return;
    d->dests[dest].hook = fn; d->dests[dest].hook_user = user;
}

extern "C" SRB_EXPORT void srb_cyc_receiver_config(void* h, int i, int enabled, int muted,
                                                   int automatic_active, double volume,
                                                   uint64_t monitor_mask, int silence_enabled,
                                                   double silence_db, double silence_seconds,
                                                   double fade_in, double fade_out) {
    auto* d = drv(h);
    if (!d || i < 0 || i >= kReceivers) return;
    {
        std::lock_guard<std::mutex> lock(d->m);
        SrbRmReceiverCfg& c = d->rcfg[i];
        c.enabled = enabled; c.muted = muted; c.automatic_active = automatic_active;
        c.volume = volume; c.monitor_mask = monitor_mask;
        c.has_envelope = 0; c.env_elapsed = 0; c.env_duration = 0; c.env_entering = 0;
    }
    srb_rr_config(d->rr, i, enabled, muted, automatic_active, volume, silence_enabled,
                  silence_db, silence_seconds, fade_in, fade_out);
}
extern "C" SRB_EXPORT void srb_cyc_receiver_reset(void* h, int i) {
    auto* d = drv(h);
    if (!d || i < 0 || i >= kReceivers) return;
    srb_rr_reset(d->rr, i);
}
// raw son count fotogramas (puede diferir del bloque: llega de la red a su ritmo).
extern "C" SRB_EXPORT int srb_cyc_receiver_receive(void* h, int i, const float* raw, std::size_t count) {
    auto* d = drv(h);
    if (!d || i < 0 || i >= kReceivers || (count && !raw)) return 0;
    std::lock_guard<std::mutex> lock(d->m);
    d->recv_buf[i].insert(d->recv_buf[i].end(), raw, raw + count * 2);
    return 1;
}
extern "C" SRB_EXPORT int srb_cyc_attach_receiver(void* h, int i, void* queue) {
    auto* d = drv(h);
    if (!d || i < 0 || i >= kReceivers) return 0;
    std::lock_guard<std::mutex> lock(d->m);
    d->raq[i] = queue;
    return 1;
}
extern "C" SRB_EXPORT std::size_t srb_cyc_receiver_queued(void* h, int i) {
    auto* d = drv(h);
    if (!d || i < 0 || i >= kReceivers) return 0;
    std::lock_guard<std::mutex> lock(d->m);
    return d->recv_buf[i].size() / 2;
}
extern "C" SRB_EXPORT void srb_cyc_receiver_stopping(void* h, int i, int stopping) {
    auto* d = drv(h);
    if (!d || i < 0 || i >= kReceivers) return;
    std::lock_guard<std::mutex> lock(d->m);
    d->stopping[i] = stopping;
}

// Estado de silencio/fundido del receptor (para los avisos de accesibilidad).
extern "C" SRB_EXPORT void srb_cyc_receiver_state(void* h, int i, std::size_t* silence_frames,
                                                  int* silent, double* fade_gain) {
    auto* d = drv(h);
    if (!d || i < 0 || i >= kReceivers) return;
    srb_rr_state(d->rr, i, silence_frames, silent, fade_gain);
}

extern "C" SRB_EXPORT void srb_cyc_server_config(void* h, int enabled,
                                                 const char* const* source_ids, int nsrc,
                                                 uint64_t remote_mask) {
    auto* d = drv(h);
    if (!d) return;
    std::lock_guard<std::mutex> lock(d->m);
    d->server_enabled = enabled;
    d->server_sources.clear();
    for (int i = 0; i < nsrc; ++i)
        if (source_ids && source_ids[i]) d->server_sources.emplace_back(source_ids[i]);
    d->server_remote_mask = remote_mask;
}

// Ejecuta un ciclo entero. Devuelve la mascara de destinos con bloque producido
// (una salida -2 sin monitor no produce, como en el bucle). out_ptrs[d] recibe
// el bloque del destino d cuando el bit d esta activo (puede ser nulo para
// omitir la copia).
extern "C" SRB_EXPORT uint64_t srb_cyc_run(
    void* h, int tok_active, int event_active, const char* event_source, int mic_open,
    double pisador, double previous_gain, double toks_gain,
    const float* duck_env, double duck_scalar,
    uint64_t auto_mask,
    const int* has_env, const double* env_elapsed, const double* env_duration,
    const int* env_entering, const int* slot_order, int nslots,
    float* const* out_ptrs, int nout, float* server_out) {
    auto* d = drv(h);
    if (!d) return 0;
    const std::size_t frames = d->frames;
    const int ndest = static_cast<int>(d->dests.size());

    // 1. Extraccion remota con jitter: el plan decide esperar, leer count
    // fotogramas (remuestreando si difiere del bloque) o emitir un hueco con
    // fundido; sin muestra previa el hueco no emite bloque. Como el bucle de
    // produccion, los receptores APAGADOS tambien drenan su buffer (bloque
    // descartado sin tocar estado). El fundido se aplica con
    // audible = no silencio y no parada pedida, como el bucle.
    // 0. Drenaje de colas acopladas de receptores: todo lo que haya, como el
    // shim H8 con drain_frames (el recorte de desbordamiento sigue haciendolo
    // submit_audio al apendar, en la app).
    {
        std::vector<float> drained;
        for (int i = 0; i < kReceivers; ++i) {
            void* q;
            { std::lock_guard<std::mutex> lock(d->m); q = d->raq[i]; }
            if (!q) continue;
            drained.clear();
            float chunk[8192 * 2];
            std::size_t got;
            while ((got = srb_queue_read(q, chunk, 8192)) > 0)
                drained.insert(drained.end(), chunk, chunk + got * 2);
            if (!drained.empty()) {
                std::lock_guard<std::mutex> lock(d->m);
                d->recv_buf[i].insert(d->recv_buf[i].end(), drained.begin(), drained.end());
            }
        }
    }
    const std::size_t target = frames * 4 + static_cast<std::size_t>(d->rate) * 150 / 1000;
    for (int i = 0; i < kReceivers; ++i) {
        d->has_block[i] = false; d->has_prefade[i] = false;
        d->blocks[i] = nullptr; d->prefade_ptr[i] = nullptr;
        SrbRmReceiverCfg c;
        int stopping;
        {
            std::lock_guard<std::mutex> lock(d->m);
            c = d->rcfg[i];
            stopping = d->stopping[i];
            if (has_env) {
                c.has_envelope = has_env[i];
                c.env_elapsed = env_elapsed ? env_elapsed[i] : 0.0;
                c.env_duration = env_duration ? env_duration[i] : 0.0;
                c.env_entering = env_entering ? env_entering[i] : 0;
                d->rcfg[i].has_envelope = c.has_envelope;
                d->rcfg[i].env_elapsed = c.env_elapsed;
                d->rcfg[i].env_duration = c.env_duration;
                d->rcfg[i].env_entering = c.env_entering;
            }
        }
        std::size_t avail, count = 0;
        {
            std::lock_guard<std::mutex> lock(d->m);
            avail = d->recv_buf[i].size() / 2;
        }
        const int status = srb_rm_remote_plan(&d->rsrc[i], avail, target, frames, &count);
        const float* block = nullptr;
        if (status < 0) {
            if (srb_rm_remote_gap(&d->rsrc[i], d->gap_buf.data(), frames, d->rate))
                block = d->gap_buf.data();
        } else if (status > 0) {
            {
                std::lock_guard<std::mutex> lock(d->m);
                auto& buf = d->recv_buf[i];
                const std::size_t have = buf.size() / 2;
                if (count > have) count = have;  // no deberia pasar: el plan ya lo mide
                std::copy_n(buf.begin(), count * 2, d->raw_in.begin());
                buf.erase(buf.begin(), buf.begin() + count * 2);
            }
            srb_rm_remote_block(&d->rsrc[i], d->raw_in.data(), count, d->prefade[i].data(),
                                frames, d->rate);
            block = d->prefade[i].data();
            d->has_prefade[i] = true;
            d->prefade_ptr[i] = d->prefade[i].data();
        }
        if (!block) {
            if (c.enabled) srb_rr_advance_missing(d->rr, i, frames, d->rate);
            continue;
        }
        if (status < 0) {
            d->prefade[i].assign(block, block + frames * 2);
            d->has_prefade[i] = true;
            d->prefade_ptr[i] = d->prefade[i].data();
            block = d->prefade[i].data();
        }
        if (!c.enabled) continue;  // drenado y descartado, como el bucle
        const int silent = srb_rr_detect_silence(d->rr, i, block, frames, d->rate);
        const int audible = (!silent && !stopping) ? 1 : 0;
        srb_rr_apply_fade(d->rr, i, block, d->fade[i].data(), frames, d->rate, audible);
        d->has_block[i] = true;
        d->blocks[i] = d->fade[i].data();
    }

    // 2. Ruteo y monitor remotos a los acumuladores por destino.
    for (int t = 0; t < ndest; ++t) {
        std::memset(d->route_acc[t].data(), 0, frames * 2 * sizeof(float));
        std::memset(d->mon_acc[t].data(), 0, frames * 2 * sizeof(float));
    }
    srb_rm_route(d->rm, d->rcfg, kReceivers, d->blocks.data(), auto_mask, toks_gain, d->rate,
                 d->masks.data(), d->route_ptr.data(), ndest);
    int slots_buf[kReceivers];
    if (!slot_order || nslots <= 0) {
        for (int i = 0; i < kReceivers; ++i) slots_buf[i] = i;
        slot_order = slots_buf; nslots = kReceivers;
    }
    srb_rm_monitor(d->rm, d->rcfg, d->prefade_ptr.data(), slot_order, nslots, d->masks.data(),
                   event_active, d->mon_ptr.data(), ndest);

    // Que destinos reciben remoto / monitor (misma regla que la envolvente Python).
    std::vector<unsigned char> has_remote(ndest, 0), has_monitor(ndest, 0);
    int remote_program = 0;
    for (int i = 0; i < kReceivers; ++i) {
        uint64_t m = d->masks[i];
        if (m) remote_program = 1;
        for (int t = 0; t < ndest && t < 64; ++t)
            if (m & (uint64_t(1) << t)) has_remote[t] = 1;
    }
    for (int k = 0; k < nslots; ++k) {
        const int i = slot_order[k];
        if (i < 0 || i >= kReceivers || !d->has_prefade[i]) continue;
        const SrbRmReceiverCfg& c = d->rcfg[i];
        if (!c.enabled) continue;
        for (int t = 0; t < ndest && t < 64; ++t) {
            if (!(c.monitor_mask & (uint64_t(1) << t))) continue;
            if (!event_active && (d->masks[i] & (uint64_t(1) << t))) continue;
            has_monitor[t] = 1;
        }
    }

    // 3. Composicion de destinos con el motor (uno nuevo por ciclo, como la envolvente).
    void* eng = srb_eng_create(frames);
    if (!eng) return 0;
    std::vector<int> slots(d->sources.size(), -1);
    for (std::size_t s = 0; s < d->sources.size(); ++s)
        slots[s] = srb_eng_add_source(eng, d->sources[s].id.c_str(), d->sources[s].flags);
    std::vector<int> ed(ndest, -1);
    for (int t = 0; t < ndest; ++t) {
        const CycDest& dst = d->dests[t];
        ed[t] = srb_eng_add_dest(eng, dst.name.c_str(), dst.kind, dst.volume, dst.mute_on_mic,
                                 dst.preview, dst.variant, dst.minus2, dst.routes_null);
        for (const auto& r : dst.routes)
            if (r.first >= 0 && r.first < (int)slots.size() && slots[r.first] >= 0)
                srb_eng_set_route(eng, ed[t], slots[r.first], r.second);
    }
    int event_slot = -1;
    if (event_source) {
        for (std::size_t s = 0; s < d->sources.size(); ++s)
            if (d->sources[s].id == event_source) { event_slot = slots[s]; break; }
    }
    srb_eng_begin(eng, tok_active, event_active, remote_program, mic_open, event_slot,
                  pisador, previous_gain, toks_gain, duck_env, duck_scalar);

    // 4. Extraccion por fuente: un bloque por capa, en orden de alta de la fuente.
    // El motor guarda el PUNTERO hasta finalize: los bloques viven en cycle_blocks.
    std::vector<std::vector<float>> cycle_blocks;
    cycle_blocks.reserve(d->sources.size() * 2 + d->server_sources.size());
    std::vector<const float*> wet_ptrs(d->sources.size(), nullptr);
    for (int layer = 0; layer < kLayers; ++layer) {
        for (std::size_t s = 0; s < d->sources.size(); ++s) {
            std::vector<float> block;
            {
                std::lock_guard<std::mutex> lock(d->m);
                auto& src = d->sources[s];
                auto& q = src.q[layer];
                if (!q.empty()) { block = std::move(q.front()); q.pop_front(); }
                else if (src.aq[layer]) {
                    auto& buf = src.aq_buf[layer];
                    std::size_t got = srb_queue_read(src.aq[layer], buf.data(), d->frames);
                    if (got < d->frames) std::memset(buf.data() + got * 2, 0, (d->frames - got) * 2 * sizeof(float));
                    block = buf;  // copia: el borrador se reutiliza el siguiente ciclo
                }
            }
            if (!block.empty() && slots[s] >= 0) {
                cycle_blocks.push_back(std::move(block));
                if (layer == 0) wet_ptrs[s] = cycle_blocks.back().data();
                srb_eng_put(eng, slots[s], layer, cycle_blocks.back().data());
            }
        }
    }

    // 4b. Mezcla del servidor: fuentes locales (wet, pre-escaladas por duck si
    // son fuentes de duck y el duck no es la unidad) + remotos con fundido,
    // seleccionados y saneados como mix_for_server / NativeRemoteMix.server.
    if (server_out) {
        if (!d->server_enabled) {
            std::memset(server_out, 0, frames * 2 * sizeof(float));
        } else {
            const int unity_duck = (!duck_env && duck_scalar == 1.0);
            std::vector<const float*> in;
            std::vector<std::vector<float>> scaled_store;
            for (const std::string& id : d->server_sources) {
                for (std::size_t s = 0; s < d->sources.size(); ++s) {
                    if (d->sources[s].id != id || !wet_ptrs[s]) continue;
                    if ((d->sources[s].flags & 2u) && !unity_duck) {
                        scaled_store.emplace_back(frames * 2);
                        float* dst = scaled_store.back().data();
                        if (duck_env) srb_scale_envelope(dst, wet_ptrs[s], duck_env, frames);
                        else srb_scale_float(dst, wet_ptrs[s], frames * 2, static_cast<float>(duck_scalar));
                        in.push_back(dst);
                    } else {
                        in.push_back(wet_ptrs[s]);
                    }
                    break;
                }
            }
            for (int i = 0; i < kReceivers; ++i) {
                if (!((d->server_remote_mask >> i) & 1)) continue;
                const SrbRmReceiverCfg& c = d->rcfg[i];
                if (!c.enabled || c.muted || !d->has_block[i]) continue;
                in.push_back(d->fade[i].data());
            }
            srb_rm_server(server_out, in.empty() ? nullptr : in.data(), nullptr, nullptr,
                          static_cast<int>(in.size()), frames);
        }
    }
    for (int t = 0; t < ndest; ++t) {
        if (has_remote[t]) srb_eng_put_remote(eng, ed[t], d->route_acc[t].data());
        if (has_monitor[t]) srb_eng_put_monitor(eng, ed[t], d->mon_acc[t].data());
        if (d->dests[t].hook) srb_eng_set_hook(eng, ed[t], d->dests[t].hook, d->dests[t].hook_user);
    }
    for (int t = 0; t < ndest; ++t)
        srb_eng_finalize(eng, ed[t], d->dests[t].kind == 3 ? d->dests[t].encoder_mode : 0);

    // 5. Recogida.
    uint64_t produced = 0;
    for (int t = 0; t < ndest; ++t) {
        if (srb_eng_pull(eng, ed[t], d->scratch.data(), frames)) {
            produced |= uint64_t(1) << t;
            if (out_ptrs && t < nout && out_ptrs[t])
                std::memcpy(out_ptrs[t], d->scratch.data(), frames * 2 * sizeof(float));
        }
    }
    srb_eng_destroy(eng);
    return produced;
}
