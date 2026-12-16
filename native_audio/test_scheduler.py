"""Paridad del núcleo de vencimiento de eventos (scheduler.cpp) contra la
regla Python original: casos dirigidos y fuzz determinista."""
import datetime
import random
import sys
import unittest

sys.path.insert(0, __file__.rsplit("/", 2)[0])

import native_scheduler  # noqa: E402


def at(day, h, m, s, year=2026, month=12):
    return datetime.datetime(year, month, day, h, m, s)


class DueEventsTargetedTests(unittest.TestCase):
    def check(self, events, second_key, previous=None):
        got = native_scheduler.due_events(events, second_key, previous)
        want = native_scheduler._due_events_py(
            events, second_key,
            native_scheduler._due_seconds(second_key, previous))
        self.assertEqual(got, want)
        return got

    def test_hhmm_padding_fires_on_the_second(self):
        ev = {"name": "a", "schedules": [{"time": "09:05", "days": range(7)}]}
        self.assertEqual(self.check([ev], at(7, 9, 5, 0)), [ev])
        self.assertEqual(self.check([ev], at(7, 9, 5, 1)), [])

    def test_exact_hhmmss(self):
        ev = {"name": "a", "schedules": [{"time": "09:05:30", "days": range(7)}]}
        self.assertEqual(self.check([ev], at(7, 9, 5, 30)), [ev])
        self.assertEqual(self.check([ev], at(7, 9, 5, 31)), [])

    def test_weekday_gate(self):
        ev = {"name": "a", "schedules": [{"time": "10:00", "days": [0]}]}  # lunes
        monday = at(7, 10, 0, 0)   # 2026-12-07 es lunes
        tuesday = at(8, 10, 0, 0)
        self.assertEqual(monday.weekday(), 0)
        self.assertEqual(self.check([ev], monday), [ev])
        self.assertEqual(self.check([ev], tuesday), [])

    def test_emission_dates_replace_weekdays(self):
        ev = {"name": "a", "emission_dates": ["2026-12-25"],
              "schedules": [{"time": "12:00", "days": [0]}]}
        # 2026-12-25 es viernes: los días de la regla no aplican con fechas.
        self.assertEqual(at(25, 12, 0, 0).weekday(), 4)
        self.assertEqual(self.check([ev], at(25, 12, 0, 0)), [ev])
        self.assertEqual(self.check([ev], at(28, 12, 0, 0)), [])  # lunes 28

    def test_disabled_never_fires(self):
        ev = {"name": "a", "disabled": True,
              "schedules": [{"time": "10:00", "days": range(7)}]}
        self.assertEqual(self.check([ev], at(7, 10, 0, 0)), [])

    def test_legacy_times_and_days(self):
        ev = {"name": "a", "times": ["08:00", "20:00"], "days": [2, 4]}
        wed = at(9, 8, 0, 0)  # miércoles
        self.assertEqual(wed.weekday(), 2)
        self.assertEqual(self.check([ev], wed), [ev])
        self.assertEqual(self.check([ev], at(9, 20, 0, 0)), [ev])
        self.assertEqual(self.check([ev], at(9, 12, 0, 0)), [])
        self.assertEqual(self.check([ev], at(10, 8, 0, 0)), [])  # jueves

    def test_legacy_single_time(self):
        ev = {"name": "a", "time": "07:30"}
        self.assertEqual(self.check([ev], at(7, 7, 30, 0)), [ev])

    def test_empty_time_never_fires(self):
        ev = {"name": "a"}
        self.assertEqual(self.check([ev], at(7, 0, 0, 0)), [])

    def test_immediate_catches_up_window(self):
        ev = {"name": "a", "immediate": True,
              "schedules": [{"time": "10:00:03", "days": range(7)}]}
        prev = at(7, 9, 59, 59)
        now = at(7, 10, 0, 5)
        self.assertEqual(self.check([ev], now, prev), [ev])
        # Desde dic 2026 un evento normal dentro de la ventana también sale:
        # antes se perdía en silencio (evento del receptor, 17 dic 2026).
        plain = {"name": "b", "schedules": [{"time": "10:00:03", "days": range(7)}]}
        self.assertEqual(self.check([plain], now, prev), [plain])
        # Y si coincide con el segundo actual, también.
        self.assertEqual(self.check([plain], at(7, 10, 0, 3), prev), [plain])

    def test_plain_event_caught_in_stall_fires_late(self):
        # El caso del 17 dic 2026: evento a las 00:00:01, tirón del hilo de
        # 00:00:00 a 00:00:03; debe salir tarde en vez de perderse en silencio.
        ev = {"name": "rubén lópez", "action": "Activar recepción remota",
              "schedules": [{"time": "00:00:01", "days": range(7)}]}
        prev = at(17, 0, 0, 0)
        now = at(17, 0, 0, 3)
        self.assertEqual(self.check([ev], now, prev), [ev])
        # Fuera de la ventana de 60 s sigue perdiéndose (tirones mayores).
        old_prev = at(16, 23, 58, 0)
        self.assertEqual(self.check([ev], at(17, 0, 1, 2), old_prev), [])
        # Y sin tirón sigue saliendo en su segundo exacto.
        self.assertEqual(self.check([ev], at(17, 0, 0, 1), prev), [ev])

    def test_window_crossing_midnight(self):
        ev = {"name": "a", "immediate": True,
              "schedules": [{"time": "00:00:01", "days": [4]}]}  # viernes
        prev = at(10, 23, 59, 58)   # jueves 10
        now = at(11, 0, 0, 2)       # viernes 11
        self.assertEqual(now.weekday(), 4)
        self.assertEqual(self.check([ev], now, prev), [ev])

    def test_large_gap_collapses_to_current_second(self):
        ev = {"name": "a", "immediate": True,
              "schedules": [{"time": "10:00:30", "days": range(7)}]}
        prev = at(7, 9, 58, 0)  # 150 s atrás: fuera de la ventana de 60
        now = at(7, 10, 0, 30)
        self.assertEqual(self.check([ev], now, prev), [ev])  # solo el actual
        now2 = at(7, 10, 0, 31)
        self.assertEqual(self.check([ev], now2, prev), [])

    def test_order_preserved(self):
        events = [{"name": str(i), "schedules": [{"time": "10:00", "days": range(7)}]}
                  for i in range(5)]
        got = self.check(events, at(7, 10, 0, 0))
        self.assertEqual([e["name"] for e in got], list("01234"))


@unittest.skipUnless(native_scheduler.HAS_NATIVE, "motor nativo no disponible")
class DueEventsFuzzTests(unittest.TestCase):
    def test_fuzz_parity(self):
        rng = random.Random(20261205)
        base = datetime.datetime(2026, 12, 1, 0, 0, 0)
        for trial in range(400):
            events = []
            for _ in range(rng.randrange(0, 8)):
                ev = {}
                style = rng.randrange(3)
                if style == 0 and rng.random() < 0.7:
                    ev["schedules"] = [
                        {"time": rng.choice([
                            f"{rng.randrange(24):02d}:{rng.randrange(60):02d}",
                            f"{rng.randrange(24):02d}:{rng.randrange(60):02d}:{rng.randrange(60):02d}",
                            "", "9:05", "25:99"]),
                         "days": sorted(rng.sample(range(7), rng.randrange(1, 8)))}
                        for _ in range(rng.randrange(1, 4))]
                elif style == 1:
                    ev["times"] = [f"{rng.randrange(24):02d}:{rng.randrange(60):02d}"
                                   for _ in range(rng.randrange(1, 3))]
                    ev["days"] = sorted(rng.sample(range(7), rng.randrange(1, 8)))
                else:
                    ev["time"] = f"{rng.randrange(24):02d}:{rng.randrange(60):02d}"
                if rng.random() < 0.3:
                    day = base + datetime.timedelta(days=rng.randrange(0, 40))
                    ev["emission_dates"] = [day.date().isoformat()]
                if rng.random() < 0.2:
                    ev["disabled"] = True
                if rng.random() < 0.4:
                    ev["immediate"] = True
                events.append(ev)
            second_key = base + datetime.timedelta(
                days=rng.randrange(0, 40), hours=rng.randrange(24),
                minutes=rng.randrange(60), seconds=rng.randrange(60))
            gap = rng.choice([None, 1, 2, 5, 30, 60, 61, 300])
            previous = (second_key - datetime.timedelta(seconds=gap)
                        if gap is not None else None)
            got = native_scheduler.due_events(events, second_key, previous)
            want = native_scheduler._due_events_py(
                events, second_key,
                native_scheduler._due_seconds(second_key, previous))
            self.assertEqual([id(e) for e in got], [id(e) for e in want],
                             f"trial {trial}: {events} {second_key} {previous}")


class PriorityOrderTests(unittest.TestCase):
    def names(self, events):
        return [e["name"] for e in native_scheduler.order_by_priority(events)]

    def test_alta_primero_y_estable(self):
        evs = [{"name": "b1"}, {"name": "A1", "priority": "Alta"}, {"name": "b2", "priority": "Baja"},
               {"name": "A2", "priority": "alta"}, {"name": "b3"}]
        self.assertEqual(self.names(evs), ["A1", "A2", "b1", "b2", "b3"])

    def test_sin_altas_no_cambia(self):
        evs = [{"name": "x"}, {"name": "y"}, {"name": "z"}]
        self.assertEqual(self.names(evs), ["x", "y", "z"])

    def test_vacio_y_uno(self):
        self.assertEqual(native_scheduler.order_by_priority([]), [])
        self.assertEqual(self.names([{"name": "u", "priority": "Alta"}]), ["u"])

    def test_prioridad_desconocida_es_baja(self):
        self.assertEqual(native_scheduler.event_priority({"priority": "otra"}), 0)
        self.assertEqual(native_scheduler.event_priority({}), 0)


if __name__ == "__main__":
    unittest.main()


class RulesMatchTests(unittest.TestCase):
    def check(self, rules, h, m, w, default=(29, 59)):
        got = native_scheduler.rules_match(rules, h, m, w, default)
        want = native_scheduler._rules_match_py(rules, h, m, w, default)
        self.assertEqual(got, want)
        return got

    def test_schedules_pair(self):
        rules = [{"enabled": True, "days": [0, 1, 2], "schedules": [[9, 30], [12, 0]]}]
        self.assertEqual(len(self.check(rules, 9, 30, 1)), 1)
        self.assertEqual(self.check(rules, 9, 31, 1), [])
        self.assertEqual(self.check(rules, 9, 30, 3), [])  # día no cubierto

    def test_hours_minutes_default(self):
        rules = [{"enabled": True, "days": range(7), "hours": [12]}]
        self.assertEqual(len(self.check(rules, 12, 29, 0)), 1)
        self.assertEqual(len(self.check(rules, 12, 59, 6)), 1)
        self.assertEqual(self.check(rules, 12, 30, 0), [])
        self.assertEqual(self.check(rules, 13, 29, 0), [])

    def test_explicit_minutes(self):
        rules = [{"enabled": True, "days": range(7), "hours": [8], "minutes": [15]}]
        self.assertEqual(len(self.check(rules, 8, 15, 2)), 1)
        self.assertEqual(self.check(rules, 8, 29, 2), [])

    def test_disabled_skipped(self):
        rules = [{"enabled": False, "days": range(7), "schedules": [[9, 30]]}]
        self.assertEqual(self.check(rules, 9, 30, 0), [])

    def test_empty_schedules_matches_nothing(self):
        rules = [{"enabled": True, "days": range(7), "schedules": []}]
        self.assertEqual(self.check(rules, 9, 30, 0), [])

    def test_schedules_key_wins_over_hours(self):
        rules = [{"enabled": True, "days": range(7), "schedules": [[10, 0]],
                  "hours": [9], "minutes": [30]}]
        self.assertEqual(self.check(rules, 9, 30, 0), [])
        self.assertEqual(len(self.check(rules, 10, 0, 0)), 1)

    def test_time_announcement_default_range60(self):
        rules = [{"days": range(7), "hours": [14]}]
        # Con el por defecto del anuncio horario, todo minuto vale.
        self.assertEqual(len(self.check(rules, 14, 7, 3, default=range(60))), 1)

    def test_float_equality_like_python(self):
        rules = [{"days": range(7), "schedules": [[9.0, 30]]}]
        self.assertEqual(len(self.check(rules, 9, 30, 0)), 1)
        rules2 = [{"days": range(7), "hours": [9.5]}]
        self.assertEqual(self.check(rules2, 9, 29, 0), [])

    def test_fuzz_parity(self):
        rng = random.Random(777)
        for trial in range(400):
            rules = []
            for _ in range(rng.randrange(0, 6)):
                rule = {}
                if rng.random() < 0.8:
                    rule["enabled"] = rng.random() < 0.8
                rule["days"] = sorted(rng.sample(range(7), rng.randrange(0, 8)))
                if rng.random() < 0.5:
                    rule["schedules"] = [[rng.randrange(24), rng.randrange(60)]
                                         for _ in range(rng.randrange(0, 4))]
                else:
                    if rng.random() < 0.8:
                        rule["hours"] = [rng.randrange(24) for _ in range(rng.randrange(0, 3))]
                    if rng.random() < 0.6:
                        rule["minutes"] = [rng.randrange(60) for _ in range(rng.randrange(0, 3))]
                rules.append(rule)
            h, m, w = rng.randrange(24), rng.randrange(60), rng.randrange(7)
            default = rng.choice([(29, 59), range(60)])
            self.assertEqual(native_scheduler.rules_match(rules, h, m, w, default),
                             native_scheduler._rules_match_py(rules, h, m, w, default),
                             f"trial {trial}: {rules} {h}:{m} w{w}")
