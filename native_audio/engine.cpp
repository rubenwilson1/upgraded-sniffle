// Motor del ciclo: compone los bloques finales de cada destino a partir de los
// bloques ya extraidos (wet/dry/variantes), las salidas remotas de srb_rm y la
// configuracion de rutas. Sin E/S ni reloj: el llamante empuja bloques y recoge
// destinos. Los puntos VST son callbacks externos (nulo = sin VST).
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <new>
#include <string>
#include <vector>

#if defined(_WIN32)
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

namespace {

// Clasificacion por fuente (config).
enum SrcFlag : unsigned {
    kSrcLocalProgramme = 1u << 0,  // deck_1_Principal, deck_5_Principal B, deck_2_Sintonias
    kSrcDuck           = 1u << 1,  // miembro de duck_sources
    kSrcToksMusic      = 1u << 2,
    kSrcToksIntro      = 1u << 3,
    kSrcRelay          = 1u << 4,
    kSrcPreview        = 1u << 5,
    kSrcReplaced       = 1u << 6,  // sustituidas por programa remoto (relay + decks)
    kSrcHw             = 1u << 7,  // mic_*/line_*: ruta denegada por defecto
};

enum DestKind : int { kDestPhysical = 0, kDestMaster = 1, kDestRecord = 2, kDestEncoder = 3 };
enum VariantMode : int { kVarWet = 0, kVarDry = 1, kVarMergeDelay = 2, kVarMergeReverb = 3, kVarMergeNone = 4 };

constexpr int kLayers = 5;  // 0 wet, 1 dry, 2 var delay, 3 var reverb, 4 var none

typedef void (*SrbEngHook)(void* user, float* stereo, std::size_t frames);

struct Source {
    std::string id;
    unsigned flags = 0;
    const float* layer[kLayers] = {nullptr, nullptr, nullptr, nullptr, nullptr};
    int order[kLayers] = {-1, -1, -1, -1, -1};  // orden de insercion por capa en el ciclo
    // Ganancia del ciclo (cache; se calcula perezosa en compute)
    int gain_valid = 0;
    float gain_scalar = 1.0f;
    std::vector<float> gain_env;
};

struct Dest {
    std::string name;
    int kind = kDestPhysical;
    float volume = 1.0f;          // 0..1 ya dividido entre 100
    int mute_on_mic = 0;
    int preview_out = 0;
    int variant = kVarWet;
    int device_minus2 = 0;
    int routes_null = 1;          // 1: todas permitidas salvo reglas; 0: usar allowed/default
    std::vector<unsigned char> allowed;  // por fuente: 0 deniega, 1 permite, 2 = sin regla (defecto)
    const float* remote = nullptr;
    const float* monitor = nullptr;
    SrbEngHook hook = nullptr;
    void* hook_user = nullptr;
    SrbEngHook post_hook = nullptr;  // efectos de programa despues del remoto automatico
    void* post_hook_user = nullptr;
    int lab_post_procesor_source = -1;
    const float* lab_post_procesor_signal = nullptr;
    std::size_t lab_out_of_range = 0;
    std::vector<float> acc;       // frames*2
    int has_block = 0;
};

struct Engine {
    std::size_t frames;
    std::vector<Source> sources;
    std::vector<Dest> dests;
    // Parametros del ciclo
    int tok_active = 0, event_active = 0, remote_program = 0, mic_open = 0;
    int event_src = -1;
    float pisador_duck = 1.0f, pisador_from = 1.0f, previous_gain = 1.0f, toks_gain = 1.0f;
    int pad_from_valid = 0;  // sin valor anterior conocido no hay rampa de declic
    const float* duck_env = nullptr;  // frames valores, o nulo
    float duck_scalar = 1.0f;
    int put_counter[kLayers] = {0, 0, 0, 0, 0};
};

void mix_add_scalar(float* dst, const float* src, std::size_t samples, float gain) {
    for (std::size_t i = 0; i < samples; ++i) dst[i] += src[i] * gain;
}

void mix_add_env(float* dst, const float* src, const float* env, std::size_t frames) {
    for (std::size_t f = 0; f < frames; ++f) {
        const float g = env[f];
        dst[f * 2] += src[f * 2] * g;
        dst[f * 2 + 1] += src[f * 2 + 1] * g;
    }
}

void gain_clip(float* block, std::size_t samples, float gain) {
    for (std::size_t i = 0; i < samples; ++i) {
        const float v = block[i] * gain;
        block[i] = v < -1.0f ? -1.0f : (v > 1.0f ? 1.0f : v);
    }
}

// programme_gain: pad * duck * previous * toks con los factores por clase.
void source_gain(Engine& e, Source& s) {
    if (s.gain_valid) return;
    s.gain_valid = 1;
    const float pad = (s.flags & kSrcLocalProgramme) ? e.pisador_duck : 1.0f;
    const float pad_from = (s.flags & kSrcLocalProgramme) ? e.pisador_from : 1.0f;
    const float previous = (s.flags & (kSrcLocalProgramme | kSrcRelay)) ? e.previous_gain : 1.0f;
    const float toks = (s.flags & (kSrcToksMusic | kSrcToksIntro | kSrcRelay)) ? e.toks_gain : 1.0f;
    const float flat = pad * previous * toks;
    const float flat_from = pad_from * previous * toks;
    // Declic del pad del pisador: si cambió desde el bloque anterior, el cambio
    // se reparte linealmente a lo largo de ESTE bloque en lugar de saltar en la
    // primera muestra. Un bloque (~10 ms) no se oye como fundido y no chasquea.
    const float span = flat - flat_from;
    const float duck_flat = (s.flags & kSrcDuck) ? e.duck_scalar : 1.0f;
    const int use_duck_env = (s.flags & kSrcDuck) && e.duck_env;
    if (use_duck_env || span != 0.0f) {
        s.gain_env.resize(e.frames);
        const float denom = e.frames > 1 ? (float)(e.frames - 1) : 1.0f;
        for (std::size_t f = 0; f < e.frames; ++f) {
            const float base = span != 0.0f ? flat_from + span * ((float)f / denom) : flat;
            s.gain_env[f] = base * (use_duck_env ? e.duck_env[f] : duck_flat);
        }
        s.gain_scalar = 1.0f;
        return;
    }
    s.gain_scalar = flat * duck_flat;
    s.gain_env.clear();
}

int route_allows(Engine& e, Dest& d, std::size_t si) {
    const Source& s = e.sources[si];
    if (d.routes_null) return 1;
    // Fuentes registradas tras crear el destino: regla por defecto.
    const unsigned char rule = si < d.allowed.size() ? d.allowed[si] : (unsigned char)2;
    if (rule == 0) return 0;
    if (rule == 1) return 1;
    return (s.flags & kSrcHw) ? 0 : 1;  // defecto: hardware denegado, resto permitido
}

// programme_routes + mix_sources sobre la vista de bloques del destino.
void compute_base(Engine& e, Dest& d) {
    const std::size_t samples = e.frames * 2;
    d.acc.assign(samples, 0.0f);
    d.has_block = 1;
    d.lab_post_procesor_signal = nullptr;
    d.lab_out_of_range = 0;
    // remote_here: el maestro usa siempre el global (destination=None en el bucle);
    // los demas destinos solo cuentan su propio remoto.
    const int remote_here = d.kind == kDestMaster ? e.remote_program : (d.remote ? 1 : 0);
    const int variant = d.variant;
    // Orden de insercion del ciclo; en modo mezcla, la variante sustituye al bloque wet.
    const int base_layer = variant == kVarDry ? 1 : 0;
    const int var_layer = variant == kVarMergeDelay ? 2 : (variant == kVarMergeReverb ? 3 : (variant == kVarMergeNone ? 4 : -1));
    std::vector<int> order;
    for (std::size_t si = 0; si < e.sources.size(); ++si) {
        if (e.sources[si].layer[base_layer]) order.push_back((int)si);
    }
    std::sort(order.begin(), order.end(), [&](int a, int b) {
        return e.sources[a].order[base_layer] < e.sources[b].order[base_layer];
    });
    if (var_layer >= 0) {  // {**wet, **variante}: entradas solo en la variante van al final
        std::vector<int> extra;
        for (std::size_t si = 0; si < e.sources.size(); ++si) {
            Source& s = e.sources[si];
            if (s.layer[var_layer] && !s.layer[base_layer]) extra.push_back((int)si);
        }
        std::sort(extra.begin(), extra.end(), [&](int a, int b) {
            return e.sources[a].order[var_layer] < e.sources[b].order[var_layer];
        });
        order.insert(order.end(), extra.begin(), extra.end());
    }
    for (const int si : order) {
        Source& s = e.sources[si];
        const float* block = s.layer[base_layer];
        if (var_layer >= 0 && s.layer[var_layer]) block = s.layer[var_layer];
        if (!block) continue;
        if (!route_allows(e, d, (std::size_t)si)) continue;
        if (e.tok_active && (s.flags & kSrcRelay)) continue;
        if (!d.preview_out && (s.flags & kSrcPreview)) continue;
        if (remote_here && (s.flags & kSrcReplaced) && (int)si != e.event_src) continue;
        if (si == d.lab_post_procesor_source) {
            // The trial only passes a fully formed overlay pulse and does not
            // change routes, volume/mute, or any programme fader or processor.
            d.lab_post_procesor_signal = block;
            continue;
        }
        source_gain(e, s);
        if (!s.gain_env.empty()) {
            mix_add_env(d.acc.data(), block, s.gain_env.data(), e.frames);
        } else if (s.gain_scalar != 0.0f) {
            mix_add_scalar(d.acc.data(), block, samples, s.gain_scalar);
        }
    }
}

static void add_lab_signal(Dest& d, std::size_t samples, float gain) {
    if (!d.lab_post_procesor_signal) return;
    mix_add_scalar(d.acc.data(), d.lab_post_procesor_signal, samples, 1.0f);
    for (std::size_t i = 0; i < samples; ++i) {
        if (std::fabs(d.acc[i] * gain) > 1.0f) ++d.lab_out_of_range;
    }
}

// Secuencia final por destino, con la posicion VST de cada tipo.
void finalize(Engine& e, Dest& d, int encoder_mode) {
    const std::size_t samples = e.frames * 2;
    if (d.device_minus2) {
        // Salida solo-monitor: sin base, sin remoto automatico, sin VST.
        // El monitor manda con el volumen propio del receptor; el volumen
        // general de la salida ya no lo atenua (pedido de Ruben, dic 2026).
        d.acc.assign(samples, 0.0f);
        d.has_block = d.monitor != nullptr;
        if (d.monitor) std::memcpy(d.acc.data(), d.monitor, samples * sizeof(float));
        if (d.has_block) gain_clip(d.acc.data(), samples, 1.0f);  // solo recorte
        return;
    }
    compute_base(e, d);
    // Remoto por destino + monitor manual: el remoto cede durante el evento, el monitor no.
    // El maestro nunca recibe sumas remotas (el bucle solo mezcla la base).
    const float gain = d.kind == kDestPhysical
        ? ((e.mic_open && d.mute_on_mic) ? 0.0f : d.volume)
        : 1.0f;
    // Silenciar-con-micro tambien cierra el monitor: es retorno por altavoz.
    const bool monitor_muted = d.kind == kDestPhysical && e.mic_open && d.mute_on_mic;
    if (d.kind == kDestEncoder && encoder_mode == 1) {
        // Modo B: cadena maestra antes de sumar el remoto.
        if (d.hook) d.hook(d.hook_user, d.acc.data(), e.frames);
        if (d.remote && !e.event_active) mix_add_scalar(d.acc.data(), d.remote, samples, 1.0f);
        if (d.post_hook) d.post_hook(d.post_hook_user, d.acc.data(), e.frames);
        add_lab_signal(d, samples, gain);
        gain_clip(d.acc.data(), samples, gain);
        if (d.monitor && !monitor_muted) mix_add_scalar(d.acc.data(), d.monitor, samples, 1.0f);
        if (d.monitor && !monitor_muted) gain_clip(d.acc.data(), samples, 1.0f);  // solo recorte
    } else {
        if (d.kind != kDestMaster) {
            if (d.remote && !e.event_active) mix_add_scalar(d.acc.data(), d.remote, samples, 1.0f);
        }
        if (d.hook) d.hook(d.hook_user, d.acc.data(), e.frames);
        add_lab_signal(d, samples, gain);
        gain_clip(d.acc.data(), samples, gain);
        // El monitor manual se suma despues del volumen general: lo gobierna
        // el volumen propio del receptor, no el de la salida.
        if (d.kind != kDestMaster) {
            if (d.monitor && !monitor_muted) mix_add_scalar(d.acc.data(), d.monitor, samples, 1.0f);
            if (d.monitor && !monitor_muted) gain_clip(d.acc.data(), samples, 1.0f);  // solo recorte
        }
    }
}

Engine* eng(void* h) { return static_cast<Engine*>(h); }

}  // namespace

extern "C" SRB_EXPORT int srb_eng_abi() { return 1; }

extern "C" SRB_EXPORT void* srb_eng_create(std::size_t frames) {
    if (!frames) return nullptr;
    Engine* e = new (std::nothrow) Engine();
    if (e) e->frames = frames;
    return e;
}

extern "C" SRB_EXPORT void srb_eng_destroy(void* h) { delete eng(h); }

extern "C" SRB_EXPORT int srb_eng_add_source(void* h, const char* id, unsigned flags) {
    Engine* e = eng(h);
    if (!e || !id) return -1;
    Source s;
    s.id = id;
    s.flags = flags;
    e->sources.push_back(std::move(s));
    return (int)e->sources.size() - 1;
}

extern "C" SRB_EXPORT int srb_eng_add_dest(void* h, const char* name, int kind, double volume,
                                           int mute_on_mic, int preview_out, int variant,
                                           int device_minus2, int routes_null) {
    Engine* e = eng(h);
    if (!e || !name) return -1;
    Dest d;
    d.name = name;
    d.kind = kind;
    d.volume = (float)volume;
    d.mute_on_mic = mute_on_mic;
    d.preview_out = preview_out;
    d.variant = variant;
    d.device_minus2 = device_minus2;
    d.routes_null = routes_null;
    d.allowed.assign(e->sources.size(), 2);
    e->dests.push_back(std::move(d));
    return (int)e->dests.size() - 1;
}

extern "C" SRB_EXPORT void srb_eng_set_route(void* h, int dest, int src, int allowed) {
    Engine* e = eng(h);
    if (!e || dest < 0 || src < 0 || dest >= (int)e->dests.size() || src >= (int)e->sources.size()) return;
    e->dests[dest].allowed[src] = allowed ? 1 : 0;
}

extern "C" SRB_EXPORT void srb_eng_set_duck(void* h, const float* env, double scalar) {
    Engine* e = eng(h);
    if (!e) return;
    e->duck_env = env;
    e->duck_scalar = (float)scalar;
}

extern "C" SRB_EXPORT void srb_eng_begin(void* h, int tok_active, int event_active, int remote_program,
                                         int mic_open, int event_src, double pisador_duck,
                                         double previous_gain, double toks_gain,
                                         const float* duck_env, double duck_scalar) {
    Engine* e = eng(h);
    if (!e) return;
    e->tok_active = tok_active;
    e->event_active = event_active;
    e->remote_program = remote_program;
    e->mic_open = mic_open;
    e->event_src = event_src;
    // Declic: con valor anterior conocido (begin previo o set_pad_from) el cambio
    // se reparte en el bloque; un motor nuevo arranca sin rampa.
    e->pisador_from = e->pad_from_valid ? e->pisador_duck : (float)pisador_duck;
    e->pad_from_valid = 1;
    e->pisador_duck = (float)pisador_duck;
    e->previous_gain = (float)previous_gain;
    e->toks_gain = (float)toks_gain;
    e->duck_env = duck_env;
    e->duck_scalar = (float)duck_scalar;
    for (int l = 0; l < kLayers; ++l) e->put_counter[l] = 0;
    for (Source& s : e->sources) {
        for (int l = 0; l < kLayers; ++l) { s.layer[l] = nullptr; s.order[l] = -1; }
        s.gain_valid = 0;
        s.gain_env.clear();
    }
    for (Dest& d : e->dests) {
        d.remote = nullptr;
        d.monitor = nullptr;
        d.has_block = 0;
    }
}

// Declic del pad: el ciclo indica el pad del bloque anterior (el motor se
// crea por ciclo y no lo recuerda). srb_eng_begin deja 1.0 por defecto.
extern "C" SRB_EXPORT void srb_eng_set_pad_from(void* h, double pad_from) {
    Engine* e = eng(h);
    if (!e) return;
    e->pisador_from = (float)pad_from;
    e->pad_from_valid = 1;
}

extern "C" SRB_EXPORT void srb_eng_put(void* h, int src, int layer, const float* block) {
    Engine* e = eng(h);
    if (!e || src < 0 || src >= (int)e->sources.size() || layer < 0 || layer >= kLayers || !block) return;
    Source& s = e->sources[src];
    if (!s.layer[layer]) s.order[layer] = e->put_counter[layer]++;
    s.layer[layer] = block;
}

extern "C" SRB_EXPORT void srb_eng_put_remote(void* h, int dest, const float* block) {
    Engine* e = eng(h);
    if (!e || dest < 0 || dest >= (int)e->dests.size()) return;
    e->dests[dest].remote = block;
}

extern "C" SRB_EXPORT void srb_eng_put_monitor(void* h, int dest, const float* block) {
    Engine* e = eng(h);
    if (!e || dest < 0 || dest >= (int)e->dests.size()) return;
    e->dests[dest].monitor = block;
}

extern "C" SRB_EXPORT void srb_eng_set_hook(void* h, int dest, SrbEngHook fn, void* user) {
    Engine* e = eng(h);
    if (!e || dest < 0 || dest >= (int)e->dests.size()) return;
    e->dests[dest].hook = fn;
    e->dests[dest].hook_user = user;
}

extern "C" SRB_EXPORT void srb_eng_set_post_hook(void* h, int dest, SrbEngHook fn, void* user) {
    Engine* e = eng(h);
    if (!e || dest < 0 || dest >= (int)e->dests.size()) return;
    e->dests[dest].post_hook = fn;
    e->dests[dest].post_hook_user = user;
}

// Laboratory only: no app configuration or clock calls this API.
extern "C" SRB_EXPORT int srb_eng_lab_stage_signal_after_procesor(void* h, int dest, int signal_source) {
    Engine* e = eng(h);
    if (!e || dest < 0 || dest >= (int)e->dests.size() || signal_source < 0 ||
        signal_source >= (int)e->sources.size()) return 0;
    Dest& d = e->dests[dest];
    if (d.kind == kDestMaster || d.device_minus2 || e->sources[signal_source].id != "deck_90_Toks") return 0;
    d.lab_post_procesor_source = signal_source;
    return 1;
}

extern "C" SRB_EXPORT std::size_t srb_eng_lab_pre_clip_count(void* h, int dest) {
    Engine* e = eng(h);
    if (!e || dest < 0 || dest >= (int)e->dests.size()) return 0;
    return e->dests[dest].lab_out_of_range;
}

extern "C" SRB_EXPORT void srb_eng_finalize(void* h, int dest, int encoder_mode) {
    Engine* e = eng(h);
    if (!e || dest < 0 || dest >= (int)e->dests.size()) return;
    finalize(*e, e->dests[dest], encoder_mode);
}

extern "C" SRB_EXPORT int srb_eng_pull(void* h, int dest, float* out, std::size_t frames) {
    Engine* e = eng(h);
    if (!e || dest < 0 || dest >= (int)e->dests.size() || !out || frames != e->frames) return 0;
    Dest& d = e->dests[dest];
    if (!d.has_block) return 0;
    std::memcpy(out, d.acc.data(), frames * 2 * sizeof(float));
    return 1;
}
