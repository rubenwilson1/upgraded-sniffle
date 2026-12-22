"""Resolve an outgoing music cue independently of gain envelopes or file EOF."""
from dataclasses import dataclass
import math
import os


def media_stamp(path):
    st = os.stat(path)
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


@dataclass(frozen=True)
class MusicCue:
    """A point and a voice-safe floor approved for this version of a local file."""
    stamp: tuple
    point_seconds: float
    protected_until_seconds: float

    @classmethod
    def bind(cls, path, *, point, protected_until):
        return cls(media_stamp(path), point, protected_until)

    def matches(self, path):
        try:
            return self.stamp == media_stamp(path)
        except (OSError, ValueError):
            return False


def audible_anchor(cue, *, total_frames, sample_rate, advance, start_seconds=0):
    """Return a PCM frame or None. Never move a cue into a protected region.

    None means the requested anchor cannot be guaranteed. The caller decides
    how to fall back for its route; it must not claim that the cue was used.
    """
    if cue is None or total_frames <= 0 or sample_rate <= 0:
        return None
    values = cue.point_seconds, cue.protected_until_seconds, advance, start_seconds
    if not all(isinstance(x, (float, int)) and math.isfinite(x) and x >= 0 for x in values):
        return None
    start = round(start_seconds * sample_rate)
    point = round(cue.point_seconds * sample_rate) - start
    safe_after = max(0, math.ceil(cue.protected_until_seconds * sample_rate) - start)
    target = point - round(advance * sample_rate)
    return target if 0 <= safe_after <= target <= point < total_frames else None
