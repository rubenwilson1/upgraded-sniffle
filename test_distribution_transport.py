import socket
import unittest
from remote_bridge_http_frames import TunnelFrames, CONTROL, AUDIO
from remote_bridge_http_tls import normalize_host

class DistributionTests(unittest.TestCase):
    def test_frames(self):
        a, b = socket.socketpair()
        with a, b:
            a.settimeout(2)
            b.settimeout(2)
            sender, receiver = TunnelFrames(a), TunnelFrames(b)
            sender.send_control({"op": "ping"})
            self.assertEqual(receiver.receive(), (CONTROL, {"op": "ping"}))
            sender.send_audio("/radio", b"audio")
            self.assertEqual(receiver.receive(), (AUDIO, ("/radio", b"audio")))

    def test_hostnames(self):
        self.assertEqual(normalize_host("Radio.Example.COM."), "radio.example.com")
        self.assertEqual(normalize_host("127.0.0.1"), "127.0.0.1")
        for host in ("../radio", "a..b", "-radio.example", "radio/example"):
            with self.subTest(host=host):
                with self.assertRaises(ValueError):
                    normalize_host(host)

if __name__ == "__main__":
    unittest.main()
