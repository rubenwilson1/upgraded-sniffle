"""Gate the dev installer on desktop icon and PCM negotiation regressions."""
import shutil
import sys
import unittest

from tests.test_hide_shortcut import (  # noqa: F401
    HideLogicTests, ParseShortcutTests, RegisterGuardTests, WiringTests,
)
from tests.test_pcm_packet_duration import PcmPacketDurationTests  # noqa: F401


@unittest.skipUnless(sys.platform == 'win32', 'Windows build gate')
class WindowsLoopbackPrerequisite(unittest.TestCase):
    def test_openssl_is_available_for_pcm_loopback(self):
        self.assertIsNotNone(shutil.which('openssl'), 'PCM loopback must run, not skip')
