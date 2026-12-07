import ast
import json
import logging
import os
import random
import sys
import tempfile
import unittest


def _manager_class(data_dir):
    src = open("main_app.py", encoding="utf-8").read()
    for node in ast.parse(src).body:
        if isinstance(node, ast.ClassDef) and node.name == "RotFileManager":
            ns = {"os": os, "json": json, "random": random, "logging": logging, "sys": sys, "DATA_DIR": data_dir}
            exec(ast.get_source_segment(src, node), ns)
            return ns["RotFileManager"]
    raise AssertionError("falta RotFileManager")


class RotPositionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.rot = os.path.join(self.d, "a.rot")
        with open(self.rot, "w", encoding="utf-8") as f:
            f.write("/x/1.mp3\n/x/2.mp3\n/x/3.mp3\n")
        self.M = _manager_class(self.d)

    def tearDown(self):
        self.tmp.cleanup()

    def test_starts_at_one_and_advances_each_play(self):
        m = self.M()
        self.assertEqual(m.get_position(self.rot), 1)
        self.assertEqual(m.get_next_track_from_rot(self.rot), "/x/1.mp3")
        self.assertEqual(m.get_position(self.rot), 2)
        self.assertEqual(m.get_next_track_from_rot(self.rot), "/x/2.mp3")
        self.assertEqual(m.get_next_track_from_rot(self.rot), "/x/3.mp3")
        self.assertEqual(m.get_position(self.rot), 1)

    def test_legacy_position_argument_is_ignored(self):
        m = self.M()
        self.assertEqual(m.get_next_track_from_rot(self.rot, 3), "/x/1.mp3")
        self.assertEqual(m.get_next_track_from_rot(self.rot, 3), "/x/2.mp3")

    def test_set_position_and_persist_across_restart(self):
        m = self.M()
        m.set_position(self.rot, 3)
        self.assertEqual(m.get_next_track_from_rot(self.rot), "/x/3.mp3")
        m2 = self.M()
        self.assertEqual(m2.get_position(self.rot), 1)
        m2.set_position(self.rot, 2)
        m3 = self.M()
        self.assertEqual(m3.get_position(self.rot), 2)
        self.assertEqual(m3.get_next_track_from_rot(self.rot), "/x/2.mp3")

    def test_suspend_persist_does_not_write(self):
        m = self.M()
        m.suspend_persist = True
        m.get_next_track_from_rot(self.rot)
        self.assertFalse(os.path.exists(os.path.join(self.d, "rot_positions.json")))

    def test_random_does_not_move_position(self):
        m = self.M()
        m.get_next_track_from_rot(self.rot, 0, True)
        self.assertEqual(m.get_position(self.rot), 1)

    def test_reset_and_clamp(self):
        m = self.M()
        m.set_position(self.rot, 3)
        m.reset(self.rot)
        self.assertEqual(m.get_position(self.rot), 1)
        m.set_position(self.rot, 9)
        self.assertEqual(m.get_position(self.rot), 1)


if __name__ == "__main__":
    unittest.main()
