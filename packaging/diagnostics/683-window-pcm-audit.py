"""Measure actual settings window and native tray actions against PCM delivery."""
import argparse
import ast
import inspect
import json
import textwrap
import ctypes
import os
import queue
import subprocess
from pathlib import Path
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QSystemTrayIcon, QTabWidget, QWidget

p=argparse.ArgumentParser()
p.add_argument('case',choices=('reposo','opciones','minimizar','minimizar-barra','bandeja','bandeja-max','opciones-densas','carga-cpu','control-qt','control-python'))
p.add_argument('--procesor',action='store_true')
p.add_argument('--carga',action='store_true')
p.add_argument('--trace-options',action='store_true')
p.add_argument('--options-checkpoint',choices=('none','observe','yield'),default='none')
p.add_argument('--skip-advert-refresh',action='store_true')
p.add_argument('--mmcss',action='store_true')
p.add_argument('--consumer-mmcss',action='store_true')
p.add_argument('--filter-early-types',action='store_true')
p.add_argument('--verify-access',action='store_true')
p.add_argument('--observe-product-priority',action='store_true')
p.add_argument('--dense-list',action='store_true')
p.add_argument('--real-sinks',action='store_true')
p.add_argument('--queue-trace',action='store_true')
p.add_argument('--native-monitor',action='store_true')
p.add_argument('--reference-monitor-clock',action='store_true')
p.add_argument('--os-speech',action='store_true')
p.add_argument('--isolate-focus',choices=('unchanged','suppress','focus-only'),default='unchanged')
p.add_argument('--first-show',action='store_true')
p.add_argument('--product-root',type=Path,default=Path(__file__).resolve().parents[2])
p.add_argument('--skip-qt-step',choices=('none','activate','raise','tray-hide'),default='none')
p.add_argument('--restore-method',choices=('tray','action','direct'),default='tray')
a=p.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-ui-audio-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp,APPDATA=tmp,SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','UiAudioLab']
    sys.path.insert(0,str(a.product_root.resolve()))
    import accessibility_manager
    if a.os_speech:
        import main_app as m
    else:
        with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
            import main_app as m
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,name,lambda *args,**kw:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    m.sd.query_devices=lambda *a,**kw:[]
    if not a.os_speech:
        m.accessibility.speak_player=lambda *a,**kw:None
    speech_backend={'nvda':bool(m.accessibility._nvda),'sapi':bool(m.accessibility._sapi)}
    m._keep_windows_audio_timing()
    m.audio_config.audio_mmcss_enabled=a.mmcss
    registrations={}
    def with_priority(name, work, *args):
        guard=m._enter_audio_mmcss() if a.consumer_mmcss else None
        if a.consumer_mmcss:registrations[name]=bool(guard)
        try:return work(*args)
        finally:
            if guard:guard[0].AvRevertMmThreadCharacteristics(guard[1])
    if a.consumer_mmcss:
        for name in ('_recording_drain_loop','_encoder_drain_loop'):
            owner=m.BroadcastMasterBus
            original=getattr(owner,name)
            def guarded(self,*args, _name=name,_original=original):
                return with_priority(_name,_original,self,*args)
            setattr(owner,name,guarded)
    if a.filter_early_types:
        def fast_forms(self,obj,event):
            kind=event.type()
            if kind not in (QEvent.Type.Show,QEvent.Type.FocusIn):return False
            if kind==QEvent.Type.Show and isinstance(obj,(QDialog,m.QMainWindow)):
                if not obj.property('srbAccessibleFormsPrepared'):
                    self.label_forms(obj)
                    if isinstance(obj,QDialog) and not isinstance(obj,m.AudioSettingsDialog):self.order_dialog(obj)
                    obj.setProperty('srbAccessibleFormsPrepared',True)
            if isinstance(obj,m.QCheckBox):self.connect_checkbox(obj)
            if kind==QEvent.Type.FocusIn and isinstance(obj,m.QComboBox):
                self.connect_combo(obj);self.announce_combo(obj,obj.currentIndex())
            return False
        m.AccessibleForms.eventFilter=fast_forms
    if a.observe_product_priority:
        import audio_thread_priority
        original_sync=audio_thread_priority.AudioThreadPriority.sync
        def observe_sync(self):
            got=original_sync(self)
            name=threading.current_thread().name
            if name=='audio server fixture' or any(tag in name for tag in ('_encoder_drain_loop','_recording_drain_loop')):
                registrations[name]=got
            return got
        audio_thread_priority.AudioThreadPriority.sync=observe_sync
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
    halt=threading.Event()
    real=None;server_reader=None; monitor_clocks=[]
    for name in m.audio_config.output_routes:
        setattr(m.audio_config,name+'_enabled',False)
    m.audio_config.monitor_enabled=True;m.audio_config.monitor_device_id=0
    m.audio_config.output_effects['monitor']['procesor']=a.procesor
    bus.remote_audio.server_enabled=True
    bus.remote_audio.send_sources=['deck_1_Principal']
    bus.remote_server_use_procesor=a.procesor
    if a.real_sinks:
        from tray_real_sinks import RealSinks
        real=RealSinks(m,e,tmp,store)
        encoder_manager.encoders=real.encoders
    else:
        encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
        bus.recorder=Recorder()
        if a.procesor:bus.recorder.use_procesor=True
        def physical_capture(name,pcm):
            if name=='monitor' and pcm is not None:store('monitor',pcm)
        if not a.native_monitor:
            bus._output=physical_capture  # intentionally bypasses physical device
        else:
            lib=ctypes.CDLL(os.environ['SRB_NATIVE_MONITOR_LAB'])
            ptr,size,flt,dbl=ctypes.c_void_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_float),ctypes.POINTER(ctypes.c_double)
            lib.lab_now.argtypes=[]; lib.lab_now.restype=ctypes.c_double
            lib.lab_start.argtypes=[size,ctypes.c_uint,ptr,ptr,ctypes.c_int]; lib.lab_start.restype=ptr
            lib.lab_state.argtypes=[ptr]; lib.lab_state.restype=ctypes.c_int
            lib.lab_copy.argtypes=[ptr,dbl,flt,size]; lib.lab_copy.restype=size
            lib.lab_close.argtypes=[ptr]; lib.lab_close.restype=None
            p0=time.perf_counter(); t0=lib.lab_now(); p1=time.perf_counter()
            assert p1-p0 < .05
            clock_offset=(p0+p1)/2-t0
            class DeviceClock:
                _handle=None
                def __init__(self, pb):
                    self.pb=pb
                def start(self):
                    render=ctypes.cast(self.pb.lib.srb_portaudio_output_render,ptr)
                    self._handle=lib.lab_start(frames,fs,self.pb.handle,render,int(a.reference_monitor_clock))
                    assert self._handle
                def collect(self):
                    assert lib.lab_state(self._handle)==1+int(a.reference_monitor_clock),lib.lab_state(self._handle)
                    stamps=np.empty(512,dtype=np.float64)
                    blocks=np.empty((512,frames,2),dtype=np.float32)
                    n=lib.lab_copy(self._handle,stamps.ctypes.data_as(dbl),blocks.ctypes.data_as(flt),512)
                    assert 30<n<512,n
                    return [(float(s)+clock_offset,b) for s,b in zip(stamps[:n],blocks[:n])]
                def close(self):
                    if self._handle:
                        lib.lab_close(self._handle)
                        self._handle=None
            def open_lab_stream(kind, playback, _options):
                assert kind=='output'
                clock=DeviceClock(playback)
                monitor_clocks.append(clock)
                return clock
            def query(*args, **kwargs):
                return dict(hostapi=0,default_low_output_latency=.02) if args[-1:]==('output',) else []
            m.sd.query_devices=query
            m.sd.query_hostapis=lambda *_: {'name':'native clock fixture'}
            m._native_queue_stream=open_lab_stream
            if sys.platform!='win32':
                original_queue=m.NativePlaybackQueue
                local_queues=[]
                class CaptureQueue(original_queue):
                    def __init__(self,*args):
                        super().__init__(*args)
                        local_queues.append(self)
                m.NativePlaybackQueue=CaptureQueue
                m.sd.OutputStream=lambda **kw: open_lab_stream('output',local_queues[-1],kw)
            bus._ndevice=True
        def drain_server():
            while not halt.is_set():
                try:pcm=bus.remote_send_queue.get(timeout=.04)
                except queue.Empty:continue
                if pcm is not None:store('server',pcm)
        def run_server_fixture():
            if not a.observe_product_priority:
                return with_priority('server',drain_server)
            from audio_thread_priority import AudioThreadPriority
            with AudioThreadPriority(lambda: m.audio_config.audio_mmcss_enabled) as priority:
                while not halt.is_set():
                    priority.sync()
                    try:pcm=bus.remote_send_queue.get(timeout=.04)
                    except queue.Empty:continue
                    if pcm is not None:store('server',pcm)
        server_reader=threading.Thread(target=run_server_fixture,name='audio server fixture',daemon=True);server_reader.start()
    source=Path(tmp,'tono.wav')
    t=np.arange(12*fs)/fs
    waveform=np.column_stack((.24*np.sin(2*np.pi*317*t),.23*np.sin(2*np.pi*701*t)))
    sf.write(source,waveform,fs,subtype='FLOAT')
    def pump(seconds):
        until=time.perf_counter()+seconds
        while time.perf_counter()<until:
            app.processEvents();time.sleep(.003)
    phases={};first=[];options_steps=[];focus_events=[]; measured_focus=[]
    lived_focus=w._focus_principal_list
    def measured_principal_focus():
        t0=time.perf_counter()
        try:
            if a.isolate_focus!='suppress': return lived_focus()
        finally:
            measured_focus.append((t0,round((time.perf_counter()-t0)*1000,3)))
    w._focus_principal_list=measured_principal_focus
    class MeasureShow(QObject):
        def eventFilter(self,obj,event):
            if event.type()==QEvent.Show:
                first.append(time.perf_counter())
            elif event.type()==QEvent.FocusIn:
                focus_events.append(time.perf_counter())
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
        if a.dense_list:
            fixture_entries=[str(Path(tmp,'Pista de prueba '+str(i)+'.wav')) for i in range(1500)]
            w._playlist_replace(fixture_entries,None,w.deck_principal_list,announce=False)
            assert w.deck_principal_list.count()==1500
        if a.case=='bandeja-max':w.showMaximized()
        else:w.show()
        w.activateWindow();pump(.2)
        if a.first_show:
            w._minimize_main_window();pump(.12)
            assert not w.isVisible() and w._minimized_tray_icon.isVisible()

        e.player_principal.play_track(str(source),-2,100,engine=e,use_dsp=False,send_to_broadcast=True,config=m.audio_config)
        pump(.8)
        assert bus._npumped_driver is not None and bus._npumped_driver.pump_running()
        if sys.platform=='win32':
            assert bus._npumped_driver.pump_mmcss_state()==int(a.mmcss),bus._npumped_driver.pump_mmcss_state()
        if a.native_monitor:
            assert len(monitor_clocks)==1 and bus._output_pipes.get('monitor') is not None
        ids={f'encoder:{enc.id}' for enc in encoder_manager.encoders}
        assert set(bus._ndriver_out_attached)>={'recording','monitor'}|ids,bus._ndriver_out_attached
        if a.procesor:
            assert {'recording','output:monitor','server'}|ids <= bus._procesor_engines.keys(),bus._procesor_engines.keys()
        if real:
            assert bus._output_pipes.get('monitor') is not None
            expected_priority=int(a.consumer_mmcss and a.mmcss and sys.platform=='win32')
            assert bus._output_pipes['monitor'].mmcss_state()==expected_priority
        traces={}
        if a.queue_trace:
            assert not real and not a.native_monitor
            class TraceEvent(ctypes.Structure):
                _fields_=[('ts',ctypes.c_double),('seq',ctypes.c_ulonglong),('evicted',ctypes.c_ulonglong),
                          ('kind',ctypes.c_uint),('depth',ctypes.c_uint),('audio',ctypes.c_uint),
                          ('sample0',ctypes.c_float),('sample1',ctypes.c_float)]
            native=native_mixer._lib
            pointer,size=ctypes.c_void_p,ctypes.c_size_t
            native.srb_lab_dispatch_now.argtypes=[]
            native.srb_lab_dispatch_now.restype=ctypes.c_double
            native.srb_lab_dispatch_arm.argtypes=[pointer,size]
            native.srb_lab_dispatch_arm.restype=ctypes.c_int
            native.srb_lab_dispatch_copy.argtypes=[pointer,ctypes.POINTER(TraceEvent),size,ctypes.POINTER(size)]
            native.srb_lab_dispatch_copy.restype=size
            a0=time.perf_counter(); wall=native.srb_lab_dispatch_now(); a1=time.perf_counter()
            assert a1-a0 < .005, a1-a0
            clock_shift=(a1+a0)/2-wall
            traces={'encoder':bus._ndriver_drain_queues['encoder:fixture'],
                    'grabador':bus._ndriver_drain_queues['recording'],
                    'server':bus.remote_send_queue}
            for q in traces.values(): assert native.srb_lab_dispatch_arm(q.handle,1024)
        baseline=time.perf_counter()
        pump(.30)
        if pressure:take_pressure()
        before=dict(bus._physical_queue_drops)
        before_monitor=dict(bus._output_stats.get('monitor',{}))
        counts=lambda: dict(dialogs=len(w.findChildren(QDialog)),menus=len(w.findChildren(QMenu)),tray_icons=len(w.findChildren(QSystemTrayIcon)))
        objects_before=counts()
        if a.case.startswith('opciones'):
            original=m.AudioSettingsDialog
            class TimedOptions(original):
                def __init__(self,*args):
                    super().__init__(*args)
                    phases['construction_finished']=time.perf_counter()
                    self.installEventFilter(filter)
                    # Check the unchanged tree outside the measured audio window.
                    phases['widget_signature'] = lambda: dict(count=len(self.findChildren(QWidget)),
                        tabs=[[tab.tabText(i) for i in range(tab.count())]
                              for tab in self.findChildren(QTabWidget)])
                    QTimer.singleShot(85,self.reject)
            m.AudioSettingsDialog=TimedOptions
            def measure(label, fn, *, skip=False):
                def wrapped(*args, **kwargs):
                    start = time.perf_counter()
                    try:
                        if not skip:
                            return fn(*args, **kwargs)
                    finally:
                        options_steps.append((label, start, time.perf_counter(), skip))
                return wrapped
            with ExitStack() as instrumentation:
                if a.options_checkpoint != 'none':
                    target = original.__init__
                    source = textwrap.dedent(inspect.getsource(target))
                    tree = ast.parse(source)
                    largest = {"ms": 0, "line": None}
                    checkpoints = [0.0,0]
                    def checkpoint(line):
                        now = time.perf_counter()
                        if checkpoints[0]:
                            since = (now-checkpoints[0])*1000
                            if since > largest['ms']:
                                largest.update(ms=round(since,3),line=line)
                            if since < 8:
                                return
                            if a.options_checkpoint == 'yield':
                                # Release the interpreter briefly without processing reentrant Qt events.
                                time.sleep(.001)
                            checkpoints[1] += 1
                        checkpoints[0] = time.perf_counter()
                    def mark(body):
                        rewritten=[]
                        for index,node in enumerate(body):
                            if index % 6 == 0:
                                call=ast.parse(f'_lab_settings_checkpoint({node.lineno + target.__code__.co_firstlineno - 1})').body[0]
                                rewritten.append(ast.copy_location(call,node))
                            if isinstance(node, (ast.For, ast.While, ast.If, ast.With, ast.Try)):
                                for key in ('body','orelse','finalbody'):
                                    if block := getattr(node,key,None):
                                        setattr(node,key,mark(block))
                            rewritten.append(node)
                        return rewritten
                    tree.body[0].body=mark(tree.body[0].body)
                    cls=ast.parse('class AudioSettingsDialog:\n    pass').body[0]
                    cls.body=tree.body
                    compiled=ast.Module(body=[cls],type_ignores=[])
                    ns={}
                    exec(compile(ast.fix_missing_locations(compiled),'options-checkpoint-probe','exec'),m.__dict__,ns)
                    code=ns['AudioSettingsDialog'].__init__.__code__
                    assert code.co_freevars==target.__code__.co_freevars
                    instrumentation.enter_context(patch.object(m,'_lab_settings_checkpoint',checkpoint,create=True))
                    instrumentation.callback(setattr,target,'__code__',target.__code__)
                    target.__code__=code
                if a.trace_options:
                    import publicidad_ui
                    from enlatados_ui import ProgramasEnlatadosPanel
                    from promos_ui import PromosPanel
                    cls = publicidad_ui.PublicidadPanel
                    refresh = cls.refresh
                    def measured_refresh(panel, *args, **kwargs):
                        return measure('Publicidad.refresh.' + panel.mode, refresh,
                                       skip=a.skip_advert_refresh)(panel, *args, **kwargs)
                    instrumentation.enter_context(patch.object(cls,'refresh',measured_refresh))
                    instrumentation.enter_context(patch.object(cls,'__init__',measure('Publicidad.__init__',cls.__init__)))
                    instrumentation.enter_context(patch.object(ProgramasEnlatadosPanel,'__init__',measure('Enlatados.__init__',ProgramasEnlatadosPanel.__init__)))
                    instrumentation.enter_context(patch.object(PromosPanel,'__init__',measure('Promos.__init__',PromosPanel.__init__)))
                begin=time.perf_counter();w._open_settings();ended=time.perf_counter()
                if a.options_checkpoint != 'none':
                    phases['checkpoint_stats']=dict(mode=a.options_checkpoint,intervals=checkpoints[1],largest=largest)
            assert phases.get('construction_finished') and first
            phases['dialog_ready_ms']=round((first[0]-begin)*1000,3)
            phases['construct_ms']=round((phases.pop('construction_finished')-begin)*1000,3)
            phases['widget_signature']=phases['widget_signature']()
            phases['traced_options_steps']=[(label,round((start-begin)*1000,3),
                                             round((end-begin)*1000,3),skipped)
                                            for label,start,end,skipped in options_steps]
        elif a.case in ('minimizar','minimizar-barra'):
            assert sys.platform=='win32' and w.isActiveWindow(), 'Real active Windows app required'
            hwnd=int(w.winId())
            begin=time.perf_counter()
            if a.case=='minimizar-barra':
                with patch.object(w,'_system_tray_available',return_value=False):
                    w._minimize_main_window()
                assert w.isMinimized() and int(w.winId())==hwnd
            else:
                assert w._system_tray_available(), 'Requires Windows notification area'
                w._minimize_main_window()
                assert not w.isVisible() and w._minimized_tray_icon.isVisible()
            ended=time.perf_counter()
        elif a.case in ('bandeja','bandeja-max'):
            assert sys.platform=='win32', 'Native Windows tray requires Windows'
            hwnd=int(w.winId())
            if not a.first_show: w._minimize_main_window()
            pump(.5)
            assert not w.isVisible() and w._minimized_tray_icon.isVisible()
            w.installEventFilter(filter);w.deck_principal_list.installEventFilter(filter)
            qt_steps=[]
            def observe(instance, name, label):
                original=getattr(instance,name)
                def measured(*args,**kwargs):
                    t0=time.perf_counter()
                    try:
                        if a.skip_qt_step!=label:return original(*args,**kwargs)
                    finally:qt_steps.append((label,round((time.perf_counter()-t0)*1000,3)))
                setattr(instance,name,measured)
                return original
            observe(w,'showMaximized','show-maximized')
            observe(w,'showNormal','show-normal')
            observe(w,'activateWindow','activate')
            observe(w,'raise_','raise')
            hide=observe(w._minimized_tray_icon,'hide','tray-hide')
            begin=time.perf_counter()
            if a.restore_method=='tray':w._minimized_tray_icon.contextMenu().defaultAction().trigger()
            elif a.restore_method=='action':w._minimized_tray_icon.activated.emit(w._minimized_tray_icon.ActivationReason.Trigger)
            else:w._show_from_hide()
            ended=time.perf_counter()
            if a.skip_qt_step=='tray-hide':hide() # Cleanup outside the measured gesture.
            phases['qt_step_ms']=qt_steps
            assert int(w.winId())==hwnd and w.isVisible() and not w._minimized_tray_icon.isVisible() and first
            user=ctypes.windll.user32
            assert user.IsWindowVisible(ctypes.c_void_p(hwnd))
            assert w.isMaximized()==(a.case=='bandeja-max')
            phases['tray_ready_ms']=round((first[0]-begin)*1000,3)
        elif a.isolate_focus=='focus-only':
            assert w.isVisible() and not w.isMinimized()
            next((x for x in w.findChildren(type(w.deck_principal_list)) if x is not w.deck_principal_list),w).setFocus()
            begin=time.perf_counter();w._focus_principal_list();ended=time.perf_counter()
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
        pump(.65)
        if a.consumer_mmcss:
            assert len(registrations)==3 and all(registrations.values()),registrations
        if a.observe_product_priority:
            assert len(registrations)==3 and all(v is a.mmcss for v in registrations.values()),registrations
        if sys.platform=='win32':
            assert bus._npumped_driver.pump_mmcss_state()==int(a.mmcss)
        QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
        phases['qt_objects_before']=objects_before
        phases['qt_objects_after']=counts()
        phases['principal_focus_ms']=[round((t-begin)*1000,2) for t in focus_events if t>=begin]
        phases['focus_call_ms']=[(round((t-begin)*1000,2),d) for t,d in measured_focus if t>=begin]
        if a.native_monitor:
            assert len(monitor_clocks)==1 and bus._output_pipes.get('monitor') is not None
            with lock:
                capture['monitor']=monitor_clocks[0].collect()
            raw=bus._output_stats['monitor']
            phases['monitor_output_delta']={k:v-before_monitor.get(k,0) for k,v in raw.items()}
        stats={}
        for name in capture:
            with lock: rows=[(ts,b) for ts,b in capture[name] if begin-.12<=ts<=ended+.45]
            assert len(rows)>=4,(a.case,name,len(rows),[float(np.max(np.abs(b))) for _,b in rows])
            ref=[b for ts,b in capture[name] if baseline <= ts <= baseline+.26]
            assert ref and min(float(np.max(np.abs(b))) for b in ref)>.015,(name,[float(np.max(np.abs(b))) for b in ref])
            gaps=np.diff([t for t,_ in rows])*1000
            # A delivery interval is not itself silence; inspect the samples too.
            silence=[float(np.max(np.abs(b)))<.015 for _,b in rows]
            silence_at_ms=[round((ts-begin)*1000,1) for (ts,_),quiet in zip(rows,silence) if quiet]
            delay_at_ms=[round((ts-begin)*1000,1) for (ts,_),delay in zip(rows[1:],gaps) if delay>1.75*1000*frames/fs]
            phase_gaps=[]; phase_at_ms=[]
            for channel,hz in enumerate((317,701)):
                lengths=np.array([len(b) for _,b in rows])
                expected=2*np.pi*hz*lengths[:-1]/fs
                powers=np.array([b[:,channel]@np.exp(-2j*np.pi*hz*np.arange(len(b))/fs) for _,b in rows])
                valid=(abs(powers)/lengths)>.015
                clean=valid[1:]&valid[:-1]
                d=np.angle(np.exp(1j*(np.diff(np.angle(powers))-expected)))
                changed = np.flatnonzero(clean & (abs(d)>.1))
                phase_gaps.append(len(changed))
                phase_at_ms.append([round((rows[i+1][0]-begin)*1000,1) for i in changed])
            stats[name]=dict(blocks=len(rows),max_delivery_ms=round(float(max(gaps)),3),
                             late_intervals=int(np.count_nonzero(gaps>1.75*1000*frames/fs)),
                             silence_at_ms=silence_at_ms,delay_at_ms=delay_at_ms,phase_discontinuities=phase_gaps,phase_discontinuities_delivered_at_ms=phase_at_ms)
        if traces:
            def at(ts):return round(1000*(ts-begin),3)
            for name,q in traces.items():
                raw=(TraceEvent*1024)();lost=size()
                n=native.srb_lab_dispatch_copy(q.handle,raw,1024,ctypes.byref(lost))
                assert n>60 and not lost.value,(name,n,lost.value)
                events=[(at(x.ts+clock_shift),x.kind,int(x.seq),int(x.evicted),x.depth,x.audio,x.sample0,x.sample1)
                        for x in raw[:n]]
                assert all(events[i][0] <= events[i+1][0] for i in range(n-1)),name
                pushes={row[2]:row for row in events if row[1]==1}
                taken={row[2]:row for row in events if row[1]==2}
                common=pushes.keys()&taken.keys()
                assert len(common)>30 and all(pushes[i][5:]==taken[i][5:] for i in common),name
                overlapping=[(seq,taken[seq][0]-pushes[seq][0]) for seq in common if -.12*1000<=taken[seq][0]<=at(ended)+450]
                assert overlapping
                print('SRB-QUEUE-TRACE',a.case,name,json.dumps(dict(gesture_end_ms=at(ended),block_ms=1000*frames/fs,
                    clock_error_bound_ms=(a1-a0)*500, events=events, max_residency_ms=round(max(v for _,v in overlapping),3),
                    delivered=[(at(ts),float(b.flat[0]),float(b.flat[b.size//2])) for ts,b in capture[name] if begin-.2<=ts<=ended+.45]),
                    separators=(',',':'),allow_nan=False),flush=True)
        if a.verify_access:
            from PySide6.QtTest import QTest
            from PySide6.QtCore import Qt
            dlg=original(w)
            dlg.show();dlg.activateWindow();pump(.15)
            try:
                assert dlg.property('srbAccessibleFormsPrepared')
                tabs=dlg.tabs; bar=tabs.tabBar(); bar.setFocus(); pump(.04)
                nav_before=(tabs.currentIndex(),tabs.tabText(tabs.currentIndex()),bar.accessibleName())
                QTest.keyClick(bar,Qt.Key_Right);pump(.04)
                nav_after=(tabs.currentIndex(),tabs.tabText(tabs.currentIndex()),bar.accessibleName())
                assert nav_before[0] != nav_after[0] and app.focusWidget() is bar and nav_before[2] and nav_after[2]
                QTest.keyClick(bar,Qt.Key_Tab);pump(.04)
                focus=app.focusWidget(); assert focus is not None and focus is not bar and dlg.isAncestorOf(focus),focus
                nav=[(nav_before[1],nav_after[1]),bar.accessibleName(),type(focus).__name__,focus.accessibleName()]
                widgets=[(type(o).__name__,o.accessibleName(),o.accessibleDescription()) for o in dlg.findChildren(QWidget) if o.accessibleName()]
                combo=dlg.system_seek_seconds
                assert combo.property('srbAccessibleCombo') and combo.accessibleName()
                assert dlg.system_development.property('srbAccessibleCheckbox') and dlg.system_development.accessibleName()
                print('SRB-OPTIONS-ACCESS',json.dumps(dict(nav=nav,widgets=widgets),ensure_ascii=True),flush=True)
            finally:
                dlg.reject();dlg.deleteLater();pump(.05)
        print('SRB-UI-PCM',a.case,json.dumps(dict(isolate_focus=a.isolate_focus,started_hidden=a.first_show,gesture_ms=round((ended-begin)*1000,3),phases=phases,outputs=stats,
              pump_continuous=bus._npumped_driver is not None,procesor=a.procesor,mmcss_state=bus._npumped_driver.pump_mmcss_state(),cpu_pressure=pressure,queue_drops={n:v-before.get(n,0) for n,v in bus._physical_queue_drops.items() if v>before.get(n,0)},ui_real=a.case.startswith(('bandeja','minimizar')),consumer_mmcss=a.consumer_mmcss,registrations=registrations,dense_list=a.dense_list,
              real_sinks=bool(real),native_monitor=a.native_monitor,reference_monitor_clock=a.reference_monitor_clock,restore_method=a.restore_method,speech_backend=speech_backend),allow_nan=False),flush=True)
        if real:
            pump(1.5)  # enough encoded tail to decode without conflating end-of-stream with restoration
            for format,audio in real.files_and_wire().items():
                active=np.array([np.max(np.abs(row))>.015 for row in np.array_split(audio,max(1,len(audio)//frames))])
                audible=np.flatnonzero(active)
                assert len(audible)>=50,(format,len(audible))
                internal=active[audible[0]:audible[-1]+1]
                print('TRAY-REAL-DESTINATION',format,dict(seconds=round(len(audio)/fs,3),peak=float(np.max(np.abs(audio))),
                    quiet_internal_blocks=int(np.count_nonzero(~internal))),flush=True)
    finally:
        for worker in workers:
            if worker.poll() is None:worker.terminate()
            worker.wait(timeout=5)
        halt.set()
        if server_reader:server_reader.join(1)
        if real:real.close()
        encoder_manager.encoders=[];bus.recorder=e.recorder;e.shutdown()
