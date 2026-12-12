"""Exercise the same receiver settings tests before building the installer."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
from test_remote_buffer_ms import RemoteBufferMsTest  # noqa: F401,E402
from test_remote_pcm_format_picker import RemotePcmFormatPickerTests  # noqa: F401,E402
from test_remote_users_pcm_picker import RemoteUsersPcmPickerTests  # noqa: F401,E402
