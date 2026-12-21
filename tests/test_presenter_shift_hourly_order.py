"""Exercise the production callbacks with fake decks; no audio device or station."""
import ast
from datetime import datetime
from functools import partial
import logging
import math
import os
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import unittest

import presentador

TREE = ast.parse((Path(__file__).resolve().parents[1] / 'main_app.py').read_text(encoding='utf-8'))
METHODS = {'_presenter_tick', '_dispatch_presenter_shift_intro', '_on_clock_tick',
           '_protected_hourly_in_progress', '_automatic_time_is_playing', '_hidden_event_active',
           '_start_presenter_voice', '_presenter_intro', '_publicidad_play', '_hold_m3u_for_pause_return',
           '_resume_music_after_pause_return', '_presenter_m3u_music', '_hold_pause_return_for_previous_pcm',
           '_presenter_broadcast_track', '_presenter_media_excluded'}


class GreetingOrder(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 17, 22)
        self.rule = {'name': 'Voz de prueba'}
        self.owner = (self.rule, {}, 'jueves-22')
        self.presenter_events = [(self.rule, 'shift_intro')]
        self.presented = []
        self.clips = []
        self.stages = []
        self.clock_action = lambda: False
        self.pending_action = lambda: None
        self.intro = NS(is_playing=False, play_track=self.play_clip, _play_token=1, source_id="intro")
        self.hour = NS(is_playing=False, _play_token=1)
        self.event = NS(is_playing=False, _play_token=2)
        self.toks = NS(is_playing=False)
        self.engine = NS(presenter_settings={'rules': [self.rule]}, scheduler_paused=False,
                         player_intro=self.intro, player_hora=NS(is_playing=False), player_toks=self.toks,
                         master_bus=NS(sample_rate=48000, block_size=480, source_buffer_frames=lambda _: 960))
        self.app = NS(audio_engine=self.engine, relay_live=False, _presenter_pending=None,
                      _presenter_shift_intro_due=None, _overlay_decks=[], _event_lock=False,
                      _dtmf_active=False, _automatic_time_playback=None,
                      _pending_scheduled_events=[], _dtmf_events=[], _blocked_events=[],
                      _presenter_state={}, _m3u_prefetch_at=float('inf'), _presenter_protected_decks={})
        for name in ('_finish_deferred_hourly_announcement', '_check_vst_peak_warnings',
                     '_check_event_recording', '_update_record_button', '_check_pending_expiry',
                     '_check_event_lock', '_automatic_remote_busy', '_auto_pisadores_tick'):
            setattr(self.app, name, lambda: False)
        self.app._presenter_shift_owner = lambda rules, now: self.owner
        self.app._presenter_clip = self.prepare_clip
        self.app._clock_due_events = lambda: self.clock_action()
        self.app._dispatch_pending_clock_event = lambda: self.pending_action()
        self.mono = 0
        self.timers = []
        ns = dict(logging=logging, math=math, os=os, time=NS(monotonic=lambda: self.mono), _REMOTE_RECEPTION_ACTIONS=(),
                  native_clock=NS(now=lambda: self.now), presentador=NS(clock_events=self.due_once,
                    exclude_advertising=presentador.exclude_advertising, media_exclusions=presentador.media_exclusions,
                    pause_call_schedule=presentador.pause_call_schedule,
                    pause_uses_advertising=presentador.pause_uses_advertising), QTimer=NS(singleShot=lambda *x: self.timers.append(x)),
                  DATA_DIR="fixture",
                  audio_config=NS(emision_use_dsp=False, principal_volume=100))
        for node in ast.walk(TREE):
            if isinstance(node, ast.FunctionDef) and node.name in METHODS:
                exec(compile(ast.Module(body=[node], type_ignores=[]), '<main_app.py>', 'exec'), ns)
                setattr(self.app, node.name, partial(ns[node.name], self.app))

    def due_once(self, *args, **kwargs):
        due, self.presenter_events = self.presenter_events, []
        return due

    def prepare_clip(self, rule, kind, **kwargs):
        self.clips.append(kind)
        return {'path': f'{kind}.wav', 'level': 30, 'turn': self.owner[2]}

    def play_clip(self, path, *args, **kwargs):
        self.assertTrue(kwargs['send_to_broadcast'])
        self.presented.append(path)
        if "on_first_pcm" in kwargs:
            kwargs["on_first_pcm"](1, 0.0)

    def start_hour(self):
        self.stages.append('hora')
        self.hour.is_playing = True
        self.app._protected_hourly_voice = (self.hour, 1)
        self.app._automatic_time_playback = (self.hour, 1)
        return True

    def test_presenter_first_then_hour_informativo_and_overlay(self):
        self.app._presenter_tick()
        self.assertFalse(self.clips)  # No render or playback from the presenter callback.
        self.clock_action = self.start_hour
        self.app._on_clock_tick()
        self.assertFalse(self.presented)
        self.hour.is_playing = False
        self.clock_action = lambda: False

        def start_news():
            self.stages.append('informativo')
            self.event.is_playing = True
            self.app._hidden_event_playback = (self.event, 2)
        self.pending_action = start_news
        self.app._on_clock_tick()  # Pending news starts before considering the greeting.
        self.assertFalse(self.presented)
        self.event.is_playing = False
        self.pending_action = lambda: None
        overlay = NS(is_playing=True)
        self.app._overlay_decks = [overlay]
        self.app._on_clock_tick()
        self.assertFalse(self.presented)
        overlay.is_playing = False
        self.app._on_clock_tick()
        self.app._presenter_tick()
        self.app._on_clock_tick()
        self.assertEqual(self.stages, ['hora', 'informativo'])
        self.assertEqual(self.presented, ['shift_intro.wav'])

    def test_music_event_allowed_and_advertising_suppresses_song_and_interactive(self):
        self.app._hidden_event_active = lambda: True
        self.app._presenter_state = presentador.new_state()
        self.app._presenter_mix_bed = lambda *args, **kwargs: ('song.wav', None)
        self.app._presenter_intro.func.__globals__['presentador'] = presentador
        with patch.object(presentador, 'matches_song_music_folders', return_value=True), \
             patch.object(presentador, 'pick_song_presenter', return_value=(self.rule, 'song.wav')) as pick:
            self.app._publicidad_runtime = NS(state=None, pending=[object()])
            self.assertTrue(self.app._presenter_intro('track.wav', self.intro, 1))
            self.assertEqual(self.app._presenter_pending['path'], 'song.wav')
            self.app._presenter_pending = None
            self.app._publicidad_runtime.state = {'actual_start': None}
            self.assertFalse(self.app._presenter_intro('track.wav', self.intro, 1))
            self.assertEqual(self.app._presenter_state['songs_since'], {'Voz de prueba': 1})
            pick.assert_called_once()
            self.owner[1]['profile'] = {'controls': {'songs': {'exclude_music_events': False}}}
            self.assertTrue(self.app._presenter_intro('track.wav', self.intro, 1))

    def test_advertising_omits_clock_and_delayed_voice_only_if_selected(self):
        self.app._publicidad_runtime = NS(state={'closed': True})
        self.presenter_events = [(self.rule, 'pause_call')]
        self.app._presenter_tick()
        self.assertEqual(self.clips, [])
        self.app._presenter_pending = {'path': 'delayed.wav', 'turn': self.owner[2], 'level': 30}
        self.app._start_presenter_voice()
        self.assertIsNone(self.app._presenter_pending)
        self.assertEqual(self.presented, [])
        self.owner[1]['profile'] = {'controls': {'songs': {'exclude_music_events': False}}}
        self.presenter_events = [(self.rule, 'pause_call')]
        self.app._presenter_tick()
        self.assertEqual(self.presented, ['pause_call.wav'])

    def test_advertising_stops_only_the_presenter_that_is_already_speaking(self):
        self.intro.is_playing = True
        self.intro.stop = lambda: self.presented.append('stop')
        self.engine.player_principal = NS(_play_token=123, play_track=lambda *a, **kw: self.presented.append('ad'))
        self.engine.playback_fade_options = lambda path: {}
        self.app._mark_hidden_event = lambda: None
        for tracked, expected in (((1, True), ['stop', 'ad']), ((1, False), ['ad']), ((99, True), ['ad'])):
            self.app._presenter_voice_for_advertising = tracked
            self.presented.clear()
            self.assertEqual(self.app._publicidad_play('cuña.wav'), 123)
            self.assertEqual(self.presented, expected)

    def test_new_media_exclusions_are_independent_and_do_not_consume_a_song(self):
        with patch.object(presentador, 'song_interactive_due') as due:
            self.app._presenter_intro.func.__globals__['presentador'] = presentador
            self.app._presenter_protected_decks = {self.fixture_deck(): (1, 'Indicativo', None)}
            self.assertFalse(self.app._presenter_intro('jingle.wav', self.intro, 1))
            due.assert_not_called()
        self.engine.presenter_settings['media_exclusions'] = {'Indicativo': False, 'Promo': True}
        self.assertFalse(self.app._presenter_media_excluded())
        self.app._presenter_protected_decks[self.fixture_deck()] = (1, 'Promo', None)
        self.assertTrue(self.app._presenter_media_excluded())

    @staticmethod
    def fixture_deck(**attrs):
        class Deck:
            _play_token = 1
            is_playing = True
            source_id = 'fixture'
        deck = Deck()
        for k, v in attrs.items():
            setattr(deck, k, v)
        return deck

    def test_delayed_and_clock_voices_do_not_speak_through_outgoing_pcm(self):
        tail = self.fixture_deck(is_playing=False)
        self.app._presenter_protected_decks = {tail: (1, 'Promo', None)}
        self.app._presenter_pending = {'path': 'delayed.wav', 'turn': self.owner[2], 'level': 30}
        self.app._start_presenter_voice()
        self.assertIsNone(self.app._presenter_pending)
        self.presenter_events = [(self.rule, 'pause_call')]
        self.app._presenter_tick()
        self.assertFalse(self.clips)
        self.assertFalse(self.presented)
        self.engine.master_bus.source_buffer_frames = lambda _: 0
        self.assertTrue(self.app._presenter_media_excluded())
        self.mono = .03
        self.assertFalse(self.app._presenter_media_excluded())
        self.presenter_events = [(self.rule, 'pause_call')]
        self.app._presenter_tick()
        self.assertEqual(self.presented, ['pause_call.wav'])

    def test_starting_protected_media_stops_only_presenter_with_matching_token(self):
        jingle = self.fixture_deck()
        self.engine.principal_decks = [jingle]
        self.engine.player_sintonias = self.fixture_deck()
        self.engine.player_auxiliar = self.fixture_deck()
        self.engine.track_type = lambda _: 'Música'
        self.engine.folder_rule = lambda _: None
        self.intro.stop = lambda: self.presented.append('stop')
        self.engine.master_bus.clear_source = lambda sid: self.presented.append('clear:' + sid)
        self.app._presenter_voice_for_advertising = (99, True)
        self.app._presenter_broadcast_track(jingle, 1, 'jingle.wav', 'Indicativo')
        self.assertEqual(self.presented, [])
        self.app._presenter_voice_for_advertising = (1, False)
        self.app._presenter_pending = {'path': 'later'}
        self.app._presenter_broadcast_track(self.engine.player_sintonias, 1, 'generic.wav', None)
        self.assertEqual(self.presented, ['stop', 'clear:intro'])
        self.assertIsNone(self.app._presenter_pending)
        self.presented.clear()
        self.app._presenter_voice_for_advertising = (1, False)
        self.engine.presenter_settings['media_exclusions'] = {'Promo': False}
        self.app._presenter_broadcast_track(jingle, 1, 'generic.wav', 'Promo')
        self.assertEqual(self.presented, [])

    def test_turn_intro_is_allowed_on_current_musical_principal_m3u_with_own_lock(self):
        self.app._presenter_tick()
        self.engine.player_principal = self.event
        self.event.is_playing = True
        self.event.current_track = 'song.wav'
        self.app._hidden_event_playback = (self.event, 2)
        self.app._event_m3u_principal_source = 'music.m3u'
        self.app._event_lock = (self.event, 2, None)
        self.engine.track_type = lambda path: 'Música'
        self.app._dispatch_presenter_shift_intro.func.__globals__['presentador'] = presentador
        with patch.object(presentador, 'matches_song_music_folders', return_value=True):
            self.start_hour()
            self.app._dispatch_presenter_shift_intro()
            self.assertFalse(self.presented)
            self.hour.is_playing = False
            self.app._event_lock = (self.hour, 1, None)
            self.app._dispatch_presenter_shift_intro()
            self.assertFalse(self.presented)
            self.app._event_lock = (self.event, 2, None)
            self.engine.track_type = lambda path: 'Publicidad'
            self.app._dispatch_presenter_shift_intro()
            self.assertFalse(self.presented)
            self.engine.track_type = lambda path: 'Música'
            self.app._dispatch_presenter_shift_intro()
            self.assertEqual(self.presented, ['shift_intro.wav'])
            self.assertEqual(self.app._event_lock, (self.event, 2, None))

    def test_previous_pcm_is_allowed_to_finish_before_plain_pause_return(self):
        previous = NS(source_id='principal',_play_token=3)
        self.engine.principal_decks = [previous]
        self.engine.player_sintonias = NS(source_id='sintonias',_play_token=1)
        self.engine.master_bus.source_buffer_frames = lambda source: 1920 if source=='principal' else 0
        due = self.app._pause_return_due = ('ordinary',self.now)
        self.app._resume_programme_if_idle = lambda: self.presented.append('resume')
        self.assertTrue(self.app._hold_pause_return_for_previous_pcm(due))
        self.assertTrue(self.app._hold_pause_return_for_previous_pcm(due))
        delay, retry = self.timers.pop()
        self.assertEqual(delay,60)
        self.mono = .04
        retry()
        self.assertEqual(self.presented,[])
        _, retry = self.timers.pop()
        self.mono = .061
        retry()
        self.assertEqual(self.presented,['resume'])
        self.assertFalse(self.app._hold_pause_return_for_previous_pcm(due))
        previous._play_token += 1
        self.assertTrue(self.app._hold_pause_return_for_previous_pcm(due))
        _, stale = self.timers.pop()
        self.app._pause_return_due = None
        self.mono = .13
        stale()
        self.assertEqual(self.presented,['resume'])

    def test_resume_held_m3u_once_after_voice_and_protected_hour(self):
        self.engine.player_principal = self.event
        def begin_return():
            self.intro.is_playing = True
            self.app._pause_return_token = 1
            return True
        self.app._pause_return_before_playlist = begin_return
        self.assertTrue(self.app._hold_m3u_for_pause_return(lambda: self.presented.append('song')))
        self.assertTrue(self.app._resume_music_after_pause_return())
        self.assertFalse(self.presented)
        self.intro.is_playing = False
        self.start_hour()
        self.assertTrue(self.app._resume_music_after_pause_return())
        self.assertFalse(self.presented)
        self.hour.is_playing = False
        self.assertTrue(self.app._resume_music_after_pause_return())
        self.assertFalse(self.presented)
        delay, drain = self.timers.pop()
        self.assertEqual(delay, 40)
        self.mono = 0.041
        drain()
        self.assertFalse(self.app._resume_music_after_pause_return())
        self.assertEqual(self.presented, ['song'])

    def test_hour_first_and_deferred_hour_are_both_blockers(self):
        self.app._deferred_hourly_announcement = (self.toks, 0)
        self.app._presenter_tick()
        self.app._on_clock_tick()
        self.assertFalse(self.presented)
        self.app._deferred_hourly_announcement = None
        self.start_hour()
        self.app._on_clock_tick()
        self.assertFalse(self.presented)
        self.hour.is_playing = False
        self.app._on_clock_tick()
        self.assertEqual(self.presented, ['shift_intro.wav'])

    def test_no_hour_or_event_does_not_wait_for_another_presenter_timer(self):
        self.app._presenter_tick()
        self.app._on_clock_tick()
        self.assertEqual(self.presented, ['shift_intro.wav'])

    def test_stale_turn_is_never_played_and_other_messages_keep_their_path(self):
        self.presenter_events.append((self.rule, 'pause_call'))
        self.app._presenter_tick()
        self.assertEqual(self.presented, ['pause_call.wav'])
        self.owner = (self.rule, {}, 'otro-turno')
        self.app._on_clock_tick()
        self.assertEqual(self.presented, ['pause_call.wav'])
        self.assertIsNone(self.app._presenter_shift_intro_due)

    def test_actual_clock_marks_start_once_while_the_greeting_is_held(self):
        rule = presentador.normalize_rule({'name': 'Voz de prueba', 'schedules': [
            {'days': [3], 'start': '22:00', 'end': '23:00'}]})
        self.engine.presenter_settings['rules'] = [rule]
        self.owner = (rule, rule['schedules'][0], 'jueves-22')
        self.app._presenter_state = presentador.new_state()
        presentador.clock_events([rule], self.now.replace(hour=21, minute=59), self.app._presenter_state)
        self.app._presenter_tick.func.__globals__['presentador'] = presentador
        self.start_hour()
        for _ in range(3):
            self.app._presenter_tick()
            self.app._on_clock_tick()
        self.assertFalse(self.presented)
        self.hour.is_playing = False
        self.app._on_clock_tick()
        self.app._presenter_tick()
        self.app._on_clock_tick()
        self.assertEqual(self.presented, ['shift_intro.wav'])

    def test_does_not_prepare_while_ads_dtmf_manual_hour_or_other_intro_active(self):
        self.app._presenter_tick()
        self.app._publicidad_runtime = NS(state={})
        self.app._on_clock_tick()
        self.app._publicidad_runtime.state = None
        self.app._dtmf_active = True
        self.app._on_clock_tick()
        self.app._dtmf_active = False
        self.engine.player_hora.is_playing = True
        self.app._on_clock_tick()
        self.engine.player_hora.is_playing = False
        self.intro.is_playing = True
        self.app._on_clock_tick()
        self.assertFalse(self.clips)
        self.intro.is_playing = False
        self.app._on_clock_tick()
        self.assertEqual(self.clips, ['shift_intro'])
