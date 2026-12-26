"""Isolated wrapper; traces phases of the unchanged hourly PCM gate."""
from functools import wraps
import json
import logging
import os
from pathlib import Path
import runpy
import sys
import threading
import time

root = Path.cwd()
fixture = root / 'packaging/diagnostics/latency-event-bridges.py'
sys.path.insert(0, str(fixture.parent))
from voice_handoff_trace import VoiceHandoffTrace

mode = sys.argv[1]
assert mode in ('observe', 'log-request', 'remote-cancel', 'log-lock')
injected = False
active = None
records = []
trace = None
installed = VoiceHandoffTrace.install
started = threading.Event()
finished = threading.Event()
contend = threading.Event()
held = threading.Event()
label_stack = ()
watch_samples = []


def sample_during_slow_dispatch():
    if not started.wait(12):
        return
    while not finished.wait(.1):
        frame = sys._current_frames().get(active)
        stack = []
        while frame is not None and len(stack) < 12:
            code = frame.f_code
            stack.append((Path(code.co_filename).name, code.co_name, frame.f_lineno))
            frame = frame.f_back
        watch_samples.append(dict(at_ms=trace.now(), phase=list(label_stack), stack=stack))
        if len(watch_samples) >= 10:
            return


def track(label, fn, *args, **kwargs):
    global injected, label_stack
    before = label_stack
    label_stack = (*before, label)
    wall = time.perf_counter()
    cpu = time.thread_time()
    try:
        if mode == label and not injected:
            injected = True
            time.sleep(.85)
        if mode == 'log-lock' and label == 'log-request' and not injected:
            injected = True
            contend.set()
            assert held.wait(1), 'Calibration failed to acquire the test log handler lock'
        return fn(*args, **kwargs)
    finally:
        records.append(dict(label=label, wall_ms=round((time.perf_counter()-wall)*1000, 3),
                            thread_cpu_ms=round((time.thread_time()-cpu)*1000, 3),
                            end_ms=trace.now()))
        label_stack = before


def install(self, main):
    global trace
    installed(self, main)
    trace = self
    cls = main.RadioAutomationMainWindow
    handler = getattr(main, '_log_handler', None)
    if handler is None:
        raise RuntimeError('Missing the normal file handler in the isolated profile')
    for method, phase in (('acquire','log-handler-acquire'), ('emit','log-handler-emit'),
                          ('shouldRollover','log-handler-rollover-check'), ('flush','log-handler-flush')):
        def measured(fn, label):
            @wraps(fn)
            def call(*args, **kwargs):
                if threading.get_ident() == active and any(x.startswith('log-') for x in label_stack):
                    return track(label, fn, *args, **kwargs)
                return fn(*args, **kwargs)
            return call
        setattr(handler, method, measured(getattr(handler, method), phase))
    if mode == 'log-lock':
        def hold_fixture_lock():
            if contend.wait(12):
                with handler.lock:
                    held.set()
                    time.sleep(.85)
        threading.Thread(target=hold_fixture_lock, daemon=True, name='fixture-log-lock').start()
    threading.Thread(target=sample_during_slow_dispatch, daemon=True, name='fixture-phase-watch').start()
    schedule = cls._execute_scheduled_event
    @wraps(schedule)
    def dispatch(instance, event, *args, **kwargs):
        global active
        if not event.get('_after_hourly_voice') or not event.get('name', '').startswith('Bolet'):
            return schedule(instance, event, *args, **kwargs)
        previous = active
        active = threading.get_ident()
        started.set()
        try:
            return track('dispatch-total', schedule, instance, event, *args, **kwargs)
        finally:
            finished.set()
            active = previous
    cls._execute_scheduled_event = dispatch
    phases = {'_event_wait_expired':'expiry', '_programme_track_busy':'programme-busy',
              '_automatic_remote_busy':'remote-busy', '_cancel_remote_event_playback':'remote-cancel',
              '_clear_event_tones':'remote-clear-tones', '_set_automatic_remote':'remote-disable-channel',
              '_execute_event_action':'action-total'}
    def measure(fn, label):
        @wraps(fn)
        def wrapper(obj, *args, **kwargs):
            if active == threading.get_ident():
                return track(label, fn, obj, *args, **kwargs)
            return fn(obj, *args, **kwargs)
        return wrapper
    for method, label in phases.items():
        setattr(cls, method, measure(getattr(cls, method), label))
    warning = logging.Logger.warning
    @wraps(warning)
    def log(logger, msg, *args, **kwargs):
        if logger.name == 'programme' and active == threading.get_ident() and isinstance(msg, str):
            for prefix, label in (('Evento solicitado:', 'log-request'), ('Evento ejecutado:', 'log-execute')):
                if msg.startswith(prefix):
                    return track(label, warning, logger, msg, *args, **kwargs)
        return warning(logger, msg, *args, **kwargs)
    logging.Logger.warning = log


VoiceHandoffTrace.install = install
os.environ.update(QT_QPA_PLATFORM='offscreen', SRB_FIXTURE_LONG_RETURN='1', SRB_FIXTURE_HOUR_BLEND='.35',
                  SRB_HOUR_EXPECT_LEAD='.35', SRB_FIXTURE_BULLETIN='1')
sys.argv = [str(fixture), 'hora', '0']
try:
    runpy.run_path(str(fixture), run_name='__main__')
finally:
    print('PHASE-EVIDENCE '+json.dumps(dict(mode=mode, injected=injected, phases=records, samples=watch_samples), ensure_ascii=True), flush=True)
