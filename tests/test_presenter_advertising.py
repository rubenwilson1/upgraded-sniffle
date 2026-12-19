from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from advertising_notice import available_spot, final_scheduled_break
import presentador
from publicidad_runtime import AdvertisingRuntime


class PresenterAdvertising(unittest.TestCase):
    def rule(self, source=None):
        profile = {'pause_call_minutes': [25, 55]}
        if source:
            profile['pause_source'] = source
        return presentador.normalize_rule({'name': 'Voz', 'schedules': [
            {'days': [0], 'start': '12:00', 'end': '15:00', 'profile': profile}]})

    def test_old_clocks_keep_minutes_new_mode_keeps_intro_only(self):
        now = datetime(2026, 12, 14, 12)
        later = now.replace(minute=23)
        for source, events in ((None, ['pause_call']), ('bad-value', ['pause_call']), ('advertising', [])):
            rule = self.rule(source)
            slot = rule['schedules'][0]
            state = presentador.new_state()
            presentador.clock_events([rule], now.replace(hour=11, minute=59), state)
            self.assertIn('shift_intro', [kind for _, kind in presentador.clock_events([rule], now, state)])
            self.assertEqual([25, 55], slot['profile']['pause_call_minutes'])
            self.assertEqual(events, [kind for _, kind in presentador.clock_events([rule], later, state)])

    def test_final_pass_crosses_midnight_and_skips_exclusions_and_empty_library(self):
        with TemporaryDirectory() as root:
            spot = Path(root)/'cuna.wav'
            now = datetime(2026, 12, 14, 23, 57)
            slot = dict(days=[0], start='18:00', end='00:50')
            future = datetime(2026, 12, 15, 0, 30)
            config = {'times': [dict(name='Más tarde', days='2', time='00:30:00')],
                      'spots': [dict(path=str(spot), kind='file', scheduled_slots={'days':[1], 'hours':[0], 'minutes':[30]})]}
            self.assertFalse(available_spot(config, future, future))
            self.assertTrue(final_scheduled_break(config, slot, now, now))
            spot.touch()
            self.assertTrue(available_spot(config, future, future))
            self.assertFalse(final_scheduled_break(config, slot, now, now))
            config['block'] = dict(exclusions=dict(dates=['2026-12-15']))
            self.assertTrue(final_scheduled_break(config, slot, now, now))

    def test_completion_requires_actual_pcm_and_never_runs_on_abort(self):
        now = datetime(2026, 12, 14, 12)
        elapsed = [0.0]
        played, completions = [], []
        def play(path):
            played.append(path)
            return len(played)
        runtime = AdvertisingRuntime(play, lambda _: None, lambda: elapsed[0],
                                     completed=lambda state, block, _: completions.append((state, block)))
        schedule = dict(name='bloque', _publicidad=True)
        block = dict(name='bloque', sequence=[('jingle','open'),('cuña','spot')], close_at='00:01', closing=['finish'])
        def start():
            runtime.offer(schedule, block)
            self.assertTrue(runtime.trigger('Reproducir publicidad', now, hourly_voice=False, exclusions={}))
            return runtime.current[0]
        runtime.started(start(), elapsed[0]); runtime.abort()
        self.assertFalse(completions)
        token = start()
        runtime.finished(token, now)  # Failed files submit no PCM.
        runtime.finished(token+1, now)
        self.assertFalse(completions)
        token = start()
        runtime.started(token, elapsed[0]); runtime.finished(token, now)
        runtime.started(token+1, elapsed[0]); runtime.finished(token+1, now)
        self.assertFalse(completions)
        elapsed[0] += 1
        runtime.timer(now)
        self.assertEqual(runtime.current, (token+2, 'cierre'))
        self.assertFalse(completions)
        runtime.started(token+2, elapsed[0]); runtime.finished(token+2, now)
        self.assertEqual(len(completions), 1)
        self.assertTrue(completions[0][0]['spot_aired'])
        self.assertFalse(runtime.timer(now))
