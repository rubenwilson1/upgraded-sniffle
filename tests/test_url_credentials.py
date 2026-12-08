import unittest
from urllib.parse import unquote
from player import split_url_credentials, encode_url_credentials


class UrlCredentialsTest(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(split_url_credentials("http://u:p@h:8000/m"), ("http://h:8000/m", "u", "p"))

    def test_no_credentials(self):
        self.assertEqual(split_url_credentials("http://h:8000/m?a=b@c"), ("http://h:8000/m?a=b@c", None, None))

    def test_special_characters_raw(self):
        for pw in ("p@ss", "p:ss", "p/ss", "p#ss", "p?ss", "a@b/c#d?e:f", "100%", "ñandú ü"):
            clean, user, password = split_url_credentials("https://us:%s@host.example:8443/live.mp3?x=1" % pw)
            self.assertEqual((clean, user, password), ("https://host.example:8443/live.mp3?x=1", "us", pw), pw)

    def test_percent_encoded(self):
        clean, user, password = split_url_credentials("http://us%40er:p%2Fss%23@h/m")
        self.assertEqual((clean, user, password), ("http://h/m", "us@er", "p/ss#"))

    def test_encode_roundtrip(self):
        enc = encode_url_credentials("http://u:p@s#/x?y@h:80/m")
        self.assertEqual(enc, "http://u:p%40s%23%2Fx%3Fy@h:80/m")
        clean, user, password = split_url_credentials(enc)
        self.assertEqual((clean, user, password), ("http://h:80/m", "u", "p@s#/x?y"))

    def test_empty_password(self):
        self.assertEqual(split_url_credentials("http://u@h/m"), ("http://h/m", "u", ""))


if __name__ == "__main__":
    unittest.main()
