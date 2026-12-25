from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf
from scheduled_audio_prep import PreparedStream, ScheduledAudioPrep, safe_local_audio


class ScheduledAudioPrepTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.original=str(self.root/'voice.wav')
        self.next=str(self.root/'next.wav')
        self.third=str(self.root/'third.wav')
        self.samples=np.linspace(-.3,.3,600,dtype=np.float32)
        for name in (self.original,self.next,self.third):
            sf.write(name,self.samples,44100,subtype='FLOAT')

    def reach_idle(self,prep):
        end=time.monotonic()+2
        while prep._active is not None and time.monotonic()<end:
            time.sleep(.005)
        self.assertIsNone(prep._active)

    def test_pcm_matches_original_and_is_never_used_for_a_different_path(self):
        prep=ScheduledAudioPrep()
        self.assertTrue(prep.offer(self.original))
        self.reach_idle(prep)
        self.assertIsNone(prep.take(self.next))
        samples,rate=prep.take(self.original)
        np.testing.assert_array_equal(samples[:,0],self.samples)
        self.assertEqual(rate,44100)
        self.assertIsNone(prep.take(self.original))

    def test_replaced_file_invalidates_cached_pcm(self):
        prep=ScheduledAudioPrep()
        prep.offer(self.original)
        self.reach_idle(prep)
        sf.write(self.original,self.samples[:-1],44100,subtype='FLOAT')
        self.assertIsNone(prep.take(self.original))

    def test_queue_replacement_keeps_only_latest_candidate_and_never_waits(self):
        prep=ScheduledAudioPrep()
        start=threading.Event()
        release=threading.Event()
        baseline=ScheduledAudioPrep._load
        calls=[]
        def slow(path):
            calls.append(path)
            if path==self.original:
                start.set()
                release.wait(timeout=1)
            return baseline(path)
        with patch.object(prep,'_load',side_effect=slow):
            prep.offer(self.original)
            try:
                self.assertTrue(start.wait(.7))
                self.assertIsNone(prep.take(self.original))
                prep.offer(self.next)
                prep.offer(self.third)
            finally:
                release.set()
            self.reach_idle(prep)
        self.assertEqual(calls,[self.original,self.third])
        self.assertIsNone(prep.take(self.original))
        self.assertIsNone(prep.take(self.next))
        self.assertIsNotNone(prep.take(self.third))

    def test_unsupported_sources_stay_cold(self):
        for source in ('short.wav','ftp://example.invalid/media.wav','//network/share/a.wav',r'\\network\share\a.wav',str(self.root/'voice.mp3')):
            self.assertFalse(safe_local_audio(source),source)

    def test_mp3_opt_in_matches_normal_decode_without_rewriting_file(self):
        path = str(self.root/'next.mp3')
        sf.write(path, np.tile(self.samples, 6), 44100)
        expected, rate = sf.read(path, dtype='float32', always_2d=True)
        before = Path(path).read_bytes()
        prep = ScheduledAudioPrep()
        self.assertFalse(prep.offer(path))
        self.assertTrue(prep.offer(path, allow_mp3=True))
        self.reach_idle(prep)
        actual, actual_rate = prep.take(path)
        self.assertEqual(actual_rate, rate)
        np.testing.assert_array_equal(actual, expected)
        self.assertEqual(Path(path).read_bytes(), before)

    def test_mp3_opt_in_still_rejects_network_and_other_codecs(self):
        for path in ('stream+https://example.invalid/test.mp3', '//network/share/a.mp3',
                     str(self.root/'unsupported.m3u'), 'relative.mp3'):
            self.assertFalse(safe_local_audio(path, allow_mp3=True), path)

    def test_long_local_playlist_first_track_is_open_not_decoded(self):
        prep = ScheduledAudioPrep()
        with patch('scheduled_audio_prep.MAX_PCM_BYTES', 100):
            self.assertTrue(prep.offer(self.original, streaming=True))
            self.reach_idle(prep)
            ready = prep.take(self.original)
            self.assertIsInstance(ready, PreparedStream)
            handle = ready.acquire()
            try:
                self.assertEqual(handle.tell(), 0)
                np.testing.assert_array_equal(handle.read(20, dtype='float32'), self.samples[:20])
                self.assertIsNone(ready.acquire())
            finally:
                handle.close()

    def test_replacement_after_stream_preparation_rejects_old_handle(self):
        prep = ScheduledAudioPrep()
        with patch('scheduled_audio_prep.MAX_PCM_BYTES', 100):
            self.assertTrue(prep.offer(self.original, streaming=True))
            self.reach_idle(prep)
            pending = prep._ready[2]._media
            # Windows can move a delete-shared reader out of the way, but
            # does not let os.replace overwrite another open target directly.
            # Swap under the original name while the decoder is still open.
            Path(self.original).rename(Path(self.original).with_name('previous.wav'))
            Path(self.next).rename(self.original)
            self.assertIsNone(prep.take(self.original))
            self.assertTrue(pending.closed)


    def test_detached_playlist_mp3_does_not_hold_source_and_is_size_bounded(self):
        target = self.root / 'next.mp3'
        changed = self.root / 'replacement.mp3'
        sf.write(target, np.tile(self.samples, 12), 44100)
        sf.write(changed, np.tile(-self.samples, 14), 44100)
        prep = ScheduledAudioPrep()
        formats = {'.mp3'}
        self.assertFalse(prep.offer_detached('//network/share/next.mp3', formats=formats))
        self.assertFalse(prep.offer_detached(str(self.root / 'remote.m3u'), formats=formats))
        with patch('scheduled_audio_prep.MAX_PCM_BYTES', target.stat().st_size - 1):
            self.assertTrue(prep.offer_detached(str(target), formats=formats))
            self.reach_idle(prep)
            self.assertIsNone(prep.take(str(target)))
        limit = max(target.stat().st_size, changed.stat().st_size)
        self.assertGreater(12 * len(self.samples) * 4, limit)
        with patch('scheduled_audio_prep.MAX_PCM_BYTES', limit):
            self.assertTrue(prep.offer_detached(str(target), formats=formats))
            self.reach_idle(prep)
            self.assertIsInstance(prep._ready[2], PreparedStream)
            changed.replace(target)  # A Windows writer can replace the source.
            self.assertIsNone(prep.take(str(target)))
            self.assertTrue(prep.offer_detached(str(target), formats=formats))
            self.reach_idle(prep)
            handle = prep.take(str(target)).acquire()
            try:
                expected, _ = sf.read(target, dtype='float32')
                np.testing.assert_array_equal(handle.read(len(expected), dtype='float32'), expected)
            finally:
                handle.close()

    def test_detached_bulletin_refreshes_replaced_same_name_before_take(self):
        path=self.root/'bulletin.mp3'
        replacement=self.root/'new.mp3'
        sf.write(path,np.tile(self.samples,8),44100)
        sf.write(replacement,np.tile(-self.samples,8),44100)
        expected,rate=sf.read(replacement,dtype='float32',always_2d=True)
        prior=path.read_bytes()
        final=replacement.read_bytes()
        prep=ScheduledAudioPrep(detached_stream=True)
        self.assertTrue(prep.offer(str(path),allow_mp3=True,streaming=True))
        self.reach_idle(prep)
        replacement.replace(path)  # The detached cache retains no source file handle.
        self.assertNotEqual(prior,final)
        self.assertTrue(prep.offer(str(path),allow_mp3=True,streaming=True))
        self.reach_idle(prep)
        decoded,actual_rate=prep.take(str(path))
        np.testing.assert_array_equal(decoded,expected)
        self.assertEqual(actual_rate,rate)
        self.assertEqual(path.read_bytes(),final)

    def test_folder_singleton_refresh_and_multiple_files_leave_draw_untouched(self):
        folder=self.root/'current'
        folder.mkdir()
        primary=folder/'news.wav'
        new=self.root/'replaced.wav'
        sf.write(primary,self.samples,44100,subtype='FLOAT')
        sf.write(new,-self.samples,44100,subtype='FLOAT')
        prep=ScheduledAudioPrep(detached_stream=True)
        self.assertTrue(prep.offer_unique_folder(str(folder),('.wav',)))
        self.reach_idle(prep)
        new.replace(primary)
        self.assertTrue(prep.offer_unique_folder(str(folder),('.wav',)))
        self.reach_idle(prep)
        decoded,rate=prep.take(str(primary))
        self.assertEqual(rate,44100)
        np.testing.assert_array_equal(decoded[:,0],-self.samples)
        extra=folder/'other.wav'
        sf.write(extra,self.samples,44100,subtype='FLOAT')
        self.assertTrue(prep.offer_unique_folder(str(folder),('.wav',)))
        self.reach_idle(prep)
        self.assertIsNone(prep.take(str(primary)))
        self.assertIsNone(prep.take(str(extra)))
        self.assertFalse(prep.offer_unique_folder('//network/share/folder',('.wav',)))

    def test_detached_bulletin_recheck_does_not_reload_or_republish_consumed_pcm(self):
        from scheduled_audio_prep import playback_cache_key
        prep=ScheduledAudioPrep(detached_stream=True)
        self.assertTrue(prep.offer(self.original,streaming=True))
        self.reach_idle(prep)
        entered=threading.Event()
        release=threading.Event()
        def stat(path):
            if threading.current_thread().name=='preparar-audio-local':
                entered.set()
                release.wait(1)
            return playback_cache_key(path)
        with patch('scheduled_audio_prep.playback_cache_key',side_effect=stat), patch.object(prep,'_load',wraps=prep._load) as load:
            self.assertTrue(prep.offer(self.original,streaming=True))
            try:
                self.assertTrue(entered.wait(.7))
                self.assertIsNotNone(prep.take(self.original))
            finally:
                release.set()
            self.reach_idle(prep)
            self.assertIsNone(prep.take(self.original))
            load.assert_not_called()



class ProgrammePollingTest(unittest.TestCase):
    def test_short_poll_only_processes_new_second_or_housekeeping_deadline(self):
        import ast
        from datetime import datetime, timedelta
        from types import SimpleNamespace as NS
        source=Path(__file__).resolve().parents[1]/'main_app.py'
        tree=ast.parse(source.read_text(encoding='utf-8'))
        func=next(node for node in ast.walk(tree) if isinstance(node,ast.FunctionDef) and node.name=='_poll_programme_clock')
        wall=datetime(2026,12,14,14,0,0,730000)
        at=[0.0]
        calls=[]
        offset=[0]
        scope=dict(native_clock=NS(now=lambda:wall+timedelta(seconds=at[0]),offset_us=lambda:offset[0]),
                   time=NS(monotonic=lambda:at[0]))
        exec(compile(ast.Module(body=[func],type_ignores=[]),str(source),'exec'),scope)
        obj=NS(_on_clock_tick=lambda:calls.append(at[0]))
        for step in range(18):
            at[0]=step/20
            scope[func.name](obj)
        self.assertEqual(calls,[0,.30,.80])
        offset[0]=1000000
        scope[func.name](obj)
        self.assertEqual(calls,[0,.30,.80,.85])
