/* PortAudio falso para pruebas de audio_io.cpp: expone la misma superficie
 * ABI, dos dispositivos de mentira y memoria de lo abierto/escrito para que
 * el test pueda inspeccionarlo con funciones extra fakepa_*. */
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

typedef int PaError;
typedef double PaTime;

typedef struct PaDeviceInfo {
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
} PaDeviceInfo;

typedef struct PaHostApiInfo {
    int structVersion;
    int type;
    const char* name;
    int deviceCount;
    int defaultInputDevice;
    int defaultOutputDevice;
} PaHostApiInfo;

typedef struct PaStreamParameters {
    int device;
    int channelCount;
    unsigned long sampleFormat;
    PaTime suggestedLatency;
    void* hostApiSpecificStreamInfo;
} PaStreamParameters;

static PaDeviceInfo g_devices[2];
static PaHostApiInfo g_api;
static int g_initialized = 0;
static int g_open_error = 0;
static int g_write_error = 0;
static int g_open_count = 0;
static int g_close_count = 0;
static int g_start_count = 0;
static int g_stop_count = 0;
static unsigned long g_written_frames = 0;
static double g_last_rate = 0;
static int g_last_channels = 0;
static unsigned long g_last_blocksize = 0;
static double g_last_latency = 0;
static int g_last_device = -1;
static int g_last_flags = 0;

static void init_tables(void) {
    memset(&g_api, 0, sizeof(g_api));
    g_api.structVersion = 1;
    g_api.type = 99;
    g_api.name = "FakeAPI";
    g_api.deviceCount = 2;
    g_api.defaultOutputDevice = 0;
    memset(g_devices, 0, sizeof(g_devices));
    g_devices[0].structVersion = 1;
    g_devices[0].name = "Fake Speakers";
    g_devices[0].hostApi = 0;
    g_devices[0].maxInputChannels = 0;
    g_devices[0].maxOutputChannels = 2;
    g_devices[0].defaultSampleRate = 48000.0;
    g_devices[1].structVersion = 1;
    g_devices[1].name = "Fake Mic Array";
    g_devices[1].hostApi = 0;
    g_devices[1].maxInputChannels = 2;
    g_devices[1].maxOutputChannels = 0;
    g_devices[1].defaultSampleRate = 44100.0;
}

int Pa_Initialize(void) { g_initialized = 1; init_tables(); return 0; }
int Pa_Terminate(void) { g_initialized = 0; return 0; }
const char* Pa_GetErrorText(PaError error) {
    if (error == -9999) return "Fake error";
    if (error == -9981) return "Output underflowed";
    return "No error";
}
int Pa_GetDeviceCount(void) { return g_initialized ? 2 : -9996; }
const PaDeviceInfo* Pa_GetDeviceInfo(int index) {
    if (index < 0 || index > 1) return NULL;
    return &g_devices[index];
}
const PaHostApiInfo* Pa_GetHostApiInfo(int index) { return index == 0 ? &g_api : NULL; }
int Pa_GetDefaultOutputDevice(void) { return 0; }
int Pa_GetDefaultInputDevice(void) { return 0; }

typedef int (*PaStreamCallback)(const void* input, void* output,
                                unsigned long frameCount, const void* timeInfo,
                                unsigned long statusFlags, void* userData);

static PaStreamCallback g_last_callback = NULL;
static void* g_last_userdata = NULL;

int Pa_OpenStream(void** stream, const PaStreamParameters* input,
                  const PaStreamParameters* output, double rate,
                  unsigned long blocksize, unsigned long flags,
                  void* callback, void* user) {
    (void)input;
    if (g_open_error) return g_open_error;
    g_last_callback = (PaStreamCallback)callback;
    g_last_userdata = user;
    g_last_rate = rate;
    g_last_blocksize = blocksize;
    g_last_flags = (int)flags;
    if (output) {
        g_last_device = output->device;
        g_last_channels = output->channelCount;
        g_last_latency = output->suggestedLatency;
    }
    ++g_open_count;
    *stream = malloc(16);
    return 0;
}
int Pa_CloseStream(void* stream) { free(stream); ++g_close_count; return 0; }
int Pa_StartStream(void* stream) { (void)stream; ++g_start_count; return 0; }
int Pa_StopStream(void* stream) { (void)stream; ++g_stop_count; return 0; }
int Pa_AbortStream(void* stream) { (void)stream; ++g_stop_count; return 0; }
int Pa_WriteStream(void* stream, const void* buffer, unsigned long frames) {
    (void)stream; (void)buffer;
    if (g_write_error) return g_write_error;
    g_written_frames += frames;
    return 0;
}
int Pa_IsStreamActive(void* stream) { (void)stream; return 1; }
const char* Pa_GetVersionText(void) { return "PortAudio V19-fake"; }

/* Introspección para las pruebas */
void fakepa_reset(void) {
    g_open_error = 0; g_write_error = 0;
    g_open_count = 0; g_close_count = 0; g_start_count = 0; g_stop_count = 0;
    g_written_frames = 0; g_last_rate = 0; g_last_channels = 0;
    g_last_blocksize = 0; g_last_latency = 0; g_last_device = -1; g_last_flags = 0;
}
void fakepa_set_open_error(int error) { g_open_error = error; }
void fakepa_set_write_error(int error) { g_write_error = error; }
int fakepa_open_count(void) { return g_open_count; }
int fakepa_close_count(void) { return g_close_count; }
int fakepa_start_count(void) { return g_start_count; }
int fakepa_stop_count(void) { return g_stop_count; }
unsigned long fakepa_written_frames(void) { return g_written_frames; }
double fakepa_last_rate(void) { return g_last_rate; }
int fakepa_last_channels(void) { return g_last_channels; }
unsigned long fakepa_last_blocksize(void) { return g_last_blocksize; }
double fakepa_last_latency(void) { return g_last_latency; }
int fakepa_last_device(void) { return g_last_device; }

/* Bombeo manual del stream por callback: entrada (el callback recibe `input`)
 * o salida (el callback rellena un búfer y se suma para inspección). */
static float g_pump_buffer[8192 * 2];

double fakepa_pump_output(unsigned long frames, unsigned long flags) {
    double sum = 0.0;
    unsigned long i;
    if (!g_last_callback) return -1.0;
    if (frames > 8192) frames = 8192;
    memset(g_pump_buffer, 0, sizeof(g_pump_buffer));
    g_last_callback(NULL, g_pump_buffer, frames, NULL, flags, g_last_userdata);
    for (i = 0; i < frames * 2; ++i) sum += g_pump_buffer[i];
    return sum;
}

void fakepa_pump_input(const float* data, unsigned long frames) {
    if (g_last_callback) g_last_callback(data, NULL, frames, NULL, 0, g_last_userdata);
}

int fakepa_has_callback(void) { return g_last_callback != NULL; }
void* fakepa_last_userdata(void) { return g_last_userdata; }
