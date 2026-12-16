"""File-only adapter for the same C++ processor, with no app/encoder imports."""
import ctypes
from pathlib import Path
import wave

import numpy as np

# threshold dB, ratio, attack ms, release ms; makeup read from controls.
_DANCE = ((-14,4,15,120),(-16,2.5,5,80),(-18,2,1,60),(-20,2,.5,50))
SHAPES = {'Dance': (_DANCE,1.5,-.5)}


def _prepare_library(library):
    lib = library if isinstance(library, ctypes.CDLL) else ctypes.CDLL(str(Path(library).resolve(strict=True)))
    ptr, integer, double = ctypes.c_void_p, ctypes.c_int, ctypes.c_double
    for name, result, args in (
        ('create', ptr, [integer]), ('destroy', None, [ptr]),
        ('set_band', None, [ptr, integer]+[double]*5),
        ('set_drive', None, [ptr, double]), ('set_output_gain_db', None, [ptr,double]),
        ('set_limiter_enabled', None, [ptr,integer]), ('set_limiter_ceiling_db', None, [ptr,double]),
        ('process', None, [ptr]*3+[integer]),
    ):
        f = getattr(lib, 'srb_mb_' + name)
        f.argtypes, f.restype = args, result
    return lib


class BlockProcessor:
    """A fresh, per-playback processor; input blocks are never modified."""
    def __init__(self, library, rate, settings):
        self.lib = _prepare_library(library)
        self.handle = self.lib.srb_mb_create(rate)
        if not self.handle:
            raise RuntimeError('No se pudo iniciar el motor nativo.')
        try:
            self.update_settings(settings)
        except Exception:
            self.close()
            raise

    def update_settings(self, settings):
        # Owner calls this between blocks, never alongside process() or close().
        shape, drive, ceiling = SHAPES[settings['shape']]
        for i, params in enumerate(shape):
            self.lib.srb_mb_set_band(self.handle, i, *params, settings['bands'][i])
        self.lib.srb_mb_set_drive(self.handle, drive)
        self.lib.srb_mb_set_output_gain_db(self.handle, settings['gain'])
        self.lib.srb_mb_set_limiter_enabled(self.handle, settings['protect'])
        self.lib.srb_mb_set_limiter_ceiling_db(self.handle, settings.get('ceiling_db', ceiling))

    def process(self, frames):
        x = np.ascontiguousarray(frames, dtype=np.float32)
        if x.ndim != 2 or x.shape[1] != 2 or not self.handle:
            raise ValueError('El motor necesita un bloque estéreo y una sesión activa.')
        y = np.empty_like(x)
        if len(x):
            self.lib.srb_mb_process(self.handle, x.ctypes.data, y.ctypes.data, len(x))
            if not np.isfinite(y).all():
                raise ValueError('El motor devolvió valores no válidos.')
        return y

    def close(self):
        if self.handle:
            self.lib.srb_mb_destroy(self.handle)
            self.handle = None


def render(library, source, target, settings):
    """Process bounded PCM16 mono/stereo to a new PCM16 stereo WAV. No playback."""
    target = Path(target)
    if target.suffix.lower() != '.wav':
        raise ValueError('El archivo de salida debe ser WAV.')
    created = False
    try:
        with wave.open(str(source), 'rb') as reader:
            rate, channels = reader.getframerate(), reader.getnchannels()
            if reader.getsampwidth() != 2 or channels not in (1,2) or rate not in (44100,48000):
                raise ValueError('Usa un WAV PCM de 16 bits, mono o estéreo, a 44,1 o 48 kHz.')
            if not 0 < reader.getnframes() <= 120 * rate:
                raise ValueError('La prueba admite fragmentos de hasta dos minutos.')
            processor = BlockProcessor(library, rate, settings)
            count = 0
            try:
                with target.open('xb') as raw:
                    created = True
                    with wave.open(raw, 'wb') as writer:
                        writer.setparams((2, 2, rate, 0, 'NONE', 'not compressed'))
                        while pcm := reader.readframes(1024):
                            x = np.frombuffer(pcm, dtype='<i2').reshape(-1, channels).astype(np.float32)/32768
                            if channels == 1:
                                x = np.repeat(x, 2, axis=1)
                            y = processor.process(x)
                            count += int(np.count_nonzero(np.abs(y) > 1))
                            writer.writeframesraw((np.clip(y, -1, 1).astype(np.float64)*32767).astype('<i2').tobytes())
            finally:
                processor.close()
    except Exception:
        if created:
            target.unlink(missing_ok=True)
        raise
    return count
