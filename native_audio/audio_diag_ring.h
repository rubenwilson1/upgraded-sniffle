#pragma once
#include <array>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>

struct SrbAudioDiagEvent {
    std::uint64_t epoch_us, kind, first, second;
};

// Single producer and single consumer per ring. No I/O, waits or allocation.
class SrbAudioDiagRing {
    static constexpr std::size_t capacity = 128;
    std::array<SrbAudioDiagEvent, capacity> items{};
    std::atomic<std::size_t> write{0}, read{0}, dropped{0};
public:
    void push(std::uint64_t kind, std::uint64_t a, std::uint64_t b) {
        const auto w = write.load(std::memory_order_relaxed);
        const auto next = (w + 1) % capacity;
        if (next == read.load(std::memory_order_acquire)) {
            dropped.fetch_add(1, std::memory_order_relaxed);
            return;
        }
        using namespace std::chrono;
        items[w] = {static_cast<std::uint64_t>(duration_cast<microseconds>(system_clock::now().time_since_epoch()).count()), kind, a, b};
        write.store(next, std::memory_order_release);
    }
    std::size_t take(SrbAudioDiagEvent* out, std::size_t max, std::size_t* lost) {
        auto r = read.load(std::memory_order_relaxed);
        const auto w = write.load(std::memory_order_acquire);
        std::size_t n = 0;
        while (r != w && n < max) {
            out[n++] = items[r];
            r = (r + 1) % capacity;
        }
        read.store(r, std::memory_order_release);
        *lost = dropped.exchange(0, std::memory_order_relaxed);
        return n;
    }
};
