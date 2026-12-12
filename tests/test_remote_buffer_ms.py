import copy
import unittest
from remote_audio import RemoteAudioRouter


class RemoteBufferMsTest(unittest.TestCase):
    def test_existing_profile_all_slots_reset_once_without_touching_routes(self):
        router = RemoteAudioRouter()
        self.assertEqual([x.buffer_ms for x in router.receivers], [50] * 10)
        cfg = router.export_config()
        cfg.pop('receiver_buffer_policy_v1')
        for i, row in enumerate(cfg['receivers']):
            row.update(name=f'Fixture {i}', buffer_ms=400 + i * 50,
                       monitor_destinations=['monitor2'], username=f'user{i}',
                       address='fixture.invalid', mode='direct')
        cfg['send_sources'] = ['mic_1']
        original = copy.deepcopy(cfg)
        router.load_config(cfg)
        self.assertEqual(cfg, original)
        actual = router.export_config()
        self.assertTrue(actual['receiver_buffer_policy_v1'])
        self.assertEqual(actual['previous_receiver_buffers'], [400 + i * 50 for i in range(10)])
        for original_row, new_row in zip(original['receivers'], actual['receivers']):
            self.assertEqual(new_row, dict(original_row, buffer_ms=50))
        self.assertEqual(actual['send_sources'], original['send_sources'])
        self.assertFalse(any(x.enabled for x in router.receivers))
        actual['receivers'][0]['buffer_ms'] = 200
        router.load_config(actual)
        self.assertEqual(router.receivers[0].buffer_ms, 200)

    def test_new_default_and_invalid_values(self):
        router = RemoteAudioRouter()
        cfg = router.export_config()
        cfg['receivers'][0]['buffer_ms'] = 'wrong'
        cfg['receivers'][1]['buffer_ms'] = 5
        cfg['receivers'][2]['buffer_ms'] = 99999
        router.load_config(cfg)
        self.assertEqual([r.buffer_ms for r in router.receivers[:3]], [50, 50, 3000])

    def test_buffer_reset_preserves_legacy_format_untouched(self):
        # Combinado PCM + 50 ms: el búfer se migra a 50, pero el formato
        # Opus guardado NO se convierte ni se toca; la recepción sigue
        # detenida hasta elegir PCM conscientemente.
        router = RemoteAudioRouter()
        cfg = router.export_config()
        cfg.pop('receiver_buffer_policy_v1', None)
        cfg['receivers'][0].update(name='Legada', buffer_ms=900, bitrate=128000,
                                   address='fixture.invalid', username='u',
                                   monitor_destinations=['monitor2'])
        cfg['receivers'][1].update(name='PCM', buffer_ms=150, bitrate=1536000)
        router.load_config(cfg)
        actual = router.export_config()
        self.assertEqual(actual['receivers'][0]['buffer_ms'], 50)
        self.assertEqual(actual['receivers'][0]['bitrate'], 128000)
        self.assertEqual(actual['receivers'][1]['buffer_ms'], 50)
        self.assertEqual(actual['receivers'][1]['bitrate'], 1536000)
        self.assertEqual(actual['previous_receiver_buffers'][:2], [900, 150])
        self.assertFalse(any(x.enabled for x in router.receivers))
