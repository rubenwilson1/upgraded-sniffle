import tempfile
from pathlib import Path
import unittest

from fade_handoff import MusicCue, audible_anchor


class FadeHandoffTests(unittest.TestCase):
    def test_real_lead_before_music_point(self):
        cue = MusicCue((), 17.19, 17.00)
        for rate in (44_100, 48_000):
            duration = round(18.56 * rate)
            first = audible_anchor(cue, total_frames=duration, sample_rate=rate, advance=.10)
            earlier = audible_anchor(cue, total_frames=duration, sample_rate=rate, advance=.15)
            self.assertEqual(first, round(17.09 * rate))
            self.assertEqual(first-earlier, rate//20)

    def test_source_coordinate_survives_trimmed_intro(self):
        cue = MusicCue((), 4.4, 3.9)
        result = audible_anchor(cue, total_frames=4 * 48_000, sample_rate=48_000,
                                advance=.10, start_seconds=.8)
        self.assertEqual(result, 168_000)

    def test_no_anchor_before_end_of_protected_section(self):
        cue = MusicCue((), 17.19, 17.00)
        opts = dict(total_frames=891_000, sample_rate=48_000)
        self.assertIsNone(audible_anchor(cue, advance=.20, **opts))
        self.assertIsNone(audible_anchor(cue, advance=float('nan'), **opts))
        self.assertIsNone(audible_anchor(cue, advance=-1, **opts))
        self.assertIsNone(audible_anchor(MusicCue((), 900, 0), advance=.10, **opts))

    def test_cue_not_reused_for_replacement_with_same_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / 'track.wav'
            newer = Path(tmp) / 'new.wav'
            media.write_bytes(b'original')
            newer.write_bytes(b'replaced')
            cue = MusicCue.bind(media, point=17.19, protected_until=17)
            self.assertTrue(cue.matches(media))
            newer.replace(media)
            self.assertFalse(cue.matches(media))
