"""Known cold failure. Only generated tock/voice fixture PCM, not studio audio.

Run 50868050281, trial 5; symmetric seven 10 ms bins around the failure.
"""
import base64
import hashlib
import zlib
import numpy as np
from pcm_cold_spectral_guard import EARLY_LEVEL_LIMIT, early_news_level

SAMPLE_RATE=44100
WINDOW=441
VOICE_START=3*WINDOW+415
CHECKSUM='3b9caf273e448416943d8dd9ac6d851e19f73daa885bfe671834b800789b3319'
CAPTURE=(
    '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'
)


def run():
    raw=zlib.decompress(base64.b64decode(CAPTURE,validate=True))
    assert hashlib.sha256(raw).hexdigest()==CHECKSUM and len(raw)==7*WINDOW*4
    pcm=np.frombuffer(raw,dtype='<f4')
    phase=2*np.pi*np.arange(WINDOW)/SAMPLE_RATE
    p=np.linalg.pinv(np.array([fn(phase*f) for f in (317,2123,761,1000) for fn in (np.sin,np.cos)]).T).T
    def measure(a):
        b=np.linalg.norm((a.reshape(-1,WINDOW)@p).reshape(-1,4,2),axis=2)
        return early_news_level(a,SAMPLE_RATE,WINDOW,b,4,VOICE_START,2123.)
    base,details=measure(pcm)
    assert details and details['used_samples']==WINDOW and details['raw_window']>EARLY_LEVEL_LIMIT
    assert details['residual_window']<.00001 and base<EARLY_LEVEL_LIMIT, (base,details)
    verified=[]
    for gain, expected in ((.024,True),(.026,False),(.050,False)):
        for shift in (0,np.pi/2,np.pi):
            trial=pcm.copy()
            trial[3*WINDOW:4*WINDOW] += gain*np.sin(phase*2123+shift)
            measured,_=measure(trial)
            assert (measured<EARLY_LEVEL_LIMIT)==expected,(gain,shift,measured)
            assert abs(measured-gain)<.00001,(gain,shift,measured)
            verified.append((gain,round(measured,7)))
    print('PASS EARLY-NEWS-RESIDUE retained window',details,'SHA-256',CHECKSUM, 'controls',verified,flush=True)


if __name__=='__main__':
    run()
