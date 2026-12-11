// Presentador automático y horarios de AutoIntros: lógica pura, sin E/S.
// Espejo de presentador.py de la app actual: parse_hhmm, schedule_active,
// schedule_remaining y clock_events (intro de turno, aviso de pausa, vuelta
// de la pausa y despedida, cada uno una sola vez). La ventana aporta las
// franjas ya convertidas a minutos y recorre las reglas; aquí solo vive la
// lógica comprobable con pruebas.
#include <cstdint>
#include <map>
#include <string>

#ifdef _WIN32
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

extern "C" {

// Una franja horaria: máscara de días (bit 0 = lunes ... bit 6 = domingo) e
// inicio y fin en minutos desde medianoche (parse_hhmm; -1 si inválido).
struct SrbPresenterSlot {
    uint32_t days_mask;
    int32_t start_min;
    int32_t end_min;
};

// "HH:MM" a minutos desde medianoche, o -1 si no es una hora válida.
// Admite espacios alrededor, como parse_hhmm de presentador.py.
SRB_EXPORT int srb_presenter_parse_hhmm(const char* text) {
    if (!text) return -1;
    const char* p = text;
    while (*p == ' ' || *p == '\t') ++p;
    int h = 0, digits = 0;
    while (*p >= '0' && *p <= '9' && digits < 3) {
        h = h * 10 + (*p - '0');
        ++p;
        ++digits;
    }
    if (digits < 1 || digits > 2 || *p != ':') return -1;
    ++p;
    if (!(p[0] >= '0' && p[0] <= '9' && p[1] >= '0' && p[1] <= '9'))
        return -1;
    const int m = (p[0] - '0') * 10 + (p[1] - '0');
    p += 2;
    while (*p == ' ' || *p == '\t') ++p;
    if (*p != '\0') return -1;
    if (h > 23 || m > 59) return -1;
    return h * 60 + m;
}

namespace {

// True si la franja está activa. Una franja que cruza medianoche (22:00 a
// 02:00) cuenta los días de su inicio; la parte de madrugada pertenece al
// día siguiente. "23:59" cubre hasta el final del día.
int slot_active(const SrbPresenterSlot& s, int weekday, int minutes) {
    const int start = s.start_min;
    int end = s.end_min;
    if (end == 1439) end = 1440;
    if (start < 0 || end < 0 || start == end) return 0;
    const uint32_t today = 1u << weekday;
    const uint32_t yesterday = 1u << ((weekday + 6) % 7);
    if (start < end) {
        return (s.days_mask & today) && start <= minutes && minutes < end;
    }
    if ((s.days_mask & today) && minutes >= start) return 1;
    if ((s.days_mask & yesterday) && minutes < end) return 1;
    return 0;
}

// Minutos que faltan para que termine la franja, o -1 si no está activa.
int slot_remaining(const SrbPresenterSlot& s, int weekday, int minutes) {
    const int start = s.start_min;
    int end = s.end_min;
    if (end == 1439) end = 1440;
    if (start < 0 || end < 0 || start == end) return -1;
    const uint32_t today = 1u << weekday;
    const uint32_t yesterday = 1u << ((weekday + 6) % 7);
    if (start < end) {
        if ((s.days_mask & today) && start <= minutes && minutes < end)
            return end - minutes;
        return -1;
    }
    if ((s.days_mask & today) && minutes >= start)
        return 1440 - minutes + end;
    if ((s.days_mask & yesterday) && minutes < end) return end - minutes;
    return -1;
}

}  // namespace

// True si alguna franja está activa a esta hora. Sin franjas, nunca.
SRB_EXPORT int srb_presenter_schedule_active(const SrbPresenterSlot* slots,
                                             int32_t count, int32_t weekday,
                                             int32_t minutes) {
    if (!slots || count <= 0) return 0;
    for (int32_t i = 0; i < count; ++i) {
        if (slot_active(slots[i], weekday, minutes)) return 1;
    }
    return 0;
}

// Minutos que faltan para que termine la franja activa (la que más dure),
// o -1 si ninguna está activa.
SRB_EXPORT int srb_presenter_schedule_remaining(const SrbPresenterSlot* slots,
                                                int32_t count, int32_t weekday,
                                                int32_t minutes) {
    if (!slots || count <= 0) return -1;
    int best = -1;
    for (int32_t i = 0; i < count; ++i) {
        const int left = slot_remaining(slots[i], weekday, minutes);
        if (left >= 0 && (best < 0 || left > best)) best = left;
    }
    return best;
}

// Eventos por reloj de srb_presenter_clock_tick.
enum {
    SRB_PRESENTER_SHIFT_INTRO = 1,
    SRB_PRESENTER_PAUSE_CALL = 2,
    SRB_PRESENTER_PAUSE_RETURN = 4,
    SRB_PRESENTER_FAREWELL = 8
};

namespace {

// Estado de los eventos por reloj, como el was_active/fired de new_state()
// de presentador.py. Las claves disparadas llevan el día; al empezar cada
// pasada se podan las de otros días (equivalente a la poda de presentador.py
// y acotada en tamaño).
struct PresenterClock {
    bool first_pass = true;  // pasada actual es la primera: solo tomar nota
    std::map<std::string, int> was_active;
    std::map<std::string, std::string> fired;  // clave -> día
};

bool fired_today(PresenterClock* clock, const std::string& key,
                 const std::string& day) {
    const auto it = clock->fired.find(key);
    return it != clock->fired.end() && it->second == day;
}

}  // namespace

SRB_EXPORT void* srb_presenter_clock_new() { return new PresenterClock; }

SRB_EXPORT void srb_presenter_clock_free(void* clock) {
    delete static_cast<PresenterClock*>(clock);
}

// Empieza una pasada del reloj (una por latido del temporizador): decide si
// es la primera pasada y poda lo disparado en días anteriores.
SRB_EXPORT void srb_presenter_clock_begin(void* clock, const char* day) {
    PresenterClock* c = static_cast<PresenterClock*>(clock);
    if (!c) return;
    c->first_pass = c->was_active.empty();
    const std::string today = day ? day : "";
    for (auto it = c->fired.begin(); it != c->fired.end();) {
        if (it->second != today) {
            it = c->fired.erase(it);
        } else {
            ++it;
        }
    }
}

// Procesa un locutor en la pasada actual y devuelve los eventos que tocan
// (máscara SRB_PRESENTER_*). pause_minute es el minuto de la pausa
// publicitaria configurado; el aviso suena dos minutos antes.
SRB_EXPORT int srb_presenter_clock_tick(void* clock, const char* name,
                                        int enabled,
                                        const SrbPresenterSlot* slots,
                                        int32_t count, int32_t weekday,
                                        const char* day, int32_t hour,
                                        int32_t minute, int32_t pause_minute) {
    PresenterClock* c = static_cast<PresenterClock*>(clock);
    if (!c) return 0;
    const std::string n = name ? name : "";
    const std::string today = day ? day : "";
    const int minutes = hour * 60 + minute;
    const int active =
        enabled &&
        srb_presenter_schedule_active(slots, count, weekday, minutes);
    const auto was_it = c->was_active.find(n);
    const int was = was_it != c->was_active.end() ? was_it->second : 0;
    c->was_active[n] = active;
    if (!active) return 0;
    int events = 0;
    const int started_now = !was && !c->first_pass;
    if (started_now) {
        events |= SRB_PRESENTER_SHIFT_INTRO;
        c->fired["shift:" + n + ":" + std::to_string(minutes)] = today;
    }
    if (minute == 0 || minute == 30) {
        const std::string key = "ret:" + n + ":" + std::to_string(minutes);
        if (!fired_today(c, key, today) && !started_now &&
            !fired_today(c, "shift:" + n + ":" + std::to_string(minutes),
                         today)) {
            c->fired[key] = today;
            events |= SRB_PRESENTER_PAUSE_RETURN;
        }
    }
    const int call_minute = ((pause_minute - 2) % 60 + 60) % 60;
    if (minute == call_minute) {
        const std::string key = "call:" + n + ":" + std::to_string(hour);
        if (!fired_today(c, key, today)) {
            c->fired[key] = today;
            const int left = srb_presenter_schedule_remaining(slots, count,
                                                              weekday, minutes);
            if (left >= 0 && left <= 60) {
                events |= SRB_PRESENTER_FAREWELL;
            } else {
                events |= SRB_PRESENTER_PAUSE_CALL;
            }
        }
    }
    return events;
}

}  // extern "C"
