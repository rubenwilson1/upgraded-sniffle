"""Run DDNS regressions, including real Windows-user DPAPI with a synthetic value."""
import sys
import unittest
from tests.test_ddns_plan import DdnsPlanTests  # noqa: F401
from tests.test_ddns_profile import DdnsProfileTests  # noqa: F401
from tests.test_ddns_service import DdnsServiceTests  # noqa: F401
from tests.test_ddns_ui import DdnsUiTests  # noqa: F401
from ddns_profile import protect_secret, reveal_secret


@unittest.skipUnless(sys.platform == 'win32', 'Windows DPAPI')
class WindowsDdnsCredentialsTest(unittest.TestCase):
    def test_dpapi_roundtrip(self):
        secret = 'offline-fixture-only'
        blob = protect_secret(secret)
        self.assertNotIn(secret, blob)
        self.assertEqual(reveal_secret(blob), secret)
