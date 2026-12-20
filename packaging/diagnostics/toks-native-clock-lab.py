"""Proof-only: prepared hourly pips in the native cycle while Python cannot run."""
import argparse
import ctypes
from datetime import datetime, timezone
from pathlib import Path
import queue
import sys
import threading
import time

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

parser=argparse.ArgumentParser()
parser.add_argument('route',choices=('relay','remote','motor-parado','procesado-callback','fifo-interfaz','fifo-python'))
parser.add_argument('--utc-epoch',type=int,help='schedule actual selected civil slot via its UTC epoch')
opts=parser.parse_args()
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from native_cycle import NativeCycleDriver,KIND_ENCODER,KIND_MASTER,KIND_RECORD,KIND_PHYSICAL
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
arm=lib.srb_cyc_lab_overlay_utc; arm.argtypes=[ptr,ctypes.c_int,fptr,z,ctypes.c_int64];arm.restype=ctypes.c_int
utc=lib.srb_clock_utc_us;utc.argtypes=[];utc.restype=ctypes.c_int64
clock_offset=lib.srb_clock_offset_us;clock_offset.argtypes=[];clock_offset.restype=ctypes.c_int64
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

q=NativeAudioQueue()
relay_tone=(.26*np.sin(2*np.pi*317*np.arange(fs*10)/fs)).astype(np.float32)
signal=np.repeat(relay_tone[:,None],2,axis=1)
q.append(signal)
d.add_source('deck_90_Toks',0)
if opts.route!='remote':
    d.add_source('relay',0);d.attach_queue('relay',q,0)
    dry=NativeAudioQueue();dry.append(signal);d.attach_queue('relay',dry,1)
else:
    d.attach_receiver(0,q)
captures={}
use_bounded=opts.route.startswith('fifo-')
capacities={'encoder':8,'recorder':8,'monitor':3,'server-send':8} if use_bounded else {}
destinations={'master':KIND_MASTER,'encoder':KIND_ENCODER,'encoder-flat':KIND_ENCODER,
              'recorder':KIND_RECORD,'recorder-flat':KIND_RECORD,'monitor':KIND_PHYSICAL,
              'monitor-excluded':KIND_PHYSICAL}
for name,kind in destinations.items():
    routes={'deck_90_Toks':False,'relay':True} if name=='monitor-excluded' else None
    d.add_dest(name,kind,routes=routes,variant=1 if name.endswith('-flat') else 0)
    captures[name]=NativeBusQueue(native_mixer._lib,block,capacities.get(name,600))
    d.attach_output(name,captures[name])
captures['server-send']=NativeBusQueue(native_mixer._lib,block,capacities.get('server-send',600))
d.attach_server(captures['server-send'])
d.server_config(True,('deck_90_Toks','relay') if opts.route!='remote' else ('deck_90_Toks',),
                remote_indices=[0] if opts.route=='remote' else ())
if opts.route=='remote':
    d.receiver_config(0,ReceiverConfig('fixture',enabled=True,muted=False,automatic_active=True,
                                      buffer_ms=120,fade_in=0.,fade_out=0.))
callback_calls=[]
if opts.route=='procesado-callback':
    def processed(pcm):
        callback_calls.append(time.monotonic());return pcm
    d.set_hook('encoder',processed)
d.set_params(auto_mask=d.mask_of(n for n in destinations if n!='master'))
short,long=fs//10,fs//2
pips=time_pips(0,5*fs+long,1000,short,long,fs,fs,20,round(.005*fs))
assert pips is not None
pips=np.ascontiguousarray(pips,dtype=np.float32)
assert pips.shape==(5*fs+long,2)

def pump(for_seconds):
    limit=time.monotonic()+for_seconds
    while time.monotonic()<limit:
        app.processEvents();time.sleep(.004)

drain_stop=threading.Event()
drained={n:[] for n in capacities}
workers=[]
for name in capacities:
    def drain(n=name):
        output=captures[n]
        while not drain_stop.is_set():
            try:
                chunk=output.get(.030)
            except queue.Empty:
                continue
            if chunk is not None:drained[n].append(chunk[:,0].copy())
    worker=threading.Thread(target=drain,daemon=True);worker.start();workers.append(worker)


def take_pcm(output):
    clips=[]
    while True:
        try:
            chunk=output.get_nowait()
        except queue.Empty:
            break
        if chunk is not None:clips.append(chunk[:,0].copy())
    return np.concatenate(clips)


def measure(pcm, expect, expected_relay):
    n=fs//100;phase=np.arange(n)/fs
    basis=np.array([fn(2*np.pi*f*phase) for f in (317,1000) for fn in (np.sin,np.cos)]).T
    fit=pcm[:len(pcm)//n*n].reshape(-1,n)@np.linalg.pinv(basis).T
    relay,pulse=np.linalg.norm(fit.reshape(-1,2,2),axis=2).T
    runs=np.flatnonzero(np.diff(np.r_[False,pulse>.07,False])).reshape(-1,2)
    if not expect:
        assert len(runs)==0 and abs(np.median(relay[-92:-48])-expected_relay)<.012,runs
        return dict(pulses=0,relay=round(float(np.median(relay[-92:-48])),4))
    assert len(runs)==6,runs
    gaps=np.diff(runs[:,0])*10
    assert np.max(np.abs(gaps-1000))<=10,runs
    assert np.all((runs[:5,1]-runs[:5,0])*10<=110) and 480<=(runs[-1,1]-runs[-1,0])*10<=510,runs
    heard=np.concatenate([np.arange(a,b) for a,b in runs])
    levels=[float(np.median(relay[heard[0]-28:heard[0]-5])),float(np.median(relay[heard])),
            float(np.median(relay[heard[-1]+3:heard[-1]+25]))]
    assert all(abs(x-expected_relay)<.012 for x in levels),levels
    assert np.percentile(relay[heard],5)>expected_relay-.02
    return dict(pulses=len(runs),relay_levels=[round(x,4) for x in levels],gaps_ms=gaps.tolist())

try:
    if opts.route=='motor-parado':
        when=utc()+200_000
        assert arm(d._h,d._sources['deck_90_Toks'],pips.ctypes.data_as(fptr),len(pips),when)
        pump(.34)
        assert status()[3]==0 and not d.pump_running()
        try:
            captures['master'].get_nowait()
            raise AssertionError('Unexpected output for a stopped engine')
        except queue.Empty:
            pass
        print('PIPS-UTC motor-parado: no hay PCM; no se decide qué hacer al reanudar',flush=True)
    else:
        target_us=opts.utc_epoch*1_000_000 if opts.utc_epoch else (utc()//1_000_000+3)*1_000_000
        while target_us-utc()>1_750_000:
            pump(.03)
        assert target_us-utc()>1_050_000,(target_us,utc())
        assert d.pump_start();pump(.62)
        assert arm(d._h,d._sources['deck_90_Toks'],pips.ctypes.data_as(fptr),len(pips),target_us)
        assert not arm(d._h,d._sources['deck_90_Toks'],pips.ctypes.data_as(fptr),len(pips),target_us)
        while target_us-utc()>340_000:
            pump(.004)
        last_tick=qt_ticks[-1];qt0=utc()
        if opts.route=='fifo-interfaz': time.sleep(.70)
        else: freeze(700)
        qt1=utc()
        assert qt_ticks[-1]==last_tick and qt0<target_us<qt1,(qt0,target_us,qt1)
        active,target,first,sent=status()
        target_utc=datetime.fromtimestamp(target_us/1e6,timezone.utc).isoformat()
        if callback_calls:
            assert sent==0 and active!=2,(active,sent)
            print('PIPS-UTC procesado-callback',dict(target_utc=target_utc,frames_during_freeze=sent,
                                                  callbacks=len(callback_calls),native_output_continuous=False),flush=True)
        else:
            assert active==1 and sent>short and 0<=first-target<=.075,(active,target,first,sent)
            while target_us+5_850_000>utc():
                pump(.025)
            d.pump_stop()
            pump(.1)
            drain_stop.set()
            for worker in workers: worker.join(2.)
            mode,target,first,sent=status()
            assert mode==2 and sent==len(pips)
            measurements={}
            for name,output in captures.items():
                drops=d.output_drops(name) if name in destinations else None
                if name in capacities and opts.route=='fifo-python':
                    if drops is not None: assert drops>0,(name,drops)
                    measurements[name]=dict(drops=drops,native_buffers=capacities[name],verified_pcm=False)
                    continue
                if drops is not None: assert drops==0,(name,drops)
                try:
                    audio=np.concatenate(drained[name]) if name in drained else take_pcm(output)
                    measures=measure(audio,name!='monitor-excluded',
                                     0. if (opts.route,name)==('remote','master') else .26)
                except AssertionError as exc:
                    raise AssertionError((opts.route,name,exc.args)) from exc
                measurements[name]=measures
                print('PIPS-DEST',opts.route,name,measures,flush=True)
            print('PIPS-UTC',opts.route,dict(target_utc=target_utc,correction_us=clock_offset(),sent_frames=sent,
                  start_delta_ms=round((first-target)*1000,3),ui_hold_ms=round((qt1-qt0)/1000),python_blocked=opts.route!='fifo-interfaz',
                  duplicate_arm_rejected=True,destinations=measurements,actual_hardware=False),flush=True)
finally:
    drain_stop.set()
    for worker in workers: worker.join(2.)
    qt.stop();d.close()
