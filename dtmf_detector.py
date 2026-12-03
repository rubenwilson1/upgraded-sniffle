import numpy as np
from native_mixer import TonePowerBank, tone_loudest_channel, tone_energy

class DTMFDetector:
    """Streaming detector with 40 ms windows and two-window debounce."""
    keys = ("123A", "456B", "789C", "*0#D")
    def __init__(self, target_code="*", sample_rate=44100, duration_ms=40, gap_ms=3000, threshold=-60):
        self.target_code = target_code.strip().upper()
        self.sample_rate = sample_rate
        self.n = int(sample_rate * .04)
        self.hop = self.n // 2
        t = np.arange(self.n) / sample_rate
        self.window = np.hanning(self.n)
        self.bank = np.exp(-2j*np.pi*np.array([697,770,852,941,1209,1336,1477,1633])[:,None]*t)
        self._tone_power = TonePowerBank(self.bank)
        self.required = max(1, int(np.ceil((duration_ms / 1000 - self.n / sample_rate) / (self.hop / sample_rate))) + 1)
        self.max_gap = max(1, int(gap_ms / 1000 * sample_rate / self.hop))
        self.threshold = 10 ** (threshold / 10)
        self.reset()
    def reset(self):
        self.buffer = np.empty(0)
        self.candidate = None
        self.count = 0
        self.latched = None
        self.sequence = ""
        self.gap = 0
    def process_chunk(self, chunk):
        a = np.asarray(chunk, dtype=float)
        if a.ndim == 2:
            a = a[:, tone_loudest_channel(a)]
        self.buffer = np.concatenate((self.buffer, a))
        matched = False
        while len(self.buffer) >= self.n:
            x, self.buffer = self.buffer[:self.n], self.buffer[self.hop:]
            x = x - x.mean()
            w = x*self.window
            p = self._tone_power.power(w)
            lo, hi = np.argmax(p[:4]), np.argmax(p[4:])+4
            a, b = p[lo], p[hi]
            total = tone_energy(w)*self.n
            key = None
            if tone_energy(x, mean=True) >= self.threshold and min(a,b)>0 and .16 < a/b < 6.3 and a > 4*np.max(np.delete(p[:4],lo)) and b > 4*np.max(np.delete(p[4:],hi-4)) and a+b > .18*total:
                key = self.keys[lo][hi-4]
            if key == self.candidate:
                self.count += 1
            else:
                self.candidate, self.count = key, 1
            self.gap += 1
            if self.gap > self.max_gap:
                self.sequence = ""
            if self.count >= (self.required if key else 1) and key != self.latched:
                self.latched = key
                if key:
                    self.gap = 0
                    self.sequence = (self.sequence+key)[-len(self.target_code):]
                    if self.sequence == self.target_code:
                        matched = True
                        self.sequence = ""
        return matched
