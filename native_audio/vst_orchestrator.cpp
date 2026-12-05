// Orquestación VST en C++: hilo trabajador por puente, colas de un elemento,
// tiempos de espera, protocolo VST1/VPR1 por tuberías y la cadena completa
// (ganancias, techo, picos). El proceso host lo crea Python (subprocess) y
// presta los handles de las tuberías; aquí solo se leen y escriben.
//
// La semántica replica vst_bridge.py / vst_chain.py (bypass ante error,
// respuesta tardía se descarta, 100 fallos seguidos tumban el puente) con una
// diferencia deliberada: un timeout de parámetros también deja la petición
// pendiente para drenar la respuesta tardía, en vez de arriesgar que una
// respuesta vieja se lea como si fuera la siguiente.
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstring>
#include <cmath>
#include <mutex>
#include <new>
#include <string>
#include <thread>
#include <vector>

#if defined(_WIN32)
#include <windows.h>
#else
#include <cerrno>
#include <unistd.h>
#endif

#if defined(_WIN32)
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

// Núcleos ya validados (mixer.cpp).
extern "C" int srb_vst_exchange(void* reader, std::size_t (*read)(void*, unsigned char*, std::size_t),
                                void* writer, std::size_t (*write)(void*, const unsigned char*, std::size_t),
                                const float* input, float* output, std::size_t frames);
extern "C" float srb_peak(const float* src, std::size_t samples);
extern "C" void srb_scale_float(float* dst, const float* src, std::size_t samples, float gain);
extern "C" double srb_vst_output(float* output, const float* audio, std::size_t count,
                                 float gain, int protect, double ceiling);

namespace {

#if defined(_WIN32)
std::size_t pipe_read(void* h, unsigned char* dst, std::size_t bytes) {
    DWORD got = 0;
    if (!ReadFile(static_cast<HANDLE>(h), dst, static_cast<DWORD>(bytes), &got, nullptr)) return 0;
    return got;
}
std::size_t pipe_write(void* h, const unsigned char* src, std::size_t bytes) {
    DWORD put = 0;
    if (!WriteFile(static_cast<HANDLE>(h), src, static_cast<DWORD>(bytes), &put, nullptr)) return 0;
    return put;
}
void close_handle(void* h) { CloseHandle(static_cast<HANDLE>(h)); }
#else
std::size_t pipe_read(void* h, unsigned char* dst, std::size_t bytes) {
    for (;;) {
        ssize_t got = ::read(static_cast<int>(reinterpret_cast<intptr_t>(h)), dst, bytes);
        if (got > 0) return static_cast<std::size_t>(got);
        if (got < 0 && errno == EINTR) continue;
        return 0;
    }
}
std::size_t pipe_write(void* h, const unsigned char* src, std::size_t bytes) {
    for (;;) {
        ssize_t put = ::write(static_cast<int>(reinterpret_cast<intptr_t>(h)), src, bytes);
        if (put > 0) return static_cast<std::size_t>(put);
        if (put < 0 && errno == EINTR) continue;
        return 0;
    }
}
void close_handle(void* h) { ::close(static_cast<int>(reinterpret_cast<intptr_t>(h))); }
#endif

constexpr std::size_t kMaxFrames = 8192;
constexpr std::size_t kMaxParamBody = 4 * 1024 * 1024;
constexpr int kMissedLimit = 100;

struct VstBridge {
    void* reader;
    void* writer;
    int owns_handles;
    std::mutex m;
    std::condition_variable cv_req;
    std::condition_variable cv_resp;
    bool has_request = false;
    bool req_is_param = false;
    std::size_t req_frames = 0;
    std::vector<float> req_audio;
    unsigned req_cmd = 0, req_index = 0;
    float req_value = 0.0f;
    bool has_response = false;
    bool resp_ok = false;
    bool resp_is_param = false;
    std::vector<float> resp_audio;
    uint32_t resp_status = 0;
    std::vector<unsigned char> resp_body;
    bool pending = false;
    int missed = 0;
    std::atomic<int> failed{0};
    std::string last_error;
    bool stop = false;
    std::thread worker;

    VstBridge(void* r, void* w, int own) : reader(r), writer(w), owns_handles(own) {}

    bool write_all(const unsigned char* src, std::size_t bytes) {
        while (bytes) {
            const auto sent = pipe_write(writer, src, bytes);
            if (!sent || sent > bytes) return false;
            src += sent;
            bytes -= sent;
        }
        return true;
    }
    bool read_all(unsigned char* dst, std::size_t bytes) {
        while (bytes) {
            const auto got = pipe_read(reader, dst, bytes);
            if (!got || got > bytes) return false;
            dst += got;
            bytes -= got;
        }
        return true;
    }

    void fail(const char* what) {
        last_error = what;
        failed.store(1);
    }

    void run() {
        std::unique_lock<std::mutex> lk(m);
        for (;;) {
            cv_req.wait(lk, [&] { return has_request || stop; });
            if (stop) return;
            const bool is_param = req_is_param;
            const std::size_t frames = req_frames;
            const unsigned cmd = req_cmd, index = req_index;
            const float value = req_value;
            std::vector<float> audio;
            audio.swap(req_audio);
            has_request = false;
            lk.unlock();

            bool ok = false;
            uint32_t status = 0;
            std::vector<unsigned char> body;
            if (!is_param) {
                resp_audio.resize(frames * 2);
                const int result = srb_vst_exchange(reader, pipe_read, writer, pipe_write,
                                                    audio.data(), resp_audio.data(), frames);
                if (result == 1) {
                    ok = true;
                } else {
                    lk.lock();
                    fail(result == 0 ? "Puente desconectado"
                         : (result == -1 ? "Respuesta VST inválida" : "Audio VST inválido"));
                    lk.unlock();
                }
            } else {
                unsigned char header[12];
                std::memcpy(header, "VPR1", 4);
                header[4] = static_cast<unsigned char>(cmd & 255);
                header[5] = static_cast<unsigned char>((cmd >> 8) & 255);
                header[6] = static_cast<unsigned char>((cmd >> 16) & 255);
                header[7] = static_cast<unsigned char>((cmd >> 24) & 255);
                header[8] = static_cast<unsigned char>(index & 255);
                header[9] = static_cast<unsigned char>((index >> 8) & 255);
                header[10] = static_cast<unsigned char>((index >> 16) & 255);
                header[11] = static_cast<unsigned char>((index >> 24) & 255);
                bool sent = write_all(header, sizeof(header));
                if (sent && cmd == 2) {
                    unsigned char raw[4];
                    std::memcpy(raw, &value, 4);
                    sent = write_all(raw, sizeof(raw));
                }
                unsigned char resp_header[12];
                if (sent && read_all(resp_header, sizeof(resp_header)) &&
                    std::memcmp(resp_header, "VPR1", 4) == 0) {
                    const uint32_t length = resp_header[4] | (resp_header[5] << 8) |
                        (resp_header[6] << 16) | (static_cast<uint32_t>(resp_header[7]) << 24);
                    status = resp_header[8] | (resp_header[9] << 8) |
                        (resp_header[10] << 16) | (static_cast<uint32_t>(resp_header[11]) << 24);
                    if (length <= kMaxParamBody) {
                        body.resize(length);
                        if (length == 0 || read_all(body.data(), length)) ok = true;
                    }
                }
                if (!ok) {
                    lk.lock();
                    fail("Respuesta de parámetros VST inválida");
                    lk.unlock();
                }
            }

            lk.lock();
            resp_ok = ok;
            resp_is_param = is_param;
            resp_status = status;
            resp_body.swap(body);
            has_response = true;
            cv_resp.notify_one();
        }
    }
};

VstBridge* bridge(void* h) { return static_cast<VstBridge*>(h); }

struct VstChain {
    std::mutex m;
    std::vector<VstBridge*> bridges;  // prestados: su vida la dueña Python
    double in_gain = 1.0, out_gain = 1.0;
    int protect = 0;
    double ceiling = 0.8912509381337456;  // 10^(-1/20)
    double peaks[4] = {0.0, 0.0, 0.0, 0.0};  // entrada, salida, máximo, clips
    std::vector<float> original;
    double bridge_timeout = 0.040;
};

VstChain* chain(void* h) { return static_cast<VstChain*>(h); }

}  // namespace

extern "C" SRB_EXPORT void* srb_vstb_open(void* reader, void* writer, int owns_handles) {
    if (!reader || !writer) return nullptr;
    auto* b = new (std::nothrow) VstBridge(reader, writer, owns_handles);
    if (!b) return nullptr;
    b->worker = std::thread([b] { b->run(); });
    return b;
}

extern "C" SRB_EXPORT void srb_vstb_close(void* h) {
    auto* b = bridge(h);
    if (!b) return;
    {
        std::lock_guard<std::mutex> lk(b->m);
        b->stop = true;
        b->cv_req.notify_one();
    }
    // Si el trabajador está bloqueado en E/S, sale al romperse las tuberías:
    // el llamador mata el proceso host antes de cerrar.
    if (b->worker.joinable()) b->worker.join();
    if (b->owns_handles) {
        close_handle(b->reader);
        close_handle(b->writer);
    }
    delete b;
}

extern "C" SRB_EXPORT int srb_vstb_process(void* h, float* stereo, std::size_t frames,
                                           double timeout_s) {
    auto* b = bridge(h);
    if (!b || !stereo || !frames || frames > kMaxFrames) return 0;
    if (b->failed.load()) return 0;
    std::unique_lock<std::mutex> lk(b->m, std::try_to_lock);
    if (!lk.owns_lock()) return 0;  // ocupado (parámetros desde la UI): bypass
    if (b->pending) {
        if (b->has_response) {
            const bool ok = b->resp_ok;
            b->has_response = false;
            b->pending = false;
            if (!ok) { b->failed.store(1); return 0; }
            // Respuesta tardía: se descarta y se sigue con el bloque nuevo.
        } else {
            b->missed += 1;
            if (b->missed >= kMissedLimit) {
                b->fail("Puente VST sin respuesta sostenida");
                return 0;
            }
            return 0;
        }
    }
    b->req_is_param = false;
    b->req_frames = frames;
    b->req_audio.assign(stereo, stereo + frames * 2);
    b->has_request = true;
    b->pending = true;
    b->cv_req.notify_one();
    const bool answered = b->cv_resp.wait_for(lk,
        std::chrono::duration<double>(timeout_s), [&] { return b->has_response; });
    if (!answered) {
        b->missed += 1;
        if (timeout_s >= 1.0 || b->missed >= kMissedLimit)
            b->fail("Tiempo de espera VST agotado");
        return 0;  // pending sigue true: la respuesta tardía se drena la próxima vez
    }
    b->has_response = false;
    b->pending = false;
    if (!b->resp_ok) { b->failed.store(1); return 0; }
    if (b->resp_is_param || b->resp_audio.size() != frames * 2) {
        b->fail("Respuesta VST de tipo inesperado");
        return 0;
    }
    b->missed = 0;
    std::memcpy(stereo, b->resp_audio.data(), frames * 2 * sizeof(float));
    return 1;
}

extern "C" SRB_EXPORT int srb_vstb_param(void* h, unsigned cmd, unsigned index, float value,
                                         double timeout_s, unsigned char* out, std::size_t cap,
                                         std::size_t* out_len) {
    auto* b = bridge(h);
    if (!b || b->failed.load()) return -1;
    std::unique_lock<std::mutex> lk(b->m);  // bloqueante: espera su turno tras el audio
    if (b->pending) {
        if (b->has_response) {
            const bool ok = b->resp_ok;
            b->has_response = false;
            b->pending = false;
            if (!ok) { b->failed.store(1); return -1; }
            // Respuesta tardía descartada.
        } else {
            return -1;  // hay una petición de audio en vuelo: la UI reintenta
        }
    }
    b->req_is_param = true;
    b->req_cmd = cmd;
    b->req_index = index;
    b->req_value = value;
    b->has_request = true;
    b->pending = true;
    b->cv_req.notify_one();
    const bool answered = b->cv_resp.wait_for(lk,
        std::chrono::duration<double>(timeout_s), [&] { return b->has_response; });
    if (!answered) return -1;  // pending sigue true: se drena la próxima vez
    b->has_response = false;
    b->pending = false;
    if (!b->resp_ok) { b->failed.store(1); return -1; }
    if (!b->resp_is_param) { b->fail("Respuesta VST de tipo inesperado"); return -1; }
    if (out_len) *out_len = b->resp_body.size();
    if (b->resp_body.size() > cap) return -2;
    if (!b->resp_body.empty()) std::memcpy(out, b->resp_body.data(), b->resp_body.size());
    return static_cast<int>(b->resp_status);
}

extern "C" SRB_EXPORT int srb_vstb_failed(void* h) {
    auto* b = bridge(h);
    return !b || b->failed.load();
}

extern "C" SRB_EXPORT int srb_vstb_missed(void* h) {
    auto* b = bridge(h);
    return b ? b->missed : 0;
}

extern "C" SRB_EXPORT int srb_vstb_last_error(void* h, char* out, std::size_t cap) {
    auto* b = bridge(h);
    if (!b || !out || !cap) return 0;
    std::lock_guard<std::mutex> lk(b->m);
    const std::size_t n = std::min(cap - 1, b->last_error.size());
    std::memcpy(out, b->last_error.data(), n);
    out[n] = 0;
    return static_cast<int>(n);
}

extern "C" SRB_EXPORT void* srb_vstch_create(double bridge_timeout) {
    auto* c = new (std::nothrow) VstChain();
    if (c && bridge_timeout > 0) c->bridge_timeout = bridge_timeout;
    return c;
}

extern "C" SRB_EXPORT void srb_vstch_destroy(void* h) {
    delete chain(h);  // no cierra los puentes: los dueños son los VSTBridge de Python
}

extern "C" SRB_EXPORT void srb_vstch_clear(void* h) {
    auto* c = chain(h);
    if (!c) return;
    std::lock_guard<std::mutex> lk(c->m);
    c->bridges.clear();
}

extern "C" SRB_EXPORT int srb_vstch_add(void* h, void* vst_bridge) {
    auto* c = chain(h);
    auto* b = bridge(vst_bridge);
    if (!c || !b) return -1;
    std::lock_guard<std::mutex> lk(c->m);
    c->bridges.push_back(b);
    return static_cast<int>(c->bridges.size()) - 1;
}

extern "C" SRB_EXPORT int srb_vstch_replace(void* h, int index, void* vst_bridge) {
    auto* c = chain(h);
    auto* b = bridge(vst_bridge);
    if (!c || !b || index < 0) return 0;
    std::lock_guard<std::mutex> lk(c->m);
    if (static_cast<std::size_t>(index) >= c->bridges.size()) return 0;
    c->bridges[static_cast<std::size_t>(index)] = b;
    return 1;
}

extern "C" SRB_EXPORT void srb_vstch_set_gains(void* h, double in_db, double out_db,
                                               int protect_peaks, double ceiling_db) {
    auto* c = chain(h);
    if (!c) return;
    std::lock_guard<std::mutex> lk(c->m);
    c->in_gain = std::pow(10.0, in_db / 20.0);
    c->out_gain = std::pow(10.0, out_db / 20.0);
    c->protect = protect_peaks;
    c->ceiling = std::pow(10.0, ceiling_db / 20.0);
}

extern "C" SRB_EXPORT int srb_vstch_process(void* h, float* stereo, std::size_t frames) {
    auto* c = chain(h);
    if (!c || !stereo || !frames || frames > kMaxFrames) return 0;
    std::vector<VstBridge*> snapshot;
    double in_gain, out_gain, ceiling;
    int protect;
    {
        std::lock_guard<std::mutex> lk(c->m);
        snapshot = c->bridges;
        in_gain = c->in_gain;
        out_gain = c->out_gain;
        protect = c->protect;
        ceiling = c->ceiling;
    }
    bool any_alive = false;
    for (auto* b : snapshot)
        if (!b->failed.load()) any_alive = true;
    if (!any_alive) return 0;
    const std::size_t samples = frames * 2;
    {
        std::lock_guard<std::mutex> lk(c->m);
        if (c->original.size() != samples) c->original.assign(samples, 0.0f);
        std::memcpy(c->original.data(), stereo, samples * sizeof(float));
    }
    if (in_gain != 1.0) srb_scale_float(stereo, stereo, samples, static_cast<float>(in_gain));
    const double input_peak = srb_peak(stereo, samples);
    for (auto* b : snapshot) {
        if (b->failed.load()) continue;
        srb_vstb_process(b, stereo, frames, c->bridge_timeout);
    }
    bool all_failed = true;
    for (auto* b : snapshot)
        if (!b->failed.load()) all_failed = false;
    if (all_failed) {
        std::lock_guard<std::mutex> lk(c->m);
        std::memcpy(stereo, c->original.data(), samples * sizeof(float));
        return 0;
    }
    const double peak = srb_vst_output(stereo, stereo, samples, static_cast<float>(out_gain),
                                       protect, ceiling);
    std::lock_guard<std::mutex> lk(c->m);
    c->peaks[0] = input_peak;
    c->peaks[1] = peak;
    if (peak > c->peaks[2]) c->peaks[2] = peak;
    if (peak >= 1.0) c->peaks[3] += 1.0;
    return 1;
}

extern "C" SRB_EXPORT void srb_vstch_peaks(void* h, double* out4) {
    auto* c = chain(h);
    if (!c || !out4) return;
    std::lock_guard<std::mutex> lk(c->m);
    std::memcpy(out4, c->peaks, sizeof(c->peaks));
}

extern "C" SRB_EXPORT void srb_vstch_reset_peaks(void* h) {
    auto* c = chain(h);
    if (!c) return;
    std::lock_guard<std::mutex> lk(c->m);
    c->peaks[0] = c->peaks[1] = c->peaks[2] = c->peaks[3] = 0.0;
}

extern "C" SRB_EXPORT uint64_t srb_vstch_failed_mask(void* h) {
    auto* c = chain(h);
    if (!c) return 0;
    std::lock_guard<std::mutex> lk(c->m);
    uint64_t mask = 0;
    for (std::size_t i = 0; i < c->bridges.size() && i < 64; ++i)
        if (c->bridges[i]->failed.load()) mask |= uint64_t(1) << i;
    return mask;
}

// Adaptador con la firma de gancho del motor de ciclo (SrbEngHook): el usuario
// es la cadena. Permite enganchar una cadena nativa sin pasar por Python.
extern "C" SRB_EXPORT void srb_vstch_hook(void* user, float* stereo, std::size_t frames) {
    srb_vstch_process(user, stereo, frames);
}
