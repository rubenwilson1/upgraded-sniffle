import io
import unittest
import urllib.error
from unittest.mock import patch

from ddns_service import DdnsService, IP_LOOKUP, fetch


class ImmediateWorker:
    def submit(self, function, *args):
        function(*args)

    def shutdown(self, **args):
        pass


class DdnsServiceTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.ip = '1.1.1.1'
        self.calls = []
        self.reply = (200, 'good 1.1.1.1')
        self.rows = [dict(id='id', kind='noip', enabled=True, host='station.example', name='Station',
                          minutes=1, username='fixture', secret_dpapi='opaque')]
        self.s = DdnsService(get=self.get, unlock=lambda _: 'fixture-secret', clock=lambda: self.now,
                              executor=ImmediateWorker())

    def get(self, url, auth=''):
        self.calls.append((url, auth))
        if url == IP_LOOKUP:
            return 200, self.ip
        return self.reply

    def checks(self, seconds=0):
        self.now += seconds
        self.s.tick()
        self.s.tick()
        return len([url for url, _ in self.calls if url != IP_LOOKUP])

    def test_runs_enabled_at_manual_interval_and_updates_only_when_ip_changes(self):
        self.s.configure(self.rows)
        self.assertEqual(self.checks(), 1)
        self.ip = '8.8.8.8'
        self.assertEqual(self.checks(59), 1)
        self.assertEqual(self.checks(1), 2)
        self.s.configure([dict(self.rows[0])])
        self.assertEqual(self.checks(60), 2)
        self.assertEqual(self.s.statuses(), {'id': 'actualizado'})
        self.assertEqual(len([url for url, _ in self.calls if url == IP_LOOKUP]), 3)

    def test_loads_disabled_and_rejects_private_ip_without_provider_call(self):
        self.s.configure([dict(self.rows[0], enabled=False)])
        self.assertEqual(self.checks(), 0)
        self.assertFalse(self.calls)
        self.ip = '192.168.1.1'
        self.s.configure(self.rows)
        self.assertEqual(self.checks(), 0)
        self.assertEqual(self.s.statuses(), {'id': 'No se pudo comprobar la IPv4 pública'})

    def test_provider_error_pauses_until_change_and_never_echoes_body(self):
        self.reply = (401, 'echoed-token')
        self.s.configure(self.rows)
        self.assertEqual(self.checks(), 1)
        self.assertNotIn('echoed-token', str(self.s.statuses()))
        self.assertEqual(self.checks(99999), 1)
        self.s.configure([dict(self.rows[0], name='changed')])
        self.assertEqual(self.checks(), 2)

    def test_rate_limit_uses_at_least_thirty_minutes_and_shutdown_stops_work(self):
        self.reply = (429, '')
        self.s.configure(self.rows)
        self.assertEqual(self.checks(), 1)
        self.assertEqual(self.checks(1799), 1)
        self.assertEqual(self.checks(1), 2)
        self.s.close()
        self.assertEqual(self.checks(1800), 2)

    def test_http_transport_uses_no_redirect_and_no_proxy(self):
        with patch('ddns_service.urllib.request.build_opener') as make:
            make.return_value.open.side_effect = urllib.error.HTTPError(
                'https://fixture.invalid/', 302, '', {}, io.BytesIO(b'untrusted-body'))
            self.assertEqual(fetch('https://fixture.invalid/', 'Basic synthetic'), (302, ''))
            proxy, redirect = make.call_args.args
            self.assertEqual(proxy.proxies, {})
            self.assertIsNone(redirect.redirect_request(None, None, 302, '', {}, 'https://other.invalid/'))
