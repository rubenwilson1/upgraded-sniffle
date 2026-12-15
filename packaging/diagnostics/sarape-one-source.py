"""Offline loopback: one actual encoder, two distinctive synthetic PCM inputs, no bridge login."""
import collections
import hashlib
import http.client
import json
import logging
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QCoreApplication


def packaged_ffmpeg(tmp):
    if sys.platform != 'win32':
        return shutil.which('ffmpeg')
    if os.getenv('RUNNER_ENVIRONMENT') != 'github-hosted':
        raise RuntimeError('Windows install is for the isolated CI image only')
    url='https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/v1.70.495-dev/ServiciosRadioBroadcaster_Setup_DEV.exe'
    installer, app = tmp/'installer.exe', tmp/'app'
    with urllib.request.urlopen(url, timeout=80) as response, installer.open('wb') as out:
        shutil.copyfileobj(response,out)
    with installer.open('rb') as stream:
        assert hashlib.file_digest(stream,'sha256').hexdigest()=='7c07cd78a247e0f68e06a0062c48797453332aaa902563dc914dee70fcef7b95'
    subprocess.run([str(installer),'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/DIR='+str(app)],check=True,timeout=180)
    version=json.loads((app/'build_info.json').read_text(encoding='utf-8-sig'))
    assert version['commit']=='b60e482f8d0372483c537a67dfca687cb4ba231e'
    print('FFmpeg from version',version['version'],flush=True)
    return str(next(p for p in (app/'ffmpeg.exe',app/'_internal'/'ffmpeg.exe') if p.is_file()))


def run(root):
    ffmpeg=packaged_ffmpeg(root)
    assert ffmpeg
    os.environ['LOCALAPPDATA']=str(root)
    os.environ['APPDATA']=str(root)
    os.environ['SRB_MAIN_DATA_DIR']=str(root)
    sys.argv += ['--profile','SarapeLab']
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda self:None):
        import main_app as m
    sys.excepthook=sys.__excepthook__
    import stream_encoder as se
    from server import integrated_server,MountPointState
    from native_encoder import NativeSession
    se._resolve_ffmpeg_path=lambda:ffmpeg
    error_records=[]
    class Errors(logging.Handler):
        def emit(self, record):
            if record.name in ('server','stream_encoder','native_encoder','main_app') and record.exc_info:
                exc=record.exc_info[1]
                error_records.append((round(time.monotonic()-start,3),record.name,type(exc).__name__,getattr(exc,'winerror',None)))
    start=time.monotonic()
    logging.getLogger().addHandler(Errors(level=logging.ERROR))
    with socket.socket() as probe:
        probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
    original_broadcast=MountPointState.broadcast
    original_pump=NativeSession.pump
    series=collections.defaultdict(list)
    captures=collections.defaultdict(bytearray)
    phase='boot'
    def mark(key, val=1):
        series[(phase,key)].append((time.monotonic(),val))
    def broadcast(self, chunk, source=None):
        ok=original_broadcast(self,chunk,source)
        if ok:mark('integrated_source_bytes',len(chunk))
        return ok
    def pump(self, pipe, observe):
        def sent(addr,n):
            mark('native_socket_sent_bytes',n)
            return observe(addr,n)
        return original_pump(self,pipe,sent)
    app=QCoreApplication([])
    engine=m.MultiDeckAudioEngine()
    bus=engine.master_bus
    r=bus.remote_audio.receivers[0]
    r.fade_in=r.fade_out=0;r.buffer_ms=100;r.volume=1
    enc=se.Encoder(name='Fixture',codec='MP3',port=port,mount='/synthetic',bind_host='127.0.0.1',auto_connect=False,send_metadata=False)
    sendpcm=enc.send_pcm
    def input_pcm(data):
        # Counts PCM submitted to the feeder, not confirmation of pipe writes.
        mark('pcm_to_feeder_bytes',len(data))
        return sendpcm(data)
    enc.send_pcm=input_pcm
    se.encoder_manager.encoders=[enc]
    finish=threading.Event()
    def listen():
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=12)
        try:
            conn.request('GET','/synthetic'); response=conn.getresponse()
            print('Local HTTP',response.status,response.getheader('Content-Type'),flush=True)
            while not finish.is_set():
                chunk=response.read1(4096)
                if not chunk:break
                mark('listener_bytes',len(chunk));captures[phase].extend(chunk)
        except Exception as exc:
            if not finish.is_set():mark('listener_error');print('Listener exception',type(exc).__name__,flush=True)
        finally:conn.close()
    worker=None
    try:
        with patch.object(NativeSession,'pump',pump), patch.object(MountPointState,'broadcast',broadcast):
            ok,result=enc.connect();assert ok,result
            native=enc._session is not None
            print('Native encoder session',native,'compiled cycle',bus._ndriver is not None,flush=True)
            if sys.platform=='win32': assert native and bus._ndriver is not None
            worker=threading.Thread(target=listen,daemon=True);worker.start()
            rate, frames=44100,1024
            index=0
            phase_seconds=float(os.environ.get('SRB_FIXTURE_SECONDS','45'))
            for label, remote_enabled, automatic, remote_feeds in (
                ('local',False,False,False),('remote-connected-muted',True,False,True),
                ('remote-routed',True,True,True),('remote-starved-control',True,True,False),('local-restored',False,False,False)):
                bus.remote_audio.set_receiver_enabled(0,remote_enabled)
                bus.remote_audio.set_receiver_automatic(0,automatic)
                phase=label
                duration=min(4,phase_seconds) if label=='remote-starved-control' else phase_seconds
                begin=time.monotonic();tick=0
                while time.monotonic()<begin+duration:
                    indexes=np.arange(index,index+frames);index+=frames
                    if not automatic:
                        tone=(.24*np.sin(2*np.pi*419*indexes/rate)).astype(np.float32)
                        bus.submit_audio('deck_1_Principal',np.column_stack((tone,tone)),rate)
                    if remote_feeds:
                        tone=(.24*np.sin(2*np.pi*997*indexes/rate)).astype(np.float32)
                        bus.submit_remote_audio(0,np.column_stack((tone,tone)),rate,detect=False)
                    tick+=1;app.processEvents();time.sleep(max(0,begin+tick*frames/rate-time.monotonic()))
                print('PHASE',label,'encoder still connected',enc.is_connected,'native pump',bus._npumped_driver is not None,flush=True)
            errors_during_run=list(error_records)
            finish.set()
            enc.disconnect(); integrated_server.stop_all()
            worker.join(timeout=3)
        for label in captures:
            if label=='boot':continue
            payload=bytes(captures[label]); half=int(len(payload)*.30)
            dec=subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-f','mp3','-i','pipe:0','-ac','1','-f','f32le','pipe:1'],input=payload[half:],capture_output=True,timeout=15)
            x=np.frombuffer(dec.stdout,dtype='<f4')
            if len(x)>rate:x=x[-rate:]
            rms=float(np.sqrt(np.mean(x*x))) if len(x) else None
            hz=round(np.argmax(np.abs(np.fft.rfft(x)))*rate/len(x)) if rms is not None and rms>.001 else None
            metrics={key:{'total':sum(v for _,v in seq),'max_gap_s':round(max((b[0]-a[0] for a,b in zip(seq,seq[1:])),default=0),3)} for (phasekey,key),seq in series.items() if phasekey==label}
            print('CAPTURE',label,json.dumps(dict(rms=rms,hz=hz,edges=metrics)),flush=True)
        print('PRE-CLEANUP ERRORS',json.dumps(errors_during_run),flush=True)
        assert all(captures[p] for p in ('local','remote-connected-muted','remote-routed','remote-starved-control','local-restored'))
    finally:
        finish.set();se.encoder_manager.encoders=[];engine.shutdown()

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='srb-sarape-lab-',ignore_cleanup_errors=True) as tmp:
        run(Path(tmp))
