// Entrada/salida de audio en C++: carga PortAudio dinámicamente (la DLL que ya
// viaja con sounddevice en el instalador, o la del sistema), enumera
// dispositivos y abre streams bloqueantes de salida. Los ids de dispositivo
// son los índices de PortAudio, los mismos que expone sounddevice, así que la
// configuración guardada sigue siendo válida. sounddevice queda de respaldo.
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <string>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#define SRB_EXPORT __declspec(dllexport)
static void* load_library(const char* path) { return reinterpret_cast<void*>(LoadLibraryA(path)); }
static void* load_symbol(void* lib, const char* name) { return reinterpret_cast<void*>(GetProcAddress(static_cast<HMODULE>(lib), name)); }
#else
#include <dlfcn.h>
#define SRB_EXPORT __attribute__((visibility("default")))
static void* load_library(const char* path) { return dlopen(path, RTLD_NOW | RTLD_LOCAL); }
static void* load_symbol(void* lib, const char* name) { return dlsym(lib, name); }
#endif

namespace {

// Superficie ABI de PortAudio 19 que usamos (estable desde hace años).
using PaError = int;
using PaTime = double;

struct PaDeviceInfo {
    int structVersion;
    const char* name;
    int hostApi;
    int maxInputChannels;
    int maxOutputChannels;
    PaTime defaultLowInputLatency;
    PaTime defaultLowOutputLatency;
    PaTime defaultHighInputLatency;
    PaTime defaultHighOutputLatency;
    double defaultSampleRate;
};

struct PaHostApiInfo {
    int structVersion;
    int type;
    const char* name;
    int deviceCount;
    int defaultInputDevice;
    int defaultOutputDevice;
};

struct PaStreamParameters {
    int device;
    int channelCount;
    unsigned long sampleFormat;
    PaTime suggestedLatency;
    void* hostApiSpecificStreamInfo;
};

constexpr unsigned long paFloat32 = 0x1;
constexpr unsigned long paNoFlag = 0x0;
constexpr int paNoError = 0;
constexpr int paWASAPI = 13;
constexpr unsigned long paWinWasapiAutoConvert = 1u << 6;

struct PaWasapiStreamInfo {
    unsigned long size;
    unsigned long hostApiType;
    unsigned long version;
    unsigned long flags;
    unsigned long channelMask;
    void* hostProcessorOutput;
    void* hostProcessorInput;
    int threadPriority;
};

struct PortAudio {
    bool attempted = false;
    bool ready = false;
    int users = 0;
    void* lib = nullptr;
    PaError (*Initialize)();
    PaError (*Terminate)();
    const char* (*GetErrorText)(PaError);
    int (*GetDeviceCount)();
    const PaDeviceInfo* (*GetDeviceInfo)(int);
    const PaHostApiInfo* (*GetHostApiInfo)(int);
    int (*GetDefaultOutputDevice)();
    int (*GetDefaultInputDevice)();
    PaError (*OpenStream)(void**, const PaStreamParameters*, const PaStreamParameters*,
                          double, unsigned long, unsigned long, void*, void*);
    PaError (*CloseStream)(void*);
    PaError (*StartStream)(void*);
    PaError (*StopStream)(void*);
    PaError (*AbortStream)(void*);
    PaError (*WriteStream)(void*, const void*, unsigned long);
    PaError (*IsStreamActive)(void*);
    const char* (*GetVersionText)();
};

PortAudio g_pa;
std::mutex g_pa_mutex;

bool pull_symbols(PortAudio& pa) {
    const struct {
        const char* name;
        void** slot;
    } entries[] = {
        {"Pa_Initialize", reinterpret_cast<void**>(&pa.Initialize)},
        {"Pa_Terminate", reinterpret_cast<void**>(&pa.Terminate)},
        {"Pa_GetErrorText", reinterpret_cast<void**>(&pa.GetErrorText)},
        {"Pa_GetDeviceCount", reinterpret_cast<void**>(&pa.GetDeviceCount)},
        {"Pa_GetDeviceInfo", reinterpret_cast<void**>(&pa.GetDeviceInfo)},
        {"Pa_GetHostApiInfo", reinterpret_cast<void**>(&pa.GetHostApiInfo)},
        {"Pa_GetDefaultOutputDevice", reinterpret_cast<void**>(&pa.GetDefaultOutputDevice)},
        {"Pa_GetDefaultInputDevice", reinterpret_cast<void**>(&pa.GetDefaultInputDevice)},
        {"Pa_OpenStream", reinterpret_cast<void**>(&pa.OpenStream)},
        {"Pa_CloseStream", reinterpret_cast<void**>(&pa.CloseStream)},
        {"Pa_StartStream", reinterpret_cast<void**>(&pa.StartStream)},
        {"Pa_StopStream", reinterpret_cast<void**>(&pa.StopStream)},
        {"Pa_AbortStream", reinterpret_cast<void**>(&pa.AbortStream)},
        {"Pa_WriteStream", reinterpret_cast<void**>(&pa.WriteStream)},
        {"Pa_IsStreamActive", reinterpret_cast<void**>(&pa.IsStreamActive)},
        {"Pa_GetVersionText", reinterpret_cast<void**>(&pa.GetVersionText)},
    };
    for (const auto& entry : entries) {
        *entry.slot = load_symbol(pa.lib, entry.name);
        if (!*entry.slot) return false;
    }
    return true;
}

// Orden de búsqueda: ruta explícita (entorno SRB_PORTAUDIO, lo usan las
// pruebas), la DLL empaquetada con sounddevice junto al ejecutable, y la
// biblioteca del sistema.
bool try_load(PortAudio& pa, const char* explicit_path) {
    const char* env = explicit_path && *explicit_path ? explicit_path
        : std::getenv("SRB_PORTAUDIO");
    if (env && *env) {
        pa.lib = load_library(env);
        return pa.lib && pull_symbols(pa);
    }
#if defined(_WIN32)
    const char* candidates[] = {
        "portaudio_x64.dll",
        "portaudio.dll",
        "_sounddevice_data\\portaudio-binaries\\portaudio_x64.dll",
        "libportaudio.dll",
    };
#elif defined(__APPLE__)
    const char* candidates[] = {
        "libportaudio.dylib",
        "libportaudio.2.dylib",
        "/opt/homebrew/lib/libportaudio.dylib",
        "/usr/local/lib/libportaudio.dylib",
    };
#else
    const char* candidates[] = {
        "libportaudio.so.2",
        "libportaudio.so",
    };
#endif
    for (const char* candidate : candidates) {
        pa.lib = load_library(candidate);
        if (pa.lib && pull_symbols(pa)) return true;
        if (pa.lib) pa.lib = nullptr;
    }
    pa.lib = nullptr;
    return false;
}

int ensure_loaded(const char* explicit_path, char* err, std::size_t err_size) {
    const std::lock_guard<std::mutex> lock(g_pa_mutex);
    if (!g_pa.attempted || (explicit_path && *explicit_path)) {
        g_pa.attempted = true;
        g_pa.ready = try_load(g_pa, explicit_path ? explicit_path : "");
    }
    if (!g_pa.ready) {
        if (err && err_size) std::snprintf(err, err_size, "%s", "PortAudio no disponible");
        return -1;
    }
    if (g_pa.users == 0) {
        const PaError rc = g_pa.Initialize();
        if (rc != paNoError) {
            if (err && err_size) std::snprintf(err, err_size, "%s", g_pa.GetErrorText(rc));
            return rc;
        }
    }
    ++g_pa.users;
    return paNoError;
}

void release_loaded() {
    const std::lock_guard<std::mutex> lock(g_pa_mutex);
    if (g_pa.ready && g_pa.users > 0 && --g_pa.users == 0) g_pa.Terminate();
}

struct NativeOutput {
    void* stream = nullptr;
    std::string name;
};

}  // namespace

// --- Enumeración ------------------------------------------------------------

extern "C" SRB_EXPORT int srb_audio_load(const char* explicit_path, char* err, std::size_t err_size) {
    return ensure_loaded(explicit_path, err, err_size) == paNoError ? 1 : 0;
}

extern "C" SRB_EXPORT int srb_audio_device_count() {
    const std::lock_guard<std::mutex> lock(g_pa_mutex);
    if (!g_pa.ready) return -1;
    const int count = g_pa.GetDeviceCount();
    return count < 0 ? 0 : count;
}

extern "C" SRB_EXPORT int srb_audio_default_output() {
    const std::lock_guard<std::mutex> lock(g_pa_mutex);
    if (!g_pa.ready) return -1;
    return g_pa.GetDefaultOutputDevice();
}

extern "C" SRB_EXPORT int srb_audio_default_input() {
    const std::lock_guard<std::mutex> lock(g_pa_mutex);
    if (!g_pa.ready) return -1;
    return g_pa.GetDefaultInputDevice();
}

extern "C" SRB_EXPORT int srb_audio_device_info(int index, char* name, std::size_t name_size,
    int* max_input, int* max_output, double* default_rate, char* host, std::size_t host_size) {
    const std::lock_guard<std::mutex> lock(g_pa_mutex);
    if (!g_pa.ready || index < 0 || index >= g_pa.GetDeviceCount()) return 0;
    const PaDeviceInfo* info = g_pa.GetDeviceInfo(index);
    if (!info) return 0;
    const PaHostApiInfo* api = g_pa.GetHostApiInfo(info->hostApi);
    if (name && name_size) std::snprintf(name, name_size, "%s", info->name ? info->name : "");
    if (host && host_size) std::snprintf(host, host_size, "%s", api && api->name ? api->name : "");
    if (max_input) *max_input = info->maxInputChannels;
    if (max_output) *max_output = info->maxOutputChannels;
    if (default_rate) *default_rate = info->defaultSampleRate;
    return 1;
}

// --- Streams por callback (colas nativas, sin Python por bloque) ------------

// Callbacks de mixer.cpp (misma biblioteca): el userData es el handle de la cola.
struct PaStreamCallbackTimeInfo;
extern "C" int srb_portaudio_output_callback(const void*, void*, unsigned long,
    const PaStreamCallbackTimeInfo*, unsigned long, void*);
extern "C" int srb_portaudio_input_callback(const void*, void*, unsigned long,
    const PaStreamCallbackTimeInfo*, unsigned long, void*);
extern "C" int srb_portaudio_monitor_mono(const void*, void*, unsigned long,
    const PaStreamCallbackTimeInfo*, unsigned long, void*);
extern "C" int srb_portaudio_monitor_stereo(const void*, void*, unsigned long,
    const PaStreamCallbackTimeInfo*, unsigned long, void*);

enum SrbAudioCallbackKind {
    SRB_AUDIO_CB_PLAYBACK_QUEUE = 0,
    SRB_AUDIO_CB_CAPTURE_QUEUE = 1,
    SRB_AUDIO_CB_MONITOR_MONO = 2,
    SRB_AUDIO_CB_MONITOR_STEREO = 3,
};

// --- Salida bloqueante ------------------------------------------------------

extern "C" SRB_EXPORT void* srb_audio_output_open(int device, double rate, int channels,
    unsigned long blocksize, double latency_s, int wasapi_autoconvert,
    char* err, std::size_t err_size) {
    if (ensure_loaded("", err, err_size) != paNoError) return nullptr;
    PaStreamParameters params{};
    params.device = device;
    params.channelCount = channels;
    params.sampleFormat = paFloat32;
    params.suggestedLatency = latency_s;
    PaWasapiStreamInfo wasapi{};
#if defined(_WIN32)
    if (wasapi_autoconvert) {
        wasapi.size = sizeof(PaWasapiStreamInfo);
        wasapi.hostApiType = paWASAPI;
        wasapi.version = 1;
        wasapi.flags = paWinWasapiAutoConvert;
        params.hostApiSpecificStreamInfo = &wasapi;
    }
#else
    (void)wasapi_autoconvert;
#endif
    void* stream = nullptr;
    const PaError rc = g_pa.OpenStream(&stream, nullptr, &params, rate, blocksize,
                                       paNoFlag, nullptr, nullptr);
    if (rc != paNoError) {
        if (err && err_size) std::snprintf(err, err_size, "%s", g_pa.GetErrorText(rc));
        release_loaded();
        return nullptr;
    }
    auto* output = new (std::nothrow) NativeOutput();
    if (!output) {
        g_pa.CloseStream(stream);
        release_loaded();
        return nullptr;
    }
    output->stream = stream;
    return output;
}

extern "C" SRB_EXPORT int srb_audio_output_start(void* ptr, char* err, std::size_t err_size) {
    auto* output = static_cast<NativeOutput*>(ptr);
    if (!output || !output->stream) return -1;
    const PaError rc = g_pa.StartStream(output->stream);
    if (rc != paNoError && err && err_size) std::snprintf(err, err_size, "%s", g_pa.GetErrorText(rc));
    return rc;
}

// Devuelve el código de PortAudio: 0 bien, paOutputUnderflowed (-9981) si el
// búfer se quedó corto (el llamador lo cuenta, igual que sounddevice).
extern "C" SRB_EXPORT int srb_audio_output_write(void* ptr, const float* interleaved,
    unsigned long frames) {
    auto* output = static_cast<NativeOutput*>(ptr);
    if (!output || !output->stream) return -1;
    return g_pa.WriteStream(output->stream, interleaved, frames);
}

extern "C" SRB_EXPORT int srb_audio_output_active(void* ptr) {
    auto* output = static_cast<NativeOutput*>(ptr);
    if (!output || !output->stream) return 0;
    return g_pa.IsStreamActive(output->stream);
}

extern "C" SRB_EXPORT void srb_audio_output_close(void* ptr, int abort) {
    auto* output = static_cast<NativeOutput*>(ptr);
    if (!output) return;
    if (output->stream) {
        if (abort) g_pa.AbortStream(output->stream);
        else g_pa.StopStream(output->stream);
        g_pa.CloseStream(output->stream);
        output->stream = nullptr;
    }
    delete output;
    release_loaded();
}

// Abre un stream por callback alimentado por una cola nativa (playback,
// captura o monitor). El userData que recibe el callback es el handle de la
// cola, exactamente como hacía sounddevice con _open_portaudio_stream.
extern "C" SRB_EXPORT void* srb_audio_stream_open_cb(
    int input_device, int output_device, int channels_in, int channels_out,
    double rate, unsigned long blocksize, double latency_s, int wasapi_autoconvert,
    int callback_kind, void* userdata, char* err, std::size_t err_size) {
    if (ensure_loaded("", err, err_size) != paNoError) return nullptr;
    void* callback = nullptr;
    switch (callback_kind) {
        case SRB_AUDIO_CB_PLAYBACK_QUEUE: callback = reinterpret_cast<void*>(&srb_portaudio_output_callback); break;
        case SRB_AUDIO_CB_CAPTURE_QUEUE: callback = reinterpret_cast<void*>(&srb_portaudio_input_callback); break;
        case SRB_AUDIO_CB_MONITOR_MONO: callback = reinterpret_cast<void*>(&srb_portaudio_monitor_mono); break;
        case SRB_AUDIO_CB_MONITOR_STEREO: callback = reinterpret_cast<void*>(&srb_portaudio_monitor_stereo); break;
        default:
            if (err && err_size) std::snprintf(err, err_size, "%s", "tipo de callback desconocido");
            return nullptr;
    }
    PaStreamParameters input{};
    PaStreamParameters output{};
    PaWasapiStreamInfo wasapi_in{};
    PaWasapiStreamInfo wasapi_out{};
    const PaStreamParameters* in_params = nullptr;
    const PaStreamParameters* out_params = nullptr;
#if defined(_WIN32)
    const bool wasapi = wasapi_autoconvert != 0;
#else
    const bool wasapi = false;
    (void)wasapi_autoconvert;
#endif
    if (channels_in > 0 && input_device >= 0) {
        input.device = input_device;
        input.channelCount = channels_in;
        input.sampleFormat = paFloat32;
        input.suggestedLatency = latency_s;
        if (wasapi) {
            wasapi_in.size = sizeof(PaWasapiStreamInfo);
            wasapi_in.hostApiType = paWASAPI;
            wasapi_in.version = 1;
            wasapi_in.flags = paWinWasapiAutoConvert;
            input.hostApiSpecificStreamInfo = &wasapi_in;
        }
        in_params = &input;
    }
    if (channels_out > 0 && output_device >= 0) {
        output.device = output_device;
        output.channelCount = channels_out;
        output.sampleFormat = paFloat32;
        output.suggestedLatency = latency_s;
        if (wasapi) {
            wasapi_out.size = sizeof(PaWasapiStreamInfo);
            wasapi_out.hostApiType = paWASAPI;
            wasapi_out.version = 1;
            wasapi_out.flags = paWinWasapiAutoConvert;
            output.hostApiSpecificStreamInfo = &wasapi_out;
        }
        out_params = &output;
    }
    if (!in_params && !out_params) {
        if (err && err_size) std::snprintf(err, err_size, "%s", "stream sin entrada ni salida");
        return nullptr;
    }
    void* stream = nullptr;
    const PaError rc = g_pa.OpenStream(&stream, in_params, out_params, rate, blocksize,
                                       paNoFlag, callback, userdata);
    if (rc != paNoError) {
        if (err && err_size) std::snprintf(err, err_size, "%s", g_pa.GetErrorText(rc));
        release_loaded();
        return nullptr;
    }
    auto* opened = new (std::nothrow) NativeOutput();
    if (!opened) {
        g_pa.CloseStream(stream);
        release_loaded();
        return nullptr;
    }
    opened->stream = stream;
    return opened;
}
