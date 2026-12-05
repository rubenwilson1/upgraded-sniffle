"""Pruebas de la fachada de sesión C++ (FASE 5a).

- Configuración: carga/guardado atómico en disco y paridad byte a byte con
  json de Python sobre radio_config.json real.
- Parrilla: los índices que vencen coinciden con native_scheduler (C++ y
  Python) evento a evento, con fuzz sobre horarios, días y fechas.
"""
import datetime
import json
import os
import random
import tempfile
import unittest

import native_json
import native_scheduler
import native_session

if not native_session.HAS_NATIVE:
    raise unittest.SkipTest("srb_audio sin fachada de sesión")

def _base_second():
    return datetime.datetime(2026, 12, 5, 12, 0, 0)


def _due_indices_ref(events, second_key, previous_second=None):
    """Referencia pura en Python con la semántica exacta de _flatten:
    reglas explícitas sin days nunca casan; reglas sintetizadas heredan
    days del evento o los 7 días por defecto."""
    due_seconds = native_scheduler._due_seconds(second_key, previous_second)
    out = []
    for i, ev in enumerate(events):
        if ev.get("disabled", False):
            continue
        stamps = due_seconds if ev.get("immediate") else [second_key]
        em = ev.get("emission_dates")
        fired = False
        for st in stamps:
            if fired:
                break
            sched = ev.get("schedules", [
                {"time": v, "days": ev.get("days", range(7))}
                for v in ev.get("times", [ev.get("time", "")])])
            for rule in sched:
                t = rule.get("time", "")
                m = (native_scheduler._TIME_RE.match(t)
                     if isinstance(t, str) else None)
                if not m:
                    continue
                hh, mm = int(m.group(1)), int(m.group(2))
                ss = int(m.group(3)) if m.group(3) else 0
                if (st.hour, st.minute, st.second) != (hh, mm, ss):
                    continue
                if em:
                    ok = st.date().isoformat() in em
                else:
                    ok = st.weekday() in rule.get("days", ())
                if ok:
                    fired = True
                    break
        if fired:
            out.append(i)
    return out


class TestSessionConfig(unittest.TestCase):
    def test_set_get_roundtrip(self):
        cfg = {"name": "Radio", "port": 8080, "volume": 0.75, "on": True,
               "list": [1, "dos", None], "nested": {"a": [1.5, -2]}}
        with native_session.NativeSession() as s:
            s.config = cfg
            self.assertEqual(s.config, cfg)

    def test_save_and_load_file(self):
        cfg = {"unicode": "Español ñ áéí", "n": 42, "x": 3.25}
        with native_session.NativeSession() as s:
            s.config = cfg
            with tempfile.TemporaryDirectory() as td:
                path = os.path.join(td, "radio_config.json")
                s.config_save(path)
                with open(path, "rb") as f:
                    raw = f.read().decode("utf-8")
                self.assertEqual(raw, json.dumps(cfg, ensure_ascii=False, indent=4))
                self.assertFalse(os.path.exists(path + ".tmp"))
                with native_session.NativeSession() as s2:
                    s2.config_load(path)
                    self.assertEqual(s2.config, cfg)

    def test_realistic_config_roundtrip(self):
        cfg = {
            "encoder": {"host": "icecast.example.com", "port": 8000,
                        "mount": "/radio", "bitrate": 128, "enabled": True},
            "pisadores": [{"file": "C:\\audio\\cuna.mp3", "gain": -3.5}],
            "folders": {"música": ["C:\\Música", "D:\\Reserva ñ"]},
            "update_channel": "dev", "development_updates": True,
            "last_window": {"x": -1, "y": 20, "w": 1024.0, "h": 768},
            "empty": [], "nothing": None,
        }
        with native_session.NativeSession() as s, tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "radio_config.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=4)
            s.config_load(path)
            self.assertEqual(s.config, cfg)
            out = os.path.join(td, "out.json")
            s.config_save(out)
            with open(out, "rb") as f:
                raw = f.read().decode("utf-8")
            self.assertEqual(raw, json.dumps(cfg, ensure_ascii=False, indent=4))

    def test_invalid_json_raises(self):
        with native_session.NativeSession() as s:
            with self.assertRaises(ValueError):
                s.config_load("/no/existe/archivo.json")
            raw = b'{"roto": '
            import ctypes
            err = ctypes.create_string_buffer(128)
            rc = native_session._lib.srb_session_config_set_json(
                s._h, raw, len(raw), err, len(err))
            self.assertEqual(rc, 0)


class TestSessionEvents(unittest.TestCase):
    def test_events_roundtrip(self):
        evs = [{"time": "19:00", "days": [0, 1, 2]},
               {"times": ["08:00", "12:30"], "emission_dates": ["2026-12-05"]}]
        with native_session.NativeSession() as s:
            s.events = evs
            self.assertEqual(s.events, evs)

    def test_events_due_matches_scheduler(self):
        cases = [
            [{"time": "12:00:00"}],
            [{"time": "12:00", "days": [5]}],  # 5-dic-2026 es sábado (5)
            [{"times": ["11:59", "12:00", "12:01"], "days": [0, 5]}],
            [{"schedules": [{"time": "12:00:00", "days": [5]}]}],
            [{"time": "12:00:00", "disabled": True}],
            [{"time": "12:00:00", "immediate": True}],
            [{"time": "12:00:00", "emission_dates": ["2026-12-05"]}],
            [{"time": "12:00:00", "emission_dates": ["2026-12-06"]}],
            [{"schedules": [{"time": "12:00:00"}]}],  # sin days: nunca
        ]
        with native_session.NativeSession() as s:
            for evs in cases:
                s.events = evs
                for prev in (None, _base_second() - datetime.timedelta(seconds=30)):
                    got = s.events_due(_base_second(), prev)
                    expected = _due_indices_ref(evs, _base_second(), prev)
                    self.assertEqual(got, expected, (evs, prev))

    def test_events_due_fuzz(self):
        rng = random.Random(20261205)
        for _ in range(400):
            evs = []
            for _ in range(rng.randrange(0, 7)):
                ev = {}
                style = rng.randrange(4)
                if style == 0:
                    ev["time"] = f"{rng.randrange(24):02d}:{rng.randrange(60):02d}"
                elif style == 1:
                    ev["times"] = [f"{rng.randrange(24):02d}:{rng.randrange(60):02d}"
                                   f":{rng.randrange(60):02d}"
                                   for _ in range(rng.randrange(1, 4))]
                elif style == 2:
                    ev["schedules"] = [
                        {"time": f"{rng.randrange(24):02d}:{rng.randrange(60):02d}",
                         "days": sorted(rng.sample(range(7), rng.randrange(0, 8)))}
                        for _ in range(rng.randrange(0, 4))]
                else:
                    ev["time"] = f"{rng.randrange(24):02d}:{rng.randrange(60):02d}"
                if rng.random() < 0.4:
                    ev["days"] = sorted(rng.sample(range(7), rng.randrange(0, 8)))
                if rng.random() < 0.2:
                    ev["disabled"] = True
                if rng.random() < 0.2:
                    ev["immediate"] = True
                if rng.random() < 0.3:
                    ev["emission_dates"] = [
                        f"2026-12-{rng.randrange(1, 29):02d}"
                        for _ in range(rng.randrange(1, 3))]
                evs.append(ev)
            second = _base_second() + datetime.timedelta(
                seconds=rng.randrange(0, 86400))
            prev = second - datetime.timedelta(
                seconds=rng.choice([1, 2, 17, 60, 61]))
            with native_session.NativeSession() as s:
                s.events = evs
                got = s.events_due(second, prev)
            expected = _due_indices_ref(evs, second, prev)
            self.assertEqual(got, expected, (evs, second, prev))


if __name__ == "__main__":
    unittest.main()
