import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from timelist import parse_two_digit_list as p, cartesian_pairs


class T(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(p("08", 0, 23), [8])
        self.assertEqual(p("10, 08;09,08", 0, 23), [8, 9, 10])
    def test_bad(self):
        for text in ("", "8", "24", "ab", "08 09", ",", " , ", "12,24"):
            self.assertIsNone(p(text, 0, 23), text)
    def test_trailing_commas(self):
        self.assertEqual(p("12,", 0, 23), [12])
        self.assertEqual(p(",12", 0, 23), [12])
        self.assertEqual(p("08,,09,", 0, 23), [8, 9])
    def test_allowed(self):
        self.assertEqual(p("29,59", 0, 59, {29, 59}), [29, 59])
        self.assertIsNone(p("30", 0, 59, {29, 59}))
    def test_pairs(self):
        self.assertEqual(cartesian_pairs([8, 9], [0, 30]), [(8, 0), (8, 30), (9, 0), (9, 30)])

if __name__ == "__main__":
    unittest.main()
