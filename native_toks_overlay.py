"""Opt-in hourly overlay bridge. The mixer owns timing; Qt only reads ownership."""
import ctypes as c
import datetime as dt
import time

import numpy as np
import native_scheduler
from native_mixer import process_deck_audio, time_pips
from overlay_programme import SETTING, normalize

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
                ('update',[P,U,F,Z],I),('update_programme',[P,U,F,Z,c.c_uint],I),
                ('state',[P,U,c.POINTER(Z),c.POINTER(Z)],I),
                ('active',[P],U),('stop',[P,U],None)):
            fn=getattr(lib,'srb_cyc_toks_plan_'+name);fn.argtypes=args;fn.restype=out
            setattr(self,'_'+name,fn)
        self.utc_us=lib.srb_cyc_toks_programme_utc
        self.utc_us.argtypes=[];self.utc_us.restype=U
        self.handle=self._create()
        if not self.handle:raise RuntimeError('No native programme signal plan')
        self._last_check=0.;self._last_key=None
        self._attached=None

    def __del__(self):
        if getattr(self,'handle',None):
            self._destroy(self.handle);self.handle=None

    def attach(self,drv,source):
        drv.add_source(source,0)
        if not self._attach(drv._h,drv._sources[source],self.handle):
            raise RuntimeError('Could not attach native programme signal plan')
        self._attached=drv._h

    def stop(self,slot=0):
        self._stop(self.handle,slot)

    def state(self,slot):
        sent,total=Z(),Z()
        state=self._state(self.handle,slot,c.byref(sent),c.byref(total))
        return state,sent.value,total.value

    def active(self):
        slot=self._active(self.handle)
        return TokView(self,slot) if slot else None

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
        slot=0 if source_dsp or not toks.get('enabled') else self.next_occurrence(toks,now)
        fades=toks.get('fades',{})
        key=(slot,toks.get('volume',100),fades.get('in',0.),fades.get('out',0.),normalize(toks.get(SETTING)))
        if key==self._last_key:
            return
        # Replacing future configuration never cuts already-started pips.
        if self._last_key and self._last_key[0] and slot!=self._last_key[0]:
            previous=self._last_key[0]
            # The scheduler sampled UTC around this boundary; let the native
            # render acknowledge the armed slot before replacing it with a future one.
            if previous<=now<=previous+75_000 and self.state(previous)[0]==1 and toks.get('enabled') and not source_dsp:
                return
        if not slot:
            if self._update(self.handle,0,None,0):self._last_key=key
            return
        rate=self.rate; short=round(rate*.1);long=short*5
        pcm=time_pips(0,5*rate+long,1000,short,long,rate,rate,100,max(1,min(short//2,round(rate*.005))))
        if pcm is None:
            return
        pcm,_=process_deck_audio(pcm,1.,1.,float(key[1])/100.,0,len(pcm),float(key[2])*rate,float(key[3])*rate,'linear')
        pcm=np.ascontiguousarray(pcm,dtype=np.float32)
        if self._update_programme(self.handle,slot,pcm.ctypes.data_as(F),len(pcm),key[4]):
            self._last_key=key
