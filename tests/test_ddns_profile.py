import unittest
from unittest.mock import patch

from ddns_profile import make_provider, protect_secret


class DdnsProfileTests(unittest.TestCase):
    def setUp(self):
        self.values = dict(kind="cpanel_url", name="Fixture", minutes="1",
                           secret="https://fixture.invalid/cpanelwebcall/test-only")

    def test_does_not_persist_plaintext_and_defaults_to_disabled(self):
        out = make_provider(self.values, protect=lambda value: "fake-opaque-dpapi")
        self.assertNotIn("test-only", repr(out))
        self.assertFalse(out["enabled"])
        self.assertEqual(out["minutes"], 1)

    def test_blank_same_provider_edit_reuses_blob_without_decrypting(self):
        old = make_provider(self.values, protect=lambda value: "fake-opaque-dpapi")
        result = make_provider(dict(self.values, secret="", name="New name"), old)
        self.assertEqual(result["secret_dpapi"], old["secret_dpapi"])
        self.assertEqual(result["id"], old["id"])

    def test_provider_change_never_reuses_other_credential(self):
        old = make_provider(self.values, protect=lambda value: "fake-opaque-dpapi")
        with self.assertRaises(ValueError):
            make_provider(dict(self.values, kind="custom_url", secret=""), old)

    def test_save_fails_closed_if_windows_credential_store_fails(self):
        def failure(value):
            raise RuntimeError(value)
        with self.assertRaises(ValueError) as err:
            make_provider(self.values, protect=failure)
        self.assertNotIn("test-only", str(err.exception))
        with patch("ddns_profile.sys.platform", "linux"), self.assertRaises(ValueError):
            protect_secret(self.values["secret"])
