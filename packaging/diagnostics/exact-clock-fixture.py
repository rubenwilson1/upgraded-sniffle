"""Synthetic loopback SNTP and WAV verification for unmodified 495 EXE."""
import datetime as dt
import math
from pathlib import Path
import socket
import struct
import sys
import time
import wave

NTP_EPOCH = 2208988800


def ntp_stamp(value):
    instant = value + NTP_EPOCH
    sec = math.floor(instant)
    return struct.pack('!II', sec & 0xFFFFFFFF, int((instant-sec) * 2**32))


def serve(root):
    target = dt.datetime.now(dt.timezone.utc).replace(hour=17, minute=0, second=0, microsecond=0)
    offset = target.timestamp() - time.time() - 45
    (root / 'test-weekday.txt').write_text(str(target.weekday()))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(('127.0.0.1', 123))
        s.settimeout(1.0)
        (root / 'sntp-ready').touch()
        end = time.monotonic() + 140
        while time.monotonic() < end:
            try:
                req, addr = s.recvfrom(1024)
            except TimeoutError:
                continue
            if len(req) < 48 or addr[0] != '127.0.0.1' or req[0] & 7 != 3:
                continue
            reply = bytearray(48)
            reply[0:2] = b'\x24\x01'
            reply[24:32] = req[40:48]
            reply[32:40] = ntp_stamp(time.time() + offset)
            reply[40:48] = ntp_stamp(time.time() + offset)
            s.sendto(reply, addr)
            (root / 'sntp-replied').touch()


def generate(root):
    fs = 44100
    for name, hz, seconds in [('h11m00.wav',317,1.0),('bulletin.wav',1031,.7)]:
        with wave.open(str(root / name), 'wb') as out:
            out.setparams((2,2,fs,0,'NONE','not compressed'))
            samples = [int(8000*math.sin(2*math.pi*hz*i/fs)) for i in range(round(fs*seconds))]
            out.writeframes(b''.join(struct.pack('<hh', x, x) for x in samples))


def verify(root):
    import numpy as np
    files = list((root / 'record').glob('*.wav'))
    if len(files) != 1:
        raise AssertionError(f'Expected one external WAV, got {files}')
    with wave.open(str(files[0]), 'rb') as f:
        fs, ch = f.getframerate(), f.getnchannels()
        assert f.getsampwidth() == 2 and ch == 2
        pcm = np.frombuffer(f.readframes(f.getnframes()),dtype='<i2').reshape(-1,ch)[:,0] / 32768.0
    n = round(.01*fs)
    t = np.arange(n)/fs
    basis = np.array([fn(2*np.pi*hz*t) for hz in (317,1031) for fn in (np.sin,np.cos)]).T
    windows = pcm[:len(pcm)//n*n].reshape(-1,n)
    band = np.linalg.norm((windows@np.linalg.pinv(basis).T).reshape(-1,2,2),axis=2)
    voice, news = [np.flatnonzero(band[:,i]>.055) for i in range(2)]
    assert len(voice)>=92 and len(news)>=62, (len(voice),len(news),float(np.max(np.abs(pcm))))
    assert 0<=news[0]-voice[-1]<=40,(voice[-1],news[0])
    mixed = np.flatnonzero((band[:,0]>.055)&(band[:,1]>.055))
    assert len(mixed)<=1 and all(k==news[0] for k in mixed), mixed
    # The common 10-ms bin can straddle a clean handoff, but exclude sustained overlap.
    print('PASS exact 495 locally recorded WAV, Costa Rica 11:00, voice/first bulletin frames:',
          int(voice[0]),int(voice[-1]),int(news[0]),len(mixed),flush=True)


if __name__ == '__main__':
    mode, folder = sys.argv[1:]
    {'serve':serve,'generate':generate,'verify':verify}[mode](Path(folder))
