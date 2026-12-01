import socket
import unittest
import tempfile
from remote_bridge_credentials import Credentials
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

class CredentialTests(unittest.TestCase):
    def test_distribution_permission(self):
        with tempfile.TemporaryDirectory() as root:
            credentials = Credentials(root)
            credentials.put_user("radio", "test-password")
            self.assertFalse(credentials.authorize_distribution("radio", "test-password"))
            credentials.set_distribution("radio", True)
            self.assertTrue(credentials.authorize_distribution("radio", "test-password"))
            self.assertFalse(credentials.authorize_distribution("radio", "wrong"))
            credentials.set_enabled("radio", False)
            self.assertFalse(credentials.authorize_distribution("radio", "test-password"))

class AudienceTests(unittest.TestCase):
    def test_head_and_capacity(self):
        from remote_bridge_http_origin import OriginMountFeed
        from unittest.mock import Mock
        frames = Mock()
        mount = Mock()
        mount.http_auth_enabled = False
        mount.reserve_remote_listener.side_effect = [200, 503]
        feed = OriginMountFeed(frames, lambda: {"/radio": mount})
        def request(n, head=False):
            feed.control({"op": "authorize", "id": str(n).zfill(32),
                          "mount": "/radio", "secure": True, "head": head})
            return frames.send_control.call_args.args[0]["status"]
        self.assertEqual(request(1), 200)
        self.assertEqual(request(2), 503)
        self.assertEqual(request(3, True), 200)
        self.assertEqual(mount.reserve_remote_listener.call_count, 2)
        self.assertEqual(len(feed.reservations), 1)
        feed.release(str(1).zfill(32))
        self.assertFalse(feed.reservations)
        mount.release_remote_listener.assert_called_once_with(str(1).zfill(32))

    def test_private_head(self):
        from remote_bridge_http_origin import OriginMountFeed
        from unittest.mock import Mock
        frames, mount = Mock(), Mock()
        mount.http_auth_enabled = True
        mount.check_listener_credentials.return_value = False
        feed = OriginMountFeed(frames, lambda: {"/radio": mount})
        for secure, expected in ((False, 403), (True, 401)):
            feed.control({"op": "authorize", "id": "0"*32, "mount": "/radio",
                          "secure": secure, "head": True})
            self.assertEqual(frames.send_control.call_args.args[0]["status"], expected)
        mount.reserve_remote_listener.assert_not_called()

class ReconnectionTests(unittest.TestCase):
    def test_registry_reconnect(self):
        from remote_bridge_http_sessions import OriginRegistry, OriginSession, Audience
        from unittest.mock import Mock
        registry = OriginRegistry()
        old = OriginSession("radio", Mock())
        listener = Audience("/radio")
        old.audience[listener.id] = listener
        registry.register(old)
        registry.remove(old)
        self.assertTrue(listener.closed.is_set())
        self.assertTrue(old.closed.is_set())
        self.assertIsNone(registry.get("radio"))
        new = OriginSession("radio", Mock())
        registry.register(new)
        registry.remove(old)
        self.assertIs(registry.get("radio"), new)
        self.assertEqual(registry.statistics()["listeners"], 0)

if __name__ == "__main__":
    unittest.main()
