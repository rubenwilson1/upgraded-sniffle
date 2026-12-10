import datetime
import json
import os
import struct
import threading
import time
import unittest
from types import SimpleNamespace

import native_clock
import remote_transport as transport


@unittest.skipUnless(native_clock.CHAIN_AVAILABLE, 'requiere reloj C++')
class ChainClockTests(unittest.TestCase):
    def tearDown(self):
        native_clock.configure_chain({}, {})

    def test_multiple_sources_never_selects_automatically(self):
        native_clock.configure_chain(dict(send=True, follow=True, source=-1), {0: 'Uno', 1: 'Dos'})
        session = native_clock.chain_session(0)
        try:
            self.assertTrue(native_clock.chain_accept(0, session, native_clock.chain_packet()))
            self.assertEqual(native_clock.chain_status()[0], 1)
        finally:
            native_clock.chain_disconnect(0, session)

    def test_primary_wall_time_and_disconnection(self):
        native_clock.configure_chain(dict(send=True, follow=True, source=1), {0: 'Uno', 1: 'Dos'})
        old, first, second = [native_clock.chain_session(i) for i in (1, 0, 1)]
        try:
            msg = native_clock.chain_packet()
            self.assertEqual(len(msg), 24)
            stamp = int(time.time() * 1_000_000)
            zone = 9 * 3600  # el principal está en UTC+9, no usa la zona del receptor
            msg = msg[:12] + struct.pack('!QI', stamp, zone + 86400)
            self.assertTrue(native_clock.chain_accept(0, first, msg))
            self.assertTrue(native_clock.chain_accept(1, old, msg))
            self.assertFalse(native_clock.chain_accept(1, second, b'audio'))
            self.assertEqual(native_clock.chain_status()[0], 2)
            self.assertTrue(native_clock.chain_accept(1, second, msg))
            self.assertEqual(native_clock.chain_status()[0], 3)
            principal = datetime.datetime.fromtimestamp(stamp / 1_000_000 + zone, datetime.timezone.utc).replace(tzinfo=None)
            self.assertLess(abs((native_clock.now() - principal).total_seconds()), .15)
            native_clock.chain_disconnect(1, old)
            self.assertEqual(native_clock.chain_status()[0], 3)
            native_clock.chain_disconnect(1, second)
            self.assertEqual(native_clock.chain_status()[0], 2)
            self.assertLess(abs((native_clock.now() - datetime.datetime.now()).total_seconds()), .15)
        finally:
            native_clock.chain_disconnect(0, first)
            native_clock.chain_disconnect(1, second)

    def test_saved_source_still_required_when_only_other_candidate_remains(self):
        native_clock.configure_chain(dict(send=True, follow=True, source=1), {0: 'Uno'})
        session = native_clock.chain_session(0)
        try:
            native_clock.chain_accept(0, session, native_clock.chain_packet())
            self.assertEqual(native_clock.chain_status()[0], 2)
        finally:
            native_clock.chain_disconnect(0, session)

    def test_single_source_and_audio_not_sent_to_clock_decoder(self):
        native_clock.configure_chain(dict(send=True, follow=True), {0: 'Uno'})
        stopped = threading.Event()
        received = []
        def audio(packet):
            self.assertEqual(native_clock.chain_status()[0], 3)
            received.append(packet)
            stopped.set()
        receiver = SimpleNamespace(clock_index=0, stop_event=stopped, on_packet=audio)
        def frame(packet):
            return struct.pack('!H', len(packet)) + packet
        import io
        payload = io.BytesIO(frame(native_clock.chain_packet()) + frame(b'Opus'))
        transport._receive_audio(receiver, SimpleNamespace(recv=payload.read))
        self.assertEqual(received, [b'Opus'])
        self.assertEqual(native_clock.chain_status()[0], 2)

    def test_older_hello_does_not_ask_for_clock_packets(self):
        self.assertNotIn('srb_clock_v1', json.loads(transport.request_token('test', 128000, 'test')))
        self.assertTrue(json.loads(transport.request_token('test', 128000, 'test', 0))['srb_clock_v1'])
        self.assertEqual(native_clock.chain_packet(), b'')


if __name__ == '__main__':
    unittest.main()
