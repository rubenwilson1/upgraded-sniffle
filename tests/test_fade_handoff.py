import hashlib
import json
import tempfile
from pathlib import Path
import unittest

from fade_handoff import (PROGRAMME_MUSIC_CUE_ADVANCE, PROGRAMME_MUSIC_PREFERRED_ADVANCE,
                          MusicCue, audible_anchor, cue_for_path, load_verified_cues,
                          preferred_audible_anchor)


class FadeHandoffTests(unittest.TestCase):
    def test_real_lead_before_music_point(self):
        cue = MusicCue((), 17.19, 17.00)
        for rate in (44_100, 48_000):
            duration = round(18.56 * rate)
            first = audible_anchor(cue, total_frames=duration, sample_rate=rate, advance=.10)
            earlier = audible_anchor(cue, total_frames=duration, sample_rate=rate, advance=PROGRAMME_MUSIC_CUE_ADVANCE)
            self.assertEqual(first, round(17.09 * rate))
            self.assertEqual(earlier, None)  # 0,20 s cruzaría el tramo protegido: no se mueve
            self.assertEqual(audible_anchor(cue, total_frames=duration, sample_rate=rate, advance=.15), round(17.04 * rate))
            self.assertEqual(first-round(17.04 * rate), rate//20)

    def test_preferred_advance_falls_back_without_crossing_floor(self):
        for rate in (44_100, 48_000):
            kwargs = dict(advance=PROGRAMME_MUSIC_CUE_ADVANCE,
                          preferred=PROGRAMME_MUSIC_PREFERRED_ADVANCE,
                          sample_rate=rate, total_frames=8 * rate)
            self.assertEqual(preferred_audible_anchor(MusicCue((), 6.20, 5.70), **kwargs), round(5.85 * rate))
            self.assertEqual(preferred_audible_anchor(MusicCue((), 6.20, 5.85), **kwargs), round(5.85 * rate))
            self.assertEqual(preferred_audible_anchor(MusicCue((), 6.20, 5.85 + .25 / rate), **kwargs), round(6.00 * rate))
            self.assertEqual(preferred_audible_anchor(MusicCue((), 6.20, 5.93), **kwargs), round(6.00 * rate))
            self.assertEqual(preferred_audible_anchor(MusicCue((), 6.20, 6.00), **kwargs), round(6.00 * rate))
            self.assertIsNone(preferred_audible_anchor(MusicCue((), 6.20, 6.05), **kwargs))
            self.assertIsNone(preferred_audible_anchor(None, **kwargs))

    def test_route_without_preference_keeps_configured_advance(self):
        cue = MusicCue((), 17.19, 17.00)
        self.assertEqual(preferred_audible_anchor(cue, total_frames=18 * 48000, sample_rate=48000,
                                                  advance=.10), round(17.09 * 48000))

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

    def test_profile_catalog_rejects_replacement_and_ambiguous_marks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media = root / 'track.wav'
            media.write_bytes(b'original')
            config = root / 'puntos-musicales.json'
            row = dict(path=str(media), sha256=hashlib.sha256(b'original').hexdigest(),
                       point_seconds=17.19, protected_until_seconds=17)
            def load(rows):
                config.write_text(json.dumps(dict(version=1, media=rows)), encoding='utf-8')
                return load_verified_cues(config)
            self.assertEqual(load_verified_cues(config), {})
            self.assertEqual(cue_for_path(load([row]), str(media)).point_seconds, 17.19)
            self.assertEqual(load([row, dict(row, point_seconds=18)]), {})
            media.write_bytes(b'modified')
            self.assertEqual(load([row]), {})
