"""Reenvio nativo bus -> reproduccion (fase c1): el hilo C++ mueve bloques
de una NativeBusQueue a una NativePlaybackQueue con el mismo comportamiento
que put_nowait (descarta y cuenta overflow si no cabe)."""
import os
import sys
import time

import numpy as np
import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import native_mixer
from native_mixer import NativeBusQueue, NativePipe, NativePlaybackQueue

FRAMES = 8

pytestmark = pytest.mark.skipif(native_mixer._lib is None, reason="sin libreria nativa")


def _block(value):
    return np.full((FRAMES, 2), value, dtype=np.float32)


def _render(pb, frames):
    out = np.zeros((frames, 2), dtype=np.float32)
    got = pb.render(out)
    return out[:got]


@pytest.fixture
def pipe_parts():
    bus = NativeBusQueue(native_mixer._lib, FRAMES, 4)
    pb = NativePlaybackQueue(64)
    pipe = NativePipe(bus, pb)
    yield bus, pb, pipe
    pipe.close()
    bus.close()
    del pb


def test_pipe_forwards_blocks_in_order(pipe_parts):
    bus, pb, pipe = pipe_parts
    for i in range(1, 4):
        bus.push_latest(_block(float(i)))
    time.sleep(0.3)
    out = _render(pb, 3 * FRAMES)
    assert len(out) == 3 * FRAMES
    for i in range(1, 4):
        np.testing.assert_array_equal(
            out[(i - 1) * FRAMES:i * FRAMES], _block(float(i)))
    assert pipe.take_overflow() == 0


def test_pipe_drops_when_playback_full_and_counts():
    bus = NativeBusQueue(native_mixer._lib, FRAMES, 4)
    pb = NativePlaybackQueue(1)  # cabe 1 bloque
    pipe = NativePipe(bus, pb)
    try:
        for i in range(1, 5):
            bus.push_latest(_block(float(i)))
        time.sleep(0.5)
        overflow = pipe.take_overflow()
        kept = _render(pb, 4 * FRAMES)
        assert len(kept) + overflow * FRAMES <= 4 * FRAMES
        assert overflow >= 2
    finally:
        pipe.close()
        bus.close()


def test_pipe_destroy_with_blocked_take_does_not_hang():
    bus = NativeBusQueue(native_mixer._lib, FRAMES, 4)
    pb = NativePlaybackQueue(64)
    pipe = NativePipe(bus, pb)
    time.sleep(0.05)  # el hilo esta bloqueado en take
    started = time.monotonic()
    pipe.close()
    assert time.monotonic() - started < 1.0
    bus.close()


def test_pipe_rejects_foreign_objects():
    bus = NativeBusQueue(native_mixer._lib, FRAMES, 4)
    try:
        with pytest.raises(RuntimeError):
            NativePipe(bus, bus)
        with pytest.raises(RuntimeError):
            NativePipe(object(), object())
    finally:
        bus.close()
