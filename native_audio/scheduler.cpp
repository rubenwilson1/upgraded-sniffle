// Núcleo de vencimiento de eventos programados (FASE 4a).
//
// Decide qué eventos de la parrilla vencen en uno o varios segundos
// concretos, con exactamente la misma regla que el bucle Python:
//
//   para cada evento no deshabilitado, alguna regla cuyo "HH:MM:SS"
//   coincida con el del instante y, si el evento tiene fechas de emisión,
//   la fecha ISO del instante esté entre ellas; si no, el weekday del
//   instante esté en los días de la regla.
//
// Todos los eventos comprueban todos los instantes de la ventana de
// recuperación (due_seconds); el llamador coloca el segundo actual al final
// del array de instantes. (Hasta dic 2026 solo los "immediate" miraban la
// ventana y un evento normal atrapado en un tirón se perdía en silencio.)
//
// El desduplicado contra las colas de espera y la ejecución quedan en el
// llamador: este núcleo solo responde "qué eventos vencen".
#include <cstddef>
#include <cstdint>
#include <unordered_set>

#include "scheduler_internal.h"

#if defined(_WIN32)
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

namespace {

using srbsession::SrbRuleC;
using srbsession::SrbDateC;
using srbsession::SrbStampC;

// Reglas de exclusión (toks horarios, anuncio de la hora):
//   enabled y weekday en days y
//   ([h, m] en schedules si la regla trae "schedules";
//    si no, h en hours y m en minutes)
// Listas aplanadas: offsets y conteos por regla sobre arrays compartidos.
inline bool list_has(const int32_t* values, int32_t count, int32_t x) {
    for (int32_t i = 0; i < count; ++i) {
        if (values[i] == x) return true;
    }
    return false;
}

inline uint64_t date_key(int32_t event_index, int32_t ymd) {
    return (static_cast<uint64_t>(static_cast<uint32_t>(event_index)) << 32)
         | static_cast<uint32_t>(ymd);
}

}  // namespace

extern "C" SRB_EXPORT int32_t srb_events_due(
    const uint8_t* disabled, const uint8_t* immediate, const uint8_t* has_dates,
    int32_t n_events,
    const void* rules_raw, int32_t n_rules,
    const void* dates_raw, int32_t n_dates,
    const void* stamps_raw, int32_t n_stamps,
    int32_t* out_indices, int32_t out_capacity) {
    const SrbRuleC* rules = static_cast<const SrbRuleC*>(rules_raw);
    const SrbDateC* dates = static_cast<const SrbDateC*>(dates_raw);
    const SrbStampC* stamps = static_cast<const SrbStampC*>(stamps_raw);
    if (!disabled || !immediate || !has_dates || n_events < 0 || n_rules < 0
            || n_dates < 0 || n_stamps < 0
            || (n_rules && !rules) || (n_dates && !dates) || (n_stamps && !stamps)
            || !out_indices || out_capacity < 0) {
        return -1;
    }
    std::unordered_set<uint64_t> date_set;
    date_set.reserve(static_cast<size_t>(n_dates) * 2 + 1);
    for (int32_t i = 0; i < n_dates; ++i) {
        date_set.insert(date_key(dates[i].event_index, dates[i].ymd));
    }
    int32_t found = 0;
    for (int32_t ev = 0; ev < n_events; ++ev) {
        if (disabled[ev]) continue;
        // Todos los eventos miran toda la ventana de recuperación.
        const int32_t first_stamp = 0;
        bool due = false;
        for (int32_t r = 0; r < n_rules && !due; ++r) {
            if (rules[r].event_index != ev) continue;
            for (int32_t s = first_stamp; s < n_stamps; ++s) {
                const SrbStampC& st = stamps[s];
                if (st.hour != rules[r].hour || st.minute != rules[r].minute
                        || st.second != rules[r].second) {
                    continue;
                }
                if (has_dates[ev]) {
                    if (date_set.find(date_key(ev, st.ymd)) != date_set.end()) {
                        due = true;
                        break;
                    }
                } else if (rules[r].days_mask & (1u << st.weekday)) {
                    due = true;
                    break;
                }
            }
        }
        if (due) {
            if (found < out_capacity) out_indices[found] = ev;
            ++found;
        }
    }
    if (found > out_capacity) return -1 - found;  // faltan huecos: -(1+necesarios)
    return found;
}

extern "C" SRB_EXPORT int32_t srb_rules_match(
    const uint8_t* enabled, const uint8_t* days_mask, const uint8_t* has_sched,
    const int32_t* sched_off, const int32_t* sched_cnt,
    const int32_t* hours_off, const int32_t* hours_cnt,
    const int32_t* mins_off, const int32_t* mins_cnt,
    int32_t n_rules,
    const int32_t* sched_pairs, const int32_t* hours, const int32_t* mins,
    int32_t hour, int32_t minute, int32_t weekday,
    int32_t* out_indices, int32_t out_capacity) {
    if (!enabled || !days_mask || !has_sched || !sched_off || !sched_cnt
            || !hours_off || !hours_cnt || !mins_off || !mins_cnt
            || n_rules < 0 || !sched_pairs || !hours || !mins
            || !out_indices || out_capacity < 0 || weekday < 0 || weekday > 6) {
        return -1;
    }
    int32_t found = 0;
    for (int32_t r = 0; r < n_rules; ++r) {
        if (!enabled[r] || !(days_mask[r] & (1u << weekday))) continue;
        bool hit;
        if (has_sched[r]) {
            hit = false;
            const int32_t* pairs = sched_pairs + sched_off[r] * 2;
            for (int32_t i = 0; i < sched_cnt[r]; ++i) {
                if (pairs[i * 2] == hour && pairs[i * 2 + 1] == minute) {
                    hit = true;
                    break;
                }
            }
        } else {
            hit = list_has(hours + hours_off[r], hours_cnt[r], hour)
               && list_has(mins + mins_off[r], mins_cnt[r], minute);
        }
        if (hit) {
            if (found < out_capacity) out_indices[found] = r;
            ++found;
        }
    }
    if (found > out_capacity) return -1 - found;
    return found;
}

// Orden de la cola de eventos por prioridad (Rubén, 10-12-2026).
//
// priorities[i] vale 1 para un evento de prioridad ALTA y 0 para BAJA.
// out_order recibe los índices 0..n-1 con los ALTA primero y, dentro de cada
// prioridad, en el orden original (estable). Devuelve n, o -1 si los
// argumentos no son válidos.
extern "C" SRB_EXPORT int32_t srb_events_order(
        const int32_t* priorities, int32_t n, int32_t* out_order) {
    if (n < 0 || (n > 0 && (!priorities || !out_order))) return -1;
    int32_t pos = 0;
    for (int32_t i = 0; i < n; ++i) {
        if (priorities[i] > 0) out_order[pos++] = i;
    }
    for (int32_t i = 0; i < n; ++i) {
        if (priorities[i] <= 0) out_order[pos++] = i;
    }
    return n;
}
