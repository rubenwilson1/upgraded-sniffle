"""Prueba de recepción MP3 aislada: audio sintético y destino de memoria."""
import csv, sys, math, os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import numpy as np
from scipy import signal
from native_cycle import NativeCycleDriver, KIND_PHYSICAL
from remote_audio import RemoteAudioRouter
from remote_controller import StreamingResampler, RemoteFrameBuffer, RATE, FRAME
from remote_mp3 import MP3_FORMATS, RemoteMP3Encoder, RemoteMP3Decoder

FS=44100; BLOCK=1024; SECONDS=int(os.getenv("SRB_TEST_SECONDS","32"))
n=math.ceil(SECONDS*FS/BLOCK)
a=np.random.default_rng(52).normal(size=(n*BLOCK,2))
a=signal.sosfilt(signal.butter(3,[180,1900],btype='bandpass',fs=FS,output='sos'),a,axis=0)
# Keep common content (for mono) and a quieter independent channel component.
mono=a[:,0]*.25
src=np.ascontiguousarray(np.column_stack((mono+a[:,1]*.04,mono-a[:,1]*.04)),dtype=np.float32)

def transport_packets(code):
    rate, ch, bits=MP3_FORMATS[code]
    c1=StreamingResampler(FS,RATE); c2=StreamingResampler(RATE,rate); c3=StreamingResampler(rate,FS)
    p1=RemoteFrameBuffer(); p2=RemoteFrameBuffer(); enc=RemoteMP3Encoder(code); dec=RemoteMP3Decoder(code)
    frames=[]
    for cycle in range(1,n+1):
        p1.append(c1.convert(src[(cycle-1)*BLOCK:cycle*BLOCK]))
        while p1.frames>=FRAME:
            p2.append(c2.convert(p1.read_reusable(FRAME)))
            while p2.frames>=enc.frame_size:
                for pkt in enc.encode(p2.read_reusable(enc.frame_size)):
                    for block in dec.decode(pkt):
                        got=c3.convert(block)
                        if len(got): frames.append((cycle*BLOCK,len(pkt),got))
    return frames,enc.frame_size

def run(packets,target,case,phase=0):
    drv=NativeCycleDriver.open(BLOCK,FS)
    drv.add_dest('principal',KIND_PHYSICAL)
    r=RemoteAudioRouter().receivers[0]; r.enabled=True; r.muted=False; r.automatic_active=True; r.buffer_ms=target
    drv.receiver_config(0,r,[])
    mask=drv.mask_of(('principal',)); out=[]; j=0; prev=0
    jitter,stall,maxkbps=case
    rng=np.random.default_rng(26+phase)
    art=[]; last_send=0.
    for source,sized,pcm in packets:
        last_send=max(source,last_send)+(sized+40)*8/maxkbps*FS/1000 if maxkbps else float(source)
        # Two consecutive producer blocks may be delayed; TCP keeps order.
        delay=rng.uniform(0,jitter)+(stall if ((source//BLOCK+phase) % 215 in (100,101)) else 0)
        prev=max(prev,last_send+delay*FS/1000)
        art.append(prev)
    drops=0; first=None
    for cyc in range(1,n+1):
        while j<len(art) and art[j] <= cyc*BLOCK:
            drv.receiver_receive(0,packets[j][2]); j+=1
        block=drv.run(auto_mask=mask,slot_order=())['principal'].copy()
        nz=float(np.sqrt(np.mean(block**2)))>.012
        if first is None and nz: first=cyc
        if first is not None and not nz: drops+=1
        out.append(block.mean(1))
    drv.close()
    s=np.concatenate(out); compare=src.mean(1)
    # Search same 400ms probe around each input position; retain only clear, correctly aligned windows.
    lag=[]; rho=[]; size=FS//3; maxlag=FS//2
    for i in range(1,SECONDS-1):
        j=i*FS; u=compare[j:j+size]; v=s[j:j+size+maxlag]
        cc=signal.correlate(v,u,'valid',method='fft'); k=int(np.argmax(cc)); w=v[k:k+size]
        r=float(cc[k]/(np.linalg.norm(u)*np.linalg.norm(w)+1e-12))
        if r>.55: lag.append(1000*k/FS); rho.append(r)
    return (round((first or 0)*1000*BLOCK/FS,1),round(float(np.median(lag)),1) if lag else '',round(float(np.percentile(lag,95)),1) if lag else '',len(lag),drops,round(float(np.median(rho)),3) if rho else '')

if __name__=='__main__':
    w=csv.writer(sys.stdout); w.writerow(('kbps','channels','rate','frame_ms','case','buffer_ms','first_ms','lag_median_ms','lag_p95_ms','probe_windows','silent_blocks','correlation'))
    cases={'clean':(0,0,0),'jitter':(8,35,0),'stress':(18,65,0),'link256':(8,35,256)}
    for code,(rate,ch,bps) in MP3_FORMATS.items():
        if rate != 44100 or code < 2100000 or bps not in (32000,64000,96000,128000,192000,320000):continue
        packets,fs=transport_packets(code)
        for tag,case in cases.items():
            for target in (200,125,100,75,50,25):
                w.writerow((bps//1000,ch,rate,round(1000*fs/rate,2),tag,target,*run(packets,target,case)))
        sys.stdout.flush()
