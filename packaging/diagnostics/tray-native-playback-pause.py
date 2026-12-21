"""Distinguish remote holes from output queue starvation using native device clocks.

No real device, user profile, network, or programme input. The scratch playback
clock calls the same queue render function as PortAudio while Python is blocked.
"""
import argparse
import ctypes as c
from pathlib import Path
import sys
import threading
import time

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from native_cycle import KIND_PHYSICAL, NativeCycleDriver, _HOOK
from native_engine import NativeEngine
from native_mixer import NativeAudioQueue, NativeBusQueue, NativePipe, NativePlaybackQueue, _lib
from remote_audio import RemoteAudioRouter
from processor_preview_engine import BlockProcessor

RATE=44100
BLOCK=1024
ROUTES={'principal':441,'master2':441,'monitor':1024}
PAUSE=2.3


def hold_python():
    if sys.platform=='win32':
        sleep=c.PyDLL('kernel32').Sleep
        sleep.argtypes=[c.c_ulong];sleep.restype=None
        sleep(round(PAUSE*1000))
    else:
        sleep=c.PyDLL(None).usleep
        sleep.argtypes=[c.c_uint];sleep.restype=c.c_int
        sleep(round(PAUSE*1e6))


def tone(duration,value=.15):
    n=round(duration*RATE)
    x=(value*np.sin(np.arange(n)*2*np.pi*317/RATE)).astype('float32')
    return np.ascontiguousarray(np.repeat(x[:,None],2,axis=1))


def longest_missing(sizes,frames):
    gaps=np.flatnonzero(np.diff(np.r_[False,sizes<frames,False]))
    return int(max(gaps[1::2]-gaps[::2],default=0))


def attach_processor(drv, pure_native, callback_times):
    # Independent, synthetic settings. Compare the same DSP at the same point,
    # changing only how the pump enters it and where scratch space is owned.
    settings=dict(shape='Dance', bands=[3,2,1.5,2], gain=3.5)
    proc=BlockProcessor(_lib,RATE,settings)
    if not pure_native:
        def python_effect(pcm):
            callback_times.append(time.monotonic())
            return proc.process(pcm)
        drv.set_hook('principal',python_effect)
        return proc.close
    create=_lib.srb_mb_lab_hook_create;create.argtypes=[c.c_void_p,c.c_size_t];create.restype=c.c_void_p
    destroy=_lib.srb_mb_lab_hook_destroy;destroy.argtypes=[c.c_void_p];destroy.restype=None
    hook=c.cast(_lib.srb_mb_lab_hook_run,_HOOK)
    a=BlockProcessor(_lib,RATE,settings);b=BlockProcessor(_lib,RATE,settings)
    ref=create(a.handle,BLOCK);instance=create(proc.handle,BLOCK)
    assert ref and instance
    try:
        rng=np.random.default_rng(597)
        for _ in range(32):
            source=rng.uniform(-.8,.8,(BLOCK,2)).astype(np.float32)
            got=source.copy()
            hook(ref,got.ctypes.data_as(c.POINTER(c.c_float)),BLOCK)
            np.testing.assert_array_equal(got,b.process(source))
    finally:
        destroy(ref);a.close();b.close()
    drv._l.srb_cyc_set_hook(drv._h,drv._dests['principal'],hook,instance)
    print('SRB-TRAY-PROCESSOR pcm_bitwise_equal_frames=32768',flush=True)
    def close():
        destroy(instance)
        proc.close()
    return close


def test(scenario, priorities):
    drv=NativeCycleDriver.open(BLOCK,RATE)
    assert drv is not None
    outputs={};tasks=[];gate=threading.Barrier(1+len(ROUTES))
    source=NativeAudioQueue();src='deck_1_Principal'
    native_clock=_lib.srb_lab_capture_playback_clock
    native_clock.argtypes=[c.c_void_p,c.c_size_t,c.c_double,c.c_size_t,c.c_void_p,c.c_void_p,c.c_void_p]
    native_clock.restype=None
    arrival=scenario=='remote-gap'
    for name,frame in ROUTES.items():
        bus=NativeBusQueue(_lib,BLOCK,8);pb=NativePlaybackQueue(16);pipe=NativePipe(bus,pb)
        pipe.set_mmcss(priorities)
        drv.add_dest(name,KIND_PHYSICAL)
        drv.attach_output(name,bus)
        ticks=round(4.55*RATE/frame); copied=np.zeros(ticks,dtype=np.uintp);peaks=np.zeros(ticks,dtype=np.float32);times=np.zeros(ticks,dtype=np.float64)
        outputs[name]=(bus,pb,pipe,copied,peaks,times)
        def capture(play=pb,frame=frame,ticks=ticks,copied=copied,peaks=peaks,times=times):
            gate.wait()
            native_clock(play.handle,frame,RATE,ticks,copied.ctypes.data,peaks.ctypes.data,times.ctypes.data)
        tasks.append(threading.Thread(target=capture,daemon=True))
    if arrival:
        receiver=RemoteAudioRouter().receivers[0];receiver.enabled=True;receiver.muted=False;receiver.automatic_active=True;receiver.buffer_ms=200
        drv.receiver_config(0,receiver)
        drv.receiver_receive(0,tone(1.0))
    else:
        drv.add_source(src,NativeEngine._flags(src,(),(),None))
        source.append(tone(5.5));drv.attach_queue(src,source)
    visited=[]
    cleanup_effect=lambda:None
    if scenario in ('python-procesor-freeze','native-procesor-freeze'):
        cleanup_effect=attach_processor(drv,scenario=='native-procesor-freeze',visited)
    if scenario=='python-hook-freeze':
        def python_effect(pcm):
            visited.append(time.monotonic())
            return pcm
        drv.set_hook('principal',python_effect)
    try:
        drv.set_params(auto_mask=drv.mask_of(ROUTES) if arrival else 0,slot_order=())
        drv.set_pump_mmcss(priorities)
        assert drv.pump_start()
        time.sleep(.11)
        for t in tasks:t.start()
        gate.wait()
        if arrival:
            # Let the initial audio genuinely run out, not merely be muted.
            time.sleep(.91+PAUSE)
            drv.receiver_receive(0,tone(1.55))
        else:
            time.sleep(.75)
            hold_python()
        for t in tasks:t.join(7);assert not t.is_alive()
        for name,(_,_,pipe,copied,peaks,times) in outputs.items():
            frames=ROUTES[name];elapsed=times-times[0]
            window=(elapsed>=.35)&(elapsed<3.9)
            active=peaks[window];sizes=copied[window]
            quiet_but_full=int(np.count_nonzero((active<.0001)&(sizes==frames)))
            under=int(np.count_nonzero(sizes<frames)); full=int(np.count_nonzero(sizes==0))
            worst=round(longest_missing(sizes,frames)*frames*1000/RATE)
            row=dict(scenario=scenario,name=name,worker_priority=pipe.mmcss_state(),pump_priority=drv.pump_mmcss_state(),
                     missing_callbacks=under,fully_empty_callbacks=full,longest_short_queue_ms=worst,
                     quiet_full_callbacks=quiet_but_full,peak_before=float(np.max(peaks[(elapsed>.30)&(elapsed<.60)])),
                     peak_after=float(np.max(peaks[(elapsed>3.5)&(elapsed<4.1)])))
            print('SRB-TRAY-PAUSE',row,flush=True)
            assert row['peak_before']>.1 and row['peak_after']>.1,row
            if scenario=='remote-gap':assert quiet_but_full>RATE/frames and worst<350,row
            if scenario in ('native-freeze','native-procesor-freeze'):assert worst<350 and quiet_but_full<15,row
            if scenario in ('python-hook-freeze','python-procesor-freeze'):assert full>RATE*1.4/frames and worst>=1600,row
        if scenario in ('python-hook-freeze','python-procesor-freeze'):assert max(np.diff(visited))>1.6
    finally:
        drv.close()
        cleanup_effect()
        for bus,_,pipe,*_ in outputs.values():pipe.close();bus.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('case',choices=('remote-gap','native-freeze','python-hook-freeze','python-procesor-freeze','native-procesor-freeze'))
    p.add_argument('--mmcss',action='store_true')
    a=p.parse_args();test(a.case,a.mmcss)
