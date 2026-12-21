#pragma once

// Register only this dedicated audio thread, at the existing Audio task level.
// The Windows thread that registers must also revert, including on shutdown.
class AudioThreadPriority {
public:
    int apply(bool enabled) {
#if defined(_WIN32)
        if (!enabled) {
            if (handle_) { leave_(handle_); handle_ = nullptr; }
            return 0;
        }
        if (!avrt_) avrt_ = LoadLibraryExW(L"avrt.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
        if (!avrt_) return 2;
        const auto enter = reinterpret_cast<Enter>(GetProcAddress(avrt_, "AvSetMmThreadCharacteristicsW"));
        leave_ = reinterpret_cast<Leave>(GetProcAddress(avrt_, "AvRevertMmThreadCharacteristics"));
        DWORD task = 0;
        if (enter && leave_) handle_ = enter(L"Audio", &task);
        return handle_ ? 1 : 2;
#else
        return enabled ? 2 : 0;
#endif
    }

    ~AudioThreadPriority() {
#if defined(_WIN32)
        apply(false);
        if (avrt_) FreeLibrary(avrt_);
#endif
    }

private:
#if defined(_WIN32)
    using Enter = HANDLE (WINAPI*)(LPCWSTR, LPDWORD);
    using Leave = BOOL (WINAPI*)(HANDLE);
    HMODULE avrt_ = nullptr;
    HANDLE handle_ = nullptr;
    Leave leave_ = nullptr;
#endif
};

