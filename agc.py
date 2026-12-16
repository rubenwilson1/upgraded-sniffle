"""AGC en tiempo real por bloques para las salidas de Broadcaster.

Etapa opcional anterior al Procesor: lleva el nivel del programa hacia un
objetivo con realce y recorte limitados, puerta de silencio (no sube ruido
en las pausas) y techo de pico. Una sola configuracion, como el Procesor.
"""
import json
import math
from pathlib import Path

import numpy as np

RESPONSE_DEFAULT = 3.0
RESPONSE_MIN, RESPONSE_MAX = 1.0, 12.0
AGC_START = {'enabled': False, 'target_db': -18.0, 'max_boost_db': 12.0, 'response_seconds': RESPONSE_DEFAULT}
AGC_LEGACY_FIELDS = {'enabled', 'target_db', 'max_boost_db'}

TARGET_MIN, TARGET_MAX = -30.0, 0.0
LEGACY_TARGET_MAX = -6.0
BOOST_MIN, BOOST_MAX = 0.0, 24.0
_MAX_CUT_DB = 24.0
_GATE_DB = -60.0          # por debajo se considera pausa: no se realza
_CEILING_DB = -1.0        # techo de pico tras aplicar la ganancia
_FALL_RATIO = 10.0 / RESPONSE_DEFAULT  # no persigue valles entre notas o compases
_GAIN_DEADBAND_DB = 1.0
_BOOST_DB_PER_S = 1.0
_CUT_DB_PER_S = 1.5
_PEAK_DECAY_DB_PER_S = 1.0
_PEAK_MARGIN_DB = 0.75
_GATE_REOPEN_DB = -57.0


def response_path(store):
    path = Path(store)
    return path.with_name(path.stem + '-respuesta.json')


def _read_options(store):
    try:
        options = json.loads(response_path(store).read_text(encoding='utf-8'))
        if isinstance(options, dict):
            return options
    except (OSError, ValueError):
        pass
    return {}


def read_agc_settings(store):
    try:
        saved = json.loads(Path(store).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return dict(AGC_START)
    if (not isinstance(saved, dict) or set(saved) != AGC_LEGACY_FIELDS
            or type(saved['enabled']) is not bool
            or not (type(saved['target_db']) in (int, float)
                    and TARGET_MIN <= saved['target_db'] <= LEGACY_TARGET_MAX)
            or not (type(saved['max_boost_db']) in (int, float)
                    and BOOST_MIN <= saved['max_boost_db'] <= BOOST_MAX)):
        raise ValueError('Los ajustes de AGC no son válidos.')
    # Older versions still read agc.json and use -6 if the new target is
    # higher. The existing response sidecar carries only the extended target.
    options = _read_options(store)
    target = options.get('target_db')
    if (saved['target_db'] == LEGACY_TARGET_MAX and type(target) in (int, float)
            and LEGACY_TARGET_MAX < target <= TARGET_MAX):
        saved['target_db'] = float(target)
    response = options.get('response_seconds')
    if not (type(response) in (int, float) and RESPONSE_MIN <= response <= RESPONSE_MAX):
        response = RESPONSE_DEFAULT
    return dict(saved, response_seconds=float(response))


class AgcProcessor:
    """Nivelacion lenta de programa con estado propio por ruta."""

    def __init__(self, rate, settings):
        if rate <= 0:
            raise ValueError('Frecuencia de muestreo no válida.')
        self.rate = rate
        self.target_db = float(settings['target_db'])
        self.max_boost_db = float(settings['max_boost_db'])
        self.response_seconds = float(settings.get('response_seconds', RESPONSE_DEFAULT))
        self._level_db = None
        self._gain_db = 0.0
        self._peak_db = -180.0
        self._gate_open = False
        self._ramp = None

    def update_settings(self, settings):
        self.target_db = float(settings['target_db'])
        self.max_boost_db = float(settings['max_boost_db'])
        self.response_seconds = float(settings.get('response_seconds', self.response_seconds))

    def process(self, frames):
        x = np.ascontiguousarray(frames, dtype=np.float32)
        if x.ndim != 2 or x.shape[1] != 2 or len(x) == 0:
            return x
        peak = float(np.max(np.abs(x)))
        if not math.isfinite(peak):
            return x
        rms = float(np.sqrt(np.mean(x * x)))
        level_db = 20.0 * math.log10(max(rms, 1e-9))
        n = len(x)
        dt = n / self.rate
        self._gate_open = level_db >= (_GATE_DB if self._gate_open else _GATE_REOPEN_DB)
        peak_db = 20.0 * math.log10(max(peak, 1e-9))
        self._peak_db = max(peak_db, self._peak_db - _PEAK_DECAY_DB_PER_S * dt)
        if self._gate_open:
            if self._level_db is None:
                self._level_db = level_db
            else:
                tau = self.response_seconds * (1.0 if level_db > self._level_db else _FALL_RATIO)
                self._level_db += (level_db - self._level_db) * -math.expm1(-dt / tau)
            target = min(max(self.target_db - self._level_db, -_MAX_CUT_DB), self.max_boost_db)
            if abs(target - self._gain_db) <= _GAIN_DEADBAND_DB and self._gain_db <= self.max_boost_db:
                target = self._gain_db
            # Keep some headroom, and hold past peaks instead of releasing the
            # gain as soon as one block of a drum beat ends.
            target = min(target, _CEILING_DB - _PEAK_MARGIN_DB - self._peak_db)
        else:
            # Freeze the programme estimate through silence; do not amplify it.
            target = 0.0
        delta = min(max(target - self._gain_db, -_CUT_DB_PER_S * dt), _BOOST_DB_PER_S * dt)
        if self._ramp is None or len(self._ramp) != n:
            self._ramp = np.arange(1, n + 1, dtype=np.float32) / n
        gains_db = self._gain_db + delta * self._ramp
        # Catch a new peak immediately if the slow programme gain would pass
        # the existing ceiling. This is separate from the normal gain ride.
        np.minimum(gains_db, _CEILING_DB - peak_db, out=gains_db)
        if not self._gate_open:
            np.minimum(gains_db, 0.0, out=gains_db)
        self._gain_db = float(gains_db[-1])
        return x * np.power(10.0, gains_db / 20.0)[:, None]
