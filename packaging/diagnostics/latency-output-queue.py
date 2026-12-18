"""Actual C++ output FIFO with a simulated device clock, no device or encoders."""
import json
import math
from pathlib import Path
import sys
import time

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from native_mixer import NativePlaybackQueue

RATE, BLOCK = 44100, 1024


def run(buffer_ms, stalls_ms):
    reserve=max(2,math.ceil(buffer_ms*RATE/(1000*BLOCK)))
    fifo=NativePlaybackQueue(reserve*2+4)
    blank=np.zeros((BLOCK,2),dtype=np.float32)
    out=np.zeros_like(blank)
    for _ in range(reserve):
        fifo.put_nowait(blank)
    total=2000
    stats=dict(underflow=0,driver=0)
    epochs = {200,550,900,1250,1600}
    # A producer stall begins just before its expected write on these ticks.
    due = [(i * BLOCK/RATE) + max((max(0,gap/1000-(i-index)*BLOCK/RATE) for index,gap in zip(sorted(epochs),stalls_ms) if 0<=i-index<=12),default=0.) for i in range(total)]
    stamps={}
    full=0
    missing_frames=0
    phase_cpu=time.process_time()
    n=0
    for tick in range(total):
        now=tick*BLOCK/RATE
        while n<total and due[n]<=now+1e-10:
            value=(n+1)/(total+1)
            try:
                values=np.full((BLOCK,2),value,dtype=np.float32)
                fifo.put_nowait(values)
                stamps[n+1]=now
            except Exception as exc:
                import queue
                if not isinstance(exc,queue.Full):
                    raise
                full+=1
            n+=1
        received=fifo.render(out)
        missing_frames += BLOCK - received
        if received:
            index=round(float(out[0,0])*(total+1))
            if index:
                stamps[index]=now-stamps[index]
    fifo.update_stats(stats)
    latencies=[1000*stamps[x] for x in range(1,150) if x in stamps]
    return dict(setting_ms=buffer_ms,reserve_blocks=reserve,nominal_queue_ms=round(reserve*BLOCK*1000/RATE,3),
                median_steady_queue_ms=round(float(np.median(latencies)),3), simulated_seconds=round(total*BLOCK/RATE,2),
                underrun_callbacks=stats['underflow'], missing_frames=missing_frames, overflows=full, fifo_process_cpu_ms=round((time.process_time()-phase_cpu)*1000,2))


if __name__=='__main__':
    for name,stalls in (('sin_tiron',(0,0,0,0,0)), ('tirones_mixtos',(20,35,50,75,100))):
        for buffer_ms in (100,50):
            print(json.dumps(dict(case=name, **run(buffer_ms,stalls)),ensure_ascii=False),flush=True)
