"""Apply the audio priority preference on the worker that owns the thread."""
import logging
import sys


def _enter_audio_mmcss():
    if sys.platform != 'win32':
        return None
    try:
        import ctypes as c
        from ctypes import wintypes as w
        avrt = c.WinDLL('avrt', use_last_error=True)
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
    def __init__(self, preference):
        self._preference = preference if sys.platform == 'win32' else None
        self._requested = False
        self._registration = None

    def sync(self):
        enabled = bool(self._preference and self._preference())
        if enabled != self._requested:
            self._requested = enabled
            if enabled:
                self._registration = _enter_audio_mmcss()
            else:
                self.close()
        return self._registration is not None

    def close(self):
        registration, self._registration = self._registration, None
        self._requested = False
        if registration is not None:
            registration[0].AvRevertMmThreadCharacteristics(registration[1])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
