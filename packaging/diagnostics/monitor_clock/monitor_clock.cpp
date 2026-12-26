// Diagnostic only: queue rendering and its clock run without Python or hardware.
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <thread>
#include <vector>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#include <avrt.h>
#define LAB_EXPORT extern "C" __declspec(dllexport)
#else
#define LAB_EXPORT extern "C" __attribute__((visibility("default")))
#endif
using Clock = std::chrono::steady_clock;
using Render = std::size_t (*)(void*, float*, std::size_t);
constexpr std::size_t kBlocks = 512;
struct Sentry {
    std::atomic<bool> stop{false};
    std::atomic<int> clock_setup{0};
    std::size_t count{0};
    std::size_t frames;
    std::vector<double> stamps;
    std::vector<float> pcm;
    std::thread worker;
    Sentry(std::size_t block, unsigned rate, void* target, Render fn, bool reference)
        : frames(block), stamps(kBlocks), pcm(kBlocks*2*frames), worker([=] {
        const auto tick = std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(double(block)/rate));
#ifdef _WIN32
        HANDLE avrt = nullptr;
        HANDLE timer = nullptr;
        if (reference) {
            DWORD idx = 0;
            avrt = AvSetMmThreadCharacteristicsW(L"Pro Audio", &idx);
            // Only the isolated software device clock is registered here.
            timer = CreateWaitableTimerExW(nullptr,nullptr,0x00000002,TIMER_ALL_ACCESS);
            if (!avrt || !timer || !AvSetMmThreadPriority(avrt,AVRT_PRIORITY_HIGH)) {
                if (timer) CloseHandle(timer);
                if (avrt) AvRevertMmThreadCharacteristics(avrt);
                clock_setup.store(-1);
                return;
            }
        }
#endif
        clock_setup.store(reference ? 2 : 1);
        auto next = Clock::now()+tick;
        while (!stop.load(std::memory_order_relaxed) && count<kBlocks) {
#ifdef _WIN32
            if (timer) {
                const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(next-Clock::now()).count();
                if (ns>0) {
                    LARGE_INTEGER delay{};
                    delay.QuadPart = -std::max<long long>(1,ns/100);
                    if (!SetWaitableTimer(timer,&delay,0,nullptr,nullptr,FALSE) ||
                        WaitForSingleObject(timer,1000)!=WAIT_OBJECT_0) {
                        clock_setup.store(-2);
                        break;
                    }
                }
            } else
#endif
            std::this_thread::sleep_until(next);
            if (stop.load(std::memory_order_relaxed)) break;
            const auto now=Clock::now();
            fn(target, pcm.data()+count*frames*2, frames);
            stamps[count++] = std::chrono::duration<double>(now.time_since_epoch()).count();
            next += tick;
            if (now > next + tick) next = now + tick;
        }
#ifdef _WIN32
        if (timer) CloseHandle(timer);
        if (avrt) AvRevertMmThreadCharacteristics(avrt);
#endif
    }) {}
    void join() {
        stop.store(true, std::memory_order_relaxed);
        if (worker.joinable()) worker.join();
    }
    ~Sentry() { join(); }
};
LAB_EXPORT double lab_now() { return std::chrono::duration<double>(Clock::now().time_since_epoch()).count(); }
LAB_EXPORT void* lab_start(std::size_t frames, unsigned rate, void* target, Render render, int reference) {
    if (!target || !render || !rate || !frames || frames>16384) return nullptr;
    try { return new Sentry(frames,rate,target,render,reference!=0); } catch (...) { return nullptr; }
}
LAB_EXPORT int lab_state(void* handle) { return static_cast<Sentry*>(handle)->clock_setup.load(); }
LAB_EXPORT std::size_t lab_copy(void* handle, double* stamps, float* pcm, std::size_t capacity) {
    auto& x = *static_cast<Sentry*>(handle);
    x.join();
    if (capacity<x.count) return 0;
    std::copy_n(x.stamps.data(),x.count,stamps);
    std::copy_n(x.pcm.data(),x.count*x.frames*2,pcm);
    return x.count;
}
LAB_EXPORT void lab_close(void* handle) { delete static_cast<Sentry*>(handle); }
