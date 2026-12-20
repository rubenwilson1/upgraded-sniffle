"""Proof-only: prepared hourly pips in the native cycle while Python cannot run."""
import argparse
import ctypes
from pathlib import Path
import queue
import sys
import time

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

parser=argparse.ArgumentParser()
parser.add_argument('route',choices=('relay','remote','motor-parado'))
opts=parser.parse_args()
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from native_cycle import NativeCycleDriver,KIND_ENCODER
import native_mixer
from native_mixer import NativeAudioQueue, NativeBusQueue, time_pips
from remote_audio import ReceiverConfig

fs,block=44100,1024
d=NativeCycleDriver.open(block,fs)
assert d is not None
app=QApplication([])
qt_ticks=[]
qt=QTimer();qt.setInterval(10);qt.timeout.connect(lambda: qt_ticks.append(time.monotonic()));qt.start()
lib=d._l
ptr=ctypes.c_void_p; fptr=ctypes.POINTER(ctypes.c_float); dbl=ctypes.c_double; z=ctypes.c_size_t
arm=lib.srb_cyc_lab_overlay_at; arm.argtypes=[ptr,ctypes.c_int,fptr,z,dbl];arm.restype=ctypes.c_int
probe=lib.srb_cyc_lab_overlay_probe; probe.argtypes=[ptr,ctypes.POINTER(dbl),ctypes.POINTER(dbl),ctypes.POINTER(z)];probe.restype=ctypes.c_int

def status():
    target,first,sent=dbl(),dbl(),z()
    mode=probe(d._h,ctypes.byref(target),ctypes.byref(first),ctypes.byref(sent))
    return mode,target.value,first.value,sent.value

# PyDLL deliberately holds the CPython GIL through this call, unlike time.sleep.
if sys.platform=='win32':
    block_python=ctypes.PyDLL('kernel32.dll').Sleep
    block_python.argtypes=[ctypes.c_ulong];block_python.restype=None
    def freeze(ms): block_python(ms)
else:
    block_python=ctypes.PyDLL(None).usleep
    block_python.argtypes=[ctypes.c_uint];block_python.restype=ctypes.c_int
    def freeze(ms): assert block_python(1000*ms)==0

q=NativeAudioQueue();q_output=NativeBusQueue(native_mixer._lib,block,600)
relay_tone=(.26*np.sin(2*np.pi*317*np.arange(fs*10)/fs)).astype(np.float32)
signal=np.repeat(relay_tone[:,None],2,axis=1)
q.append(signal)
d.add_source('deck_90_Toks',0)
if opts.route!='remote':
    d.add_source('relay',0);d.attach_queue('relay',q,0)
else:
    d.attach_receiver(0,q)
d.add_dest('encoder:lab',KIND_ENCODER)
if opts.route=='remote':
    d.receiver_config(0,ReceiverConfig('fixture',enabled=True,muted=False,automatic_active=True,
                                      buffer_ms=120,fade_in=0.,fade_out=0.))
d.attach_output('encoder:lab',q_output)
d.set_params(auto_mask=d.mask_of(['encoder:lab']))
short,long=fs//10,fs//2
pips=time_pips(0,5*fs+long,1000,short,long,fs,fs,20,round(.005*fs))
assert pips is not None
pips=np.ascontiguousarray(pips,dtype=np.float32)
assert pips.shape==(5*fs+long,2)

def pump(for_seconds):
    limit=time.monotonic()+for_seconds
    while time.monotonic()<limit:
        app.processEvents();time.sleep(.004)

try:
    if opts.route=='motor-parado':
        assert arm(d._h,d._sources['deck_90_Toks'],pips.ctypes.data_as(fptr),len(pips),.2)
        pump(.34)
        assert status()[3]==0 and not d.pump_running()
        try:
            q_output.get_nowait()
            raise AssertionError('Unexpected output for a stopped engine')
        except queue.Empty:
            pass
        print('PIPS-NATIVE motor-parado: no hay PCM; la prueba no fija un comportamiento al reanudar',flush=True)
    else:
        assert d.pump_start();pump(.75)
        assert arm(d._h,d._sources['deck_90_Toks'],pips.ctypes.data_as(fptr),len(pips),.55)
        assert not arm(d._h,d._sources['deck_90_Toks'],pips.ctypes.data_as(fptr),len(pips),.55)
        pump(.20)
        last_tick=qt_ticks[-1]
        freeze(700)
        assert qt_ticks[-1]==last_tick
        active,target,first,sent=status()
        assert active==1 and sent>short and 0<=first-target<=.075,(active,target,first,sent)
        pump(5.65)
        d.pump_stop()
        mode,target,first,sent=status()
        assert mode==2 and sent==len(pips)
        assert d.output_drops('encoder:lab')==0
        clips=[]
        while True:
            try:
                chunk=q_output.get_nowait()
            except queue.Empty:
                break
            if chunk is not None:clips.append(chunk[:,0].copy())
        pcm=np.concatenate(clips)
        n=fs//100;phase=np.arange(n)/fs
        basis=np.array([fn(2*np.pi*f*phase) for f in (317,1000) for fn in (np.sin,np.cos)]).T
        fit=pcm[:len(pcm)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
        relay,pulse=np.linalg.norm(fit.reshape(-1,2,2),axis=2).T
        runs=np.flatnonzero(np.diff(np.r_[False,pulse>.07,False])).reshape(-1,2)
        assert len(runs)==6,runs
        assert np.max(np.abs(np.diff(runs[:,0])-100))<=1,runs
        heard=np.concatenate([np.arange(a,b) for a,b in runs])
        levels=[float(np.median(relay[heard[0]-28:heard[0]-5])),float(np.median(relay[heard])),
                float(np.median(relay[heard[-1]+4:heard[-1]+30]))]
        assert all(abs(x-.26)<.012 for x in levels),levels
        assert np.percentile(relay[heard],5)>.24
        print('PIPS-NATIVE',opts.route,dict(pulses=len(runs),frames=sent,start_delta_ms=round((first-target)*1000,3),
              relay_levels=[round(x,4) for x in levels],gaps_ms=(np.diff(runs[:,0])*10).tolist(),
              python_block_ms=700,engine_stayed_live=True),flush=True)
finally:
    qt.stop();d.close()
