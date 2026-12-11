// Locuciones horarias: nombres candidatos del archivo de cada minuto
// (hXXmYY.<ext>), como _time_announcement_names de la app actual. Sin E/S:
// la ventana busca en las carpetas; aquí solo vive la lista comprobable
// con pruebas.
#include <cstdio>

#ifdef _WIN32
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

namespace {
const char* const kHourlyExts[] = {".mp3", ".wav", ".ogg", ".flac",
                                   ".m4a", ".aac", ".wma", ".opus"};
constexpr int kHourlyExtCount = 8;
constexpr int kHourlyMaxHours = 3;
}  // namespace

// Devuelve los nombres candidatos, primero los del formato configurado y
// luego los del otro (12/24 horas), sin repetidos. `out` apunta a
// max_names * name_cap bytes y cada nombre queda terminado en cero.
// Devuelve el número de nombres, -1 ante argumentos inválidos o
// -(1+necesarios) si no caben.
extern "C" SRB_EXPORT int srb_hourly_names(int hour, int minute, int format24,
                                           char* out, int name_cap,
                                           int max_names) {
    if (!out || name_cap < 16 || max_names < 1 || hour < 0 || hour > 23 ||
        minute < 0 || minute > 59) {
        return -1;
    }
    int hours[kHourlyMaxHours] = {0, 0, 0};
    int n_hours = 0;
    const int h12 = hour % 12;
    const auto push = [&](int h) {
        for (int i = 0; i < n_hours; ++i) {
            if (hours[i] == h) return;
        }
        if (n_hours < kHourlyMaxHours) hours[n_hours++] = h;
    };
    if (format24) {
        push(hour);
        push(h12);
        if (h12 == 0) push(12);
    } else {
        push(h12);
        if (h12 == 0) push(12);
        push(hour);
    }
    const int total = n_hours * kHourlyExtCount;
    if (total > max_names) return -1 - total;
    int written = 0;
    for (int i = 0; i < n_hours; ++i) {
        for (int e = 0; e < kHourlyExtCount; ++e) {
            std::snprintf(out + written * name_cap, std::size_t(name_cap),
                          "h%02dm%02d%s", hours[i], minute, kHourlyExts[e]);
            ++written;
        }
    }
    return written;
}
