from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf
from cart_audio_prep import CartAudioPrep, MAX_CLIP, MAX_PAGE, is_direct_local


class CartAudioPrepTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.a,self.b = [str(self.root/f'{label}.wav') for label in ('a','b')]
        self.data=np.linspace(-.4,.4,77,dtype=np.float32)
        sf.write(self.a,self.data,44100,subtype='FLOAT')
        sf.write(self.b,self.data[::-1],44100,subtype='FLOAT')

    def idle(self,bank):
        deadline=time.monotonic()+1.0
        while bank._loading and time.monotonic()<deadline:
            time.sleep(.005)
        self.assertFalse(bank._loading)

    def test_same_clip_can_replay_and_changed_content_is_not_served(self):
        bank=CartAudioPrep()
        bank.replace_page([self.a,self.b,self.a])
        self.idle(bank)
        for _ in range(2):
            audio,rate=bank.get(self.a)
            self.assertEqual(rate,44100)
            self.assertFalse(audio.flags.writeable)
            np.testing.assert_array_equal(audio[:,0],self.data)
        sf.write(self.a,self.data[:-1],44100,subtype='FLOAT')
        self.assertIsNone(bank.get(self.a))
        np.testing.assert_array_equal(bank.get(self.b)[0][:,0],self.data[::-1])

    def test_switching_page_discards_inflight_and_does_not_block_press(self):
        bank=CartAudioPrep()
        started,release=threading.Event(),threading.Event()
        loader=CartAudioPrep._get_audio
        def held(path,limit):
            if path==self.a:
                started.set()
                release.wait(1)
            return loader(path,limit)
        with patch.object(bank,'_get_audio',side_effect=held):
            bank.replace_page([self.a])
            try:
                self.assertTrue(started.wait(.5))
                bank.replace_page([self.b])
                self.assertIsNone(bank.get(self.a))
                self.assertIsNone(bank.get(self.b))
            finally:
                release.set()
            self.idle(bank)
        self.assertIsNone(bank.get(self.a))
        self.assertIsNotNone(bank.get(self.b))
        bank.replace_page([])
        self.assertIsNone(bank.get(self.b))

    def test_memory_limit_and_network_or_directory_not_treated_as_a_clip(self):
        for value in ('relative.wav','http://example.invalid/file.wav','//example.invalid/share/one.wav',str(self.root)):
            self.assertFalse(is_direct_local(value))
        bank=CartAudioPrep()
        calls=[]
        limit=MAX_CLIP
        def take(path,remaining):
            calls.append(remaining)
            return None,np.empty(limit//4,dtype=np.float32),44100
        with patch.object(bank,'_get_audio',side_effect=take):
            bank.replace_page([str(self.root/f'{i}.wav') for i in range(10)])
            self.idle(bank)
        self.assertEqual(calls,[limit]*(MAX_PAGE//limit))
        self.assertEqual(sum(row[1].nbytes for row in bank._cache.values()),MAX_PAGE)
