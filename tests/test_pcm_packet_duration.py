import json
import socket
import tempfile
import unittest
from pathlib import Path

from remote_controller import pcm_accepted_packet_sizes, pcm_packet_sizes
from remote_pcm import PCM_FORMATS, PCM_MAX_PACKET, PCM_PACKET_FIELD, PCM_PACKET_MS
from remote_transport import authenticate, request_token, write_packet
from remote_users import RemoteUsers


class PcmPacketDurationTests(unittest.TestCase):
    def test_all_formats_have_25ms_packets_within_transport_limit(self):
        for code, (rate, channels) in PCM_FORMATS.items():
            with self.subTest(rate=rate, channels=channels):
                sizes = pcm_packet_sizes(rate, channels, PCM_PACKET_MS)
                expected = (rate + 39) // 40
                self.assertIn(expected * channels * 2, sizes)
                self.assertLessEqual(max(sizes), PCM_MAX_PACKET)
                # Migración: el receptor nuevo también admite paquetes antiguos de 5 ms.
                self.assertTrue(set(pcm_packet_sizes(rate, channels, 5)) <= set(pcm_accepted_packet_sizes(rate, channels)))
                self.assertTrue(set(sizes) <= set(pcm_accepted_packet_sizes(rate, channels)))

    def test_handshake_defaults_to_5ms_only_when_the_client_is_old(self):
        with tempfile.TemporaryDirectory() as d:
            store = RemoteUsers(str(Path(d) / 'users.json'))
            store.put('fixture', 'secret', maximum=1536000, create=True)
            left, right = socket.socketpair()
            try:
                write_packet(left, request_token('secret', 1536000, 'fixture'))
                self.assertEqual(authenticate(right, store, 1536000)[3], 25)
                old = {'user': 'fixture', 'password': 'secret', 'bitrate': 1536000}
                write_packet(left, json.dumps(old).encode())
                self.assertEqual(authenticate(right, store, 1536000)[3], 5)
            finally:
                left.close()
                right.close()


if __name__ == '__main__':
    unittest.main()
