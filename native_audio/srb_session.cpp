// FASE 5a — Fachada de sesión de la aplicación en C++.
//
// Un objeto sesión que posee la configuración y la parrilla de eventos como
// DOM JSON (json_internal.h), con persistencia atómica en disco y consulta
// de eventos que vencen (scheduler.cpp). Es el contrato estable que la GUI
// Qt en C++ consumirá; desde Python se ejerce con la suite de pruebas.
#include <cstdio>
#include <cstdlib>
#include <new>
#include <cstring>
#include <string>
#include <vector>

#if defined(_WIN32)
#include <windows.h>
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

#include "json_internal.h"
#include "scheduler_internal.h"

namespace {

using srbjson::JValue;

struct Session {
    JValue config{JValue::Obj, false, 0, 0.0, "", {}, {}};
    JValue events;  // siempre array
    Session() { events.type = JValue::Arr; }
};

void set_err(char* err, size_t err_size, const std::string& msg) {
    if (err && err_size) std::snprintf(err, err_size, "%s", msg.c_str());
}

bool read_file(const char* path, std::string& out, std::string& err) {
    FILE* f = std::fopen(path, "rb");
    if (!f) {
        err = std::string("no se pudo abrir ") + path;
        return false;
    }
    char buf[65536];
    size_t n;
    out.clear();
    while ((n = std::fread(buf, 1, sizeof(buf), f)) > 0) out.append(buf, n);
    if (std::ferror(f)) {
        std::fclose(f);
        err = std::string("error leyendo ") + path;
        return false;
    }
    std::fclose(f);
    return true;
}

bool write_file_atomic(const char* path, const std::string& text, std::string& err) {
    std::string tmp = std::string(path) + ".tmp";
    FILE* f = std::fopen(tmp.c_str(), "wb");
    if (!f) {
        err = std::string("no se pudo escribir ") + tmp;
        return false;
    }
    const size_t wrote = std::fwrite(text.data(), 1, text.size(), f);
    if (std::fclose(f) != 0 || wrote != text.size()) {
        std::remove(tmp.c_str());
        err = std::string("error escribiendo ") + tmp;
        return false;
    }
#if defined(_WIN32)
    if (!MoveFileExA(tmp.c_str(), path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        std::remove(tmp.c_str());
        err = std::string("no se pudo reemplazar ") + path;
        return false;
    }
#else
    if (std::rename(tmp.c_str(), path) != 0) {
        std::remove(tmp.c_str());
        err = std::string("no se pudo reemplazar ") + path;
        return false;
    }
#endif
    return true;
}

bool parse_into(const char* text, size_t len, JValue& out, std::string& err) {
    srbjson::Parser parser{text, text + len, text, {}};
    if (!parser.parse(out)) {
        err = parser.err;
        return false;
    }
    parser.ws();
    if (parser.p != parser.end) {
        err = "contenido tras el valor JSON";
        return false;
    }
    return true;
}

const JValue* member(const JValue& obj, const char* key) {
    if (obj.type != JValue::Obj) return nullptr;
    for (const auto& kv : obj.members) {
        if (kv.first == key) return &kv.second;
    }
    return nullptr;
}

bool truthy(const JValue* v) {
    if (!v) return false;
    switch (v->type) {
        case JValue::Null: return false;
        case JValue::Bool: return v->b;
        case JValue::Int: return v->i != 0;
        case JValue::Real: return v->d != 0.0;
        case JValue::Str: return !v->s.empty();
        case JValue::Arr: return !v->items.empty();
        case JValue::Obj: return !v->members.empty();
    }
    return false;
}

// "HH:MM" o "HH:MM:SS" estricto (dos dígitos por grupo), como la regex del
// aplanado Python. Devuelve false si no casa.
bool parse_time(const std::string& t, int32_t& h, int32_t& m, int32_t& s) {
    auto two = [](const char* p) {
        return p[0] >= '0' && p[0] <= '9' && p[1] >= '0' && p[1] <= '9'
               ? (p[0] - '0') * 10 + (p[1] - '0') : -1;
    };
    if (t.size() == 5 && t[2] == ':') {
        h = two(t.data());
        m = two(t.data() + 3);
        s = 0;
        return h >= 0 && m >= 0;
    }
    if (t.size() == 8 && t[2] == ':' && t[5] == ':') {
        h = two(t.data());
        m = two(t.data() + 3);
        s = two(t.data() + 6);
        return h >= 0 && m >= 0 && s >= 0;
    }
    return false;
}

// "YYYY-MM-DD" estricto → año*10000+mes*100+día; 0 si no casa.
int32_t parse_ymd(const std::string& d) {
    if (d.size() != 10 || d[4] != '-' || d[7] != '-') return 0;
    for (size_t i = 0; i < d.size(); ++i) {
        if (i == 4 || i == 7) continue;
        if (d[i] < '0' || d[i] > '9') return 0;
    }
    const int y = std::atoi(d.substr(0, 4).c_str());
    const int mo = std::atoi(d.substr(5, 2).c_str());
    const int dy = std::atoi(d.substr(8, 2).c_str());
    return y * 10000 + mo * 100 + dy;
}

uint8_t days_mask_of(const JValue* days) {
    uint8_t mask = 0;
    if (days && days->type == JValue::Arr) {
        for (const JValue& d : days->items) {
            if (d.type == JValue::Int && d.i >= 0 && d.i <= 6) {
                mask |= static_cast<uint8_t>(1u << d.i);
            }
        }
    }
    return mask;
}

}  // namespace

extern "C" SRB_EXPORT void* srb_session_create() {
    return new (std::nothrow) Session();
}

extern "C" SRB_EXPORT void srb_session_destroy(void* h) {
    delete static_cast<Session*>(h);
}

extern "C" SRB_EXPORT int srb_session_config_load(void* h, const char* path,
                                                  char* err, size_t err_size) {
    if (!h || !path) return 0;
    std::string text, error;
    if (!read_file(path, text, error) || !parse_into(text.data(), text.size(),
                                                     static_cast<Session*>(h)->config, error)) {
        set_err(err, err_size, error);
        return 0;
    }
    return 1;
}

extern "C" SRB_EXPORT int srb_session_config_save(void* h, const char* path, int32_t indent,
                                                  char* err, size_t err_size) {
    if (!h || !path) return 0;
    std::string text;
    srbjson::serialize_into(text, static_cast<Session*>(h)->config, indent, 0);
    std::string error;
    if (!write_file_atomic(path, text, error)) {
        set_err(err, err_size, error);
        return 0;
    }
    return 1;
}

extern "C" SRB_EXPORT int srb_session_config_set_json(void* h, const char* text, size_t len,
                                                      char* err, size_t err_size) {
    if (!h || !text) return 0;
    JValue v;
    std::string error;
    if (!parse_into(text, len, v, error)) {
        set_err(err, err_size, error);
        return 0;
    }
    static_cast<Session*>(h)->config = std::move(v);
    return 1;
}

extern "C" SRB_EXPORT int64_t srb_session_config_json(const void* h, char* out, int64_t capacity) {
    if (!h) return -1;
    std::string text;
    srbjson::serialize_into(text, static_cast<const Session*>(h)->config, 0, 0);
    if (static_cast<int64_t>(text.size()) > capacity) return -static_cast<int64_t>(text.size()) - 1;
    if (!text.empty()) std::memcpy(out, text.data(), text.size());
    return static_cast<int64_t>(text.size());
}

extern "C" SRB_EXPORT int srb_session_events_set_json(void* h, const char* text, size_t len,
                                                      char* err, size_t err_size) {
    if (!h || !text) return 0;
    JValue v;
    std::string error;
    if (!parse_into(text, len, v, error) || v.type != JValue::Arr) {
        set_err(err, err_size, error.empty() ? "la parrilla debe ser un array JSON" : error);
        return 0;
    }
    static_cast<Session*>(h)->events = std::move(v);
    return 1;
}

extern "C" SRB_EXPORT int64_t srb_session_events_json(const void* h, char* out, int64_t capacity) {
    if (!h) return -1;
    std::string text;
    srbjson::serialize_into(text, static_cast<const Session*>(h)->events, 0, 0);
    if (static_cast<int64_t>(text.size()) > capacity) return -static_cast<int64_t>(text.size()) - 1;
    if (!text.empty()) std::memcpy(out, text.data(), text.size());
    return static_cast<int64_t>(text.size());
}

extern "C" SRB_EXPORT int32_t srb_session_events_due(
    void* h, const void* stamps_raw, int32_t n_stamps,
    int32_t* out_indices, int32_t out_capacity) {
    if (!h || !stamps_raw || n_stamps < 1 || !out_indices) return -1;
    const Session& session = *static_cast<const Session*>(h);
    const JValue& events = session.events;
    const int32_t n_events = static_cast<int32_t>(events.items.size());

    std::vector<uint8_t> disabled(n_events ? n_events : 1, 0);
    std::vector<uint8_t> immediate(n_events ? n_events : 1, 0);
    std::vector<uint8_t> has_dates(n_events ? n_events : 1, 0);
    std::vector<srbsession::SrbRuleC> rules;
    std::vector<srbsession::SrbDateC> dates;
    for (int32_t i = 0; i < n_events; ++i) {
        const JValue& ev = events.items[i];
        if (ev.type != JValue::Obj) continue;
        if (truthy(member(ev, "disabled"))) disabled[i] = 1;
        if (truthy(member(ev, "immediate"))) immediate[i] = 1;
        const JValue* em_dates = member(ev, "emission_dates");
        if (em_dates && em_dates->type == JValue::Arr && !em_dates->items.empty()) {
            has_dates[i] = 1;
            for (const JValue& d : em_dates->items) {
                if (d.type == JValue::Str) {
                    const int32_t ymd = parse_ymd(d.s);
                    if (ymd) dates.push_back({i, ymd});
                }
            }
        }
        std::vector<const JValue*> sched;
        std::vector<JValue> owned;  // reglas sintetizadas (sin "schedules" explícito)
        if (const JValue* s = member(ev, "schedules")) {
            if (s->type == JValue::Arr) {
                for (const JValue& r : s->items) sched.push_back(&r);
            }
        } else {
            // Reglas sintetizadas: times (o time) × days del evento.
            const JValue* times = member(ev, "times");
            const JValue* time = member(ev, "time");
            std::vector<const std::string*> ts;
            if (times && times->type == JValue::Arr) {
                for (const JValue& t : times->items) {
                    if (t.type == JValue::Str) ts.push_back(&t.s);
                }
            } else if (time && time->type == JValue::Str) {
                ts.push_back(&time->s);
            }
            const JValue* ev_days = member(ev, "days");
            JValue all_days;
            if (!ev_days) {  // por defecto, los 7 días (como range(7) en Python)
                all_days.type = JValue::Arr;
                for (int d = 0; d < 7; ++d) {
                    JValue dv;
                    dv.type = JValue::Int;
                    dv.i = d;
                    all_days.items.push_back(std::move(dv));
                }
                ev_days = &all_days;
            }
            for (const std::string* t : ts) {
                JValue rule;
                rule.type = JValue::Obj;
                JValue tv;
                tv.type = JValue::Str;
                tv.s = *t;
                rule.members.emplace_back("time", std::move(tv));
                if (ev_days) rule.members.emplace_back("days", *ev_days);
                owned.push_back(std::move(rule));
            }
            for (const JValue& r : owned) sched.push_back(&r);
        }
        for (const JValue* rule : sched) {
            if (rule->type != JValue::Obj) continue;
            const JValue* t = member(*rule, "time");
            if (!t || t->type != JValue::Str) continue;
            int32_t hh, mm, ss;
            if (!parse_time(t->s, hh, mm, ss)) continue;
            rules.push_back({i, hh, mm, ss, days_mask_of(member(*rule, "days"))});
        }
    }
    return srb_events_due(disabled.data(), immediate.data(), has_dates.data(), n_events,
                          rules.empty() ? nullptr : rules.data(), static_cast<int32_t>(rules.size()),
                          dates.empty() ? nullptr : dates.data(), static_cast<int32_t>(dates.size()),
                          stamps_raw, n_stamps, out_indices, out_capacity);
}
