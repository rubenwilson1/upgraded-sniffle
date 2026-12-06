import ast
import logging
import os
import queue
import socket
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock


def _encoder_class():
    tree = ast.parse(Path(__file__).resolve().parents[1].joinpath("stream_encoder.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Encoder")
    ns = dict(uuid=uuid, threading=threading, queue=queue, time=time, logging=logging, os=os, socket=socket,
              NativeEncoderQueue=MagicMock(), EncoderReconnectLoop=MagicMock(), np=MagicMock())
    exec(compile(ast.Module(body=[cls], type_ignores=[]), "<encoder>", "exec"), ns)
    return ns["Encoder"]


class ShoutcastPortTests(unittest.TestCase):
    def test_saved_port_migrates_once(self):
        Encoder = _encoder_class()
        old = Encoder.from_dict({"server_type": "Shoutcast v1", "port": 8001})
        self.assertEqual(old.port, 8000)
        saved = old.to_dict()
        self.assertTrue(saved["sc_listen_port"])
        self.assertEqual(Encoder.from_dict(saved).port, 8000)

    def test_other_servers_keep_their_port(self):
        Encoder = _encoder_class()
        self.assertEqual(Encoder.from_dict({"server_type": "Icecast Externo", "port": 8000}).port, 8000)
        self.assertEqual(Encoder.from_dict({"server_type": "Servidor Integrado", "port": 8000}).port, 8000)


if __name__ == "__main__":
    unittest.main()
