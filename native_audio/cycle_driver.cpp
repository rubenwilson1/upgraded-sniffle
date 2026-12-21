// Motor del ciclo completo (H6b): un solo artefacto C++ que ejecuta el ciclo
// entero desde las colas: extraccion por fuente (ausencia si la cola esta
// vacia), estado de receptores (silencio y fundidos via srb_rr), ruteo y
// monitor remotos (srb_rm) y composicion de destinos (srb_eng). Sin E/S ni
// reloj y SIN enganchar a produccion: lo valida test_cycle_driver.py contra la
// cadena NativeRemoteMix + NativeEngine, a su vez validada contra el bucle
// Python en el soak H6a. Los VST siguen fuera, como ganchos por destino.
// Mezcla del servidor (srb_rm_server) y la E/S de dispositivos quedan para
// fases siguientes.
#include "audio_diag_ring.h"
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <deque>
#include <mutex>
#include <memory>
#include <string>
#include <utility>
#include <vector>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <thread>

#if defined(_WIN32)
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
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
extern "C" std::size_t srb_queue_cycle_lead(void*, std::size_t);
extern "C" std::size_t srb_queue_read_cycle(void*, float*, std::size_t);
extern "C" int srb_bus_queue_push(void*, const float*);
extern "C" int64_t srb_clock_utc_us();
extern "C" int srb_chain_clock_utc_now(int64_t*,int64_t*);
// Duck (mixer.cpp): estado opaco redeclarado con el mismo layout que DuckState.
extern "C" float srb_voice_rms(const float* src, std::size_t frames);
struct SrbDuckMirror { double manual_gain, auto_gain, voice_until; };
extern "C" int srb_duck_control(float* envelope, std::size_t frames, double rate,
                                SrbDuckMirror* state, double now, int voice_enabled,
                                int voice, double hold_ms, double manual_floor,
                                int manual_active, double manual_down, double manual_up,
                                double auto_floor, double auto_down, double auto_up);
extern "C" void* srb_eng_create(std::size_t);
extern "C" void srb_eng_destroy(void*);
extern "C" int srb_eng_add_source(void*, const char*, unsigned);
extern "C" int srb_eng_add_dest(void*, const char*, int, double, int, int, int, int, int);
extern "C" void srb_eng_set_route(void*, int, int, int);
extern "C" void srb_eng_begin(void*, int, int, int, int, int, double, double, double, const float*, double);
extern "C" void srb_eng_set_pad_from(void*, double);
extern "C" void srb_eng_put(void*, int, int, const float*);
extern "C" void srb_eng_put_remote(void*, int, const float*);
extern "C" void srb_eng_set_overlay_programme(void*, int, const float*);
extern "C" void srb_eng_put_monitor(void*, int, const float*);
extern "C" void srb_eng_set_hook(void*, int, SrbEngHook, void*);
extern "C" void srb_eng_set_post_hook(void*, int, SrbEngHook, void*);
extern "C" void srb_eng_finalize(void*, int, int);
extern "C" int srb_eng_pull(void*, int, float*, std::size_t);
extern "C" void srb_eng_set_duck(void*, const float*, double);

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

// Laboratory only: one prepared overlay buffers into the native cycle, not Qt.
// An interrupted pump offers no time guarantee and no automatic replay decision.
struct LabTimedOverlay {
    int source = -1, state = 0;
    bool use_programme_utc = false;
    double target = 0.0, first_render = 0.0;
    std::size_t frames_sent = 0;
    std::vector<float> pcm;
};

static double lab_steady_now() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

// Experimental application plan, owned by the bus, not by one driver instance.
// States: 1 armed, 2 sounding, 3 complete/cancelled, 4 unavailable (policy undecided).
struct ProgrammeToks {
    struct Pulse { int64_t utc = 0; std::size_t sent = 0; std::vector<float> pcm; unsigned programme = 100; };
    std::mutex m;
    Pulse armed, active;
    std::deque<std::pair<int64_t,int>> done;

    int state(int64_t utc) const {
        if (!utc) return 0;
        if (armed.utc == utc) return 1;
        if (active.utc == utc) return 2;
        for (const auto& row : done) if (row.first == utc) return row.second;
        return 0;
    }
    void finish(int64_t utc, int status) {
        if (utc) done.emplace_back(utc,status);
        if (done.size() > 16) done.pop_front();
    }
};
using ToksHandle = std::shared_ptr<ProgrammeToks>;

static int64_t programme_utc_us() {
    int64_t utc = 0, offset = 0;
    return srb_chain_clock_utc_now(&utc,&offset) == 3 ? utc : srb_clock_utc_us();
}

struct CycDest {
    std::string name;
    int kind = 0;  // 0 fisica, 1 maestra, 2 grabacion, 3 codificador
    double volume = 1.0;
    int mute_on_mic = 0, preview = 0, variant = 0, minus2 = 0, routes_null = 1;
    int encoder_mode = 0;
    std::vector<std::pair<int, int>> routes;  // (slot de fuente, permitida)
    SrbEngHook hook = nullptr;
    void* hook_user = nullptr;
    SrbEngHook post_hook = nullptr;
    void* post_hook_user = nullptr;
    void* oq = nullptr;  // cola de salida fisica acoplada (H11c), prestada
};

// Parametros de un ciclo (H12). CycParams es la vista con punteros (modo
// directo); CycParamsStore es la copia por valor que la bomba guarda bajo m.
struct CycParams {
    int tok_active = 0, event_active = 0, mic_open = 0;
    const char* event_source = nullptr;
    double pisador = 1.0, previous_gain = 1.0, toks_gain = 1.0;
    const float* duck_env = nullptr;  // solo modo directo; la bomba usa el duck interno
    double duck_scalar = 1.0;
    uint64_t auto_mask = 0;
    const int* has_env = nullptr;
    const double* env_elapsed = nullptr;
    const double* env_duration = nullptr;
    const int* env_entering = nullptr;
    const int* slot_order = nullptr;
    int nslots = -1;  // -1: todas las ranuras; 0: ninguna (nada monitorizado)
};
struct CycParamsStore {
    int tok_active = 0, event_active = 0, mic_open = 0;
    std::string event_source;
    double pisador = 1.0, previous_gain = 1.0, toks_gain = 1.0;
    double duck_scalar = 1.0;
    uint64_t auto_mask = 0;
    int has_env_any = 0;
    int has_env[kReceivers] = {};
    double env_elapsed[kReceivers] = {};
    double env_duration[kReceivers] = {};
    int env_entering[kReceivers] = {};
    int slot_order[kReceivers] = {};
    int nslots = -1;  // -1: todas; 0: ninguna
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
    std::vector<unsigned long long> oq_drops;  // bloques descartados por cola llena, por destino
    void* server_q = nullptr;                // cola del envio al servidor (H12), prestada
    SrbEngHook server_hook = nullptr;        // gancho VST del envio al servidor, prestado
    void* server_hook_user = nullptr;
    SrbRmReceiverCfg rcfg[kReceivers] = {};
    std::deque<float> recv_buf[kReceivers];  // muestras L/R consecutivas (jitter, no bloques)
    void* raq[kReceivers] = {};              // cola nativa acoplada por receptor (H11b), prestada
    SrbRmSource rsrc[kReceivers] = {};
    SrbAudioDiagRing rx_diag;
    std::size_t rbuf_frames[kReceivers] = {};  // objetivo de búfer por receptor (0 = 4 bloques + 150 ms)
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
    std::vector<float> server_buf;         // mezcla del servidor cuando solo hay cola
    // Duck interno (H11d): la config llega cada ciclo desde Python; la rampa vive aqui.
    SrbDuckMirror duck{1.0, 1.0, 0.0};
    bool duck_cfg_set = false;
    double duck_now = 0.0;
    int duck_voice_enabled = 0;
    double duck_threshold = 0.0, duck_hold_ms = 0.0;
    double duck_manual_floor = 1.0; int duck_manual_active = 0;
    double duck_mdown = 0.0, duck_mup = 0.0;
    double duck_auto_floor = 1.0, duck_adown = 0.0, duck_aup = 0.0;
    std::vector<std::pair<int, int>> duck_voice_slots;  // (slot fuente, activo) del ciclo
    std::vector<float> duck_env_buf;
    std::vector<float> pad_env_buf;      // declic del pad del pisador en la mezcla del servidor
    float server_pad_prev = 1.0f;
    float eng_pad_prev = 1.0f;
    // Bomba nativa (H12): hilo con reloj propio que ejecuta ciclos. La config
    // llega por valor bajo m; duck_now lo pone la bomba con steady_clock.
    std::thread pump_thread;
    std::atomic<int> pump_stop{0};
    std::atomic<int> pump_running{0};
    std::atomic<bool> pump_mmcss_requested{false};
    std::atomic<int> pump_mmcss_state{0};  // 0 disabled, 1 registered, 2 unavailable
    CycParamsStore pump_cfg;
    bool pump_cfg_set = false;
    LabTimedOverlay lab_overlay;
    ToksHandle programme_toks;
    int programme_toks_source = -1;

    CycleDriver(std::size_t f, double r) : frames(f), rate(r) {
        duck_env_buf.assign(f, 1.0f);
        pad_env_buf.assign(f, 1.0f);
        server_buf.assign(f * 2, 0.0f);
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
extern "C" SRB_EXPORT void srb_cyc_destroy(void* h) {
    auto* d = drv(h);
    if (!d) return;
    d->pump_stop.store(1, std::memory_order_relaxed);
    if (d->pump_thread.joinable()) d->pump_thread.join();
    delete d;
}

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
static int arm_lab_overlay(void* h, int src, const float* pcm, std::size_t count,
                            double target, bool use_programme_utc) {
    auto* d = drv(h);
    if (!d || !pcm || src < 0 || !std::isfinite(target) || count < 1
            || count > static_cast<std::size_t>(d->rate * 6.0)) return 0;
    std::vector<float> copy;
    try { copy.assign(pcm, pcm + count * 2); } catch (...) { return 0; }
    std::lock_guard<std::mutex> lock(d->m);
    if (src >= static_cast<int>(d->sources.size()) || d->lab_overlay.state != 0) return 0;
    for (int layer = 0; layer < kLayers; ++layer)
        if (d->sources[src].aq[layer] || !d->sources[src].q[layer].empty()) return 0;
    auto& t = d->lab_overlay;
    t.pcm = std::move(copy); t.source = src; t.target = target;
    t.use_programme_utc = use_programme_utc; t.state = 1;
    return 1;
}
extern "C" SRB_EXPORT int srb_cyc_lab_overlay_at(void* h, int src, const float* pcm,
                                                  std::size_t count, double delay) {
    if (!std::isfinite(delay) || delay <= 0.0 || delay > 30.0) return 0;
    return arm_lab_overlay(h, src, pcm, count, lab_steady_now()+delay, false);
}
extern "C" SRB_EXPORT int srb_cyc_lab_overlay_utc(void* h, int src, const float* pcm,
                                                   std::size_t count, int64_t target_us) {
    const auto ahead = target_us - srb_clock_utc_us();
    if (ahead <= 0 || ahead > 30000000) return 0;
    return arm_lab_overlay(h, src, pcm, count, target_us / 1000000.0, true);
}
extern "C" SRB_EXPORT int srb_cyc_lab_overlay_probe(void* h, double* target, double* first_render,
                                                     std::size_t* sent) {
    auto* d = drv(h);
    if (!d || !target || !first_render || !sent) return 0;
    std::lock_guard<std::mutex> lock(d->m);
    const auto& t = d->lab_overlay;
    *target = t.target; *first_render = t.first_render; *sent = t.frames_sent;
    return t.state;
}
extern "C" SRB_EXPORT void* srb_cyc_toks_plan_create() {
    try { return new ToksHandle(std::make_shared<ProgrammeToks>()); } catch (...) { return nullptr; }
}
extern "C" SRB_EXPORT void srb_cyc_toks_plan_destroy(void* p) { delete static_cast<ToksHandle*>(p); }
extern "C" SRB_EXPORT int64_t srb_cyc_toks_programme_utc() { return programme_utc_us(); }
extern "C" SRB_EXPORT int srb_cyc_toks_plan_attach(void* h,int src,void* p) {
    auto* d=drv(h);
    if (!d || !p || src < 0 || d->pump_running.load(std::memory_order_relaxed)) return 0;
    std::lock_guard<std::mutex> lock(d->m);
    if (src >= static_cast<int>(d->sources.size())) return 0;
    d->programme_toks=*static_cast<ToksHandle*>(p); d->programme_toks_source=src;
    return 1;
}
extern "C" SRB_EXPORT int srb_cyc_toks_plan_update_programme(void* p,int64_t utc,const float* pcm,std::size_t count,unsigned level) {
    if (!p || level>100 || (utc && (!pcm || !count || count>600000))) return 0;
    auto& a=**static_cast<ToksHandle*>(p);
    std::lock_guard<std::mutex> lock(a.m);
    if (!utc) { a.armed={}; return 1; }
    const int state=a.state(utc);
    if (state>1) return 1;
    if (utc < programme_utc_us()) return 0;  // caller never arms a past slot
    try {
        ProgrammeToks::Pulse newpulse{utc,0,std::vector<float>(pcm,pcm+2*count),level};
        a.armed=std::move(newpulse);
    } catch (...) { return 0; }
    return 1;
}
extern "C" SRB_EXPORT int srb_cyc_toks_plan_update(void* p,int64_t utc,const float* pcm,std::size_t count) {
    return srb_cyc_toks_plan_update_programme(p,utc,pcm,count,100);
}
extern "C" SRB_EXPORT int srb_cyc_toks_plan_state(void* p,int64_t utc,std::size_t* sent,std::size_t* total) {
    if (!p) return 0;
    auto& a=**static_cast<ToksHandle*>(p);
    std::lock_guard<std::mutex> lock(a.m);
    if (sent) *sent=a.active.utc==utc ? a.active.sent : 0;
    if (total) *total=a.active.utc==utc ? a.active.pcm.size()/2 : a.armed.utc==utc ? a.armed.pcm.size()/2 : 0;
    return a.state(utc);
}
extern "C" SRB_EXPORT int64_t srb_cyc_toks_plan_active(void* p) {
    if (!p) return 0;
    auto& a=**static_cast<ToksHandle*>(p);
    std::lock_guard<std::mutex> lock(a.m);
    return a.active.utc;
}
extern "C" SRB_EXPORT void srb_cyc_toks_plan_stop(void* p,int64_t utc) {
    if (!p) return;
    auto& a=**static_cast<ToksHandle*>(p);
    std::lock_guard<std::mutex> lock(a.m);
    if (a.active.utc && (!utc || a.active.utc==utc)) {a.finish(a.active.utc,3);a.active={};}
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
    d->oq_drops.push_back(0);
    d->route_acc.emplace_back(d->frames * 2, 0.0f);
    d->mon_acc.emplace_back(d->frames * 2, 0.0f);
    d->route_ptr.push_back(d->route_acc.back().data());
    d->mon_ptr.push_back(d->mon_acc.back().data());
    return idx;
}
extern "C" SRB_EXPORT void srb_cyc_set_dest_volume(void* h, int dest, double volume, int mute_on_mic) {
    // Cambio en caliente del volumen (y silenciar-con-micro) de un destino:
    // solo escribe el valor; el ciclo lo recoge en su instantanea bajo el mismo
    // candado. No reconstruye el driver ni toca los dispositivos, asi que no
    // corta el audio de ninguna salida.
    auto* d = drv(h);
    if (!d || dest < 0 || dest >= (int)d->dests.size()) return;
    std::lock_guard<std::mutex> lock(d->m);
    d->dests[dest].volume = volume;
    d->dests[dest].mute_on_mic = mute_on_mic;
}
extern "C" SRB_EXPORT int srb_cyc_dest_index(void* h, const char* name) {
    auto* d = drv(h);
    if (!d || !name) return -1;
    for (std::size_t i = 0; i < d->dests.size(); ++i)
        if (d->dests[i].name == name) return static_cast<int>(i);
    return -1;
}
extern "C" SRB_EXPORT void srb_cyc_duck_config(void* h, int voice_enabled, double threshold,
                                               double hold_ms, double manual_floor,
                                               int manual_active, double manual_down,
                                               double manual_up, double auto_floor,
                                               double auto_down, double auto_up, double now) {
    auto* d = drv(h);
    if (!d) return;
    std::lock_guard<std::mutex> lock(d->m);
    d->duck_voice_enabled = voice_enabled; d->duck_threshold = threshold;
    d->duck_hold_ms = hold_ms; d->duck_manual_floor = manual_floor;
    d->duck_manual_active = manual_active; d->duck_mdown = manual_down; d->duck_mup = manual_up;
    d->duck_auto_floor = auto_floor; d->duck_adown = auto_down; d->duck_aup = auto_up;
    d->duck_now = now; d->duck_cfg_set = true;
}
extern "C" SRB_EXPORT void srb_cyc_duck_voice(void* h, int src, int active) {
    auto* d = drv(h);
    if (!d || src < 0 || src >= (int)d->sources.size()) return;
    std::lock_guard<std::mutex> lock(d->m);
    d->duck_voice_slots.emplace_back(src, active);
}
extern "C" SRB_EXPORT void srb_cyc_duck_state(void* h, double* manual_gain, double* auto_gain,
                                              double* voice_until) {
    auto* d = drv(h);
    if (!d) return;
    std::lock_guard<std::mutex> lock(d->m);
    if (manual_gain) *manual_gain = d->duck.manual_gain;
    if (auto_gain) *auto_gain = d->duck.auto_gain;
    if (voice_until) *voice_until = d->duck.voice_until;
}
extern "C" SRB_EXPORT void srb_cyc_duck_set_state(void* h, double manual_gain, double auto_gain,
                                                  double voice_until) {
    auto* d = drv(h);
    if (!d) return;
    std::lock_guard<std::mutex> lock(d->m);
    d->duck.manual_gain = manual_gain; d->duck.auto_gain = auto_gain;
    d->duck.voice_until = voice_until;
}
extern "C" SRB_EXPORT int srb_cyc_attach_server(void* h, void* queue) {
    auto* d = drv(h);
    if (!d) return 0;
    std::lock_guard<std::mutex> lock(d->m);
    d->server_q = queue;
    return 1;
}
extern "C" SRB_EXPORT int srb_cyc_attach_output(void* h, int dest, void* queue) {
    auto* d = drv(h);
    if (!d || dest < 0 || dest >= (int)d->dests.size()) return 0;
    d->dests[dest].oq = queue;
    return 1;
}
extern "C" SRB_EXPORT unsigned long long srb_cyc_output_drops(void* h, int dest) {
    auto* d = drv(h);
    if (!d || dest < 0 || dest >= (int)d->dests.size()) return 0;
    unsigned long long n = d->oq_drops[dest];
    d->oq_drops[dest] = 0;
    return n;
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
extern "C" SRB_EXPORT void srb_cyc_set_post_hook(void* h, int dest, SrbEngHook fn, void* user) {
    auto* d = drv(h);
    if (!d || dest < 0 || dest >= (int)d->dests.size()) return;
    d->dests[dest].post_hook = fn; d->dests[dest].post_hook_user = user;
}
extern "C" SRB_EXPORT void srb_cyc_set_server_hook(void* h, SrbEngHook fn, void* user) {
    auto* d = drv(h);
    if (!d) return;
    std::lock_guard<std::mutex> lock(d->m);
    d->server_hook = fn; d->server_hook_user = user;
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
// Objetivo de búfer del receptor, en fotogramas (0 = valor por defecto antiguo).
extern "C" SRB_EXPORT void srb_cyc_receiver_buffer(void* h, int i, std::size_t frames) {
    auto* d = drv(h);
    if (!d || i < 0 || i >= kReceivers) return;
    std::lock_guard<std::mutex> lock(d->m);
    d->rbuf_frames[i] = frames;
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
extern "C" SRB_EXPORT std::size_t srb_cyc_take_rx_diag(void* h, SrbAudioDiagEvent* out,
    std::size_t max, std::size_t* lost) {
    return static_cast<CycleDriver*>(h)->rx_diag.take(out, max, lost);
}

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
// El cuerpo del ciclo, compartido por srb_cyc_run (modo directo) y la bomba.
static uint64_t cycle_exec(CycleDriver* d, const CycParams& prm,
                           float* const* out_ptrs, int nout, float* server_out,
                           double lab_block_at = -1.0) {
    const int tok_active = prm.tok_active, event_active = prm.event_active;
    const char* event_source = prm.event_source;
    const int mic_open = prm.mic_open;
    const double pisador = prm.pisador, previous_gain = prm.previous_gain;
    const double toks_gain = prm.toks_gain;
    const float* duck_env = prm.duck_env;
    const double duck_scalar = prm.duck_scalar;
    const uint64_t auto_mask = prm.auto_mask;
    const int* has_env = prm.has_env;
    const double* env_elapsed = prm.env_elapsed;
    const double* env_duration = prm.env_duration;
    const int* env_entering = prm.env_entering;
    const int* slot_order = prm.slot_order;
    int nslots = prm.nslots;  // no const: el cuerpo lo sustituye si falta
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
    const std::size_t default_target = frames * 4 + static_cast<std::size_t>(d->rate) * 150 / 1000;
    for (int i = 0; i < kReceivers; ++i) {
        std::size_t target = default_target;
        { std::lock_guard<std::mutex> lock(d->m); if (d->rbuf_frames[i] > 0) target = d->rbuf_frames[i]; }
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
            d->rx_diag.push(i + 1, avail, count);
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
    // nslots < 0 (o lista ausente con nslots > 0): todas las ranuras.
    // nslots == 0: ninguna ranura monitorizada. Antes una lista vacia se leia
    // como "todas" y el monitor no se podia desactivar.
    if (nslots < 0 || (!slot_order && nslots > 0)) {
        for (int i = 0; i < kReceivers; ++i) slots_buf[i] = i;
        slot_order = slots_buf; nslots = kReceivers;
    } else if (!slot_order) {
        slot_order = slots_buf; nslots = 0;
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
            // Sin la regla anti-doble: el monitor cuenta aunque el receptor
            // ya suene en ese destino (pedido de Ruben, dic 2026).
            has_monitor[t] = 1;
        }
    }

    // 3. Composicion de destinos con el motor (uno nuevo por ciclo, como la envolvente).
    // Volumen y silenciar-con-micro pueden cambiar en caliente desde la UI
    // (srb_cyc_set_dest_volume): instantanea bajo candado, sin reconstruir nada.
    std::vector<double> dest_vol(ndest, 1.0);
    std::vector<int> dest_mute(ndest, 0);
    {
        std::lock_guard<std::mutex> lock(d->m);
        for (int t = 0; t < ndest; ++t) {
            dest_vol[t] = d->dests[t].volume;
            dest_mute[t] = d->dests[t].mute_on_mic;
        }
    }
    void* eng = srb_eng_create(frames);
    if (!eng) return 0;
    std::vector<int> slots(d->sources.size(), -1);
    for (std::size_t s = 0; s < d->sources.size(); ++s)
        slots[s] = srb_eng_add_source(eng, d->sources[s].id.c_str(), d->sources[s].flags);
    std::vector<int> ed(ndest, -1);
    for (int t = 0; t < ndest; ++t) {
        const CycDest& dst = d->dests[t];
        ed[t] = srb_eng_add_dest(eng, dst.name.c_str(), dst.kind, dest_vol[t], dest_mute[t],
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
    // Duck interno (H11d): con config activa el motor apunta al borrador
    // duck_env_buf; su contenido se calcula tras la extraccion (bloques dry de
    // ESTE ciclo, como _ducking_envelope) y antes de la mezcla del servidor y
    // finalize, que es cuando se lee. Sin config se usan los parametros.
    const bool duck_internal = d->duck_cfg_set;
    const float* duck_env_use = duck_internal ? d->duck_env_buf.data() : duck_env;
    double duck_scalar_use = duck_internal ? 1.0 : duck_scalar;
    srb_eng_begin(eng, tok_active, event_active, remote_program, mic_open, event_slot,
                  pisador, previous_gain, toks_gain, duck_env_use, duck_scalar_use);
    srb_eng_set_pad_from(eng, d->eng_pad_prev);
    d->eng_pad_prev = static_cast<float>(pisador);

    // 4. Extraccion por fuente: un bloque por capa, en orden de alta de la fuente.
    // El motor guarda el PUNTERO hasta finalize: los bloques viven en cycle_blocks.
    std::vector<std::vector<float>> cycle_blocks;
    cycle_blocks.reserve(d->sources.size() * kLayers + d->server_sources.size() + kReceivers);
    std::vector<const float*> wet_ptrs(d->sources.size(), nullptr);
    std::vector<const float*> dry_ptrs(d->sources.size(), nullptr);
    // Read every timing gate before consuming any of the referenced audio.
    // Source registration order must not add or remove a mixer block.
    std::vector<std::size_t> ingress_leads(d->sources.size() * kLayers, 0);
    {
        std::lock_guard<std::mutex> lock(d->m);
        for (std::size_t s = 0; s < d->sources.size(); ++s)
            for (int layer = 0; layer < kLayers; ++layer)
                if (auto* queue = d->sources[s].aq[layer])
                    ingress_leads[s * kLayers + layer] = srb_queue_cycle_lead(queue, d->frames);
    }
    std::vector<float> lab_overlay_block, programme_envelope;
    int lab_overlay_source = -1, programme_overlay_source = -1;
    if (lab_block_at>=0.0 && d->programme_toks) {
        auto& clock=*d->programme_toks;
        std::lock_guard<std::mutex> lock(clock.m);
        std::size_t offset=0;
        if (!clock.active.utc && clock.armed.utc) {
            const auto steady=lab_steady_now();
            const auto wall=programme_utc_us();
            const double dist=((clock.armed.utc-wall)/1e6 + steady-lab_block_at)*d->rate;
            if (dist < -static_cast<double>(frames) || wall > clock.armed.utc+55000) {
                clock.finish(clock.armed.utc,4);clock.armed={};
            } else if (dist < static_cast<double>(frames)) {
                offset=static_cast<std::size_t>(std::ceil(std::max(0.0,dist)));
                if (offset<frames) {clock.active=std::move(clock.armed);clock.armed={};}
            }
        }
        if (clock.active.utc) {
            auto& pulse=clock.active;
            const auto count=std::min(frames-offset,pulse.pcm.size()/2-pulse.sent);
            lab_overlay_block.assign(frames*2,0.0f);
            std::copy_n(pulse.pcm.data()+pulse.sent*2,count*2,lab_overlay_block.data()+offset*2);
            lab_overlay_source=d->programme_toks_source;
            if (pulse.programme < 100 && count && !tok_active) {
                programme_overlay_source=d->programme_toks_source;
                const auto length=pulse.pcm.size()/2;
                const auto ramp=std::max<std::size_t>(1,static_cast<std::size_t>(d->rate*.01));
                const float depth=1.0f-static_cast<float>(pulse.programme)/100.0f;
                programme_envelope.assign(frames,1.0f);
                for (std::size_t i=0; i<count; ++i) {
                    const auto frame=pulse.sent+i;
                    const auto edge=std::min(frame,length-1-frame);
                    const float mix=static_cast<float>(std::min(ramp,edge))/static_cast<float>(ramp);
                    programme_envelope[offset+i]=1.0f-depth*mix;
                }
            }
            pulse.sent+=count;
            if (pulse.sent==pulse.pcm.size()/2) {clock.finish(pulse.utc,3);pulse={};}
        }
    }
    if (lab_block_at >= 0.0) {
        std::lock_guard<std::mutex> lock(d->m);
        auto& t = d->lab_overlay;
        const auto available = t.pcm.size() / 2 - t.frames_sent;
        double real_steady = 0.0, observed = 0.0, target_steady = t.target;
        if (t.state == 1 && t.use_programme_utc) {
            real_steady = lab_steady_now();
            observed = srb_clock_utc_us() / 1000000.0;
            target_steady = real_steady + (t.target - observed);
        }
        const double until = (target_steady - lab_block_at) * d->rate;
        if (t.state == 1 && available && (t.frames_sent || until < static_cast<double>(frames))) {
            if (!t.use_programme_utc) observed = lab_steady_now();
            if (t.frames_sent == 0 && (until < -static_cast<double>(frames) || observed > t.target + .055)) {
                t.state = -1;  // Measurement impossible: no punctual cycle observed. No retry in this lab.
            } else {
                const auto offset = t.frames_sent ? 0 : static_cast<std::size_t>(std::ceil(std::max(0.0, until)));
                const auto count = offset < frames ? std::min(frames - offset, available) : 0;
                if (count) {
                    if (!t.frames_sent) t.first_render = observed + offset / d->rate;
                    lab_overlay_block.assign(frames * 2, 0.0f);
                    std::copy_n(t.pcm.data() + 2*t.frames_sent, 2*count, lab_overlay_block.data() + 2*offset);
                    t.frames_sent += count;
                    lab_overlay_source = t.source;
                    if (t.frames_sent == t.pcm.size()/2) t.state = 2;
                }
            }
        }
    }
    if (!programme_envelope.empty() && programme_overlay_source==lab_overlay_source &&
        slots[programme_overlay_source]>=0)
        srb_eng_set_overlay_programme(eng,slots[programme_overlay_source],programme_envelope.data());
    for (int layer = 0; layer < kLayers; ++layer) {
        for (std::size_t s = 0; s < d->sources.size(); ++s) {
            std::vector<float> block;
            if (static_cast<int>(s) == lab_overlay_source) block = lab_overlay_block;
            else
            {
                std::lock_guard<std::mutex> lock(d->m);
                auto& src = d->sources[s];
                auto& q = src.q[layer];
                if (!q.empty()) { block = std::move(q.front()); q.pop_front(); }
                else if (src.aq[layer]) {
                    auto& buf = src.aq_buf[layer];
                    const auto lead = ingress_leads[s * kLayers + layer];
                    if (lead) std::memset(buf.data(), 0, lead * 2 * sizeof(float));
                    std::size_t got = lead;
                    if (got < d->frames)
                        got += srb_queue_read_cycle(src.aq[layer], buf.data() + lead * 2, d->frames - lead);
                    if (got < d->frames) std::memset(buf.data() + got * 2, 0, (d->frames - got) * 2 * sizeof(float));
                    block = buf;  // copia: el borrador se reutiliza el siguiente ciclo
                }
            }
            if (!block.empty() && slots[s] >= 0) {
                cycle_blocks.push_back(std::move(block));
                if (layer == 0) wet_ptrs[s] = cycle_blocks.back().data();
                if (layer == 1) dry_ptrs[s] = cycle_blocks.back().data();
                srb_eng_put(eng, slots[s], layer, cycle_blocks.back().data());
            }
        }
    }

    // 4a-duck: con duck interno, calcula la envolvente/ganancia con los bloques
    // dry extraidos y marca duck_env_use/duck_scalar_use como la produccion:
    // envolvente si la rampa varia, si no escalar min(manual, auto); 1.0 = unidad.
    if (duck_internal) {
        int voice = 0;
        {
            std::lock_guard<std::mutex> lock(d->m);
            if (d->duck_voice_enabled) {
                for (const auto& vs : d->duck_voice_slots) {
                    if (!vs.second) continue;
                    const float* blk = (vs.first >= 0 && vs.first < (int)dry_ptrs.size())
                                       ? dry_ptrs[vs.first] : nullptr;
                    if (blk && srb_voice_rms(blk, frames) >= d->duck_threshold) { voice = 1; break; }
                }
            }
            const int varies = srb_duck_control(d->duck_env_buf.data(), frames, d->rate, &d->duck,
                                                d->duck_now, d->duck_voice_enabled, voice,
                                                d->duck_hold_ms, d->duck_manual_floor,
                                                d->duck_manual_active, d->duck_mdown, d->duck_mup,
                                                d->duck_auto_floor, d->duck_adown, d->duck_aup);
            if (varies) { duck_env_use = d->duck_env_buf.data(); duck_scalar_use = 1.0; }
            else { duck_env_use = nullptr; duck_scalar_use = std::min(d->duck.manual_gain, d->duck.auto_gain); }
            d->duck_voice_slots.clear();
        }
        if (!duck_env_use)
            srb_eng_set_duck(eng, nullptr, duck_scalar_use);  // escalar: anula el puntero del borrador
    }

    // 4b. Mezcla del servidor: fuentes locales (wet, pre-escaladas por duck si
    // son fuentes de duck y el duck no es la unidad, y por el pad del pisador
    // si son programa local) + remotos con fundido, seleccionados y saneados
    // como mix_for_server / NativeRemoteMix.server. Sin el pad aqui la
    // emision no bajaba la musica bajo el presentador aunque los monitores si.
    if (server_out || d->server_q) {
        // Declic: conserva el pad del ciclo anterior para repartir el cambio.
        const float server_pad_prev = d->server_pad_prev;
        d->server_pad_prev = static_cast<float>(pisador);
        float* server_dst = server_out ? server_out : d->server_buf.data();
        if (!d->server_enabled) {
            std::memset(server_dst, 0, frames * 2 * sizeof(float));
        } else {
            const int unity_duck = (!duck_env_use && duck_scalar_use == 1.0);
            std::vector<const float*> in;
            std::vector<std::vector<float>> scaled_store;
            for (const std::string& id : d->server_sources) {
                for (std::size_t s = 0; s < d->sources.size(); ++s) {
                    if (d->sources[s].id != id || !wet_ptrs[s]) continue;
                    const float pad = (d->sources[s].flags & 1u)
                                          ? static_cast<float>(pisador)
                                          : 1.0f;
                    const float pad0 = (d->sources[s].flags & 1u)
                                           ? server_pad_prev
                                           : 1.0f;
                    const bool duck_scale = (d->sources[s].flags & 2u) && !unity_duck;
                    // Declic: un cambio de pad se reparte linealmente dentro
                    // del bloque; un salto de una muestra chasquea.
                    const bool pad_ramp = pad0 != pad;
                    if (duck_scale || pad != 1.0f || pad_ramp) {
                        scaled_store.emplace_back(frames * 2);
                        float* dst = scaled_store.back().data();
                        if (pad_ramp) {
                            const float denom = frames > 1 ? static_cast<float>(frames - 1) : 1.0f;
                            for (std::size_t f = 0; f < frames; ++f)
                                d->pad_env_buf[f] = pad0 + (pad - pad0) * (static_cast<float>(f) / denom);
                            if (duck_scale) {
                                if (duck_env_use) {
                                    for (std::size_t f = 0; f < frames; ++f)
                                        d->pad_env_buf[f] *= duck_env_use[f];
                                } else {
                                    for (std::size_t f = 0; f < frames; ++f)
                                        d->pad_env_buf[f] *= static_cast<float>(duck_scalar_use);
                                }
                            }
                            srb_scale_envelope(dst, wet_ptrs[s], d->pad_env_buf.data(), frames);
                        } else if (duck_scale) {
                            if (duck_env_use) srb_scale_envelope(dst, wet_ptrs[s], duck_env_use, frames);
                            else srb_scale_float(dst, wet_ptrs[s], frames * 2, static_cast<float>(duck_scalar_use));
                            if (pad != 1.0f) srb_scale_float(dst, dst, frames * 2, pad);
                        } else {
                            srb_scale_float(dst, wet_ptrs[s], frames * 2, pad);
                        }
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
            srb_rm_server(server_dst, in.empty() ? nullptr : in.data(), nullptr, nullptr,
                          static_cast<int>(in.size()), frames);
        }
        // Toma el par del gancho de forma coherente si cambia con la bomba
        // activa. No mantengas d->m al llamar a Python.
        SrbEngHook server_hook;
        void* server_hook_user;
        {
            std::lock_guard<std::mutex> lock(d->m);
            server_hook = d->server_hook;
            server_hook_user = d->server_hook_user;
        }
        if (server_hook) server_hook(server_hook_user, server_dst, frames);
        if (d->server_q) srb_bus_queue_push(d->server_q, server_dst);
    }
    for (int t = 0; t < ndest; ++t) {
        if (has_remote[t]) srb_eng_put_remote(eng, ed[t], d->route_acc[t].data());
        if (has_monitor[t]) srb_eng_put_monitor(eng, ed[t], d->mon_acc[t].data());
        if (d->dests[t].hook) srb_eng_set_hook(eng, ed[t], d->dests[t].hook, d->dests[t].hook_user);
        if (d->dests[t].post_hook) srb_eng_set_post_hook(eng, ed[t], d->dests[t].post_hook, d->dests[t].post_hook_user);
    }
    for (int t = 0; t < ndest; ++t)
        srb_eng_finalize(eng, ed[t], d->dests[t].kind == 3 ? d->dests[t].encoder_mode : 0);

    // 5. Recogida.
    uint64_t produced = 0;
    for (int t = 0; t < ndest; ++t) {
        if (srb_eng_pull(eng, ed[t], d->scratch.data(), frames)) {
            produced |= uint64_t(1) << t;
            if (d->dests[t].oq)
                d->oq_drops[t] += srb_bus_queue_push(d->dests[t].oq, d->scratch.data()) ? 1 : 0;
            if (out_ptrs && t < nout && out_ptrs[t])
                std::memcpy(out_ptrs[t], d->scratch.data(), frames * 2 * sizeof(float));
        }
    }
    srb_eng_destroy(eng);
    return produced;
}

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
    CycParams prm;
    prm.tok_active = tok_active; prm.event_active = event_active;
    prm.event_source = event_source; prm.mic_open = mic_open;
    prm.pisador = pisador; prm.previous_gain = previous_gain; prm.toks_gain = toks_gain;
    prm.duck_env = duck_env; prm.duck_scalar = duck_scalar;
    prm.auto_mask = auto_mask;
    prm.has_env = has_env; prm.env_elapsed = env_elapsed;
    prm.env_duration = env_duration; prm.env_entering = env_entering;
    prm.slot_order = slot_order; prm.nslots = nslots;
    return cycle_exec(d, prm, out_ptrs, nout, server_out);
}

// ---- H12: bomba nativa ----

// Fija la config que la bomba usara cada ciclo (copia por valor bajo mutex).
extern "C" SRB_EXPORT void srb_cyc_set_params(
    void* h, int tok_active, int event_active, const char* event_source, int mic_open,
    double pisador, double previous_gain, double toks_gain, double duck_scalar,
    uint64_t auto_mask,
    const int* has_env, const double* env_elapsed, const double* env_duration,
    const int* env_entering, const int* slot_order, int nslots) {
    auto* d = drv(h);
    if (!d) return;
    std::lock_guard<std::mutex> lock(d->m);
    CycParamsStore& c = d->pump_cfg;
    c.tok_active = tok_active; c.event_active = event_active;
    c.event_source = event_source ? event_source : "";
    c.mic_open = mic_open;
    c.pisador = pisador; c.previous_gain = previous_gain; c.toks_gain = toks_gain;
    c.duck_scalar = duck_scalar;
    c.auto_mask = auto_mask;
    c.has_env_any = has_env ? 1 : 0;
    for (int i = 0; i < kReceivers; ++i) {
        c.has_env[i] = has_env ? has_env[i] : 0;
        c.env_elapsed[i] = env_elapsed ? env_elapsed[i] : 0.0;
        c.env_duration[i] = env_duration ? env_duration[i] : 0.0;
        c.env_entering[i] = env_entering ? env_entering[i] : 0;
    }
    c.nslots = nslots < 0 ? -1 : (nslots <= kReceivers ? nslots : kReceivers);
    for (int i = 0; i < c.nslots; ++i) c.slot_order[i] = slot_order[i];
    d->pump_cfg_set = true;
}

extern "C" SRB_EXPORT void srb_cyc_pump_set_mmcss(void* h, int enabled) {
    auto* d = drv(h);
    if (d) d->pump_mmcss_requested.store(enabled != 0, std::memory_order_relaxed);
}

extern "C" SRB_EXPORT int srb_cyc_pump_mmcss_state(void* h) {
    auto* d = drv(h);
    return d ? d->pump_mmcss_state.load(std::memory_order_relaxed) : 0;
}

// Register only this dedicated audio thread, at the existing Audio task level.
// The Windows thread that registers must also revert, including on shutdown.
class PumpAudioPriority {
public:
    int apply(bool enabled) {
#if defined(_WIN32)
        if (!enabled) {
            if (handle_) { leave_(handle_); handle_ = nullptr; }
            return 0;
        }
        if (!avrt_) avrt_ = LoadLibraryExW(L"avrt.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
        if (!avrt_) return 2;
        const auto enter = reinterpret_cast<Enter>(GetProcAddress(avrt_, "AvSetMmThreadCharacteristicsW"));
        leave_ = reinterpret_cast<Leave>(GetProcAddress(avrt_, "AvRevertMmThreadCharacteristics"));
        DWORD task = 0;
        if (enter && leave_) handle_ = enter(L"Audio", &task);
        return handle_ ? 1 : 2;
#else
        return enabled ? 2 : 0;
#endif
    }

    ~PumpAudioPriority() {
#if defined(_WIN32)
        apply(false);
        if (avrt_) FreeLibrary(avrt_);
#endif
    }

private:
#if defined(_WIN32)
    using Enter = HANDLE (WINAPI*)(LPCWSTR, LPDWORD);
    using Leave = BOOL (WINAPI*)(HANDLE);
    HMODULE avrt_ = nullptr;
    HANDLE handle_ = nullptr;
    Leave leave_ = nullptr;
#endif
};

static void pump_main(CycleDriver* d) {
    PumpAudioPriority priority;
    bool registered_request = d->pump_mmcss_requested.load(std::memory_order_relaxed);
    d->pump_mmcss_state.store(priority.apply(registered_request), std::memory_order_relaxed);
    const std::chrono::duration<double> tick(double(d->frames) / d->rate);
    auto next = std::chrono::steady_clock::now() + tick;
    while (!d->pump_stop.load(std::memory_order_relaxed)) {
        std::this_thread::sleep_until(next);
        const double block_at = std::chrono::duration<double>(next.time_since_epoch()).count();
        next += std::chrono::duration_cast<std::chrono::steady_clock::duration>(tick);
        const bool requested = d->pump_mmcss_requested.load(std::memory_order_relaxed);
        if (requested != registered_request) {
            registered_request = requested;
            d->pump_mmcss_state.store(priority.apply(requested), std::memory_order_relaxed);
        }
        CycParamsStore c;
        {
            std::lock_guard<std::mutex> lock(d->m);
            if (!d->pump_cfg_set) continue;
            c = d->pump_cfg;
            // El duck interno usa la hora del reloj de la bomba (epoca steady):
            // voz y retenciones viven siempre en la misma epoca dentro del driver.
            d->duck_now = std::chrono::duration<double>(
                std::chrono::steady_clock::now().time_since_epoch()).count();
        }
        CycParams prm;
        prm.tok_active = c.tok_active; prm.event_active = c.event_active;
        prm.event_source = c.event_source.empty() ? nullptr : c.event_source.c_str();
        prm.mic_open = c.mic_open;
        prm.pisador = c.pisador; prm.previous_gain = c.previous_gain;
        prm.toks_gain = c.toks_gain; prm.duck_scalar = c.duck_scalar;
        prm.auto_mask = c.auto_mask;
        if (c.has_env_any) {
            prm.has_env = c.has_env; prm.env_elapsed = c.env_elapsed;
            prm.env_duration = c.env_duration; prm.env_entering = c.env_entering;
        }
        prm.slot_order = c.nslots > 0 ? c.slot_order : nullptr;
        prm.nslots = c.nslots;
        cycle_exec(d, prm, nullptr, 0, nullptr, block_at);
    }
    priority.apply(false);
    d->pump_mmcss_state.store(0, std::memory_order_relaxed);
    d->pump_running.store(0, std::memory_order_relaxed);
}

extern "C" SRB_EXPORT int srb_cyc_pump_start(void* h) {
    auto* d = drv(h);
    if (!d) return 0;
    if (d->pump_running.load(std::memory_order_relaxed)) return 1;
    d->pump_stop.store(0, std::memory_order_relaxed);
    d->pump_running.store(1, std::memory_order_relaxed);
    try {
        d->pump_thread = std::thread(pump_main, d);
    } catch (...) {
        d->pump_running.store(0, std::memory_order_relaxed);
        return 0;
    }
    return 1;
}

extern "C" SRB_EXPORT void srb_cyc_pump_stop(void* h) {
    auto* d = drv(h);
    if (!d) return;
    d->pump_stop.store(1, std::memory_order_relaxed);
    if (d->pump_thread.joinable()) d->pump_thread.join();
}

extern "C" SRB_EXPORT int srb_cyc_pump_running(void* h) {
    auto* d = drv(h);
    return d ? d->pump_running.load(std::memory_order_relaxed) : 0;
}
