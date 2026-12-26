"""Public ad request routing using the production callbacks, without audio I/O."""
import ast
from collections import deque
import datetime as dt
from datetime import datetime
from functools import partial
import logging
import os
from pathlib import Path
import queue
from threading import Event
from types import SimpleNamespace as NS
import unittest

from publicidad_runtime import AdvertisingRuntime

SOURCE = Path(__file__).resolve().parents[1] / 'main_app.py'
TREE = ast.parse(SOURCE.read_text(encoding='utf-8'))
METHODS = {'_run_first_pending', '_take_explicit_publicidad', '_execute_publicidad_event',
           '_finish_publicidad_manual_relay_break', '_publicidad_tick', '_poll_tone_actions', '_dtmf_break',
           '_publicidad_queue_due', '_publicidad_drop_replaced_playback', '_publicidad_started', '_publicidad_pips_conflict',
           '_publicidad_natural_return'}


class ExplicitPublicidad(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 18, 0, 10)
        self.mono = 5
        self.paths, self.speech, self.calls = [], [], []
        self.ordinary = {'name': 'Informativo', '_queued_at': 1, 'action': 'Reproducir Archivo de Audio...'}
        self.ads = {'name': 'Publicidad', '_publicidad': True, '_queued_at': 3,
                    'action': 'Reproducir Archivo de Audio...', 'kind': 'Normal'}
        self.block = {'name': 'Publicidad', 'sequence': [('cuña', 'cuña.wav')], 'exclusions': {}}
        self.runtime = AdvertisingRuntime(lambda path: self.paths.append(path) or len(self.paths), lambda token: None, lambda: self.mono)
        self.app = NS(_pending_scheduled_events=deque([self.ordinary, self.ads]),
                      _dtmf_events=deque(), _publicidad_runtime=self.runtime, _event_lock=None, _publicidad_fired=set(),
                      _dtmf_active=False, relay_live=False, _tone_messages=queue.Queue(),
                      _publicidad_timer=NS(start=lambda: self.calls.append('timer-start'), stop=lambda: self.calls.append('timer-stop')),
                      audio_engine=NS(system_settings={}, scheduler_paused=False, presenter_settings={}, toks_settings={},
                                      master_bus=NS(clear_source=lambda src: self.calls.append('clear ' + src))),
                      relay=NS(local_break=Event(), detector=object()))
        self.app._event_wait_expired = lambda ev: ev.get('expired', False)
        self.app._publicidad_config_data = lambda: {'block': {'exclusions': {}}}
        self.app._publicidad_build_block = lambda cfg, ev, now: self.block
        self.app._publicidad_runtime_get = lambda: self.runtime
        self.app._automatic_time_is_playing = self.app._protected_hourly_in_progress = lambda: False
        self.app._automatic_remote_busy = self.app._check_pending_expiry = lambda: False
        self.app._cancel_remote_event_playback = lambda: self.calls.append('close-remote')
        self.app._set_deck_status = lambda *args: self.calls.append('status-relay')
        self.app._send_event_metadata = lambda *args: self.calls.append('metadata-relay')
        ns = dict(logging=logging, datetime=dt, os=os, queue=queue, INPUT_COUNT=3, LowMFSequenceDetector=type('MF', (), {}),
                  native_clock=NS(now=lambda: self.now), time=NS(monotonic=lambda: self.mono, time=lambda: self.now.timestamp()),
                  native_scheduler=NS(rules_match_at=lambda rules, *_: rules),
                  accessibility=NS(speak_player=lambda inp, **kw: self.speech.append(inp)))
        for node in ast.walk(TREE):
            if isinstance(node, ast.FunctionDef) and node.name in METHODS:
                exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), 'exec'), ns)
                setattr(self.app, node.name, partial(ns[node.name], self.app))
        self.app._execute_immediate_event = lambda ev: (self.calls.append('same local handoff'), self.app._execute_publicidad_event(ev))
        self.app._execute_scheduled_event = lambda ev: (self.calls.append('same relay handoff'), self.app._execute_publicidad_event(ev))

    def test_only_a_simple_last_clip_can_cross_back_to_playlist(self):
        self.runtime.state = {'actual_start': 1, 'close_at': None}
        self.runtime.block = self.block.copy()
        self.assertTrue(self.app._publicidad_natural_return(self.runtime))
        for key, value in (('closed', True), ('close_at', '00:10'), ('presenter_turn', 'turno'),
                           ('hour_after_closing', True)):
            with self.subTest(key=key):
                self.runtime.state[key] = value
                self.assertFalse(self.app._publicidad_natural_return(self.runtime))
                del self.runtime.state[key]
        for key in ('closing', 'fillers', 'general', 'explicit_request'):
            with self.subTest(key=key):
                self.runtime.block[key] = ['pendiente']
                self.assertFalse(self.app._publicidad_natural_return(self.runtime))
                del self.runtime.block[key]
        for queue_ in (self.runtime.sequence, self.runtime.actions, self.runtime.pending):
            queue_.append('pendiente')
            self.assertFalse(self.app._publicidad_natural_return(self.runtime))
            queue_.clear()
        self.app.relay_live = True
        self.assertFalse(self.app._publicidad_natural_return(self.runtime))

    def test_date_minutes_skip_only_matching_scheduled_passes_in_late_clock_and_lookup(self):
        from programme_exclusions import PUBLICIDAD_MINUTE_DATES
        self.now = datetime(2026,12,24,12,25,0)
        config = {'block':{'exclusions':{PUBLICIDAD_MINUTE_DATES: [{'dates':['2026-12-24'], 'minutes':[25]}]}},
                  'times':[dict(name='25',time='12:25:00',days='3,4,5',immediate=True),
                           dict(name='55',time='11:55:00',days='3,4,5',wait_minutes=45)]}
        self.app._publicidad_observed_at = self.now - dt.timedelta(hours=1)
        delivered = []
        self.app._queue_pending_events = lambda gen: delivered.extend(gen)
        self.app._publicidad_queue_due(self.now, config)
        self.assertEqual(delivered, [])
        self.app._publicidad_queue_due(self.now, config, manual_lookup=True)
        self.assertEqual([ev['name'] for ev in delivered], ['55'])
        delivered.clear()
        for day in (23,25):
            self.app._publicidad_queue_due(self.now.replace(day=day), config)
        self.assertEqual([ev['name'] for ev in delivered], ['25','25'])

    def test_shortcut_uses_local_handoff_once_and_leaves_general_queue(self):
        self.assertIn('("Ctrl+Alt+P", lambda: self._run_first_pending(require_focus=False, only_publicidad=True))', SOURCE.read_text(encoding="utf-8"))
        self.app._run_first_pending(require_focus=False, only_publicidad=True)
        self.app._run_first_pending(require_focus=False, only_publicidad=True)
        self.assertEqual(list(self.app._pending_scheduled_events), [self.ordinary])
        self.assertEqual(self.paths, ['cuña.wav'])
        self.assertEqual(self.calls, ['same local handoff', 'close-remote', 'timer-start'])

    def test_shortcut_announces_started_only_on_first_pcm(self):
        deck = self.app._publicidad_playing_deck = NS(_play_token=1, deck_num=1)
        self.app._run_first_pending(require_focus=False, only_publicidad=True)
        self.assertFalse(any(word.startswith('Reproduciendo') for word in self.speech))
        self.app._run_first_pending(require_focus=False, only_publicidad=True)
        self.assertEqual(self.speech[-1], 'La publicidad pendiente se está preparando')
        self.app._publicidad_started(deck, 1, self.mono)
        self.assertEqual(self.speech[-1], 'Reproduciendo publicidad pendiente: Publicidad')
        self.app._publicidad_started(deck, 1, self.mono)
        self.assertEqual(self.speech.count('Reproduciendo publicidad pendiente: Publicidad'), 1)

    def test_replaced_token_does_not_hold_future_block_or_stop_its_owner(self):
        self.app._run_first_pending(require_focus=False, only_publicidad=True)
        deck = self.app._publicidad_playing_deck = NS(_play_token=2)
        self.runtime.offer(dict(self.ads, name='Posterior'), self.block)
        stopped = []
        self.runtime.interrupt = stopped.append
        self.app._publicidad_tick()
        self.assertIsNone(self.runtime.state)
        self.assertEqual(deck._play_token, 2)
        self.assertEqual(stopped, [1])
        self.assertEqual(len(self.runtime.pending), 1)
        self.assertIn('timer-stop', self.calls)

    def test_normal_hourly_pips_protect_only_their_window(self):
        self.now = self.now.replace(minute=29, second=55)
        self.app.audio_engine.toks_settings = {'enabled': True, 'half': True}
        self.app._run_first_pending(require_focus=False, only_publicidad=True)
        self.assertFalse(self.paths)
        self.assertEqual(list(self.app._pending_scheduled_events), [self.ordinary, self.ads])
        for mode in ('Reproducir en superposición', 'Desactivar toks horarios'):
            self.app.audio_engine.toks_settings['exclusions'] = [{'mode': mode}]
            self.assertFalse(self.app._publicidad_pips_conflict())
        self.now = self.now.replace(minute=25, second=0)
        self.assertFalse(self.app._publicidad_pips_conflict())

    def test_valid_dtmf_and_mf_each_use_the_same_path(self):
        for kind in ('DTMF', 'MF'):
            with self.subTest(kind=kind):
                self.setUp()
                self.app._tone_messages.put(dict(kind=kind, code='123', action='Reproducir publicidad'))
                self.app._poll_tone_actions()
                self.assertEqual(self.paths, ['cuña.wav'])
                self.assertEqual(list(self.app._pending_scheduled_events), [self.ordinary])

    def test_relay_resumes_without_consuming_the_news(self):
        self.app.relay_live = True
        self.app.relay.tone_action = 'Reproducir publicidad'
        self.app._dtmf_break()
        self.assertTrue(self.app.relay.local_break.is_set())
        self.assertTrue(self.app._dtmf_active)
        self.assertEqual(self.calls, ['clear relay', 'same relay handoff', 'timer-start'])
        self.runtime.finished(1, self.now)
        self.app._publicidad_tick()
        self.assertFalse(self.app.relay.local_break.is_set())
        self.assertFalse(self.app._dtmf_active)
        self.assertEqual(list(self.app._pending_scheduled_events), [self.ordinary])
        self.assertIn('metadata-relay', self.calls)

    def test_hour_or_expired_block_does_not_interrupt_relay(self):
        self.app.relay_live = True
        self.app._protected_hourly_in_progress = lambda: True
        self.app._run_first_pending(require_focus=False, only_publicidad=True)
        self.assertEqual(list(self.app._pending_scheduled_events), [self.ordinary, self.ads])
        self.app._protected_hourly_in_progress = lambda: False
        self.ads['expired'] = True
        self.app._run_first_pending(require_focus=False, only_publicidad=True)
        self.assertFalse(self.app.relay.local_break.is_set())
        self.assertFalse(self.paths)
        self.assertFalse(self.calls)

    def test_already_prepared_block_is_not_added_twice(self):
        self.runtime.offer(self.ads, self.block)
        self.app._pending_scheduled_events.remove(self.ads)
        self.app._publicidad_build_block = lambda *_: self.fail('cannot rebuild an already pending block')
        self.app._run_first_pending(require_focus=False, only_publicidad=True)
        self.assertEqual(self.paths, ['cuña.wav'])
        self.assertFalse(self.runtime.pending)
        self.assertEqual(list(self.app._pending_scheduled_events), [self.ordinary])
