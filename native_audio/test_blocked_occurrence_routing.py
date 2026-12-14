"""Run the programme clock regression in the Windows native installer gate."""
import importlib.util
from pathlib import Path
import unittest


def load_tests(loader, standard_tests, pattern):
    source = Path(__file__).resolve().parents[1] / "tests" / "test_event_priority_dispatch.py"
    spec = importlib.util.spec_from_file_location("event_priority_routing_fixture", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return unittest.TestSuite((standard_tests, loader.loadTestsFromModule(module)))
