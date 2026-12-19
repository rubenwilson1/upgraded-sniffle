"""FFmpeg HTTP EOF classification against a disposable loopback service."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import logging
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
import wave

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import accessibility_manager
with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda _:None):
    import player


def riff(seconds):
    out=io.BytesIO()
    with wave.open(out,'wb') as f:
        f.setparams((1,2,8000,0,'NONE','not compressed'))
        f.writeframes(b'\x10\x00'*round(8000*seconds))
    return out.getvalue()


full, short = riff(4), riff(.5)
stall_reply_started=threading.Event()
stall_reply_released=threading.Event()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        mode = self.path.split('?',1)[0]
        data = short if mode=='/short' else full
        self.send_response(200)
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        try:
            if mode in ('/truncated','/stall'):
                self.wfile.write(data[:24044]);self.wfile.flush()
                if mode=='/stall':
                    stall_reply_started.set()
                    time.sleep(2.0)
                    stall_reply_released.set()
            else:
                self.wfile.write(data)
        except OSError:
            pass

    def log_message(self,*_): pass


@contextmanager
def server():
    with ThreadingHTTPServer(('127.0.0.1',0), Handler) as httpd:
        worker=threading.Thread(target=httpd.serve_forever,daemon=True);worker.start()
        try:
            yield f'http://127.0.0.1:{httpd.server_port}'
        finally:
            httpd.shutdown();worker.join(timeout=3)


real_popen = subprocess.Popen

def short_timeout(argv,*args,**kwargs):
    argv = list(argv)
    argv[argv.index('-rw_timeout')+1] = '400000'
    return real_popen(argv,*args,**kwargs)


records=[]
log=logging.getLogger('programme');log.setLevel(logging.WARNING)
handler=logging.Handler();handler.emit=lambda record: records.append(record.getMessage());log.addHandler(handler)
with server() as base, patch.object(player.subprocess,'Popen',short_timeout):
    for mode,reason,span in (('clean','fin compatible con la duración prevista',4),
                             ('short','fin prematuro sin causa informada',.5),
                             ('truncated','respuesta truncada o rango rechazado',1.5),
                             ('stall','timeout de lectura',1.5)):
        reader=player.StreamingTrackReader(f'{base}/{mode}?token=synthetic-fixture-secret',8000)
        try:
            frames=0
            while len(chunk:=reader.read(1024)):
                frames+=len(chunk)
            result=reader.report_end(expected=4,deck=5,token=12)
            if mode=='stall':
                assert stall_reply_started.is_set() and not stall_reply_released.is_set(),'el proceso no salió antes del cierre HTTP deliberado'
                assert result in (reason,'error de FFmpeg sin causa concreta'),(mode,result,records[-1])
                if result!=reason:
                    assert 'señales=demux' in records[-1],records[-1]
            else:
                assert result==reason,(mode,result,records[-1])
            assert abs(frames/8000-span)<.03,(mode,frames)
            assert 'synthetic-fixture-secret' not in records[-1] and '127.0.0.1' not in records[-1],records[-1]
            print(f'PASS diagnóstico RSS {mode}: {frames/8000:.3f}s',flush=True)
        finally:
            reader.stop()

# Some Windows FFmpeg builds expose a decoder error but omit the I/O timeout
# text; independently guarantee the exact category when the text is present.
reader=player.StreamingTrackReader.__new__(player.StreamingTrackReader)
reader._proc=SimpleNamespace(poll=lambda:0,stderr=io.BytesIO(
    b'http://test.invalid/signed?token=fixture-secret: Operation timed out\n'))
reader._frames_read=12000;reader._sr=8000;reader._eof=True
reader._last_pcm_at=0.;reader._eof_at=.4;reader._ffmpeg_errors=set()
reader._stderr_worker=SimpleNamespace(join=lambda **_:None)
reader._classify_stderr()
assert reader.report_end(expected=4)=='timeout de lectura'
assert 'fixture-secret' not in records[-1] and 'test.invalid' not in records[-1],records[-1]
print('PASS diagnóstico RSS explicit-timeout: causa confirmada y sin URL',flush=True)
