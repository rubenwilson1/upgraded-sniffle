"""Opt-in hourly overlay bridge. The mixer owns timing; Qt only reads ownership."""
import ctypes as c
import datetime as dt
import threading
import time

import numpy as np
import native_scheduler
from native_mixer import process_deck_audio, time_pips

P=c.c_void_p; I=c.c_int; U=c.c_int64; Z=c.c_size_t; F=c.POINTER(c.c_float)


class TokView:
    deck_num=90
    def __init__(self, owner, key):
        self.owner=owner;self._play_token=key

    @property
    def is_playing(self):
        return self.owner.state(self._play_token)[0]==2

    @property
    def duration_seconds(self):
        return self.owner.state(self._play_token)[2]/self.owner.rate

    @property
    def position_seconds(self):
        return self.owner.state(self._play_token)[1]/self.owner.rate

    def stop(self):
        self.owner.stop(self._play_token)


class DeckProxy:
    """Keep legacy methods for non-owned paths and the same stop controls."""
    def __init__(self, legacy, owner):
        self.legacy,self.owner=legacy,owner

    def __getattr__(self, name):
        return getattr(self.legacy,name)

    @property
    def is_playing(self):
        return self.legacy.is_playing or bool(self.owner.active())

    def stop(self):
        self.owner.stop()
        self.legacy.stop()


class ProgrammeToks:
    def __init__(self, lib, rate, *, civil_from_utc=dt.datetime.fromtimestamp, utc_from_civil=dt.datetime.timestamp):
        self.rate=rate
        self._civil=civil_from_utc;self._epoch=utc_from_civil
        for name,args,out in (
                ('create',[],P),('destroy',[P],None),('attach',[P,I,P],I),
                ('update',[P,U,F,Z],I),('state',[P,U,c.POINTER(Z),c.POINTER(Z)],I),
                ('active',[P],U),('stop',[P,U],None)):
            fn=getattr(lib,'srb_cyc_toks_plan_'+name);fn.argtypes=args;fn.restype=out
            setattr(self,'_'+name,fn)
        self.utc_us=lib.srb_cyc_toks_programme_utc
        self.utc_us.argtypes=[];self.utc_us.restype=U
        self.handle=self._create()
        if not self.handle:raise RuntimeError('No native programme signal plan')
        self._last_check=0.;self._last_key=None
        self._attached=None
        self._worker_lock=threading.Lock()
        self._worker_event=threading.Event()
        self._worker_closed=False
        self._worker_rows={}
        self._worker_next=0
        self._legacy_deck=None
        self._launcher=None
        self._worker=None

    def __del__(self):
        if getattr(self,'handle',None):
            self._destroy(self.handle);self.handle=None

    def attach(self,drv,source):
        drv.add_source(source,0)
        if not self._attach(drv._h,drv._sources[source],self.handle):
            raise RuntimeError('Could not attach native programme signal plan')
        self._attached=drv._h

    def configure_source_dsp(self,deck,launcher):
        # Launcher is the existing deck's playback call, never a GUI method.
        self._legacy_deck,self._launcher=deck,launcher
        self._worker=threading.Thread(target=self._source_dsp_loop,name='SRB hourly source DSP lab',daemon=True)
        self._worker.start()

    def close_source_worker(self):
        with self._worker_lock:self._worker_closed=True
        self._worker_event.set()
        if self._worker is not None:self._worker.join(1.)

    def _next_worker_slot(self,slot,key=None):
        with self._worker_lock:
            old=self._worker_next
            if old and old!=slot:
                self._worker_rows.pop(old,None)
            if slot and self._worker_rows.get(slot,{}).get('state',0)<2:
                self._worker_rows[slot]=dict(state=1,key=key,token=None)
            self._worker_next=slot
        self._worker_event.set()

    def _source_dsp_loop(self):
        while True:
            self._worker_event.clear()
            with self._worker_lock:
                if self._worker_closed:return
                slot=self._worker_next
                row=self._worker_rows.get(slot)
                if not row or row['state']!=1:slot=0
            if not slot:
                self._worker_event.wait(.5);continue
            delta=(slot-self.utc_us())/1e6
            if delta>0:
                self._worker_event.wait(max(.0003,min(.4,delta-.002)));continue
            with self._worker_lock:
                if self._worker_next!=slot or self._worker_rows.get(slot) is not row or row['state']!=1:
                    continue
                if delta<-.070 or self._legacy_deck.is_playing:
                    row['state']=4  # This lab does not choose an off-engine fallback.
                    self._worker_next=0
                    continue
                row['state']=2
                self._worker_next=0
                # Claim and call while serialized with replacement. play_track
                # only starts its own producer and does not run any Qt work.
                try:
                    self._launcher(row['key'])
                    row['token']=self._legacy_deck._play_token
                except Exception:
                    row['state']=4
                    continue
                if len(self._worker_rows)>16:
                    for stale in sorted(self._worker_rows)[:-16]:self._worker_rows.pop(stale,None)

    def stop(self,slot=0):
        self._stop(self.handle,slot)
        # DeckProxy calls legacy.stop for ordinary stop controls. An hourly
        # announcer's synthetic TokView may also stop its own exact token.
        if slot:
            with self._worker_lock:
                entry=self._worker_rows.get(slot)
                if entry and entry['state']==2 and entry['token']==self._legacy_deck._play_token:
                    self._legacy_deck.stop()
                    entry['state']=3

    def state(self,slot):
        sent,total=Z(),Z()
        state=self._state(self.handle,slot,c.byref(sent),c.byref(total))
        if state:
            return state,sent.value,total.value
        with self._worker_lock:
            entry=self._worker_rows.get(slot)
            if not entry:return 0,0,0
            state=entry['state']
            if state==2 and (self._legacy_deck._play_token!=entry['token'] or not self._legacy_deck.is_playing):
                entry['state']=state=3
            if state==2:
                return state,round(self.rate*self._legacy_deck.position_seconds),round(self.rate*self._legacy_deck.duration_seconds)
            return state,0,0

    def active(self):
        slot=self._active(self.handle)
        if slot:return TokView(self,slot)
        with self._worker_lock: slots=list(self._worker_rows)
        return next((TokView(self,slot) for slot in slots if self.state(slot)[0]==2),None)

    def owns(self, stamp):
        slot=round(self._epoch(stamp)*1e6)
        if self.state(slot)[0]:
            return TokView(self,slot)
        return None

    def fade_is_for_owned_overlay(self,deadline):
        if not deadline or not self._last_key or not self._last_key[0]:
            return False
        slot=self._last_key[0]
        state,*_=self.state(slot)
        return state in (1,2) and abs(deadline-time.monotonic()-(slot-self.utc_us())/1e6)<.35

    def next_occurrence(self,toks,now_us):
        """Calendar candidates use the system's local time, including date rules."""
        start=now_us//1_000_000+1
        first=start+(55-self._civil(start).second)%60
        for epoch in range(first,first+60*121,60):
            stamp=self._civil(epoch)
            if stamp.fold:
                continue  # keep one signal for the repeated civil minute
            if not ((stamp.minute==29 and toks.get('half',True)) or
                    (stamp.minute==59 and toks.get('hour',True))):
                continue
            modes={r.get('mode','Desactivar toks horarios') for r in
                   native_scheduler.rules_match_at(toks.get('exclusions',[]),stamp,(29,59))}
            if 'Desactivar toks horarios' not in modes and 'Reproducir en superposición' in modes:
                return epoch*1_000_000
        return 0

    def sync(self,toks,source_dsp):
        mono=time.monotonic()
        if mono<self._last_check:
            return
        self._last_check=mono+.15
        now=self.utc_us()
        slot=self.next_occurrence(toks,now) if toks.get('enabled') else 0
        fades=toks.get('fades',{})
        key=(slot,toks.get('volume',100),fades.get('in',0.),fades.get('out',0.),bool(source_dsp))
        if key==self._last_key:
            return
        # Replacing future configuration never cuts already-started pips.
        if self._last_key and self._last_key[0] and slot!=self._last_key[0]:
            previous=self._last_key[0]
            # The scheduler sampled UTC around this boundary; let the native
            # render acknowledge the armed slot before replacing it with a future one.
            if (previous<=now<=previous+75_000 and self.state(previous)[0]==1 and toks.get('enabled')
                    and bool(source_dsp)==self._last_key[4]):
                return
        if not slot:
            self._next_worker_slot(0)
            if self._update(self.handle,0,None,0):self._last_key=key
            return
        if source_dsp:
            # A live stateful input DSP may not be bypassed or run in advance.
            self._update(self.handle,0,None,0)
            if self.state(slot)[0]<2 and self._worker is not None:
                self._next_worker_slot(slot,key)
            self._last_key=key
            return
        self._next_worker_slot(0)
        if self.state(slot)[0]>1:
            self._last_key=key
            return
        rate=self.rate; short=round(rate*.1);long=short*5
        pcm=time_pips(0,5*rate+long,1000,short,long,rate,rate,100,max(1,min(short//2,round(rate*.005))))
        if pcm is None:
            return
        pcm,_=process_deck_audio(pcm,1.,1.,float(key[1])/100.,0,len(pcm),float(key[2])*rate,float(key[3])*rate,'linear')
        pcm=np.ascontiguousarray(pcm,dtype=np.float32)
        if self._update(self.handle,slot,pcm.ctypes.data_as(F),len(pcm)):
            self._last_key=key
