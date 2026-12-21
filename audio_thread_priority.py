"""Scope the existing Audio MMCSS policy to individual Windows workers."""
import logging
import sys


def enter_audio_mmcss():
    if sys.platform != 'win32':
        return None
    try:
        import ctypes as c
        from ctypes import wintypes as w
        avrt = c.WinDLL('avrt.dll', use_last_error=True, winmode=0x800)
        avrt.AvSetMmThreadCharacteristicsW.argtypes = [w.LPCWSTR, c.POINTER(w.DWORD)]
        avrt.AvSetMmThreadCharacteristicsW.restype = w.HANDLE
        avrt.AvRevertMmThreadCharacteristics.argtypes = [w.HANDLE]
        avrt.AvRevertMmThreadCharacteristics.restype = w.BOOL
        index = w.DWORD()
        handle = avrt.AvSetMmThreadCharacteristicsW('Audio', c.byref(index))
        return (avrt, handle) if handle else None
    except Exception:
        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
        return None

class AudioThreadPriority:
    """One scoped registration on a dedicated thread, no process-wide priority."""

    def __init__(self, requested):
        self._enabled = requested
        self._last = False
        self._registration = None
        self.status = 0

    def __enter__(self):
        self.sync()
        return self

    def sync(self):
        enabled = bool(self._enabled()) and sys.platform == 'win32'
        if enabled == self._last:
            return
        self._last = enabled
        if enabled:
            self._registration = enter_audio_mmcss()
            self.status = 1 if self._registration else 2
        else:
            self.close()

    def close(self):
        registration, self._registration = self._registration, None
        if registration:
            api, handle = registration
            api.AvRevertMmThreadCharacteristics(handle)
        self.status = 0

    def __exit__(self, *_):
        self.close()
