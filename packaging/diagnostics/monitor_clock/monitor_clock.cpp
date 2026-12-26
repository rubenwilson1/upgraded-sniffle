// Diagnostic only: queue rendering and its clock run without Python or hardware.
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <thread>
#include <vector>
#ifdef _WIN32
#define LAB_EXPORT extern "C" __declspec(dllexport)
#else
#define LAB_EXPORT extern "C" __attribute__((visibility("default")))
#endif
using Clock = std::chrono::steady_clock;
using Render = std::size_t (*)(void*, float*, std::size_t);
constexpr std::size_t kBlocks = 512;
struct Sentry {
    std::atomic<bool> stop{false};
    std::size_t count{0};
    std::size_t frames;
    std::vector<double> stamps;
    std::vector<float> pcm;
    std::thread worker;
    Sentry(std::size_t block, unsigned rate, void* target, Render fn)
        : frames(block), stamps(kBlocks), pcm(kBlocks*2*frames), worker([=] {
        const auto tick = std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(double(block)/rate));
        auto next = Clock::now()+tick;
        while (!stop.load(std::memory_order_relaxed) && count<kBlocks) {
            std::this_thread::sleep_until(next);
            if (stop.load(std::memory_order_relaxed)) break;
            const auto now=Clock::now();
            fn(target, pcm.data()+count*frames*2, frames);
            stamps[count++] = std::chrono::duration<double>(now.time_since_epoch()).count();
            next += tick;
            if (now > next + tick) next = now + tick;
        }
    }) {}
    void join() {
        stop.store(true, std::memory_order_relaxed);
        if (worker.joinable()) worker.join();
    }
    ~Sentry() { join(); }
};
LAB_EXPORT double lab_now() { return std::chrono::duration<double>(Clock::now().time_since_epoch()).count(); }
LAB_EXPORT void* lab_start(std::size_t frames, unsigned rate, void* target, Render render) {
    if (!target || !render || !rate || !frames || frames>16384) return nullptr;
    try { return new Sentry(frames,rate,target,render); } catch (...) { return nullptr; }
}
LAB_EXPORT std::size_t lab_copy(void* handle, double* stamps, float* pcm, std::size_t capacity) {
    auto& x = *static_cast<Sentry*>(handle);
    x.join();
    if (capacity<x.count) return 0;
    std::copy_n(x.stamps.data(),x.count,stamps);
    std::copy_n(x.pcm.data(),x.count*x.frames*2,pcm);
    return x.count;
}
LAB_EXPORT void lab_close(void* handle) { delete static_cast<Sentry*>(handle); }
