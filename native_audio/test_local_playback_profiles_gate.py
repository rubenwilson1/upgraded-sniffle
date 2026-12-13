"""Run the local playback profile checks in the Windows installer workflow."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
from test_device_playback_buffer import DevicePlaybackBufferTests  # noqa: F401,E402
from test_performance_profile_buffer import PerformanceProfileBufferTests  # noqa: F401,E402
