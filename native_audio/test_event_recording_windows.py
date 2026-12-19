"""Diagnostic branch only: use the isolated Windows runner for the bulletin.

The normal Windows suite still discovers test_informativo_windows directly.
The lab workflow entry point has a separate queue and cannot publish a build.
"""
from native_audio.test_informativo_windows import InformativoWindows  # noqa: F401
