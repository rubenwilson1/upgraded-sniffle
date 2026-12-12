"""Run the hourly lookup cases in the Windows installer's native test gate."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
from test_time_announcement_search import TimeAnnouncementSearchTests  # noqa: F401,E402
