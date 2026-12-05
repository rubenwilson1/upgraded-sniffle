#pragma once

// Tipos internos de scheduler.cpp compartidos con srb_session.cpp.
#include <cstdint>

namespace srbsession {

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

}  // namespace srbsession

// El núcleo exportado de vencimiento, reutilizable dentro de la biblioteca.
// La declaración debe llevar el mismo modificador de exportación que la
// definición (MSVC: error C2375 si difiere).
#if defined(_WIN32)
#define SRB_SCHED_EXPORT __declspec(dllexport)
#else
#define SRB_SCHED_EXPORT __attribute__((visibility("default")))
#endif
extern "C" SRB_SCHED_EXPORT int32_t srb_events_due(
    const uint8_t* disabled, const uint8_t* immediate, const uint8_t* has_dates,
    int32_t n_events,
    const void* rules, int32_t n_rules,
    const void* dates, int32_t n_dates,
    const void* stamps, int32_t n_stamps,
    int32_t* out_indices, int32_t out_capacity);
