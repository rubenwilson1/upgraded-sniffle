"""Measure actual settings window and native tray actions against PCM delivery."""
import argparse
import ctypes
import os
import queue
import subprocess
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QApplication

p=argparse.ArgumentParser()
p.add_argument('case',choices=('reposo','opciones','bandeja','opciones-densas','carga-cpu','control-qt','control-python'))
p.add_argument('--procesor',action='store_true')
p.add_argument('--carga',action='store_true')
a=p.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-ui-audio-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','UiAudioLab']
    sys.path.insert(0,os.environ.get('SRB_UI_FIXTURE_APP_ROOT',str(Path(__file__).resolve().parents[2])))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    from native_cycle import NativeCycleDriver
    native_start=NativeCycleDriver.pump_start
    master_taps={}
    def tapped_start(self):
        q=m.NativeBusQueue(native_mixer._lib,self.block,256)
        self.attach_output('master',q)
        master_taps[self]=q  # keep the native queue alive until shutdown
        return native_start(self)
    NativeCycleDriver.pump_start=tapped_start
    def drain_master(q):
        out=[]
        while len(out)<256:
            try:block=q.get_nowait()
            except queue.Empty:break
            if block is not None:out.append(block)
        return out
    sys.excepthook=sys.__excepthook__
    for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,name,lambda *args,**kw:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    m.sd.query_devices=lambda *a,**kw:[];m.accessibility.speak_player=lambda *a,**kw:None
    m._keep_windows_audio_timing();sys.setswitchinterval(.002)
    app=QApplication([])
    accessible=m.AccessibleForms(app);app.installEventFilter(accessible)
    w=m.RadioAutomationMainWindow();e=w.audio_engine;bus=e.master_bus
    for name in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,name).stop()
    encoder_manager.stop_auto_connect()
    fs=bus.sample_rate;frames=bus.block_size
    capture={name:[] for name in ('encoder','grabador','monitor','server')};lock=threading.Lock()
    def store(name,pcm):
        with lock:capture[name].append((time.perf_counter(),pcm.copy()))
    class Sink:
        _op_lock=threading.RLock();id='fixture';volume=100;processed=True;is_connected=True;auto_connect=False;send_metadata=False
        procesor=False;agc=False
        def send_audio(self,pcm,*a,**kw):store('encoder',pcm)
        def disconnect(self,*a,**kw): pass
    class Recorder:
        is_recording=True;processed=True;use_vst=False;use_procesor=False;use_agc=False
        def write_audio(self,pcm,*a,**kw):store('grabador',pcm)
    sink=Sink()
    if a.procesor:
        bus._processor_master_override=True
        sink.procesor=True;sink.processed=False
    encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    bus.recorder=Recorder()
    if a.procesor:bus.recorder.use_procesor=True
    def physical_capture(name,pcm):
        if name=='monitor' and pcm is not None:store('monitor',pcm)
    bus._output=physical_capture  # deliberately never opens a device
    m.audio_config.monitor_enabled=True;m.audio_config.monitor_device_id=0
    m.audio_config.output_effects['monitor']['procesor']=a.procesor
    bus.remote_audio.server_enabled=True
    bus.remote_audio.send_sources=['deck_1_Principal']
    bus.remote_server_use_procesor=a.procesor
    halt=threading.Event()
    def drain_server():
        while not halt.is_set():
            try:pcm=bus.remote_send_queue.get(timeout=.04)
            except queue.Empty:continue
            if pcm is not None:store('server',pcm)
    server_reader=threading.Thread(target=drain_server,daemon=True);server_reader.start()
    source=Path(tmp,'tono.wav')
    t=np.arange(12*fs)/fs
    waveform=np.column_stack((.24*np.sin(2*np.pi*317*t),.23*np.sin(2*np.pi*701*t)))
    sf.write(source,waveform,fs,subtype='FLOAT')
    def pump(seconds):
        until=time.perf_counter()+seconds
        while time.perf_counter()<until:
            app.processEvents();time.sleep(.003)
    phases={};first=[]
    class MeasureShow(QObject):
        def eventFilter(self,obj,event):
            if event.type()==QEvent.Show:
                first.append(time.perf_counter())
            return False
    filter=MeasureShow()
    if a.case=='opciones-densas':
        ad_data=w._publicidad_config_data()
        ad_data['times']=[dict(name='Pase '+str(i),days='1,2,3,4,5,6,7',time=f'{i//60:02d}:{i%60:02d}:00') for i in range(360)]
        ad_data['fillers']=[dict(name='Relleno '+str(i),folders=[str(Path(tmp)/str(i))],windows=[dict(days=list(range(7)),start='00:00',end='23:59')]) for i in range(32)]
        w._publicidad_config_data=lambda:ad_data
    workers=[]
    def cpu_affinity():
        if sys.platform=='win32':
            from ctypes import wintypes
            k=ctypes.WinDLL('kernel32',use_last_error=True)
            k.GetCurrentProcess.restype=wintypes.HANDLE
            k.GetProcessAffinityMask.argtypes=(wintypes.HANDLE,ctypes.POINTER(ctypes.c_size_t),ctypes.POINTER(ctypes.c_size_t))
            k.SetProcessAffinityMask.argtypes=(wintypes.HANDLE,ctypes.c_size_t)
            old=ctypes.c_size_t();system=ctypes.c_size_t()
            h=k.GetCurrentProcess()
            if not k.GetProcessAffinityMask(h,ctypes.byref(old),ctypes.byref(system)):raise ctypes.WinError(ctypes.get_last_error())
            chosen=old.value & -old.value
            if not k.SetProcessAffinityMask(h,chosen):raise ctypes.WinError(ctypes.get_last_error())
            return chosen
        chosen=min(os.sched_getaffinity(0));os.sched_setaffinity(0,{chosen});return chosen
    pressure=a.carga or a.case=='carga-cpu'
    constrained=cpu_affinity() if pressure else None
    def take_pressure():
        snippet='''
import ctypes,os,sys,time
n=int(sys.argv[1])
if sys.platform=='win32':
    k=ctypes.windll.kernel32;k.GetCurrentProcess.restype=ctypes.c_void_p
    k.SetProcessAffinityMask.argtypes=(ctypes.c_void_p,ctypes.c_size_t)
    assert k.SetProcessAffinityMask(k.GetCurrentProcess(),n)
else:os.sched_setaffinity(0,{n})
end=time.monotonic()+2.0
x=1
while time.monotonic()<end:
    for i in range(9000):x=(x*1664525+1013904223)&0xffffffff
'''
        for _ in range(3):workers.append(subprocess.Popen([sys.executable,'-c',snippet,str(constrained)]))
        pump(.22)
        assert all(p.poll() is None for p in workers)
    try:
        w.show();w.activateWindow();pump(.2)
        e.player_principal.play_track(str(source),-2,100,engine=e,use_dsp=False,send_to_broadcast=True,config=m.audio_config)
        pump(.8)
        assert bus._npumped_driver is not None and bus._npumped_driver.pump_running()
        before=dict(bus._physical_queue_drops)
        assert set(bus._ndriver_out_attached)>={'encoder:fixture','recording','monitor'},bus._ndriver_out_attached
        if a.procesor:
            assert {'encoder:fixture','recording','output:monitor','server'} <= bus._procesor_engines.keys(),bus._procesor_engines.keys()
        baseline=time.perf_counter()
        pump(.30)
        if pressure:take_pressure()
        driver_before=bus._npumped_driver
        tap=master_taps[driver_before]
        pre_master=drain_master(tap)
        assert pre_master and max(float(np.max(np.abs(b))) for b in pre_master)>.015
        if a.case.startswith('opciones'):
            original=m.AudioSettingsDialog
            class TimedOptions(original):
                def __init__(self,*args):
                    super().__init__(*args)
                    phases['construction_finished']=time.perf_counter()
                    self.installEventFilter(filter)
                    QTimer.singleShot(85,self.reject)
            m.AudioSettingsDialog=TimedOptions
            begin=time.perf_counter();w._open_settings();ended=time.perf_counter()
            assert phases.get('construction_finished') and first
            phases['dialog_ready_ms']=round((first[0]-begin)*1000,3)
            phases['construct_ms']=round((phases.pop('construction_finished')-begin)*1000,3)
        elif a.case=='bandeja':
            assert sys.platform=='win32', 'Native Windows tray requires Windows'
            hwnd=int(w.winId());w._minimize_main_window();pump(.5)
            assert not w.isVisible() and w._minimized_tray_icon.isVisible()
            w.installEventFilter(filter)
            begin=time.perf_counter();w._minimized_tray_icon.contextMenu().defaultAction().trigger();ended=time.perf_counter()
            assert int(w.winId())==hwnd and w.isVisible() and not w._minimized_tray_icon.isVisible() and first
            user=ctypes.windll.user32
            assert user.IsWindowVisible(ctypes.c_void_p(hwnd))
            phases['tray_ready_ms']=round((first[0]-begin)*1000,3)
        elif a.case=='control-qt':
            begin=time.perf_counter();time.sleep(.30);ended=time.perf_counter()
        elif a.case=='control-python':
            # Negative control: native OS sleep via PyDLL intentionally holds GIL.
            begin=time.perf_counter()
            if sys.platform=='win32':ctypes.PyDLL('kernel32').Sleep(300)
            else:ctypes.PyDLL(None).usleep(300_000)
            ended=time.perf_counter()
        else:
            begin=time.perf_counter();pump(.6);ended=time.perf_counter()
        at_end=drain_master(tap)
        pump(.95)
        assert bus._npumped_driver is driver_before
        recovered_master=drain_master(tap)
        stats={}
        for name in capture:
            with lock: history=list(capture[name])
            rows=[(ts,b) for ts,b in history if begin-.12<=ts<=ended+.20]
            ref=[b for ts,b in history if baseline <= ts <= baseline+.26]
            assert ref and min(float(np.max(np.abs(b))) for b in ref)>.015,(name,[float(np.max(np.abs(b))) for b in ref])
            gaps=np.diff([t for t,_ in rows])*1000
            # A delivery interval is not itself silence; inspect the samples too.
            silence=[float(np.max(np.abs(b)))<.015 for _,b in rows]
            silence_at_ms=[round((ts-begin)*1000,1) for (ts,_),quiet in zip(rows,silence) if quiet]
            delay_at_ms=[round((ts-begin)*1000,1) for (ts,_),delay in zip(rows[1:],gaps) if delay>1.75*1000*frames/fs]
            phase_gaps=[]
            for channel,hz in enumerate((317,701)):
                phase=2*np.pi*hz*np.arange(frames)/fs
                expected=2*np.pi*hz*frames/fs
                powers=np.array([b[:,channel]@np.exp(-1j*phase) for _,b in rows])
                clean=(abs(powers[1:])>15)&(abs(powers[:-1])>15)
                d=np.angle(np.exp(1j*(np.diff(np.angle(powers))-expected)))
                phase_gaps.append(int(np.count_nonzero(clean & (abs(d)>.1))))
            last_before=next((ts for ts,_ in reversed(history) if ts<begin),None)
            first_after=next((ts for ts,_ in history if ts>=begin),None)
            in_gesture=sum(begin<=ts<=ended for ts,_ in history)
            first_recovery=next((ts for ts,_ in history if ts>=ended),None)
            stats[name]=dict(blocks=len(rows),within_gesture=in_gesture,
                             previous_block_ms=round((last_before-begin)*1000,3) if last_before is not None else None,
                             next_block_ms=round((first_after-begin)*1000,3) if first_after is not None else None,
                             after_gesture_ms=round((first_recovery-ended)*1000,3) if first_recovery is not None else None,
                             max_delivery_ms=round(float(max(gaps)),3) if len(gaps) else None,
                             late_intervals=int(np.count_nonzero(gaps>1.75*1000*frames/fs)),
                             silence_at_ms=silence_at_ms,delay_at_ms=delay_at_ms,phase_discontinuities=phase_gaps)
        print('SRB-UI-PCM',a.case,dict(gesture_ms=round((ended-begin)*1000,3),phases=phases,outputs=stats,
              master=dict(blocks=len(at_end),silent=sum(float(np.max(np.abs(b)))<.015 for b in at_end),after=len(recovered_master),
                          after_silent=sum(float(np.max(np.abs(b)))<.015 for b in recovered_master)),
              pump_continuous=bus._npumped_driver is not None,procesor=a.procesor,cpu_pressure=pressure,queue_drops={n:v-before.get(n,0) for n,v in bus._physical_queue_drops.items() if v>before.get(n,0)},ui_real=a.case=='bandeja'),flush=True)
    finally:
        for worker in workers:
            if worker.poll() is None:worker.terminate()
            worker.wait(timeout=5)
        halt.set();server_reader.join(1)
        encoder_manager.encoders=[];bus.recorder=e.recorder;e.shutdown()
