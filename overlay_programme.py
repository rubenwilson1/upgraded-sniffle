"""Persist the programme gain for allowed hourly overlays; never a pips gain."""

SETTING = 'overlay_music_percent'


def normalize(value):
    return value if type(value) is int and 0 <= value <= 100 else 100
