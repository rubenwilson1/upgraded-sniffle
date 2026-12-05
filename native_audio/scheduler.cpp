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
// Los eventos "immediate" comprueban todos los instantes de la ventana de
// recuperación (due_seconds); el resto solo el último (second_key), que el
// llamador coloca al final del array de instantes.
//
// El desduplicado contra las colas de espera y la ejecución quedan en el
// llamador: este núcleo solo responde "qué eventos vencen".
#include <cstddef>
#include <cstdint>
#include <unordered_set>

#if defined(_WIN32)
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

namespace {

struct SrbRuleC {
    int32_t event_index;
    int32_t hour;
    int32_t minute;
    int32_t second;
    uint8_t days_mask;  // bit 0 = lunes (weekday() de Python)
};

struct SrbDateC {
    int32_t event_index;
    int32_t ymd;  // año*10000 + mes*100 + día
};

struct SrbStampC {
    int32_t hour;
    int32_t minute;
    int32_t second;
    int32_t weekday;  // 0 = lunes
    int32_t ymd;
};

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
        // Los inmediatos miran toda la ventana; el resto solo el último instante.
        const int32_t first_stamp = immediate[ev] ? 0 : (n_stamps ? n_stamps - 1 : 0);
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
