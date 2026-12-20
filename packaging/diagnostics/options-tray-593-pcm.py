"""Measure actual settings window and native tray actions against PCM delivery."""
import argparse
import ctypes
import os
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
p.add_argument('case',choices=('reposo','opciones','bandeja','opciones-densas'))
a=p.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-ui-audio-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','UiAudioLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,name,lambda *args,**kw:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    m.sd.query_devices=lambda *a,**kw:[];m.accessibility.speak_player=lambda *a,**kw:None
    m._keep_windows_audio_timing();sys.setswitchinterval(.002)
    app=QApplication([]);w=m.RadioAutomationMainWindow();e=w.audio_engine;bus=e.master_bus
    for name in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,name).stop()
    encoder_manager.stop_auto_connect()
    fs=bus.sample_rate;frames=bus.block_size
    before_profile=[];capture={'encoder':[],'grabador':[]};lock=threading.Lock()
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
    sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    bus.recorder=Recorder()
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
    try:
        w.show();w.activateWindow();pump(.2)
        e.player_principal.play_track(str(source),-2,100,engine=e,use_dsp=False,send_to_broadcast=True,config=m.audio_config)
        pump(.8)
        assert bus._npumped_driver is not None and bus._npumped_driver.pump_running()
        before={n:dict(s) for n,s in bus._output_stats.items()}
        if a.case.startswith('opciones'):
            original=m.AudioSettingsDialog
            def construct(*args):
                dlg=original(*args);phases['construction_finished']=time.perf_counter()
                dlg.installEventFilter(filter);QTimer.singleShot(85,dlg.reject)
                return dlg
            m.AudioSettingsDialog=construct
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
        else:
            begin=time.perf_counter();pump(.25);ended=time.perf_counter()
        pump(.6)
        stats={}
        for name in capture:
            with lock: rows=[(ts,b) for ts,b in capture[name] if begin-.12<=ts<=ended+.20]
            assert len(rows)>=8,(a.case,name,len(rows))
            gaps=np.diff([t for t,_ in rows])*1000
            # A delivery interval is not itself silence; inspect the samples too.
            silence=[float(np.max(np.abs(b)))<.015 for _,b in rows]
            phase_gaps=[]
            for channel,hz in enumerate((317,701)):
                phase=2*np.pi*hz*np.arange(frames)/fs
                expected=2*np.pi*hz*frames/fs
                powers=np.array([b[:,channel]@np.exp(-1j*phase) for _,b in rows])
                clean=(abs(powers[1:])>15)&(abs(powers[:-1])>15)
                d=np.angle(np.exp(1j*(np.diff(np.angle(powers))-expected)))
                phase_gaps.append(int(np.count_nonzero(clean & (abs(d)>.1))))
            stats[name]=dict(blocks=len(rows),max_delivery_ms=round(float(max(gaps)),3),
                             late_intervals=int(np.count_nonzero(gaps>1.75*1000*frames/fs)),
                             silent_blocks=sum(silence),phase_discontinuities=phase_gaps)
        print('SRB-UI-PCM',a.case,dict(gesture_ms=round((ended-begin)*1000,3),phases=phases,outputs=stats,
              pump_continuous=bus._npumped_driver is not None,ui_real=a.case=='bandeja'),flush=True)
    finally:
        encoder_manager.encoders=[];bus.recorder=e.recorder;e.shutdown()
