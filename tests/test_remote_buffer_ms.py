import unittest
from remote_audio import RemoteAudioRouter


class RemoteBufferMsTest(unittest.TestCase):
    def test_default_and_roundtrip(self):
        r = RemoteAudioRouter()
        self.assertEqual(r.receivers[0].buffer_ms, 400)
        cfg = r.export_config()
        cfg["receivers"][0]["buffer_ms"] = 750
        cfg["receivers"][1]["buffer_ms"] = 5
        cfg["receivers"][2]["buffer_ms"] = "x"
        del cfg["receivers"][3]["buffer_ms"]
        r.load_config(cfg)
        self.assertEqual([x.buffer_ms for x in r.receivers[:4]], [750, 150, 400, 400])
        self.assertEqual(r.export_config()["receivers"][0]["buffer_ms"], 750)


if __name__ == "__main__":
    unittest.main()
