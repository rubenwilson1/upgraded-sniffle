// Reloj de cadena por el canal de audio TLS existente. El transporte solo
// invoca estas funciones después de autenticar la conexión de audio.
#include <array>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <ctime>
#include <mutex>

#ifdef _WIN32
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

extern "C" int64_t srb_clock_utc_us();

namespace {
using Steady = std::chrono::steady_clock;
using namespace std::chrono_literals;
constexpr std::array<uint8_t, 12> kMarker{'S','R','B',0,'C','L','O','C','K',13,10,1};
constexpr int kPacketSize = int(kMarker.size()) + 12;
constexpr int kReceiverCount = 10;
constexpr int64_t kMinTime = 946684800000000LL; // 2000-01-01
constexpr int64_t kMaxTime = 7258118400000000LL; // 2200-01-01
constexpr int64_t kUS = 1000000;

int64_t system_now_us() {
    return std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
}

int civil_delta(std::time_t sec) {
    std::tm local{};
#ifdef _WIN32
    if (localtime_s(&local, &sec) != 0) return 0;
    const auto local_as_utc = _mkgmtime64(&local);
#else
    if (!localtime_r(&sec, &local)) return 0;
    const auto local_as_utc = timegm(&local);
#endif
    return static_cast<int>(local_as_utc - sec);
}

uint64_t read_u(const uint8_t* p, int size) {
    uint64_t value = 0;
    for (int i = 0; i < size; ++i) value = (value << 8) | p[i];
    return value;
}

void write_u(uint8_t* p, uint64_t value, int size) {
    for (int i = size; i > 0; value >>= 8) p[--i] = static_cast<uint8_t>(value & 255);
}

struct Sample {
    uint64_t session = 0;
    int64_t utc = 0;
    int zone = 0;
    Steady::time_point received{};
};

class ChainClock {
    std::mutex mutex_;
    bool send_ = false, follow_ = false;
    int source_ = -1;
    std::array<Sample,kReceiverCount> samples_{};
    uint64_t generation_ = 0;

public:
    void configure(bool send, bool follow, int source) {
        const std::lock_guard<std::mutex> lock(mutex_);
        send_ = send;
        follow_ = follow;
        source_ = source >= 0 && source < kReceiverCount ? source : -1;
    }
    uint64_t begin(int index) {
        if (index < 0 || index >= kReceiverCount) return 0;
        const std::lock_guard<std::mutex> lock(mutex_);
        auto& entry = samples_[index];
        entry = {};
        entry.session = ++generation_;
        return entry.session;
    }
    void disconnect(int index, uint64_t session) {
        if (index < 0 || index >= kReceiverCount || !session) return;
        const std::lock_guard<std::mutex> lock(mutex_);
        if (samples_[index].session == session) samples_[index] = {};
    }
    int make(uint8_t* out, int capacity) {
        if (!out || capacity < kPacketSize) return 0;
        const std::lock_guard<std::mutex> lock(mutex_);
        if (!send_) return 0;
        // El emisor anuncia su propio reloj NTP/local, no reenvía un receptor
        // que a su vez pueda seguirlo (así no hay bucles de sincronización).
        const int64_t utc = srb_clock_utc_us();
        std::memcpy(out, kMarker.data(), kMarker.size());
        write_u(out + kMarker.size(), uint64_t(utc), 8);
        write_u(out + kMarker.size() + 8, uint64_t(civil_delta(static_cast<std::time_t>(utc / kUS)) + 86400), 4);
        return kPacketSize;
    }
    int accept(int index, uint64_t session, const uint8_t* data, int len) {
        if (!data || len < int(kMarker.size()) || std::memcmp(data, kMarker.data(), kMarker.size()) != 0)
            return 0; // audio, no se modifica ni se copia
        if (len != kPacketSize || index < 0 || index >= kReceiverCount || !session) return 1;
        const auto utc = read_u(data + kMarker.size(), 8);
        const auto zone = read_u(data + kMarker.size() + 8, 4);
        if (utc < uint64_t(kMinTime) || utc > uint64_t(kMaxTime) || zone > 172800) return 1;
        const std::lock_guard<std::mutex> lock(mutex_);
        auto& entry = samples_[index];
        if (entry.session == session) {
            entry.utc = static_cast<int64_t>(utc);
            entry.zone = int(zone) - 86400;
            entry.received = Steady::now();
        }
        return 1; // mensaje de reloj: nunca pasa al decodificador
    }
    void config(int* send, int* follow, int* source) {
        const std::lock_guard<std::mutex> lock(mutex_);
        if (send) *send = send_;
        if (follow) *follow = follow_;
        if (source) *source = source_;
    }
    int current(int64_t* civil_epoch, int64_t* utc_offset, int64_t* civil_offset, int64_t* utc_epoch = nullptr) {
        const std::lock_guard<std::mutex> lock(mutex_);
        if (!follow_) return 0;
        if (source_ < 0) return 1;
        const auto& sample = samples_[source_];
        const auto elapsed = Steady::now() - sample.received;
        if (!sample.utc || elapsed > 18s) return 2;
        const auto utc = sample.utc + std::chrono::duration_cast<std::chrono::microseconds>(elapsed).count();
        const auto civil = utc + sample.zone * kUS;
        if (civil_epoch) *civil_epoch = civil;
        if (utc_epoch) *utc_epoch = utc;
        if (utc_offset || civil_offset) {
            const auto local = system_now_us();
            if (utc_offset) *utc_offset = utc - local;
            if (civil_offset) *civil_offset = civil - local - civil_delta(static_cast<std::time_t>(local / kUS)) * kUS;
        }
        return 3;
    }
};

ChainClock& chain() { static auto* clock = new ChainClock; return *clock; }
}

extern "C" SRB_EXPORT void srb_chain_clock_configure(int send, int follow, int index) { chain().configure(send != 0, follow != 0, index); }
extern "C" SRB_EXPORT uint64_t srb_chain_clock_begin(int index) { return chain().begin(index); }
extern "C" SRB_EXPORT void srb_chain_clock_disconnect(int index, uint64_t session) { chain().disconnect(index, session); }
extern "C" SRB_EXPORT int srb_chain_clock_packet(uint8_t* out, int cap) { return chain().make(out, cap); }
extern "C" SRB_EXPORT int srb_chain_clock_accept(int index, uint64_t session, const uint8_t* data, int size) { return chain().accept(index, session, data, size); }
extern "C" SRB_EXPORT void srb_chain_clock_config(int* send, int* follow, int* source) { chain().config(send, follow, source); }
extern "C" SRB_EXPORT int srb_chain_clock_now(int64_t* civil_epoch, int64_t* utc_offset, int64_t* civil_offset) {
    return chain().current(civil_epoch, utc_offset, civil_offset);
}

// Same trusted chain sample, without substituting the principal's civil zone.
extern "C" SRB_EXPORT int srb_chain_clock_utc_now(int64_t* utc_epoch, int64_t* utc_offset) {
    return chain().current(nullptr, utc_offset, nullptr, utc_epoch);
}
