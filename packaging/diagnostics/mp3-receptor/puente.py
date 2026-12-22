"""Prueba de recepción MP3 aislada: audio sintético y destino de memoria."""
from types import SimpleNamespace as NS
from pathlib import Path
import asyncio, hashlib, threading, tempfile, queue, time, ssl, subprocess
from contextlib import contextmanager
import numpy as np
from scipy import signal
from banco import FS, BLOCK, src
from remote_bridge import Bridge
from audio_diagnostics import native_drain
from native_cycle import NativeCycleDriver,KIND_PHYSICAL
from remote_controller import RemoteAudioController
from remote_audio import RemoteAudioRouter
from remote_users import RemoteUsers


@contextmanager
def bridge_fixture(cert, key):
    listen = queue.Queue()
    def host():
        async def serve():
            tasks = set()
            bridge = Bridge('', authorize_user=lambda n,p:n=='bridge-test' and p=='local-fixture-only')
            async def pair(reader, writer):
                task = asyncio.current_task(); tasks.add(task)
                try: await bridge.handle(reader, writer)
                finally: tasks.discard(task)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); context.load_cert_chain(cert,key)
            endpoint = await asyncio.start_server(pair,'127.0.0.1',0,ssl=context,limit=4096)
            stop=asyncio.Event(); listen.put((endpoint.sockets[0].getsockname()[1],asyncio.get_running_loop(),stop))
            async with endpoint: await stop.wait()
            for task in list(tasks): task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
        asyncio.run(serve())
    worker=threading.Thread(target=host,daemon=True);worker.start()
    port,loop,stop=listen.get(timeout=3)
    try: yield port
    finally: loop.call_soon_threadsafe(stop.set);worker.join(5)


def measure(root, target, code, bridge_port):
    key,cert=Path(root,'key.pem'),Path(root,'cert.pem')
    sc=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);sc.load_cert_chain(cert,key)
    cc=ssl.create_default_context(cafile=str(cert)); store=RemoteUsers(str(Path(root,'users.json')))
    a=NS(sample_rate=FS,remote_send_queue=queue.Queue(),remote_audio=RemoteAudioRouter())
    q=queue.Queue(); ready=threading.Event()
    b=NS(sample_rate=FS,remote_audio=RemoteAudioRouter(),set_remote_receiver=lambda *a:None,
         submit_remote_audio=lambda i,data,sr,detect:q.put(data.copy()))
    tx,rx=RemoteAudioController(a),RemoteAudioController(b)
    drv=NativeCycleDriver.open(BLOCK,FS); drv.add_dest('principal',KIND_PHYSICAL)
    r=b.remote_audio.receivers[0];r.enabled=True;r.muted=False;r.automatic_active=True;r.buffer_ms=target
    drv.receiver_config(0,r,[])
    mask=drv.mask_of(('principal',))
    try:
        tx.start_server('127.0.0.1',0,sc,store)
        deadline=time.monotonic()+3
        while not tx.server.listener and time.monotonic()<deadline:time.sleep(.01)
        port=tx.server.listener.getsockname()[1]
        pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        bridge=dict(host='127.0.0.1',port=bridge_port,room=f'mp3-loopback-{code}-{target}',
                    username='bridge-test',password='local-fixture-only',fingerprint=pin)
        tx.start_bridge_sender(bridge)
        rx.start_receiver(0, '',0,'local-fixture-only',context=cc,username='fixture',bitrate=code,
                          bridge=bridge,fingerprint=pin,
                          on_state=lambda s:ready.set() if s == 'conectada mediante puente' else None)
        assert ready.wait(3)
        blocks=[]; drift=[]; seconds=min(50,len(src)//FS-1)
        start=time.monotonic()+.05
        for k in range(round(seconds*FS/BLOCK)):
            when=start+k*BLOCK/FS;time.sleep(max(0.,when-time.monotonic()))
            drift.append(time.monotonic()-when)
            a.remote_send_queue.put(src[k*BLOCK:(k+1)*BLOCK].copy())
            while not q.empty(): drv.receiver_receive(0,q.get_nowait())
            blocks.append(drv.run(auto_mask=mask,slot_order=())['principal'].copy())
        waveform=np.concatenate(blocks).mean(axis=1); probe=src.mean(axis=1)
        lags=[]; corr=[]
        for t in range(1,seconds-1):
            u=probe[t*FS:t*FS+FS//3];v=waveform[t*FS:t*FS+FS//3+FS//2]
            c=signal.correlate(v,u,'valid',method='fft');j=np.argmax(c);w=v[j:j+len(u)]
            lags.append(round(1000*j/FS,2));corr.append(float(c[j]/(np.linalg.norm(u)*np.linalg.norm(w)+1e-14)))
        level=np.sqrt(np.mean(np.stack(blocks)**2,axis=(1,2)))
        first=np.flatnonzero(level>.012)[0]; drops=int(np.sum(level[first:]<.012))
        assert hasattr(drv._l, 'srb_cyc_take_rx_diag'), 'Missing native underrun diagnostics'
        events, dropped_diagnostics = native_drain(drv._l, 'srb_cyc_take_rx_diag', drv._h)
        assert not dropped_diagnostics, 'Underrun accounting lost'
        assert min(corr) >= .85, 'The probe signal could not be aligned'
        return dict(underruns=len(events), code=code,target=target,median=float(np.median(lags)),p95=float(np.percentile(lags,95)),
                    drops=drops,min_corr=round(min(corr),3),timer_late_max_ms=round(max(drift)*1000,2))
    finally:
        rx.close();tx.close();drv.close()

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='srb-lab-mp3-loopback-') as root:
        key,cert=Path(root,'key.pem'),Path(root,'cert.pem')
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost',
                        '-addext','subjectAltName=DNS:localhost,IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],check=True,capture_output=True)
        RemoteUsers(str(Path(root,'users.json'))).put('fixture','local-fixture-only',maximum=1536000,create=True)
        from concurrent.futures import ThreadPoolExecutor
        with bridge_fixture(cert,key) as port, ThreadPoolExecutor(max_workers=4) as pool:
            args=[(200,2101282),(100,2101282),(75,2101282),(100,2100641)]
            results = list(pool.map(lambda t:measure(root,*t,port),args))
            for result in results: print(result,flush=True)
            by_target = {r["target"]:r for r in results if r["code"]==2101282}
            assert by_target[200]["median"] - by_target[100]["median"] >= 50, by_target
            assert all(not r["underruns"] and not r["drops"] for r in results if r["target"] in (100,200)),results
