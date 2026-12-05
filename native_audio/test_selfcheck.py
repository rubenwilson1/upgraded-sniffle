"""Autocomprobacion del motor C++ (native_selfcheck.run): en el sandbox debe
pasar entera y producir un informe con todas las secciones."""
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
import native_mixer
import native_selfcheck

pytestmark = pytest.mark.skipif(native_mixer._lib is None, reason="sin libreria nativa")


def test_selfcheck_completo():
    ok, informe = native_selfcheck.run()
    for seccion in ("S1 biblioteca", "S2 mezcla", "S3 ducking", "S4 colas", "S5 bomba"):
        assert seccion in informe
    assert "RESULTADO: TODO CORRECTO" in informe
    assert ok


def test_selfcheck_repetible():
    # Los drivers y colas se crean y destruyen limpiamente entre ejecuciones.
    ok1, _ = native_selfcheck.run()
    ok2, _ = native_selfcheck.run()
    assert ok1 and ok2
