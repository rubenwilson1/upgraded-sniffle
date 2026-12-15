"""Source admission and continuity tests, with no open network connections."""
import queue
import threading
import unittest
from unittest.mock import Mock, patch

import server


class IntegratedSourceOwnershipTests(unittest.TestCase):
    def setUp(self):
        hub = patch.object(server.NativeAudienceHub, 'open', return_value=None)
        hub.start()
        self.addCleanup(hub.stop)
        self.port = server.ServerPortInstance('127.0.0.1', 0)
        self.mount = self.port.register_mount({'mount': '/test'})
        self.on_air = Mock()

    def test_second_encoder_stays_out_and_listener_keeps_its_stream(self):
        self.assertTrue(self.mount.reserve_source(self.on_air))
        self.assertTrue(self.mount.activate_source(self.on_air, {'ice-name': 'On air'}))
        started = self.mount.started_at
        listener = self.mount.add_listener()
        self.assertTrue(self.mount.broadcast(b'first', self.on_air))
        for method in ('SOURCE', 'PUT', 'Shoutcast'):
            with self.subTest(method=method):
                incoming = Mock()
                with patch.object(self.port, '_pump_source_stream') as pump:
                    if method == 'Shoutcast':
                        self.port._handle_shoutcast_source(incoming, self.mount, b'')
                        self.assertTrue(incoming.sendall.call_args.args[0].startswith(b'ERROR'))
                    else:
                        self.port._handle_icecast_source(incoming, method, '/test',
                            {'ice-name': 'Other', 'content-type': 'audio/ogg', 'expect': '100-continue'}, b'')
                        self.assertTrue(incoming.sendall.call_args.args[0].startswith(b'HTTP/1.0 409'))
                    pump.assert_not_called()
                    incoming.close.assert_called_once_with()
                self.assertIs(self.mount.source_socket, self.on_air)
                self.assertTrue(self.mount.source_connected)
                self.assertEqual((self.mount.name, self.mount.content_type, self.mount.started_at),
                                 ('On air', 'audio/mpeg', started))
                self.assertFalse(self.mount.broadcast(b'not admitted', incoming))
        self.assertTrue(self.mount.broadcast(b'continued', self.on_air))
        self.assertEqual([listener.get_nowait(), listener.get_nowait()], [b'first', b'continued'])
        with self.assertRaises(queue.Empty):
            listener.get_nowait()
        self.on_air.shutdown.assert_not_called()
        self.on_air.close.assert_not_called()

    def test_reservation_is_atomic_and_stale_release_is_ignored(self):
        candidates = (object(), object())
        ready = threading.Barrier(2)
        wins = queue.Queue()
        def try_reserve(candidate):
            ready.wait(timeout=2)
            wins.put((candidate, self.mount.reserve_source(candidate)))
        threads = [threading.Thread(target=try_reserve, args=(a,)) for a in candidates]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=2)
            self.assertFalse(thread.is_alive())
        results = [wins.get(timeout=1), wins.get(timeout=1)]
        self.assertEqual(sum(ok for _, ok in results), 1)
        first = next(a for a, ok in results if ok)
        second = next(a for a, ok in results if not ok)
        self.assertFalse(self.mount.source_connected)
        self.assertTrue(self.mount.activate_source(first))
        self.mount.release_source(second)
        self.assertIs(self.mount.source_socket, first)
        self.mount.release_source(first)
        self.assertTrue(self.mount.reserve_source(second))
        self.assertTrue(self.mount.activate_source(second))
        self.mount.release_source(first)
        self.assertIs(self.mount.source_socket, second)
        self.assertTrue(self.mount.source_connected)

    def test_handshake_failure_releases_reservation_and_accepts_next_source(self):
        failed = Mock()
        failed.sendall.side_effect = OSError('simulated disconnect')
        with self.assertRaises(OSError):
            self.port._handle_icecast_source(failed, 'SOURCE', '/test', {}, b'')
        failed.close.assert_called_once_with()
        self.assertIsNone(self.mount.source_socket)
        self.assertFalse(self.mount.source_connected)
        good = Mock()
        def in_pump(conn, mount, initial):
            self.assertIs(conn, good)
            self.assertIs(mount.source_socket, good)
            self.assertTrue(mount.source_connected)
            self.assertTrue(mount.broadcast(b'good', good))
        with patch.object(self.port, '_pump_source_stream', side_effect=in_pump) as pump:
            self.port._handle_icecast_source(good, 'SOURCE', '/test', {}, b'')
            pump.assert_called_once()
        self.assertIsNone(self.mount.source_socket)
        self.assertFalse(self.mount.source_connected)

    def test_shoutcast_normal_finish_allows_intentional_reconnect(self):
        first, subsequent = Mock(), Mock()
        with patch.object(self.port, '_pump_source_stream') as pump:
            self.port._handle_shoutcast_source(first, self.mount, b'\r\n\r\n')
            self.assertIsNone(self.mount.source_socket)
            self.port._handle_shoutcast_source(subsequent, self.mount, b'\r\n\r\n')
            self.assertEqual(pump.call_count, 2)
        self.assertIn(b'OK2', first.sendall.call_args.args[0])
        self.assertIn(b'OK2', subsequent.sendall.call_args.args[0])
        self.assertIsNone(self.mount.source_socket)

    def test_other_mount_has_independent_owner(self):
        other = self.port.register_mount({'mount': '/second'})
        self.assertTrue(self.mount.reserve_source(self.on_air))
        self.assertTrue(other.reserve_source(object()))
        self.assertIs(self.mount.source_socket, self.on_air)
