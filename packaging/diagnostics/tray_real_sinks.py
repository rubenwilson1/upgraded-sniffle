"""Disposable encoder, WAV, remote and native playback queue sinks; no hardware or emission account."""
import contextlib
from pathlib import Path
import ssl
import subprocess
import threading
import time
from types import SimpleNamespace

import numpy as np
import soundfile as sf


class PlaybackClock:
    """Consume the actual native playback queue at a software device clock."""
    def __init__(self, pb, frames, rate, store):
        self.pb,self.frames,self.rate,self.store=pb,frames,rate,store
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self._run,daemon=True,name='fixture playback clock')

    def _run(self):
        tick=self.frames/self.rate
        due=time.perf_counter()+tick
        out=np.zeros((self.frames,2),dtype=np.float32)
        while not self.stop.wait(max(0.,due-time.perf_counter())):
            self.pb.render(out)
            self.store('monitor',out)
            due+=tick
            if time.perf_counter()-due>tick:
                due=time.perf_counter()+tick

    def start(self):
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread.is_alive():self.thread.join(2)


class RealSinks:
    def __init__(self, m, engine, temp, store):
        from native_audio.test_encoder_stream import FakeServer
        from stream_encoder import Encoder
        from remote_audio import RemoteAudioRouter
        from remote_controller import RemoteAudioController
        from remote_users import RemoteUsers

        self.m,self.engine,self.temp=m,engine,Path(temp)
        self.stack=contextlib.ExitStack()
        self.wire=[]; self.encoders=[]; self.origins=[]
        bus=engine.master_bus
        self.rate=bus.sample_rate; self.frames=bus.block_size
        try:
            # The device is a clocked software sink, but the queue, pipe and DSP
            # feeding it are the application's own Windows route.
            m.sd.query_devices=lambda *a,**kw: {'hostapi':0,'default_low_output_latency':.02} if a and a[-1]=='output' else []
            m.sd.query_hostapis=lambda *_:{'name':'fixture device'}
            def open_output(kind,pb,options):
                assert kind=='output'
                return PlaybackClock(pb,self.frames,self.rate,store)
            m._native_queue_stream=open_output
            m.NativePlaybackQueue.open_portaudio_stream=lambda pb,*_,**__:open_output('output',pb,{})
            m.sd.OutputStream=lambda *,callback,**_:PlaybackClock(
                SimpleNamespace(render=lambda out:callback(out,len(out),None,SimpleNamespace(output_underflow=False))),
                self.frames,self.rate,store)
            bus._ndevice=True
            # Run native recording writer and both shipping FFmpeg encoders.
            rec=engine.recorder
            rec.output_dir=str(self.temp);rec.use_procesor=True
            rec.use_vst=False;rec.use_agc=False
            rec_write=rec.write_audio
            def write(block):
                store('grabador',block)
                return rec_write(block)
            rec.write_audio=write
            ok,self.recording,error=rec.start_recording('WAV')
            assert ok,error
            self.stack.callback(rec.stop_recording)
            for codec,fmt in (('MP3','mp3'),('AAC+','aac')):
                server=FakeServer();self.stack.callback(server.stop)
                enc=Encoder(name=fmt,server_type='Icecast Externo',host='127.0.0.1',port=server.port,
                            mount='/fixture',user='fixture',password='fixture',codec=codec,bitrate=128,
                            sample_rate=self.rate,processed=False,procesor=True,send_metadata=False)
                enc._start_peak_monitor=lambda:None
                if fmt=='mp3':
                    send=enc.send_audio
                    def trace(chunk,*args,**kw):
                        store('encoder',chunk)
                        return send(chunk,*args,**kw)
                    enc.send_audio=trace
                ok,error=enc.connect();assert ok,error
                self.stack.callback(enc.disconnect)
                self.wire.append((fmt,server));self.encoders.append(enc)
            # A shipping RemoteAudioController origin/receiver sending MP3 over
            # TLS, loopback only, with a temporary local trust root and user.
            key,crt=self.temp/'fixture-key.pem',self.temp/'fixture-cert.pem'
            subprocess.run(['openssl','req','-newkey','rsa:2048','-nodes','-x509','-days','1',
                '-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1',
                '-keyout',str(key),'-out',str(crt)],check=True,capture_output=True,timeout=12)
            sc=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);sc.load_cert_chain(crt,key)
            cc=ssl.create_default_context(cafile=str(crt))
            users=RemoteUsers(str(self.temp/'fixture-users.json'))
            users.put('fixture','disposable',maximum=1536000,create=True)
            origin=RemoteAudioController(bus);self.stack.callback(origin.close)
            output=SimpleNamespace(sample_rate=self.rate,remote_audio=RemoteAudioRouter(),
                set_remote_receiver=lambda *a:None,
                submit_remote_audio=lambda i,block,sr,detect:store('server',block))
            recv=RemoteAudioController(output);self.stack.callback(recv.close)
            origin.start_server('127.0.0.1',0,sc,users)
            limit=time.monotonic()+4
            while origin.server.listener is None and time.monotonic()<limit:time.sleep(.01)
            assert origin.server.listener is not None
            port=origin.server.listener.getsockname()[1];ready=threading.Event()
            recv.start_receiver(0,'127.0.0.1',port,'disposable',username='fixture',context=cc,
                               bitrate=2001282,on_state=lambda text:ready.set() if text.startswith('conectada') else None)
            assert ready.wait(5)
            self.origins=[origin,recv]
        except BaseException:
            self.stack.close()
            raise

    def files_and_wire(self):
        from stream_encoder import _resolve_ffmpeg_path
        rec=self.engine.recorder
        assert rec.stop_recording()==self.recording
        wav,rate=sf.read(self.recording,dtype='float32',always_2d=True)
        assert rate==self.rate and len(wav)>self.rate*3
        result={'wav':wav}
        for fmt,server in self.wire:
            wire=bytes(server.stream)
            assert not server.error and len(wire)>30_000,(fmt,len(wire),server.error)
            proc=subprocess.run([_resolve_ffmpeg_path(),'-hide_banner','-loglevel','error','-f',fmt,
                '-i','pipe:0','-f','f32le','-acodec','pcm_f32le','-ac','2','-ar',str(self.rate),'pipe:1'],
                input=wire,capture_output=True,timeout=12)
            assert proc.returncode==0,proc.stderr.decode(errors='replace')
            result[fmt]=np.frombuffer(proc.stdout,dtype='<f4').reshape(-1,2)
        return result

    def close(self):
        self.stack.close()
