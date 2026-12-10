import ast
import logging
import os
import random
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import media_probe_native


def _extract_player_fn():
    """Extrae pick_random_audio_from_folder de player.py sin importar la UI."""
    src = open("player.py", encoding="utf-8").read()
    tree = ast.parse(src)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "pick_random_audio_from_folder")
    ns = {
        "os": os,
        "sys": sys,
        "random": random,
        "logging": logging,
        "threading": threading,
        "media_probe_native": media_probe_native,
        "AUDIO_EXTENSIONS": (".mp3", ".wav", ".ogg"),
        "_random_folder_played": {},
        "_random_folder_lock": threading.Lock(),
    }
    exec(ast.get_source_segment(src, fn), ns)
    return ns["pick_random_audio_from_folder"], ns["_random_folder_played"]


class RandomFolderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.pick, self.played = _extract_player_fn()
        # 1 pista en la raiz y 4 repartidas en subcarpetas anidadas
        self.files = []
        for rel in ("a.mp3", os.path.join("rock", "b.mp3"),
                    os.path.join("pop", "c.mp3"),
                    os.path.join("pop", "80s", "d.mp3"),
                    os.path.join("rock", "e.mp3")):
            p = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(b"ID3")
            self.files.append(p)
        with open(os.path.join(self.root, "nota.txt"), "w") as f:
            f.write("no es audio")

    def tearDown(self):
        self.tmp.cleanup()

    def test_lista_subcarpetas_recursivamente(self):
        listed = media_probe_native.audio_files_recursive(self.root, (".mp3", ".wav", ".ogg"))
        self.assertEqual(sorted(listed), sorted(self.files))

    def test_solo_entran_audios(self):
        listed = media_probe_native.audio_files_recursive(self.root, (".mp3", ".wav", ".ogg"))
        self.assertNotIn(os.path.join(self.root, "nota.txt"), listed)

    def test_no_repite_hasta_agotar_el_pool(self):
        picks = [self.pick(self.root) for _ in range(len(self.files))]
        self.assertEqual(sorted(picks), sorted(self.files))

    def test_al_reiniciar_la_bolsa_no_repite_la_ultima(self):
        picks = [self.pick(self.root) for _ in range(len(self.files))]
        siguiente = self.pick(self.root)
        self.assertNotEqual(siguiente, picks[-1])
        self.assertIn(siguiente, self.files)

    def test_ciclos_completos_sin_repeticion_inmediata(self):
        anterior = None
        for _ in range(40):
            actual = self.pick(self.root)
            self.assertIsNotNone(actual)
            self.assertNotEqual(actual, anterior)
            anterior = actual

    def test_carpeta_con_una_sola_pista_siempre_la_devuelve(self):
        uno = os.path.join(self.root, "solo")
        os.makedirs(uno)
        p = os.path.join(uno, "unica.mp3")
        with open(p, "wb") as f:
            f.write(b"ID3")
        self.assertEqual(self.pick(uno), p)
        self.assertEqual(self.pick(uno), p)

    def test_carpeta_vacia_devuelve_none(self):
        vacia = os.path.join(self.root, "vacia")
        os.makedirs(vacia)
        self.assertIsNone(self.pick(vacia))

    def test_carpeta_inexistente_devuelve_none(self):
        self.assertIsNone(self.pick(os.path.join(self.root, "no-existe")))


if __name__ == "__main__":
    unittest.main()
