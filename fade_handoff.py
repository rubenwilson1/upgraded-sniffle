"""Resolve an outgoing music cue independently of gain envelopes or file EOF."""
from dataclasses import dataclass
import hashlib
import hmac
import json
import math
import os
import re
import stat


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


def preferred_audible_anchor(cue, *, total_frames, sample_rate, advance, preferred=None, start_seconds=0):
    """Try an earlier entry only when it leaves the same protected floor intact."""
    coordinates = dict(total_frames=total_frames, sample_rate=sample_rate, start_seconds=start_seconds)
    if preferred is not None:
        frame = audible_anchor(cue, advance=preferred, **coordinates)
        if frame is not None:
            return frame
    return audible_anchor(cue, advance=advance, **coordinates)


# Timing of the first incoming sample on marked programme audio.
# This is not an envelope duration or an overlap measured from file EOF.
PROGRAMME_MUSIC_CUE_ADVANCE = .20
PROGRAMME_MUSIC_PREFERRED_ADVANCE = .35


CUE_FILE_NAME = 'puntos-musicales.json'
_MAX_CUE_FILE_BYTES = 256 * 1024
_MAX_MEDIA_BYTES = 256 * 1024 * 1024
_MAX_CATALOG_MEDIA_BYTES = 512 * 1024 * 1024
_MEDIA_EXTENSIONS = frozenset(('.wav', '.mp3', '.ogg', '.flac', '.aac', '.m4a', '.wma', '.opus', '.aiff', '.aif', '.alac'))


def load_verified_cues(manifest_path):
    """Resolve an optional profile-side catalog off the playback/UI threads.

    The catalog binds points to bytes, not just filenames. Older profiles
    need no migration. Missing or invalid records leave existing timing alone.
    """
    try:
        with open(manifest_path, 'rb') as manifest:
            payload = manifest.read(_MAX_CUE_FILE_BYTES + 1)
        if len(payload) > _MAX_CUE_FILE_BYTES:
            return {}
        data = json.loads(payload)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or type(data.get('version')) is not int or data['version'] != 1:
        return {}
    records = data.get('media')
    if not isinstance(records, list) or len(records) > 256:
        return {}
    result, seen = {}, set()
    budget = _MAX_CATALOG_MEDIA_BYTES
    for row in records:
        if not isinstance(row, dict):
            continue
        path, expected = row.get('path'), row.get('sha256')
        point, floor = row.get('point_seconds'), row.get('protected_until_seconds')
        if (not isinstance(path, str) or not os.path.isabs(path) or '://' in path
                or path.startswith(('//', chr(92)*2)) or os.path.splitext(path)[1].lower() not in _MEDIA_EXTENSIONS
                or not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected)
                or type(point) not in (float, int) or type(floor) not in (float, int)
                or not (0 <= floor < point <= 24 * 60 * 60)):
            continue
        key = os.path.normcase(os.path.abspath(path))
        if key in seen:
            result.pop(key, None)
            continue  # No silent winner when two marks target the same source.
        seen.add(key)
        try:
            info = os.stat(path)
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= min(_MAX_MEDIA_BYTES, budget):
                continue
            budget -= info.st_size
            cue = MusicCue.bind(path, point=point, protected_until=floor)
            digest = hashlib.sha256()
            remaining = info.st_size
            with open(path, 'rb') as source:
                while block := source.read(min(256 * 1024, remaining + 1)):
                    remaining -= len(block)
                    if remaining < 0:
                        break
                    digest.update(block)
            if remaining >= 0 and cue.matches(path) and hmac.compare_digest(digest.hexdigest(), expected):
                result[key] = cue
        except (OSError, ValueError):
            continue
    return result


def cue_for_path(catalog, path):
    if not isinstance(path, str) or not os.path.isabs(path):
        return None
    return catalog.get(os.path.normcase(os.path.abspath(path)))
