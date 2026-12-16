"""AGC en tiempo real por bloques para las salidas de Broadcaster.

Etapa opcional anterior al Procesor: lleva el nivel del programa hacia un
objetivo con realce y recorte limitados, puerta de silencio (no sube ruido
en las pausas) y techo de pico. Una sola configuracion, como el Procesor.
"""
import json
import math
from pathlib import Path

import numpy as np

AGC_START = {'enabled': False, 'target_db': -18.0, 'max_boost_db': 12.0}

TARGET_MIN, TARGET_MAX = -30.0, -6.0
BOOST_MIN, BOOST_MAX = 0.0, 24.0
_MAX_CUT_DB = 24.0
_GATE_DB = -60.0          # por debajo se considera pausa: no se realza
_CEILING_DB = -1.0        # techo de pico tras aplicar la ganancia
_ATTACK_S = 2.0           # subida lenta del nivel
_RELEASE_S = 0.4          # bajada mas rapida para controlar picos de nivel
_GAIN_SMOOTH_S = 0.05     # rampa de la ganancia dentro del bloque


def read_agc_settings(store):
    try:
        saved = json.loads(Path(store).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return dict(AGC_START)
    if (not isinstance(saved, dict) or set(saved) != {'enabled', 'target_db', 'max_boost_db'}
            or type(saved['enabled']) is not bool
            or not (type(saved['target_db']) in (int, float)
                    and TARGET_MIN <= saved['target_db'] <= TARGET_MAX)
            or not (type(saved['max_boost_db']) in (int, float)
                    and BOOST_MIN <= saved['max_boost_db'] <= BOOST_MAX)):
        raise ValueError('Los ajustes de AGC no son válidos.')
    return dict(saved)


class AgcProcessor:
    """Nivelacion lenta de programa con estado propio por ruta."""

    def __init__(self, rate, settings):
        if rate <= 0:
            raise ValueError('Frecuencia de muestreo no válida.')
        self.rate = rate
        self.target_db = float(settings['target_db'])
        self.max_boost_db = float(settings['max_boost_db'])
        self._level_db = _GATE_DB
        self._gain_db = 0.0

    def update_settings(self, settings):
        self.target_db = float(settings['target_db'])
        self.max_boost_db = float(settings['max_boost_db'])

    def process(self, frames):
        x = np.ascontiguousarray(frames, dtype=np.float32)
        if x.ndim != 2 or x.shape[1] != 2 or len(x) == 0:
            return x
        peak = float(np.max(np.abs(x)))
        if not math.isfinite(peak):
            return x
        rms = float(np.sqrt(np.mean(x * x)))
        level_db = 20.0 * math.log10(max(rms, 1e-9))
        # Seguidor de nivel: sube despacio, baja deprisa.
        coef = math.exp(-len(x) / (self.rate * (_ATTACK_S if level_db > self._level_db else _RELEASE_S)))
        self._level_db = level_db + (self._level_db - level_db) * coef
        if level_db < _GATE_DB:
            desired_db = 0.0  # pausa: no realzar ruido de fondo
        else:
            desired_db = min(max(self.target_db - self._level_db, -_MAX_CUT_DB), self.max_boost_db)
        # Techo de pico: la ganancia no debe llevar los picos por encima del techo.
        peak_gain_cap = (_CEILING_DB - 20.0 * math.log10(peak)) if peak > 1e-9 else math.inf
        desired_db = min(desired_db, peak_gain_cap)
        # Rampa suave de la ganancia dentro del bloque para evitar clics.
        n = len(x)
        smooth = math.exp(-1.0 / (self.rate * _GAIN_SMOOTH_S))
        ramp = np.power(smooth, np.arange(1, n + 1, dtype=np.float64))
        gains_db = desired_db + (self._gain_db - desired_db) * ramp
        # Do not let the attack ramp overshoot the configured peak headroom
        # when a transient follows a soft passage. Recovery stays smoothed.
        np.minimum(gains_db, peak_gain_cap, out=gains_db)
        if level_db < _GATE_DB:
            np.minimum(gains_db, 0.0, out=gains_db)
        self._gain_db = float(gains_db[-1])
        return x * np.power(10.0, gains_db / 20.0).astype(np.float32)[:, None]
