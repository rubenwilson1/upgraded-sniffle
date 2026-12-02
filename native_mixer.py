"""Optional native mixer; NumPy remains the fallback."""
import ctypes
import os
import sys
from pathlib import Path
import numpy as np

_lib = None
if os.environ.get("SRB_NATIVE_AUDIO", "1") != "0":
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    name = "srb_audio.dll" if sys.platform == "win32" else "libsrb_audio.dylib" if sys.platform == "darwin" else "libsrb_audio.so"
    for path in (root / name, root / "native_audio" / name):
        try:
            lib = ctypes.CDLL(str(path))
            lib.srb_audio_abi.restype = ctypes.c_int
            if lib.srb_audio_abi() != 1:
                continue
            ptr = ctypes.POINTER(ctypes.c_float)
            lib.srb_mix_add.argtypes = [ptr, ptr, ctypes.c_size_t, ctypes.c_float]
            lib.srb_mix_add.restype = None
            lib.srb_mix_envelope.argtypes = [ptr, ptr, ptr, ctypes.c_size_t]
            lib.srb_mix_envelope.restype = None
            _lib = lib
            break
        except (OSError, AttributeError):
            continue

def mix_add(dst, src, gain):
    """Return True only if the native kernel handled this block."""
    if _lib is None or dst.shape != src.shape or dst.ndim != 2 or dst.shape[1] != 2:
        return False
    if not all(a.dtype == np.float32 and a.flags.c_contiguous and a.flags.aligned for a in (dst, src)) or not dst.flags.writeable:
        return False
    ptr = ctypes.POINTER(ctypes.c_float)
    if np.isscalar(gain):
        _lib.srb_mix_add(dst.ctypes.data_as(ptr), src.ctypes.data_as(ptr), len(dst), float(gain))
        return True
    if isinstance(gain, np.ndarray) and gain.shape == (len(dst), 1) and gain.dtype == np.float32 and gain.flags.c_contiguous and gain.flags.aligned:
        _lib.srb_mix_envelope(dst.ctypes.data_as(ptr), src.ctypes.data_as(ptr), gain.ctypes.data_as(ptr), len(dst))
        return True
    return False
