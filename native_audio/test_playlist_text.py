from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tempfile
import unittest
from unittest.mock import patch
from playlist_text import playlist_text, write_playlist_text

class PlaylistTextTests(unittest.TestCase):
    def test_redacts_local_paths_and_urls_and_keeps_order(self):
        entries = [r'C:\Private\Artist - Canción.mp3', 'https://user:pw@example.org/radio?token=ABC',
                   r'\\server\Share\10. Tema.wav', 'file:///C:/Carpeta/Se%C3%B1al.ogg',
                   '[LOCUCIÓN HORARIA]', '[SRB-TONE:{"code":"secret"}]', r'[ALEATORIA]C:\private',
                   'artist\ntrack.wav', r'C:\Private\Artist - Canción.mp3']
        self.assertEqual(playlist_text(entries).splitlines(),
           ['1. Artist - Canción','2. Audio en línea','3. 10. Tema','4. Señal','5. Locución horaria',
            '6. Tono','7. Pista aleatoria','8. artist track','9. Artist - Canción'])

    def test_retains_existing_file_if_write_cannot_finish(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Lista.txt'
            path.write_bytes(b'keep')
            with patch('playlist_text.os.replace', side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    write_playlist_text(path, ['row.mp3'])
            self.assertEqual(list(Path(folder).iterdir()), [path])
            self.assertEqual(path.read_bytes(), b'keep')
            write_playlist_text(path, ['canción.mp3'])
            self.assertEqual(path.read_bytes(), '1. canción\r\n'.encode('utf-8-sig'))
