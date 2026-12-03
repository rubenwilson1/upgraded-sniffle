import numpy as np
from native_mixer import TonePowerBank, tone_loudest_channel, tone_energy

def generate_mf(f1, f2, duration=1.0, sample_rate=44100):
    if not 10 <= f1 < sample_rate/2 or not 10 <= f2 < sample_rate/2 or f1 == f2:
        raise ValueError("Frecuencias MF inválidas")
    t = np.arange(int(duration*sample_rate))/sample_rate
    return (.35*(np.sin(2*np.pi*f1*t)+np.sin(2*np.pi*f2*t))).astype(np.float32)

class MFDetector:
    def __init__(self, f1, f2, sample_rate=44100):
        generate_mf(f1,f2,.001,sample_rate)
        self.n = int(sample_rate*max(.12, 4/min(f1,f2), 3/abs(f1-f2)))
        self.hop = self.n//2
        t = np.arange(self.n)/sample_rate
        self.window = np.hanning(self.n)
        self.bank = np.exp(-2j*np.pi*np.array([f1,f2])[:,None]*t)
        self._tone_power = TonePowerBank(self.bank)
        self.reset()
    def reset(self):
        self.buffer = np.empty(0)
        self.latched = False
    def process_chunk(self, chunk):
        a = np.asarray(chunk,dtype=float)
        if a.ndim == 2:
            a = a[:, tone_loudest_channel(a)]
        self.buffer = np.concatenate((self.buffer,a))
        matched = False
        while len(self.buffer) >= self.n:
            x = self.buffer[:self.n]
            self.buffer = self.buffer[self.hop:]
            w = (x-x.mean())*self.window
            p = self._tone_power.power(w)
            total = tone_energy(w)*self.n
            valid = total > self.n**2*1e-7 and min(p)> .08*total and sum(p)>.25*total
            if valid and not self.latched:
                matched = True
            self.latched = valid
        return matched


def parse_low_mf(code):
    values = tuple(float(v.strip().replace(",", ".")) for v in code.split(";"))
    if not 1 <= len(values) <= 16 or any(not 5 <= v <= 100 for v in values):
        raise ValueError("Frecuencias MF: 5 a 100 Hz, separadas por punto y coma")
    return values

class LowMFSequenceDetector:
    def __init__(self, frequencies, duration=2.0, gap=5.0, sample_rate=44100, threshold=-50):
        self.freqs = tuple(frequencies)
        self.sr = sample_rate
        self.n = int(sample_rate * min(duration, max(1.0, 5/min(self.freqs))))
        self.hop = max(1, sample_rate//10)
        self.duration = max(duration, self.n/sample_rate)
        self.gap = gap
        self.threshold = 10**(threshold/10)
        self.window = np.hanning(self.n)
        self.bank = np.exp(-2j*np.pi*np.array(self.freqs)[:,None]*np.arange(self.n)/sample_rate)
        self._tone_power = TonePowerBank(self.bank)
        self.reset()
    def reset(self):
        self.buffer = np.empty(0)
        self.index = 0
        self.held = 0.
        self.wait = 0.
        self.latched = False
        self.previous = None
    def process_chunk(self, chunk):
        a = np.asarray(chunk,dtype=float)
        if a.ndim == 2:
            a = a[:, tone_loudest_channel(a)]
        self.buffer = np.concatenate((self.buffer,a))
        matched = False
        dt = self.hop/self.sr
        while len(self.buffer)>=self.n:
            x = self.buffer[:self.n]
            self.buffer = self.buffer[self.hop:]
            x = x-x.mean()
            w = x*self.window
            total = tone_energy(w)*self.n
            p = self._tone_power.power(w)
            key = None
            if total>0 and tone_energy(x, mean=True)>=self.threshold and max(p)>.18*total:
                key = self.freqs[int(np.argmax(p))]
            if key != self.previous:
                self.held = 0.
                self.latched = False
                self.previous = key
            if self.index:
                self.wait += dt
                if self.wait>self.gap+self.duration:
                    self.index=0
            if key == self.freqs[self.index] and not self.latched:
                self.held += dt
                if self.held + 1e-9 >= max(dt,self.duration-self.n/self.sr):
                    self.latched=True
                    self.index+=1
                    self.wait=0.
                    if self.index==len(self.freqs):
                        matched=True
                        self.index=0
        return matched
