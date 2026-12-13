"""Priority through the real clock, queue and dispatch code, without Qt or audio."""
import ast
from collections import deque
import datetime
from functools import partial
import json
import logging
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

import native_scheduler

_METHODS = {
    '_on_clock_tick', '_clock_due_events', '_dispatch_pending_clock_event',
    '_pending_event_dispatch_blocker', '_check_event_lock', '_check_pending_expiry',
    '_event_wait_expired', '_automatic_time_is_playing', '_sort_pending_events_by_priority',
    '_queue_pending_events', '_high_priority_pending', '_finish_podcast_download',
    '_execute_scheduled_event', '_hidden_event_active',
}
_TREE = ast.parse((Path(__file__).resolve().parents[1] / 'main_app.py').read_text(encoding='utf-8'))
_NO = lambda *a, **k: False


def event(name, priority, *, overlay=False, podcast=False, second=0, wait=0, immediate=False):
    return dict(name=name, priority=priority, kind='Superpuesto' if overlay else 'Normal',
                action='Reproducir podcast (RSS)' if podcast else 'Reproducir Archivo de Audio...',
                schedules=[dict(time=f'18:00:{second:02}', days=[3])], param='audio.mp3',
                wait_seconds=wait, immediate=immediate)


class PriorityDispatchTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.
        self.correction = 0
        self.wall = datetime.datetime(2026, 12, 10, 18)
        g = dict(datetime=NS(datetime=NS(now=lambda: self.wall), timedelta=datetime.timedelta),
                 native_clock=NS(now=lambda: self.wall, offset_us=lambda: self.correction),
                 logging=logging, time=NS(monotonic=lambda: self.now, time=lambda: 1000 + self.now),
                 json=json, native_scheduler=native_scheduler, deque=deque, _REMOTE_RECEPTION_ACTIONS=(),
                 accessibility=NS(speak_player=_NO), play_instead_of_insert=lambda ev: ev,
                 _prevailing_immediate=lambda evs, now: next(ev for ev in evs if ev.get('immediate')))
        for node in ast.walk(_TREE):
            if isinstance(node, ast.FunctionDef) and node.name in _METHODS:
                exec(compile(ast.Module(body=[node], type_ignores=[]), '<main_app.py>', 'exec'), g)
        self.deck = NS(deck_num=1, _play_token=10, is_playing=False)
        self.calls, self.downloads = [], []
        self.engine = NS(scheduler_paused=False, player_principal=self.deck, principal_decks=[self.deck],
                         player_sintonias=NS(deck_num=2, _play_token=20, is_playing=False), toks_settings={},
                         master_bus=NS(remote_audio=NS(receivers=[])), time_announcement_enabled=False,
                         scheduled_events=[])
        obj = self.app = NS(audio_engine=self.engine, _m3u_prefetch_at=999, _event_lock=False,
                            _blocked_events=deque(), _pending_scheduled_events=deque(), _dtmf_events=deque(),
                            _dtmf_active=False, _overlay_decks=[], _last_clock_minute='18:00',
                            _silence_timer=NS(isActive=_NO), relay_live=False, _event_recording_owned=False,
                            _execute_immediate_event=lambda ev: self.calls.append(('inmediato', ev['name'])),
                            _execute_event_action=lambda ev: self.calls.append(('normal', ev['name'])),
                            _play_overlay_event=lambda ev: self.calls.append(('superpuesto', ev['name'])),
                            _download_podcast_event=self.downloads.append)
        for name in _METHODS:
            setattr(obj, name, partial(g[name], obj))
        for name in ('_finish_deferred_hourly_announcement', '_check_vst_peak_warnings',
                     '_check_event_recording', '_update_record_button', '_check_next_event_warning',
                     '_check_end_warning', '_check_ad_warnings', '_drop_hourly_fade_out_for_events',
                     '_automatic_remote_busy', '_cancel_remote_event_playback', '_finish_event_recording',
                     '_start_event_recording', '_resume_programme_if_idle'):
            setattr(obj, name, _NO)
        obj._programme_track_busy = lambda: self.deck.is_playing

    def tick(self, seconds=0):
        self.wall += datetime.timedelta(seconds=seconds)
        self.now += seconds
        self.app._on_clock_tick()

    def test_locucion_sin_tok_entra_en_el_primer_tick_del_minuto(self):
        for minute_enabled, excluded, expected in [(True, False, True), (False, False, False), (True, True, False)]:
            with self.subTest(minute_enabled=minute_enabled, excluded=excluded):
                self.setUp()
                self.wall = datetime.datetime(2026, 12, 10, 17, 59, 59)
                self.app._last_clock_minute = '17:59'
                self.app._refresh_playlist_schedule = _NO
                self.engine.time_announcement_enabled = True
                self.engine.automatic_time_minutes = [0] if minute_enabled else [30]
                self.engine.automatic_time_exclusions = ([dict(name='Fixture', enabled=True, days=[3], schedules=[[18, 0]])]
                                                         if excluded else [])
                self.engine.scheduled_events = [event('Informativo', 'Alta')]

                def start_hourly():
                    self.calls.append(('locución', self.wall))
                    self.deck._play_token += 1
                    self.deck.is_playing = True
                    self.app._automatic_time_playback = (self.deck, self.deck._play_token)
                    return True

                self.app._start_automatic_hourly_announcement = start_hourly
                self.tick()
                self.assertEqual(self.calls, [])
                self.tick(1)
                if expected:
                    self.assertEqual(self.calls, [('locución', datetime.datetime(2026, 12, 10, 18))])
                    self.assertEqual([e['name'] for e in self.app._pending_scheduled_events], ['Informativo'])
                    self.tick()
                    self.assertEqual(len(self.calls), 1)
                else:
                    self.assertEqual(self.calls, [('normal', 'Informativo')])

    def test_normal_alta_antes_de_baja_que_figura_primera(self):
        self.engine.scheduled_events = [event('Baja', 'Baja'), event('Alta', 'Alta')]
        self.tick()
        self.assertEqual(self.calls, [('normal', 'Alta')])
        self.tick()
        self.assertEqual(self.calls, [('normal', 'Alta'), ('normal', 'Baja')])

    def test_superpuesto_baja_espera_alta_pero_no_corta_al_arrancar(self):
        self.deck.is_playing = True
        self.engine.scheduled_events = [event('Baja', 'Baja', overlay=True), event('Alta', 'Alta')]
        self.tick()
        self.assertEqual(self.calls, [])
        self.deck.is_playing = False
        self.tick()
        self.assertEqual(self.calls, [('normal', 'Alta')])
        self.deck.is_playing = True
        self.app._hidden_event_playback = (self.deck, self.deck._play_token)
        self.tick()
        self.assertTrue(self.deck.is_playing)
        self.assertEqual(self.calls, [('normal', 'Alta'), ('superpuesto', 'Baja')])

    def test_superpuesto_alta_puede_superponerse_a_la_musica(self):
        self.deck.is_playing = True
        self.engine.scheduled_events = [event('Baja', 'Baja'), event('Alta', 'Alta', overlay=True)]
        self.tick()
        self.assertEqual(self.calls, [('superpuesto', 'Alta')])
        self.assertTrue(self.deck.is_playing)

    def test_alta_nuevo_adelanta_a_baja_ya_en_cola(self):
        self.deck.is_playing = True
        self.engine.scheduled_events = [event('Baja', 'Baja'), event('Alta', 'Alta', second=1)]
        self.tick()
        self.deck.is_playing = False
        self.tick(1)
        self.assertEqual(self.calls, [('normal', 'Alta')])

    def test_podcast_alta_retiene_superpuesto_baja_hasta_estar_listo(self):
        self.engine.scheduled_events = [event('Baja', 'Baja', overlay=True),
                                        event('Podcast', 'Alta', podcast=True, overlay=True)]
        self.tick()
        self.tick(1)
        self.assertEqual(self.calls, [])
        self.assertEqual(len(self.downloads), 1)
        self.app._finish_podcast_download((dict(self.downloads[0]), 'stream+https://example.test/a.mp3', ''))
        self.tick()
        self.assertEqual(self.calls, [('superpuesto', 'Podcast')])
        self.tick()
        self.assertEqual(self.calls, [('superpuesto', 'Podcast'), ('superpuesto', 'Baja')])

    def test_podcast_alta_caduca_y_no_vuelve_al_terminar_descarga(self):
        self.engine.scheduled_events = [event('Baja', 'Baja', overlay=True),
                                        event('Podcast', 'Alta', podcast=True, wait=2)]
        self.tick()
        self.tick(1)
        self.assertEqual(self.calls, [])
        self.tick(1)
        self.assertEqual(self.calls, [('superpuesto', 'Baja')])
        self.app._finish_podcast_download((self.downloads[0], 'podcast.mp3', ''))
        self.tick()
        self.assertEqual(self.calls, [('superpuesto', 'Baja')])

    def test_caducidad_cuenta_desde_vencimiento_no_desde_descarga(self):
        self.deck.is_playing = True
        self.engine.scheduled_events = [event('Podcast', 'Alta', podcast=True, wait=2), event('Baja', 'Baja')]
        self.tick()
        self.deck.is_playing = False
        self.tick(1)
        self.assertEqual(len(self.downloads), 1)
        self.tick(1)
        self.assertEqual(self.calls, [('normal', 'Baja')])

    def test_correccion_adelante_no_reproduce_inmediatos_saltados(self):
        self.engine.scheduled_events = [event('Saltado', 'Baja', second=2, immediate=True)]
        self.tick()
        self.correction = 3_000_000
        self.tick(3)
        self.assertEqual(self.calls, [])

    def test_correccion_atras_no_repite_evento_ya_reproducido(self):
        self.engine.scheduled_events = [event('Único', 'Baja', second=3), event('Nuevo', 'Baja', second=1)]
        self.tick(3)
        self.assertEqual(self.calls, [('normal', 'Único')])
        self.correction = -2_000_000
        self.wall -= datetime.timedelta(seconds=2)
        self.tick()
        self.tick(2)
        self.tick(1)
        self.assertEqual(self.calls, [('normal', 'Único'), ('normal', 'Nuevo')])

    def test_inmediato_baja_no_espera_al_podcast_alta(self):
        self.engine.scheduled_events = [event('Podcast', 'Alta', podcast=True),
                                        event('Urgente', 'Baja', second=1, immediate=True)]
        self.tick()
        self.tick(1)
        self.assertEqual(self.calls, [('inmediato', 'Urgente')])
