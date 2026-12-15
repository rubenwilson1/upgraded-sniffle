"""Windows-only packaging check using a local, purpose-built gain DLL."""
from pathlib import Path
import struct
import subprocess
import sys

import numpy as np

import native_vst
from vst_bridge import VSTBridge, bridge_path


def pe_machine(path):
    data = path.read_bytes()
    offset = struct.unpack_from('<I', data, 60)[0]
    if data[offset:offset + 4] != b'PE\0\0':
        raise ValueError(f'Not a PE file: {path.name}')
    return struct.unpack_from('<H', data, offset + 4)[0]


def main():
    if sys.platform != 'win32' or not getattr(sys, 'frozen', False):
        raise SystemExit('Run the frozen diagnostic on the Windows CI runner')
    app = Path(sys.executable).resolve().parent
    executable = Path(bridge_path(str(app), 32))
    fixture = Path(sys.argv[1]).resolve()
    if (pe_machine(Path(sys.executable)) != 0x8664 or pe_machine(executable) != 0x14C
            or pe_machine(fixture) != 0x14C or not native_vst.HAS_NATIVE):
        raise RuntimeError('Expected x64 frozen/native parent with x86 bridge and fixture')
    boot = subprocess.run([str(executable), '--startup-selftest'], capture_output=True, check=True, timeout=10)
    if boot.stdout.strip() != b'VST host ready (x86)':
        raise RuntimeError(f'Unexpected startup message: {boot.stdout!r}')
    print(f'Frozen parent x64, packaged x86 child startup: {boot.stdout.strip()!r}', flush=True)
    audio = np.tile(np.array([[.125, -.25]], dtype=np.float32), (512, 1))
    bridge = VSTBridge(str(executable), str(fixture), rate=44100, timeout=2.0)
    try:
        bridge.start()
        if bridge._nb is None:
            raise RuntimeError('Native subprocess transport did not start')
        for block in range(8):
            actual = bridge.process_block(audio)
            if not np.array_equal(actual, audio * .5):
                raise RuntimeError(f'Block {block}: incorrect gain or bypass: {bridge.last_error}; {bridge.stderr_tail}')
        print('Synthetic VST2 x86 via real frozen parent transport: 8/8 exact stereo PCM blocks, gain 0.5', flush=True)
    finally:
        bridge.close()
        if bridge.process is not None:
            bridge.process.wait(timeout=5)
    real = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
    if real is None:
        return
    if pe_machine(real) != 0x14C:
        raise RuntimeError('The real plugin under test must be x86')
    rate, frames, blocks = 44100, 512, 40
    t = np.arange(frames * blocks, dtype=np.float64) / rate
    tone = np.stack((.05 * np.sin(2 * np.pi * 440 * t),
                     .05 * np.sin(2 * np.pi * 554 * t)), axis=1).astype(np.float32)
    def run_pass():
        probe = VSTBridge(str(executable), str(real), rate=rate, timeout=10.0)
        try:
            probe.start()
            if probe._nb is None:
                raise RuntimeError('Native subprocess transport did not start for the real plugin')
            out = [probe.process_block(tone[i:i + frames]).copy()
                   for i in range(0, len(tone), frames)]
            return np.concatenate(out)
        finally:
            probe.close()
            if probe.process is not None:
                probe.process.wait(timeout=5)
    first = run_pass()
    second = run_pass()
    rms_in = float(np.sqrt(np.mean(tone ** 2)))
    rms_out = float(np.sqrt(np.mean(first ** 2)))
    print('REAL x86 plugin via frozen parent: pass1 ok, pass2 ok, '
          f'rms_in={rms_in:.6f} rms_out={rms_out:.6f} '
          f'bypass={bool(np.array_equal(first, tone))} '
          f'deterministic={bool(np.array_equal(first, second))}', flush=True)


if __name__ == '__main__':
    main()
