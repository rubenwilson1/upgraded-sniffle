"""Bounded audio diagnostics. UTC timestamps refer to occurrence, not file flush."""
from collections import deque
import ctypes
import datetime
import logging
from logging.handlers import RotatingFileHandler
import os
import threading
import time

_LOG = logging.getLogger('audio_diag')


class NativeEvent(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in ('epoch_us', 'kind', 'first', 'second')]


def native_drain(lib, symbol, handle):
    fn = getattr(lib, symbol, None)
    if fn is None or not handle:
        return (), 0
    if not getattr(fn, '_srb_diag_ready', False):
        fn.argtypes = (ctypes.c_void_p, ctypes.POINTER(NativeEvent), ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t))
        fn.restype = ctypes.c_size_t
        fn._srb_diag_ready = True
    events = (NativeEvent * 128)()
    lost = ctypes.c_size_t()
    n = fn(handle, events, len(events), ctypes.byref(lost))
    return events[:n], lost.value


class AudioDiagnostics:
    def __init__(self, directory):
        self.log = logging.getLogger('srb_dedicated_audio_diagnostics')
        self.log.setLevel(logging.WARNING)
        self.log.propagate = False
        self.handler = None
        try:
            self.handler = RotatingFileHandler(os.path.join(directory, 'audio-diagnostics.log'),
                                               maxBytes=2 * 1024 * 1024, backupCount=2, encoding='utf-8')
            self.log.addHandler(self.handler)
        except OSError:
            _LOG.warning('No se pudo abrir el registro de diagnóstico de audio')
        self.pending = deque(maxlen=2048)
        self.finished = threading.Event()
        self.writer = threading.Thread(target=self._run, daemon=True, name='Audio diagnostics')
        self.writer.start()

    def add(self, kind, channel, a=0, b=0, *, epoch_us=None):
        if self.handler is None or self.finished.is_set():
            return
        self.pending.append((epoch_us if epoch_us is not None else time.time_ns() // 1000, kind, channel, a, b))

    def _run(self):
        while True:
            for _ in range(2048):
                try:
                    epoch, kind, channel, a, b = self.pending.popleft()
                except IndexError:
                    break
                secs, us = divmod(epoch, 1_000_000)
                stamp = datetime.datetime.fromtimestamp(secs, datetime.timezone.utc).replace(microsecond=us).isoformat()
                self.log.warning('ocurrencia=%s tipo=%s canal=%s dato1=%d dato2=%d', stamp, kind, channel, a, b)
            if self.finished.wait(.2) and not self.pending:
                if self.handler is not None:
                    self.log.removeHandler(self.handler)
                    self.handler.close()
                return

    def close(self):
        self.finished.set()
        self.writer.join(.5)


class PcmArrivalWatch:
    def __init__(self, add, slot, clock=time.monotonic_ns, *, nominal_us=5000, prefix="pcm"):
        self.add, self.slot, self.clock = add, slot, clock
        self.last = None
        self.nominal_us = nominal_us
        self.prefix = prefix

    def observe(self):
        now = self.clock()
        previous, self.last = self.last, now
        if previous is None:
            return
        gap_us = (now - previous) // 1000
        if gap_us >= max(20_000, 3*self.nominal_us + self.nominal_us//2):
            self.add(f'{self.prefix}_gap_at_delivery', self.slot, gap_us, self.nominal_us)

    def state(self, state):
        if state.startswith(('conectada', 'desconectada')):
            self.last = None
            self.add(f'{self.prefix}_connected' if state.startswith('conectada') else f'{self.prefix}_disconnected', self.slot)
