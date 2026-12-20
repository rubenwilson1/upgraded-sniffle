"""Lab-only prepared ingress at the protected voice tail, with real mixer PCM."""
import argparse
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtCore import Qt, QObject, Slot
from PySide6.QtWidgets import QApplication

parser=argparse.ArgumentParser()
parser.add_argument('mode',choices=('gui','prepared','stream','cancel','priority','excluded','expired','unready'))
options=parser.parse_args()
with tempfile.TemporaryDirectory(prefix='srb-lab-voice-ingress-',ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:]=[sys.argv[0],'--profile','PreparedIngressLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
        import main_app as m
    from player import AudioPlayerDeck, DeckSignalBridge
    from scheduled_audio_prep import PreparedStream
    import native_mixer
    from stream_encoder import encoder_manager
    sys.excepthook=sys.__excepthook__
    for name in ('_startup_services','_start_configured_remote_server','_start_remote_services','_check_updates'):
        setattr(m.RadioAutomationMainWindow,name,lambda *args,**kw:None)
    if sys.platform!='win32':
        m.NativeBusQueue.open=classmethod(lambda cls,n,cap:cls(native_mixer._lib,n,cap))
    m.sd.query_devices=lambda *args,**kw:[]
    m.accessibility.speak_player=lambda *args,**kw:None
    app=QApplication([]); w=m.RadioAutomationMainWindow(); e=w.audio_engine; bus=e.master_bus
    for name in ('clock_timer','_presenter_timer','_tone_timer','_ddns_timer','relay_title_timer','_update_timer','_duration_refresh_timer'):
        getattr(w,name).stop()
    encoder_manager.stop_auto_connect()
    fs=bus.sample_rate; frames=bus.block_size
    assert bus._ndriver is not None, 'This experiment requires the actual native sample gate'
    bridge=DeckSignalBridge()
    voice=AudioPlayerDeck('Principal',1,bridge)
    incoming=AudioPlayerDeck('Principal B',5)
    clips=[]; lock=threading.Lock(); marks=[]
    class Sink:
        _op_lock=threading.RLock();id='fixture';volume=100;processed=True;is_connected=True;auto_connect=False;send_metadata=False
        def send_audio(self,pcm,*args,**kw):
            with lock: clips.append(pcm.copy())
        def disconnect(self,*args,**kw): pass
    sink=Sink();encoder_manager.encoders=[sink];encoder_manager.send_audio=lambda wet,**kw:sink.send_audio(wet)
    def samples(duration,left,level):
        t=np.arange(round(fs*duration))/fs
        block=np.zeros((len(t),2),np.float32)
        block[:,0 if left else 1]=level+.026*np.sin(t*2*np.pi*(317 if left else 1049))
        return block
    voice_pcm=samples(1.317,True,.20)
    prepared_pcm=samples(.607,False,.28)
    high_pcm=samples(.607,False,.47)
    paths={name:str(Path(tmp,f'{name}.wav')) for name in ('voice','prepared','high')}
    for name,pcm in (('voice',voice_pcm),('prepared',prepared_pcm),('high',high_pcm)):
        sf.write(paths[name],pcm,fs,subtype='FLOAT')
    load=lambda name: (prepared_pcm if name=='prepared' else high_pcm,fs)
    payload={n:load(n) for n in ('prepared','high')}
    mode=options.mode
    if mode=='stream': payload['prepared']=PreparedStream(sf.SoundFile(paths['prepared']))
    state={'head':None if mode=='excluded' else 'prepared','deadline':None,'claim':None}
    guard=threading.Lock()
    completed=threading.Event()
    voice_token=[None]
    staged={'current':None}
    marks_lock=threading.Lock()
    def mark(name,detail=None):
        with marks_lock: marks.append((name,round(time.monotonic()-start,4),detail))
    def advance(name, earliest=None, use_prepared=True):
        def take(file):
            mark('decoder-validation',name)
            return payload.pop(name,None) if use_prepared else None
        incoming.play_track(paths[name],-2,100,engine=e,config=m.audio_config,earliest_pcm_at=earliest,
                            prepared_audio=take,on_first_pcm=lambda *a:mark('first-next',name),
                            drain_on_natural_end=True)
        mark('start-next',name)
    def cancel(new_head=None):
        with guard:
            state['head']=new_head
            old=staged['current']
            staged['current']=None
        incoming.stop()
        bus.clear_source(incoming.source_id)
        if old is not None: old['gate'].set()
    def stage(name):
        reservation=dict(gate=threading.Event(),started=threading.Event(),released=False,stop=None)
        with guard:
            if state['head']!=name or state['claim'] is not None or name not in payload: return False
            staged['current']=reservation
        bus.reserve_local_source(incoming.source_id)
        def tail(_, offset):
            with guard:
                if (state['head']!=name or staged['current'] is not reservation or state['claim'] is not None
                        or voice_token[0]!=voice._play_token
                        or (state['deadline'] is not None and time.monotonic()>=state['deadline'])):
                    reservation['gate'].set();return
                if not bus.arm_local_ingress(voice.source_id,incoming.source_id,offset):
                    mark('gate-failed',name)
                    reservation['gate'].set();return
                state['claim']=name
                reservation['released']=True
                mark('sample-gated',name)
                reservation['gate'].set()
        def wait_tail():
            reservation['started'].wait(2.)
            reservation['gate'].wait(2.)
            with guard:
                if not reservation['released'] or state['claim']!=name:
                    reservation['stop'].set()
            return 0.
        if not voice.schedule_tail_anchor(voice_token[0],0.,tail):
            return False
        advance(name,wait_tail)
        reservation['stop']=incoming.stop_requested
        reservation['started'].set()
        return True
    class Ui(QObject):
        @Slot(int,int)
        def ended(self,deck,token):
            if deck!=voice.deck_num or token!=voice_token[0]: return
            mark('ui-voice-finished')
            with guard:
                due=state['head']
                if state['deadline'] is not None and time.monotonic()>=state['deadline']:
                    due=None
                if state['claim'] is not None:
                    mark('ack-no-replay',state['claim']);completed.set();return
                if due is not None: state['claim']=due
            if due is not None:
                advance(due,use_prepared=False)
            completed.set()
    ui=Ui();bridge.track_finished.connect(ui.ended,Qt.ConnectionType.QueuedConnection)
    def pump(until):
        while time.monotonic()<until:
            app.processEvents();time.sleep(.003)
    try:
        pump(time.monotonic()+.7)
        with lock: clips.clear()
        start=time.monotonic()
        voice.play_track(paths['voice'],-2,100,engine=e,config=m.audio_config,drain_on_natural_end=True,
                         on_first_pcm=lambda *a:mark('first-voice'))
        voice_token[0]=voice._play_token
        pump(start+.28)
        if mode=='expired': state['deadline']=start+.60
        if mode not in ('gui','excluded','unready'):
            assert stage('prepared')
        if mode in ('cancel','priority'):
            pump(start+.55)
            cancel('high' if mode=='priority' else None)
            if mode=='priority': assert stage('high')
        pump(start+1.22)
        mark('ui-hold-start');time.sleep(.35);mark('ui-hold-end')
        pump(start+2.95)
        assert completed.is_set(), marks
        with lock: pcm=np.concatenate(clips)
        left=np.flatnonzero(np.abs(pcm[:,0])>.09)
        right=np.flatnonzero(np.abs(pcm[:,1])>.14)
        assert len(left)==len(voice_pcm), (len(left),len(voice_pcm),marks)
        assert np.max(np.abs(pcm[left,0]-voice_pcm[:,0])) < 1e-4
        gap=int(right[0]-left[-1]-1) if len(right) else None
        print('PREPARED-INGRESS',mode,dict(voice_frames=len(left),next_frames=len(right),gap_frames=gap,block_size=frames,marks=marks),flush=True)
        if mode in ('excluded','cancel','expired'):
            assert not len(right) and not any(k=='sample-gated' for k,*_ in marks)
        else:
            expected=high_pcm if mode=='priority' else prepared_pcm
            assert len(right)==len(expected) and np.max(np.abs(pcm[right,1]-expected[:,1]))<1e-4,marks
            assert gap>=0,gap
            assert sum(k=='first-next' for k,*_ in marks)==1,marks
            if mode in ('prepared','stream','priority'):
                assert gap <= frames, (gap,marks)
                assert sum(k=='ack-no-replay' for k,*_ in marks)==1,marks
            else:
                assert gap>=round(fs*.12),(gap,marks)
    finally:
        voice.stop();incoming.stop();encoder_manager.encoders=[];e.shutdown()
