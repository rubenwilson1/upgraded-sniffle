import datetime
import json
import os
import struct
import threading
import time
import unittest
from types import SimpleNamespace

import native_clock
import native_scheduler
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

    def test_primary_utc_instant_and_disconnection(self):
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
            local = datetime.datetime.fromtimestamp(stamp / 1_000_000)
            self.assertLess(abs((native_clock.now() - local).total_seconds()), .15)
            native_clock.chain_disconnect(1, old)
            self.assertEqual(native_clock.chain_status()[0], 3)
            native_clock.chain_disconnect(1, second)
            self.assertEqual(native_clock.chain_status()[0], 2)
            self.assertLess(abs((native_clock.now() - datetime.datetime.now()).total_seconds()), .15)
        finally:
            native_clock.chain_disconnect(0, first)
            native_clock.chain_disconnect(1, second)

    @unittest.skipUnless(hasattr(time, 'tzset'), 'fixture changes only its own Unix process timezone')
    def test_madrid_origin_costa_rica_system_day_and_hour(self):
        origin = datetime.timezone(datetime.timedelta(hours=1))
        scenarios = [
            (datetime.datetime(2026,12,14,18,1,tzinfo=origin), datetime.datetime(2026,12,14,11,1)),
            (datetime.datetime(2026,12,15,0,1,tzinfo=origin), datetime.datetime(2026,12,14,17,1)),
        ]
        saved = os.environ.get('TZ')
        os.environ['TZ'] = 'CST6'  # isolated UTC-6, not a product setting
        time.tzset()
        try:
            native_clock.configure_chain(dict(send=True,follow=True,source=0),{0:'Fixture'})
            session = native_clock.chain_session(0)
            for source, local in scenarios:
                packet = native_clock.chain_packet()[:12] + struct.pack('!QI',round(source.timestamp()*1e6),90000)
                self.assertTrue(native_clock.chain_accept(0,session,packet))
                now = native_clock.now().replace(microsecond=0)
                self.assertEqual(now,local)
                ev = dict(immediate=True,schedules=[dict(time=local.strftime('%H:%M'),days=[local.weekday()])])
                self.assertEqual(native_scheduler.due_events([ev],now),[ev])
                self.assertEqual(native_scheduler.due_events([dict(ev, emission_dates=[local.date().isoformat()])],now)[0]['emission_dates'],[local.date().isoformat()])
                self.assertFalse(native_scheduler.due_events([dict(ev, emission_dates=['2026-12-15'])],now))
        finally:
            native_clock.chain_disconnect(0,session)
            if saved is None: os.environ.pop('TZ',None)
            else: os.environ['TZ'] = saved
            time.tzset()

    @unittest.skipUnless(hasattr(time, 'tzset'), 'fixture changes only its own Unix process timezone')
    def test_local_summer_transitions_are_not_copied_from_principal(self):
        saved = os.environ.get('TZ')
        # POSIX rules let the fixture run even on a minimal test machine.
        os.environ['TZ'] = 'CET-1CEST,M3.5.0/2,M10.5.0/3'
        time.tzset()
        session = None
        def local(utc):
            stamp = round(utc.timestamp() * 1e6)
            self.assertTrue(native_clock.chain_accept(0,session,marker+struct.pack('!QI',stamp,64800)))
            return native_clock.now().replace(microsecond=0)
        try:
            native_clock.configure_chain(dict(send=True,follow=True,source=0),{0:'Fixture'})
            session = native_clock.chain_session(0)
            marker = native_clock.chain_packet()[:12]
            utc = datetime.timezone.utc
            a,b = [local(datetime.datetime(2026,3,29,h,mn,ss,tzinfo=utc)) for h,mn,ss in ((0,59,59),(1,0,0))]
            self.assertEqual((a.hour,a.minute,a.second,b.hour,b.minute,b.second),(1,59,59,3,0,0))
            a,b = [local(datetime.datetime(2026,10,25,h,30,tzinfo=utc)) for h in (0,1)]
            self.assertEqual((a.hour,b.hour,a.fold,b.fold),(2,2,0,1))
            self.assertNotEqual(a.astimezone().utcoffset(), b.astimezone().utcoffset())
        finally:
            if session: native_clock.chain_disconnect(0,session)
            if saved is None: os.environ.pop('TZ',None)
            else: os.environ['TZ'] = saved
            time.tzset()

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
