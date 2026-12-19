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
                if mode=='/stall': time.sleep(1.2)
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
            assert result==reason,(mode,result,records[-1])
            assert abs(frames/8000-span)<.03,(mode,frames)
            assert 'synthetic-fixture-secret' not in records[-1] and '127.0.0.1' not in records[-1],records[-1]
            print(f'PASS diagnóstico RSS {mode}: {frames/8000:.3f}s',flush=True)
        finally:
            reader.stop()
