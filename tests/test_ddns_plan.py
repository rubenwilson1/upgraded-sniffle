import unittest
from urllib.parse import parse_qs, urlsplit

from ddns_plan import DYNDNS_ENDPOINTS, build_request, classify_result, parse_interval_minutes


class DdnsPlanTests(unittest.TestCase):
    def test_provider_endpoints_and_parameters(self):
        for kind, base in DYNDNS_ENDPOINTS.items():
            r = build_request(kind, "198.51.100.42", host="Radio.example.", username="fixture", secret="test-only")
            self.assertTrue(r.url.startswith(base + "?"))
            query = parse_qs(urlsplit(r.url).query)
            self.assertEqual(query["hostname"], ["Radio.example"])
            self.assertEqual(query["myip"], ["198.51.100.42"])
            self.assertEqual("system" in query, kind == "ovh")
            self.assertTrue(r.authorization.startswith("Basic "))
            self.assertNotIn(r.authorization, repr(r))

    def test_cpanel_webcall_and_custom_placeholder_are_secret(self):
        url = "https://fixture.invalid/cpanelwebcall/test-only"
        r = build_request("cpanel_url", "198.51.100.42", secret=url)
        self.assertEqual(r.url, url)
        self.assertEqual(r.authorization, "")
        self.assertNotIn(url, repr(r))
        r = build_request("custom_url", "198.51.100.42", secret="https://fixture.invalid/?a={ip}&b={ip}")
        self.assertEqual(r.url, "https://fixture.invalid/?a=198.51.100.42&b=198.51.100.42")

    def test_rejects_bad_host_and_insecure_urls_without_echoing_input(self):
        for value in ("http://fixture.invalid/test-secret", "https://user:test-secret@fixture.invalid/",
                      "https://{ip}/test-secret", "https://fixture.invalid:0/test-secret"):
            with self.assertRaises(ValueError) as error:
                build_request("cpanel_url", "198.51.100.42", secret=value)
            self.assertNotIn("test-secret", str(error.exception))
        with self.assertRaises(ValueError):
            build_request("noip", "198.51.100.42", host="host&myip=other", username="fixture", secret="test")

    def test_http_failure_overrides_body_and_body_is_not_echoed(self):
        self.assertEqual(classify_result("noip", 401, "good 198.51.100.42"), ("error", "HTTP 401"))
        self.assertEqual(classify_result("ovh", 200, "nochg 198.51.100.42"), ("unchanged", "sin cambios"))
        self.assertEqual(classify_result("dyndns", 200, "good 198.51.100.42"), ("updated", "actualizado"))
        self.assertNotIn("secret", str(classify_result("noip", 200, "secret")))
        self.assertEqual(classify_result("cpanel_url", 200, "test" )[0], "accepted")

    def test_minutes_can_be_typed_starting_at_one(self):
        self.assertEqual(parse_interval_minutes("1"), 1)
        self.assertEqual(parse_interval_minutes(" 17 "), 17)
        for raw in (0, -1, True, "1.5", "NaN", "", 525601):
            with self.assertRaises(ValueError):
                parse_interval_minutes(raw)
