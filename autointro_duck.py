"""Per-playback AutoIntro duck. No hardware or mixer dependencies."""


def autointro_music_level(rule):
    """Keep the stored 0–100 value; it is the remaining music level."""
    try:
        return max(0, min(100, int(rule.get("volume", 80))))
    except (TypeError, ValueError, OverflowError):
        return 80


class AutoIntroDuck:
    def __init__(self):
        self.request = None
        self.gain = self.origin = self.target = 1.0
        self.started = 0.0
        self.ramps = (0, 0)

    @staticmethod
    def _playing(deck, token):
        return deck.is_playing and deck._play_token == token

    def step(self, now):
        request = self.request
        target = 1.0
        if request is not None:
            voice, token, owner, gain, ramps = request
            if self._playing(voice, token) and self._playing(*owner):
                target = gain
                self.ramps = ramps
            elif self.request is request:
                self.request = None
        if self.target != target:
            self.origin, self.target, self.started = self.gain, target, now
        down, up = self.ramps
        duration = down if self.target < self.origin else up
        fraction = min(1.0, max(0.0, (now - self.started) * 1000 / duration)) if duration > 0 else 1.0
        self.gain = self.origin + (self.target - self.origin) * fraction
        return self.gain
