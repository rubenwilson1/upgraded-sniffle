import numpy as np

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
        self.reset()
    def reset(self):
        self.buffer = np.empty(0)
        self.latched = False
    def process_chunk(self, chunk):
        a = np.asarray(chunk,dtype=float)
        if a.ndim == 2:
            a = a.mean(axis=1)
        self.buffer = np.concatenate((self.buffer,a))
        matched = False
        while len(self.buffer) >= self.n:
            x = self.buffer[:self.n]
            self.buffer = self.buffer[self.hop:]
            w = (x-x.mean())*self.window
            p = abs(self.bank @ w)**2
            total = np.dot(w,w)*self.n
            valid = total > self.n**2*1e-7 and min(p)> .08*total and sum(p)>.25*total
            if valid and not self.latched:
                matched = True
            self.latched = valid
        return matched
