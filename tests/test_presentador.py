import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import presentador as p


class PresentadorTests(unittest.TestCase):
    def rule(self, **kw):
        r = p.new_rule("Ana")
        r["schedules"] = [{"days": [0, 1, 2, 3, 4], "start": "08:00", "end": "12:00"}]
        r.update(kw)
        return r

    def test_schedule_inside_and_outside(self):
        r = self.rule()
        self.assertTrue(p.schedule_active(r, 0, 8 * 60))
        self.assertTrue(p.schedule_active(r, 4, 11 * 60 + 59))
        self.assertFalse(p.schedule_active(r, 4, 12 * 60))
        self.assertFalse(p.schedule_active(r, 5, 9 * 60))

    def test_overnight_schedule(self):
        r = self.rule(schedules=[{"days": [4], "start": "22:00", "end": "02:00"}])
        self.assertTrue(p.schedule_active(r, 4, 23 * 60))
        self.assertTrue(p.schedule_active(r, 5, 60))
        self.assertFalse(p.schedule_active(r, 4, 60))

    def test_no_schedule_means_inactive(self):
        self.assertFalse(p.schedule_active(p.new_rule("x"), 0, 600))

    def test_locution_priority_and_case(self):
        with tempfile.TemporaryDirectory() as d:
            own, spk = os.path.join(d, "own"), os.path.join(d, "spk")
            os.makedirs(own); os.makedirs(spk)
            open(os.path.join(spk, "Cancion A.MP3"), "wb").close()
            r = self.rule()
            r["songs"]["folder"] = spk
            self.assertEqual(p.find_song_locution(r, "/m/cancion a.mp3"), os.path.join(spk, "Cancion A.MP3"))
            open(os.path.join(own, "cancion a.wav"), "wb").close()
            r["songs"]["own_folder"] = own
            self.assertEqual(p.find_song_locution(r, "/m/Cancion A.flac"), os.path.join(own, "cancion a.wav"))
            self.assertIsNone(p.find_song_locution(r, "/m/otra.mp3"))

    def test_pick_exclusion_with_music_event(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "t.mp3"), "wb").close()
            r = self.rule()
            r["songs"]["folder"] = d
            self.assertIsNotNone(p.pick_song_presenter([r], "/x/t.mp3", 0, 600))
            self.assertIsNone(p.pick_song_presenter([r], "/x/t.mp3", 0, 600, music_event_playing=True))
            r["songs"]["exclude_music_events"] = False
            self.assertIsNotNone(p.pick_song_presenter([r], "/x/t.mp3", 0, 600, music_event_playing=True))
            self.assertIsNone(p.pick_song_presenter([r], "/x/t.mp3", 5, 600))
            r["enabled"] = False
            self.assertIsNone(p.pick_song_presenter([r], "/x/t.mp3", 0, 600))

    def test_normalize_keeps_data_and_clamps(self):
        raw = {"name": "Luis", "enabled": False, "schedules": [{"days": [0, 9, "x"], "start": "7:30", "end": "99:00"},
               {"days": [1], "start": "07:30", "end": "09:00"}], "songs": {"level": 250, "folder": "C:/a"}, "extra": 1}
        r = p.normalize_rule(raw)
        self.assertEqual(r["name"], "Luis")
        self.assertFalse(r["enabled"])
        self.assertEqual(r["schedules"], [{"days": [1], "start": "07:30", "end": "09:00"}])
        self.assertEqual(r["songs"]["level"], 100)
        self.assertEqual(r["songs"]["folder"], "C:/a")
        self.assertEqual(r["pause_call"]["minute"], 0)
        self.assertEqual(p.normalize_rule("basura")["name"], "")


if __name__ == "__main__":
    unittest.main()
