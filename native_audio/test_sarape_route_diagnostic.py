"""Offline characterizations of two independent routes on the 495 source."""
import ast
from pathlib import Path
import threading
from types import SimpleNamespace as NS
import unittest

import numpy as np
from native_cycle import KIND_ENCODER, NativeCycleDriver
from native_engine import NativeEngine
from native_mixer import NativeAudioQueue
from remote_audio import RemoteAudioRouter

RATE, FRAMES = 44100, 1024
OUT = 'encoder:fixture'
LOCAL = 'deck_1_Principal'


def methods():
    source = Path(__file__).resolve().parents[1] / 'main_app.py'
    tree = ast.parse(source.read_text(encoding='utf-8'))
    picked = []
    for cls, names in [('BroadcastMasterBus', {'clear_source'}),
                       ('RadioAutomationMainWindow', {'_cancel_remote_event_playback','_set_automatic_remote'})]:
        body = next(node.body for node in tree.body if isinstance(node, ast.ClassDef) and node.name == cls)
        picked.extend(n for n in body if isinstance(n, ast.FunctionDef) and n.name in names)
    ns = {'NativeAudioQueue': NativeAudioQueue, 'EFFECT_RETURN_PREFIX': 'monitor_fx:'}
    exec(compile(ast.Module(body=picked, type_ignores=[]), str(source), 'exec'), ns)
    return ns


def signal(left):
    result = np.zeros((FRAMES, 2), dtype=np.float32)
    result[:, 0 if left else 1] = .2
    return result


class SarapeRouteDiagnostic(unittest.TestCase):
    def setUp(self):
        self.drv = NativeCycleDriver.open(FRAMES, RATE)
        if self.drv is None:
            self.skipTest('native cycle unavailable')
        self.addCleanup(self.drv.close)
        for source in (LOCAL, 'relay'):
            self.drv.add_source(source, NativeEngine._flags(source, set(), set(), None))
        self.drv.add_dest(OUT, KIND_ENCODER, routes={LOCAL: True, 'relay': True}, encoder_mode=1)
        self.mask = self.drv.mask_of([OUT])

    def test_relay_pcm_survives_clear_for_buffered_blocks_only(self):
        outgoing = NativeAudioQueue()
        self.drv.attach_queue('relay', outgoing, 0)
        for _ in range(4):
            outgoing.append(signal(False))
        bus = NS(_lock=threading.Lock(), _remote_primed=set(), _remote_last_sample={},
                 _sources={'relay': outgoing}, _dry={}, _variants={})
        methods()['clear_source'](bus, 'relay')
        self.assertNotIn('relay', bus._sources)
        levels = []
        for _ in range(6):
            self.drv.submit(LOCAL, signal(True))
            levels.append(self.drv.run(auto_mask=self.mask)[OUT].mean(axis=0))
        np.testing.assert_allclose(levels, [[.2,.2]]*4 + [[.2,0.]]*2, atol=1e-5)
        print('495 URL relay cleared at app boundary: after clear 4 buffered blocks coexist with local, then no relay PCM', flush=True)

    def test_resetting_event_automation_does_not_close_manual_remote_to_encoder(self):
        router = RemoteAudioRouter()
        router.set_receiver_enabled(0, True)
        router.set_receiver_muted(0, False)
        router.set_receiver_automatic(0, True)
        receiver = router.receivers[0]
        receiver.fade_in = receiver.fade_out = 0
        receiver.volume = 1
        receiver.buffer_ms = 50
        receiver.monitor_destinations = {OUT}
        state = NS(audio_engine=NS(master_bus=NS(remote_audio=router, remote_event_envelopes={})),
                   _clear_event_tones=lambda *args: None, _refresh_remote_monitor_buttons=lambda: None)
        ns = methods()
        state._set_automatic_remote = lambda *a, **kw: ns['_set_automatic_remote'](state,*a,**kw)
        ns['_cancel_remote_event_playback'](state)
        self.assertFalse(receiver.automatic_active)
        self.assertTrue(receiver.manual_active)
        self.assertFalse(receiver.muted)
        self.drv.receiver_config(0, receiver, [OUT])
        # Only the combination of an armed slot and explicit encoder destination adds this input.
        def capture(slots):
            result = []
            for _ in range(24):
                self.drv.submit(LOCAL, signal(True))
                self.drv.receiver_receive(0, signal(False))
                result.append(self.drv.run(auto_mask=self.mask, slot_order=slots)[OUT].mean(axis=0))
            return result
        np.testing.assert_allclose(capture((0,))[-1], [.2,.2], atol=1e-5)
        np.testing.assert_allclose(capture(())[-1], [.2,0.], atol=1e-5)
        print('495 native driver: cancelling remote event leaves a separately armed encoder monitor audible until its slot is removed', flush=True)

    def test_native_encoder_blocks_continue_when_automatic_remote_starves(self):
        router = RemoteAudioRouter()
        router.set_receiver_enabled(0, True)
        router.set_receiver_automatic(0, True)
        r = router.receivers[0]
        r.fade_in = r.fade_out = 0
        r.volume = 1
        r.buffer_ms = 50
        self.drv.receiver_config(0, r, [])
        # No local feed models the automatic event having already stopped the
        # local decks. Keep the same encoder destination throughout.
        def capture(count, receive):
            levels = []
            for _ in range(count):
                if receive:
                    self.drv.receiver_receive(0, signal(False))
                levels.append(self.drv.run(auto_mask=self.mask)[OUT].mean(axis=0))
            return np.asarray(levels)
        before = capture(18, True)
        starvation = capture(18, False)
        after = capture(18, True)
        np.testing.assert_allclose(before[-1], [0., .2], atol=1e-5)
        np.testing.assert_allclose(starvation[-6:], 0., atol=1e-5)
        np.testing.assert_allclose(after[-1], [0., .2], atol=1e-5)
        print('The encoder destination still receives PCM blocks, but they are zero until the automatic remote feed recovers', flush=True)
