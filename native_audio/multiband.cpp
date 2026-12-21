// Motor multibanda propio de Servicios de Radio (diseno independiente).
// Port nativo del prototipo de escucha aprobado (motor_multibanda.py):
// 4 bandas por sustraccion de paso bajo Butterworth en cascada (reconstruccion
// exacta), compresor enlazado por banda, clip suave tanh y limitador final.
// Sin reservas de memoria en el camino de audio. MBprocess es solo la
// referencia estetica; aqui no hay codigo de terceros.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <new>
#include <limits>
#include <mutex>
#include <vector>

namespace {

constexpr int kBandas = 4;
constexpr int kEqBands = 31;
constexpr double kEqMaxDb = 36.0;
constexpr double kEqQ = 1.4;
constexpr double kCortes[kBandas - 1] = {120.0, 2000.0, 7000.0};
constexpr double kTechoDb = -0.5;

// Biquad paso bajo Butterworth de 2o orden (transformada bilineal, RBJ).
struct Biquad {
    double b0, b1, b2, a1, a2;
    double z1 = 0.0, z2 = 0.0;
    double run(double x) {
        const double y = b0 * x + z1;
        z1 = b1 * x - a1 * y + z2;
        z2 = b2 * x - a2 * y;
        return y;
    }
};

struct Equalizer {
    std::array<std::array<Biquad, 2>, kEqBands> filters{};
    int count = 0;
    double run(double value, int channel) {
        for (int i = 0; i < count; ++i) value = filters[i][channel].run(value);
        return value;
    }
};

struct BandParams {
    double umbral_db = 0.0, ratio = 1.0, ataque_ms = 10.0, rec_ms = 100.0, refuerzo_db = 0.0;
};

struct Motor {
    int rate;
    // Dos secciones identicas por corte, por canal (el prototipo filtra dos veces).
    Biquad lp[2][kBandas - 1][2];  // [seccion][corte][canal]
    BandParams bandas[kBandas];
    double drive = 1.0;
    double techo_db = kTechoDb;
    double ganancia_salida_db = 0.0;  // ganancia final editable (-36 a +36 dB)
    bool limitador_activo = true;     // proteccion de picos, desactivable
    double env[kBandas] = {0, 0, 0, 0};
    double ganancia_lim[2] = {1.0, 1.0};
    Equalizer eq{}, previous_eq{};
    bool eq_transition = false;
};

double coef_suavizado(double ms, int rate) {
    return 1.0 - std::exp(-1.0 / (ms * 0.001 * rate));
}

// Test adapter: same Motor and destination location, but no interpreter in the
// per-block callback. Scratch is allocated outside the audio thread.
struct LabMbHook {
    void* motor;
    std::vector<float> scratch;
};

// Experimental mailbox. Writers prepare all coefficients away from the pump.
// The pump only tries the lock and retains its previous state if it is busy.
struct LabMbControls {
    std::array<BandParams,kBandas> bands;
    Equalizer eq;
    std::array<double,kEqBands> frequencies{}, gains{};
    int eq_count = 0;
    double drive = 0., output_db = 0.;
    bool enabled = true;
};
struct LabMbLive {
    Motor* motor;
    int rate;
    std::vector<float> scratch;
    std::mutex mutex;
    LabMbControls pending, current;
    bool ready = false, has_current = false;
    LabMbLive(Motor* m, int sample_rate, std::size_t frames): motor(m), rate(sample_rate), scratch(frames*2) {}
};

}  // namespace

extern "C" {

#if defined(_WIN32)
#define SRB_MB_EXPORT __declspec(dllexport)
#else
#define SRB_MB_EXPORT __attribute__((visibility("default")))
#endif
SRB_MB_EXPORT void* srb_mb_create(int sample_rate) {
    if (sample_rate <= 14000 || sample_rate > 192000) return nullptr;
    Motor* motor = new (std::nothrow) Motor();
    if (!motor) return nullptr;
    motor->rate = sample_rate;
    for (int corte = 0; corte < kBandas - 1; ++corte) {
        const double k = std::tan(3.14159265358979323846 * kCortes[corte] / sample_rate);
        const double kk = k * k;
        const double raiz = 1.41421356237309504880 * k;
        const double norma = 1.0 / (1.0 + raiz + kk);
        for (int seccion = 0; seccion < 2; ++seccion)
            for (int canal = 0; canal < 2; ++canal) {
                Biquad& b = motor->lp[seccion][corte][canal];
                b.b0 = kk * norma;
                b.b1 = 2.0 * b.b0;
                b.b2 = b.b0;
                b.a1 = 2.0 * (kk - 1.0) * norma;
                b.a2 = (1.0 - raiz + kk) * norma;
            }
    }
    return motor;
}

SRB_MB_EXPORT void srb_mb_destroy(void* ptr) {
    delete static_cast<Motor*>(ptr);
}

SRB_MB_EXPORT void srb_mb_reset(void* ptr) {
    Motor* motor = static_cast<Motor*>(ptr);
    if (!motor) return;
    for (auto& seccion : motor->lp)
        for (auto& corte : seccion)
            for (auto& canal : corte) canal = Biquad{canal.b0, canal.b1, canal.b2, canal.a1, canal.a2, 0.0, 0.0};
    for (double& e : motor->env) e = 0.0;
    for (auto& band : motor->eq.filters) for (auto& channel : band) channel.z1 = channel.z2 = 0.0;
    motor->eq_transition = false;
    motor->ganancia_lim[0] = motor->ganancia_lim[1] = 1.0;
}

SRB_MB_EXPORT void srb_mb_set_band(void* ptr, int banda, double umbral_db, double ratio,
                     double ataque_ms, double rec_ms, double refuerzo_db) {
    Motor* motor = static_cast<Motor*>(ptr);
    if (!motor || banda < 0 || banda >= kBandas || !std::isfinite(umbral_db) ||
        !std::isfinite(ratio) || ratio < 1.0 || !std::isfinite(ataque_ms) || ataque_ms <= 0 ||
        !std::isfinite(rec_ms) || rec_ms <= 0 || !std::isfinite(refuerzo_db)) return;
    motor->bandas[banda] = BandParams{umbral_db, ratio, ataque_ms, rec_ms, refuerzo_db};
}

SRB_MB_EXPORT void srb_mb_set_drive(void* ptr, double drive) {
    Motor* motor = static_cast<Motor*>(ptr);
    if (motor && std::isfinite(drive) && drive >= 0.0) motor->drive = drive;
}

SRB_MB_EXPORT void srb_mb_set_output_gain_db(void* ptr, double db) {
    Motor* motor = static_cast<Motor*>(ptr);
    if (!motor || !std::isfinite(db)) return;
    motor->ganancia_salida_db = std::min(36.0, std::max(-36.0, db));
}

SRB_MB_EXPORT void srb_mb_set_limiter_enabled(void* ptr, int activo) {
    Motor* motor = static_cast<Motor*>(ptr);
    if (!motor || motor->limitador_activo == (activo != 0)) return;
    motor->limitador_activo = activo != 0;
    motor->ganancia_lim[0] = motor->ganancia_lim[1] = 1.0;
}

SRB_MB_EXPORT void srb_mb_set_limiter_ceiling_db(void* ptr, double db) {
    Motor* motor = static_cast<Motor*>(ptr);
    if (motor && std::isfinite(db) && db <= 0.0 && db >= -60.0) motor->techo_db = db;
}

// Parametric equalizer after compression: its bands are independent from
// the four compressor bands, and inactive zero-gain stages are bit-neutral.
SRB_MB_EXPORT int srb_mb_set_equalizer(void* ptr, const double* frequencies,
                                      const double* gains, int count) {
    Motor* motor = static_cast<Motor*>(ptr);
    if (!motor || count < 0 || count > kEqBands || (count && (!frequencies || !gains))) return 0;
    Equalizer next{};
    for (int i = 0; i < count; ++i) {
        const double frequency = frequencies[i], gain = gains[i];
        if (!std::isfinite(frequency) || frequency < 1.0 || frequency >= motor->rate * .5 ||
            !std::isfinite(gain) || std::fabs(gain) > kEqMaxDb) return 0;
        if (gain == 0.0) continue;
        const double a = std::pow(10.0, gain / 40.0);
        const double w = 2.0 * 3.14159265358979323846 * frequency / motor->rate;
        const double alpha = std::sin(w) / (2.0 * kEqQ);
        const double c = -2.0 * std::cos(w), norm = 1.0 / (1.0 + alpha / a);
        Biquad filter{(1.0 + alpha * a) * norm, c * norm, (1.0 - alpha * a) * norm,
                      c * norm, (1.0 - alpha / a) * norm};
        next.filters[next.count++] = {filter, filter};
    }
    motor->previous_eq = motor->eq;
    motor->eq = next;
    motor->eq_transition = motor->eq.count > 0 || motor->previous_eq.count > 0;
    return 1;
}

// Bloques estereo entrelazados float32; el calculo interno es double como el prototipo.
SRB_MB_EXPORT void srb_mb_process(void* ptr, const float* entrada, float* salida, int frames) {
    Motor* motor = static_cast<Motor*>(ptr);
    if (!motor || !entrada || !salida || frames <= 0) return;
    const double techo = std::pow(10.0, motor->techo_db / 20.0);
    const int eq_ramp_frames = std::min(frames, std::max(1, motor->rate / 100));
    const double recuperacion = coef_suavizado(60.0, motor->rate);
    const double ganancia = std::pow(10.0, motor->ganancia_salida_db / 20.0);
    double ataques[kBandas], recuperaciones[kBandas];
    for (int i = 0; i < kBandas; ++i) {
        ataques[i] = coef_suavizado(motor->bandas[i].ataque_ms, motor->rate);
        recuperaciones[i] = coef_suavizado(motor->bandas[i].rec_ms, motor->rate);
    }
    for (int k = 0; k < frames; ++k) {
        const double muestra[2] = {entrada[2 * k], entrada[2 * k + 1]};
        double banda[2][kBandas];
        for (int canal = 0; canal < 2; ++canal) {
            double low[kBandas - 1];
            for (int corte = 0; corte < kBandas - 1; ++corte) {
                double y = motor->lp[0][corte][canal].run(muestra[canal]);
                y = motor->lp[1][corte][canal].run(y);
                low[corte] = y;
            }
            banda[canal][0] = low[0];
            for (int i = 1; i < kBandas - 1; ++i) banda[canal][i] = low[i] - low[i - 1];
            banda[canal][kBandas - 1] = muestra[canal] - low[kBandas - 2];
        }
        double out[2] = {0.0, 0.0};
        for (int i = 0; i < kBandas; ++i) {
            const BandParams& p = motor->bandas[i];
            const double recta = std::max(std::fabs(banda[0][i]), std::fabs(banda[1][i]));
            double s = motor->env[i];
            s += (recta > s ? ataques[i] : recuperaciones[i]) * (recta - s);
            motor->env[i] = s;
            const double nivel = 20.0 * std::log10(std::max(s, 1e-9));
            const double exceso = std::max(nivel - p.umbral_db, 0.0);
            const double reduccion = exceso * (1.0 - 1.0 / p.ratio);
            const double g = std::pow(10.0, (-reduccion + p.refuerzo_db) / 20.0);
            out[0] += banda[0][i] * g;
            out[1] += banda[1][i] * g;
        }
        // Caracter (clip suave), luego ganancia final y al final la proteccion.
        for (int canal = 0; canal < 2; ++canal) {
            double shaped = motor->eq.run(out[canal], canal);
            if (motor->eq_transition && eq_ramp_frames > 1 && k < eq_ramp_frames) {
                const double old = motor->previous_eq.run(out[canal], canal);
                const double mix = double(k) / double(eq_ramp_frames - 1);
                shaped = old + (shaped - old) * mix;
            }
            double y = (motor->drive > 0.0 ? std::tanh(shaped * motor->drive) : shaped) * ganancia;
            if (motor->limitador_activo) {
                const double objetivo = std::min(1.0, techo / std::max(std::fabs(y), 1e-9));
                double cur = motor->ganancia_lim[canal];
                if (objetivo < cur) cur = objetivo;
                else cur += recuperacion * (objetivo - cur);
                motor->ganancia_lim[canal] = cur;
                y *= cur;
            }
            salida[2 * k + canal] = static_cast<float>(y);
        }
    }
    motor->eq_transition = false;
}

SRB_MB_EXPORT void* srb_mb_lab_hook_create(void* motor, std::size_t frames) {
    if (!motor || frames == 0 || frames > std::size_t(std::numeric_limits<int>::max() / 2)) return nullptr;
    try { return new LabMbHook{motor, std::vector<float>(frames * 2)}; }
    catch (...) { return nullptr; }
}

SRB_MB_EXPORT void srb_mb_lab_hook_destroy(void* handle) {
    delete static_cast<LabMbHook*>(handle);
}

SRB_MB_EXPORT void srb_mb_lab_hook_run(void* handle, float* stereo, std::size_t frames) {
    auto* h = static_cast<LabMbHook*>(handle);
    if (!h || !stereo || !frames || frames > h->scratch.size() / 2) return;
    srb_mb_process(h->motor, stereo, h->scratch.data(), static_cast<int>(frames));
    const auto first = h->scratch.begin();
    const auto last = first + frames * 2;
    if (std::all_of(first, last, [](float x) { return std::isfinite(x); }))
        std::copy(first, last, stereo);
}

SRB_MB_EXPORT void* srb_mb_lab_live_create(int rate, std::size_t frames) {
    if (frames == 0 || frames > 16384) return nullptr;
    auto* motor = static_cast<Motor*>(srb_mb_create(rate));
    if (!motor) return nullptr;
    srb_mb_set_limiter_enabled(motor, 0);
    try { return new LabMbLive(motor, rate, frames); }
    catch (...) { srb_mb_destroy(motor); return nullptr; }
}

SRB_MB_EXPORT void srb_mb_lab_live_destroy(void* ptr) {
    if (!ptr) return;
    auto* h = static_cast<LabMbLive*>(ptr);
    srb_mb_destroy(h->motor);
    delete h;
}

SRB_MB_EXPORT int srb_mb_lab_live_publish(void* ptr, int enabled, const double* bands,
    const double* frequencies, const double* gains, int count, double drive, double output_db) {
    auto* h = static_cast<LabMbLive*>(ptr);
    if (!h || !bands || !std::isfinite(drive) || drive < 0 || !std::isfinite(output_db)) return 0;
    LabMbControls snapshot;
    Motor coefficients{};
    coefficients.rate = h->rate;
    if (!srb_mb_set_equalizer(&coefficients, frequencies, gains, count)) return 0;
    snapshot.eq = coefficients.eq;
    snapshot.eq_count = count;
    for (int i=0; i<count; ++i) { snapshot.frequencies[i] = frequencies[i]; snapshot.gains[i] = gains[i]; }
    snapshot.enabled = enabled != 0;
    snapshot.output_db = std::clamp(output_db, -36.0, 36.0);
    snapshot.drive = drive;
    for (int i=0; i<kBandas; ++i) {
        const auto* v = bands + i*5;
        if (!std::all_of(v, v+5, [](double x) { return std::isfinite(x); }) ||
            v[1] < 1. || v[2] <= 0. || v[3] <= 0.) return 0;
        snapshot.bands[i] = {v[0], v[1], v[2], v[3], v[4]};
    }
    std::lock_guard<std::mutex> lock(h->mutex);
    h->pending = snapshot;
    h->ready = true;
    return 1;
}

SRB_MB_EXPORT void srb_mb_lab_live_run(void* ptr, float* stereo, std::size_t frames) {
    auto* h = static_cast<LabMbLive*>(ptr);
    if (!h || !stereo || !frames || frames > h->scratch.size()/2) return;
    {
        std::unique_lock<std::mutex> lock(h->mutex, std::try_to_lock);
        if (lock.owns_lock() && h->ready) {
            const auto& next = h->pending;
            auto& current = h->current;
            if (next.enabled) {
                auto& motor = *h->motor;
                if (next.eq_count != current.eq_count || next.frequencies != current.frequencies || next.gains != current.gains) {
                    motor.previous_eq = motor.eq;
                    motor.eq = next.eq;
                    motor.eq_transition = motor.eq.count > 0 || motor.previous_eq.count > 0;
                }
                std::copy(next.bands.begin(), next.bands.end(), motor.bandas);
                motor.drive = next.drive;
                motor.ganancia_salida_db = next.output_db;
                current = next;
            } else current.enabled = false;
            h->has_current = true;
            h->ready = false;
        }
    }
    if (!h->has_current || !h->current.enabled) return;
    srb_mb_process(h->motor, stereo, h->scratch.data(), static_cast<int>(frames));
    const auto first=h->scratch.begin(), last=first+frames*2;
    if (std::all_of(first,last,[](float x) { return std::isfinite(x); })) std::copy(first,last,stereo);
}

}  // extern "C"
