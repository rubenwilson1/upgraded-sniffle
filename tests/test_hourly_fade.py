import ast
import logging
import textwrap
import unittest
from collections import deque
from types import SimpleNamespace


def _load():
    src = open("main_app.py", encoding="utf-8").read()
    ns = {"logging": logging}
    for node in ast.parse(src).body:
        if isinstance(node, ast.FunctionDef) and node.name == "without_fade_out":
            exec(ast.get_source_segment(src, node), ns)
        if isinstance(node, ast.ClassDef):
            for sub in node.body:
                if isinstance(sub, ast.FunctionDef) and sub.name == "_drop_hourly_fade_out_for_events":
                    exec(textwrap.dedent(ast.get_source_segment(src, sub)), ns)
    return ns["without_fade_out"], ns["_drop_hourly_fade_out_for_events"]


without_fade_out, drop = _load()


def deck(playing=True, token=7, fades=(0.0, 5.0, 3.0)):
    return SimpleNamespace(is_playing=playing, _play_token=token, fade_parameters=fades)


class HourlyFadeTests(unittest.TestCase):
    def test_pure_helper_keeps_in_and_overlap(self):
        self.assertEqual(without_fade_out((1.0, 5.0, 3.0)), (1.0, 0.0, 3.0))

    def test_fade_out_removed_when_events_queued(self):
        d = deck()
        me = SimpleNamespace(_pending_scheduled_events=deque([{"name": "x"}]), _automatic_time_playback=(d, 7))
        self.assertTrue(drop(me))
        self.assertEqual(d.fade_parameters, (0.0, 0.0, 3.0))

    def test_untouched_without_events(self):
        d = deck()
        me = SimpleNamespace(_pending_scheduled_events=deque(), _automatic_time_playback=(d, 7))
        self.assertFalse(drop(me))
        self.assertEqual(d.fade_parameters, (0.0, 5.0, 3.0))

    def test_untouched_if_not_the_locution_deck(self):
        d = deck(token=8)
        me = SimpleNamespace(_pending_scheduled_events=deque([1]), _automatic_time_playback=(d, 7))
        self.assertFalse(drop(me))
        d2 = deck(playing=False)
        me2 = SimpleNamespace(_pending_scheduled_events=deque([1]), _automatic_time_playback=(d2, 7))
        self.assertFalse(drop(me2))
        me3 = SimpleNamespace(_pending_scheduled_events=deque([1]), _automatic_time_playback=None)
        self.assertFalse(drop(me3))

    def test_wired_into_queue_and_announcement(self):
        src = open("main_app.py", encoding="utf-8").read()
        self.assertIn("self._pending_scheduled_events.append(ev)\n        self._drop_hourly_fade_out_for_events()", src)
        self.assertIn("self._automatic_time_playback = (deck, deck._play_token)\n            self._drop_hourly_fade_out_for_events()", src)


if __name__ == "__main__":
    unittest.main()


class EventMarksTests(unittest.TestCase):
    def test_marks_log_three_points_with_elapsed(self):
        import time as _t
        src = open("main_app.py", encoding="utf-8").read()
        ns = {"time": _t}
        for node in ast.parse(src).body:
            if isinstance(node, ast.FunctionDef) and node.name == "event_start_marks":
                exec(ast.get_source_segment(src, node), ns)
        lines = []
        log = SimpleNamespace(warning=lambda fmt, *a: lines.append(fmt % a))
        m = ns["event_start_marks"]("informativo", log)
        m["called"](); m["opened"](); m["started"]()
        self.assertEqual(len(lines), 3)
        self.assertIn("reproducción pedida +", lines[0])
        self.assertIn("archivo abierto +", lines[1])
        self.assertIn("primer audio sonando +", lines[2])

    def test_report_exact_file_only_after_first_audio_and_never_log_url(self):
        from datetime import datetime
        from pathlib import Path
        import time
        src = Path('main_app.py').read_text(encoding='utf-8')
        node = next(n for n in ast.parse(src).body if isinstance(n,ast.FunctionDef) and n.name=='event_start_marks')
        env = dict(time=time)
        exec(ast.get_source_segment(src,node),env)
        rows=[]
        logger=SimpleNamespace(warning=lambda msg,*args: rows.append(msg % args))
        for hour, file in ((4,r'C:\radio\parte1.mp3'),(5,r'C:\radio\parte2.mp3')):
            marks=env['event_start_marks']('jimi',logger,file,datetime(2026,12,25,hour),'show1')
            marks['called'](); marks['opened']()
            assert not any(' archivo=' in row for row in rows[-2:])
            marks['started']()
            self.assertIn(f'archivo={file!r}',rows[-1])
            self.assertIn(f'pase_enlatado=2026-12-25T0{hour}:00:00',rows[-1])
            self.assertIn("programa_id='show1'",rows[-1])
        for uri in ('stream+https://user:secret@fixture.test/audio?token=test','https://fixture.test/internal?token=test'):
            env['event_start_marks']('retransmisión',logger,uri)['started']()
            self.assertIn('[flujo en directo]',rows[-1])
            self.assertNotIn('fixture.test',rows[-1])
            self.assertNotIn('token',rows[-1])

    def test_wired(self):
        src = open("main_app.py", encoding="utf-8").read()
        self.assertIn("on_opened=marks[\"opened\"], on_started=marks[\"started\"]", src)
        self.assertIn("on_opened=None", open("player.py", encoding="utf-8").read())
