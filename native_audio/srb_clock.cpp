// Reloj interno de SRB. Cliente SNTP: no cambia nunca la hora del sistema.
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#define SRB_EXPORT __declspec(dllexport)
using Socket = SOCKET;
constexpr Socket kInvalid = INVALID_SOCKET;
#else
#include <netdb.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#define SRB_EXPORT __attribute__((visibility("default")))
using Socket = int;
constexpr Socket kInvalid = -1;
#endif

namespace {
using Steady = std::chrono::steady_clock;
using namespace std::chrono_literals;
constexpr double kNtpEpoch = 2208988800.0;
constexpr double kEra = 4294967296.0;
constexpr int kPacketSize = 48;
constexpr int kIdle = 0, kWaiting = 1, kSynced = 2, kFailed = 3, kStale = 4;

double unix_now() {
    return std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
}

struct UdpSocket {
    Socket fd = kInvalid;
    ~UdpSocket() {
        if (fd == kInvalid) return;
#ifdef _WIN32
        closesocket(fd);
#else
        close(fd);
#endif
    }
    bool timeouts() const {
#ifdef _WIN32
        const DWORD ms = 1250;
        auto data = reinterpret_cast<const char*>(&ms);
#else
        const timeval timeout{1, 250000};
        const auto& ms = timeout;
        auto data = &ms;
#endif
        return setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, data, sizeof(ms)) == 0 &&
               setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, data, sizeof(ms)) == 0;
    }
};

uint32_t read32(const uint8_t* in) {
    return (uint32_t(in[0]) << 24) | (uint32_t(in[1]) << 16) | (uint32_t(in[2]) << 8) | uint32_t(in[3]);
}

void write32(uint8_t* out, uint32_t value) {
    out[0] = uint8_t(value >> 24); out[1] = uint8_t(value >> 16);
    out[2] = uint8_t(value >> 8); out[3] = uint8_t(value);
}

void write_stamp(uint8_t* out, double utc) {
    const double seconds = utc + kNtpEpoch;
    const double integer = std::floor(seconds);
    write32(out, static_cast<uint32_t>(integer - std::floor(integer / kEra) * kEra));
    write32(out + 4, static_cast<uint32_t>((seconds - integer) * kEra));
}

double read_stamp(const uint8_t* in, double near_utc) {
    const double low = double(read32(in)) + double(read32(in + 4)) / kEra;
    // Se elige la era NTP más cercana al reloj local, incluido su salto de 2036.
    return low + kEra * std::round((near_utc + kNtpEpoch - low) / kEra) - kNtpEpoch;
}

enum class Reply { invalid, sample, stop_server };
Reply sample_offset(const uint8_t* request, const uint8_t* response, int size,
                    double sent, double received, double& offset) {
    if (size < kPacketSize || std::memcmp(request + 40, response + 24, 8) != 0)
        return Reply::invalid;
    const auto mode = response[0] & 7;
    const auto version = (response[0] >> 3) & 7;
    if (mode != 4 || (version != 3 && version != 4)) return Reply::invalid;
    if (response[1] == 0) return Reply::stop_server; // KoD: no se reintenta en esta ronda
    if ((response[0] >> 6) == 3 || response[1] > 15) return Reply::invalid;
    if ((read32(response + 32) == 0 && read32(response + 36) == 0) ||
        (read32(response + 40) == 0 && read32(response + 44) == 0)) return Reply::invalid;
    const double t2 = read_stamp(response + 32, sent);
    const double t3 = read_stamp(response + 40, received);
    const double delay = (received - sent) - (t3 - t2);
    if (t3 < t2 || delay < -.01 || delay > 1.25) return Reply::invalid;
    offset = ((t2 - sent) + (t3 - received)) / 2;
    return Reply::sample;
}

Reply query_once(const addrinfo& ai, double& offset) {
    UdpSocket sock;
    sock.fd = socket(ai.ai_family, ai.ai_socktype, ai.ai_protocol);
    if (sock.fd == kInvalid || !sock.timeouts()) return Reply::invalid;
    if (connect(sock.fd, ai.ai_addr, static_cast<int>(ai.ai_addrlen)) != 0) return Reply::invalid;
    std::array<uint8_t, kPacketSize> request{};
    std::array<uint8_t, 512> response{};
    request[0] = 0x23; // versión 4, modo cliente
    const auto start = Steady::now();
    const double t1 = unix_now();
    write_stamp(request.data() + 40, t1);
    if (send(sock.fd, reinterpret_cast<const char*>(request.data()), kPacketSize, 0) != kPacketSize) return Reply::invalid;
    const auto size = recv(sock.fd, reinterpret_cast<char*>(response.data()), static_cast<int>(response.size()), 0);
    const double t4 = unix_now();
    const auto elapsed = std::chrono::duration<double>(Steady::now() - start).count();
    if (std::abs(t4 - t1 - elapsed) > .050) return Reply::invalid; // Windows cambió la hora durante la consulta
    return sample_offset(request.data(), response.data(), static_cast<int>(size), t1, t4, offset);
}

std::string clean_host(std::string host) {
    const auto front = host.find_first_not_of(" \r\n\t");
    if (front == std::string::npos) return {};
    const auto end = host.find_last_not_of(" \r\n\t");
    host = host.substr(front, end - front + 1);
    if (host.size() > 253 || host.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:_") != std::string::npos)
        return {};
    return host;
}

// Lista de servidores separada por ';': limpia, sin duplicados, máximo 8.
std::vector<std::string> clean_hosts(const char* text) {
    std::vector<std::string> out;
    const std::string all = text ? text : "";
    std::size_t pos = 0;
    while (pos <= all.size() && out.size() < 8) {
        const auto end = all.find(';', pos);
        auto host = clean_host(all.substr(pos, end == std::string::npos ? end : end - pos));
        if (!host.empty() && std::find(out.begin(), out.end(), host) == out.end())
            out.push_back(std::move(host));
        if (end == std::string::npos) break;
        pos = end + 1;
    }
    return out;
}

// Recorre los servidores desde `start` y devuelve el primero que da muestras.
// sample_fn devuelve true si debe abortarse la ronda (reconfiguración o cierre).
template <typename Sample, typename Stop>
std::pair<std::vector<double>, std::size_t> first_responding(
        const std::vector<std::string>& hosts, std::size_t start, Sample&& sample_fn, Stop&& stop) {
    for (std::size_t k = 0; k < hosts.size(); ++k) {
        if (stop()) return {{}, hosts.size()};
        const std::size_t index = (start + k) % hosts.size();
        auto values = sample_fn(hosts[index]);
        if (!values.empty()) return {std::move(values), index};
    }
    return {{}, hosts.size()};
}

class ProgrammeClock {
    std::atomic<int64_t> offset_us_{0};
    std::mutex lock_;
    std::condition_variable cv_;
    std::thread worker_;
    bool exit_ = false, enabled_ = false, requested_ = false, has_sample_ = false;
    uint64_t generation_ = 0;
    int status_ = kIdle;
    int seconds_ = 900;
    std::vector<std::string> hosts_;
    std::size_t active_ = 0;
    Steady::time_point next_{}, last_good_{}, last_manual_{};

    std::vector<double> sample(const std::string& host, uint64_t generation) {
#ifdef _WIN32
        WSADATA info{};
        if (WSAStartup(MAKEWORD(2, 2), &info) != 0) return {};
        struct Winsock { ~Winsock() { WSACleanup(); } } winsock;
#endif
        addrinfo hints{};
        hints.ai_family = AF_UNSPEC;
        hints.ai_socktype = SOCK_DGRAM;
        hints.ai_protocol = IPPROTO_UDP;
        addrinfo* addresses = nullptr;
        if (getaddrinfo(host.c_str(), "123", &hints, &addresses) != 0) return {};
        struct Addrs { addrinfo* value; ~Addrs() { freeaddrinfo(value); } } guard{addresses};
        std::vector<double> result;
        int attempts = 0;
        for (auto* addr = addresses; addr && attempts < 4; addr = addr->ai_next) {
            for (int i = 0; i < 3 && attempts < 4; ++i) {
                {
                    std::unique_lock<std::mutex> lk(lock_);
                    auto interrupted = [&] { return exit_ || generation_ != generation; };
                    if (interrupted() || (attempts && cv_.wait_for(lk, 1s, interrupted))) return {};
                }
                double value = 0;
                ++attempts;
                const auto reply = query_once(*addr, value);
                if (reply == Reply::stop_server) return {};
                if (reply != Reply::sample) break;
                result.push_back(value);
            }
            if (!result.empty()) break;
        }
        return result;
    }

    void run() {
        std::unique_lock<std::mutex> lk(lock_);
        while (!exit_) {
            if (!enabled_) {
                cv_.wait(lk, [&] { return exit_ || enabled_; });
                continue;
            }
            if (!requested_ && Steady::now() < next_) {
                cv_.wait_until(lk, next_);
                continue;
            }
            requested_ = false;
            status_ = kWaiting;
            const auto generation = generation_;
            const auto hosts = hosts_;
            const auto start = active_;
            lk.unlock();
            auto winner = hosts.size();
            std::vector<double> values;
            try {
                auto round = first_responding(hosts, start,
                    [&](const std::string& host) {
                        try { return sample(host, generation); } catch (...) { return std::vector<double>{}; }
                    },
                    [&] {
                        std::lock_guard<std::mutex> guard(lock_);
                        return exit_ || generation_ != generation;
                    });
                values = std::move(round.first);
                winner = round.second;
            } catch (...) { /* red no disponible */ }
            std::sort(values.begin(), values.end());
            lk.lock();
            if (exit_ || generation != generation_) continue;
            if (!values.empty()) active_ = winner;
            const auto now = Steady::now();
            next_ = now + std::chrono::seconds(seconds_);
            if (!values.empty()) {
                const auto n = values.size();
                const double median = (values[n / 2] + values[(n - 1) / 2]) / 2;
                offset_us_.store(static_cast<int64_t>(std::llround(median * 1e6)), std::memory_order_relaxed);
                last_good_ = now;
                has_sample_ = true;
                status_ = kSynced;
            } else {
                status_ = has_sample_ ? kStale : kFailed;
            }
        }
    }

public:
    ~ProgrammeClock() { stop(); }
    void stop() {
        {
            std::lock_guard<std::mutex> lk(lock_);
            exit_ = true;
        }
        cv_.notify_all();
        if (worker_.joinable()) worker_.join();
    }
    int configure(bool enabled, std::vector<std::string> hosts, const std::string& preferred,
                  int seconds, bool force) {
        if (enabled && hosts.empty()) return 0;
        std::size_t active = 0;
        const auto found = std::find(hosts.begin(), hosts.end(), preferred);
        if (found != hosts.end()) active = static_cast<std::size_t>(found - hosts.begin());
        const int interval = std::clamp(seconds, 60, 86400);
        std::lock_guard<std::mutex> lk(lock_);
        if (exit_) return 0;
        if (enabled == enabled_ && hosts == hosts_ && active == active_ && interval == seconds_) {
            const auto now = Steady::now();
            if (enabled && force && status_ != kWaiting && now - last_manual_ >= 15s) {
                requested_ = true;
                status_ = kWaiting;
                last_manual_ = now;
                cv_.notify_all();
            }
            return 1;
        }
        if (enabled && !worker_.joinable()) worker_ = std::thread([this] { run(); });
        if (!enabled || hosts != hosts_ || active != active_ || !enabled_) {
            has_sample_ = false;
            offset_us_.store(0, std::memory_order_relaxed);
        }
        enabled_ = enabled;
        hosts_.swap(hosts);
        active_ = active;
        seconds_ = interval;
        requested_ = enabled;
        status_ = enabled ? kWaiting : kIdle;
        last_manual_ = Steady::now();
        ++generation_;
        cv_.notify_all();
        return 1;
    }
    int64_t offset_us() const { return offset_us_.load(std::memory_order_relaxed); }
    std::string active_server() {
        std::lock_guard<std::mutex> lk(lock_);
        return hosts_.empty() ? std::string() : hosts_[active_];
    }
    int status(int64_t* offset, int64_t* age) {
        std::lock_guard<std::mutex> lk(lock_);
        if (offset) *offset = offset_us();
        if (age) *age = has_sample_ ? std::chrono::duration_cast<std::chrono::seconds>(Steady::now() - last_good_).count() : -1;
        return status_;
    }
};

// El hilo pertenece al proceso: no se espera desde el cierre del DLL.
ProgrammeClock& programme_clock() { static auto* instance = new ProgrammeClock; return *instance; }
}

extern "C" SRB_EXPORT int srb_clock_ntp_server_valid(const char* host) {
    try { return host && !clean_host(host).empty(); } catch (...) { return 0; }
}

extern "C" SRB_EXPORT int srb_clock_ntp_configure(int enabled, const char* host, int interval_seconds, int sync_now) {
    try {
        auto hosts = clean_hosts(host);
        return programme_clock().configure(enabled != 0, std::move(hosts), hosts.empty() ? "" : hosts.front(),
                                           interval_seconds, sync_now != 0);
    } catch (...) { return 0; }
}

extern "C" SRB_EXPORT int srb_clock_ntp_configure_servers(int enabled, const char* hosts, const char* preferred, int interval_seconds, int sync_now) {
    try {
        return programme_clock().configure(enabled != 0, clean_hosts(hosts), clean_host(preferred ? preferred : ""),
                                           interval_seconds, sync_now != 0);
    } catch (...) { return 0; }
}

extern "C" SRB_EXPORT int srb_clock_ntp_active_server(char* out, int capacity) {
    try {
        if (!out || capacity <= 0) return 0;
        const auto server = programme_clock().active_server();
        const auto count = std::min<std::size_t>(server.size(), static_cast<std::size_t>(capacity - 1));
        std::memcpy(out, server.data(), count);
        out[count] = 0;
        return static_cast<int>(count);
    } catch (...) { return 0; }
}

extern "C" SRB_EXPORT int srb_clock_ntp_status(int64_t* offset_us, int64_t* sample_age_seconds) {
    return programme_clock().status(offset_us, sample_age_seconds);
}

extern "C" SRB_EXPORT int64_t srb_clock_offset_us() { return programme_clock().offset_us(); }

extern "C" SRB_EXPORT int64_t srb_clock_utc_us() {
    return std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count() + programme_clock().offset_us();
}
