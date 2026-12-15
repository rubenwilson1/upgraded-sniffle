// Motor multibanda propio de Servicios de Radio (diseno independiente).
// Port nativo del prototipo de escucha aprobado (motor_multibanda.py):
// 4 bandas por sustraccion de paso bajo Butterworth en cascada (reconstruccion
// exacta), compresor enlazado por banda, clip suave tanh y limitador final.
// Sin reservas de memoria en el camino de audio. MBprocess es solo la
// referencia estetica; aqui no hay codigo de terceros.
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <new>

namespace {

constexpr int kBandas = 4;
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
    double ganancia_salida_db = 0.0;  // ganancia final editable (-24 a +24 dB)
    bool limitador_activo = true;     // proteccion de picos, desactivable
    double env[kBandas] = {0, 0, 0, 0};
    double ganancia_lim[2] = {1.0, 1.0};
};

double coef_suavizado(double ms, int rate) {
    return 1.0 - std::exp(-1.0 / (ms * 0.001 * rate));
}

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
    motor->ganancia_salida_db = std::min(24.0, std::max(-24.0, db));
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

// Bloques estereo entrelazados float32; el calculo interno es double como el prototipo.
SRB_MB_EXPORT void srb_mb_process(void* ptr, const float* entrada, float* salida, int frames) {
    Motor* motor = static_cast<Motor*>(ptr);
    if (!motor || !entrada || !salida || frames <= 0) return;
    const double techo = std::pow(10.0, motor->techo_db / 20.0);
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
            double y = (motor->drive > 0.0 ? std::tanh(out[canal] * motor->drive) : out[canal]) * ganancia;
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
}

}  // extern "C"
