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


if __name__ == '__main__':
    main()
