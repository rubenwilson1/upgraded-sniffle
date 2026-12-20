"""Opt-in trial of a single prepared local Planner WAV following automatic voice."""
import logging
import threading
import time

from scheduled_audio_prep import safe_local_audio


def context_allows(w, event, voice, token, when=None):
    pending = w._pending_scheduled_events
    wait = event.get('_wait_for_tracks') or []
    if (not pending or pending[0] is not event or voice._play_token != token or not voice.is_playing
            or w.audio_engine.player_principal is not voice
            or w._protected_hourly_voice != (voice, token)
            or w._event_lock or w.relay_live or w._dtmf_active or w._automatic_remote_busy()
            or bool(getattr(getattr(w, '_publicidad_runtime', None), 'state', None))
            or getattr(w, '_immediate_fade_active', False) or getattr(w, '_pause_return_due', None)
            or getattr(w, '_pause_return_waiting', False) or getattr(w, '_presenter_music_resume', None)
            or getattr(w, '_stop_after_track', None) == (voice.deck_num, token)
            or getattr(w.audio_engine,'scheduler_paused',False)
            or event.get('disabled') or (wait and wait != [(voice.deck_num, token)])
            or w._event_wait_expired(event, when) or getattr(w.audio_engine.master_bus, '_ndriver', None) is None):
        return False
    if when is not None and event.get('_queued_wall') is not None:
        limit = int(event.get('wait_minutes', 0))*60+int(event.get('wait_seconds', 0))
        if limit > 0 and time.time() + max(0.,when-time.monotonic()) - event['_queued_wall'] >= limit:
            return False
    return True


class Reservation:
    def __init__(self, w, event, voice, spare):
        self.w, self.event, self.voice, self.spare = w,event,voice,spare
        self.voice_token, self.spare_token = voice._play_token,None
        self.lock, self.ready, self.started = threading.Lock(), threading.Event(), threading.Event()
        self.stop = None
        self.claimed = self.cancelled = self.early_end = False

    def valid(self, when=None):
        return context_allows(self.w,self.event,self.voice,self.voice_token,when)

    def abort(self):
        if self.w._hourly_local_ingress_trial is self:
            self.w._hourly_local_ingress_trial = None
        with self.lock:
            self.cancelled = True
            self.ready.set()
        if self.spare._play_token == self.spare_token:
            self.spare.stop()
            self.w.audio_engine.master_bus.cancel_local_ingress(self.spare.source_id)

    def stage(self, path, pcm, config):
        w=self.w
        engine=w.audio_engine
        bus=engine.master_bus
        bus.reserve_local_source(self.spare.source_id)

        def tail(at,offset):
            with self.lock:
                if not self.cancelled and self.valid(max(time.monotonic(),at)+bus.block_size/bus.sample_rate):
                    self.claimed = bus.arm_local_ingress(self.voice.source_id,self.spare.source_id,offset,strict=True)
                self.ready.set()

        if not self.voice.schedule_tail_anchor(self.voice_token,0.,tail):
            bus.cancel_local_ingress(self.spare.source_id)
            return False

        def hold_until_tail():
            self.started.wait(.25)
            self.ready.wait(max(1.,self.voice.duration_seconds+.5))
            with self.lock:
                if (not self.claimed or self.cancelled) and self.stop is not None:
                    self.stop.set()
            return 0.

        def opened_error(_reason):
            with self.lock:
                self.cancelled = True
                self.ready.set()

        self.spare.play_track(path,-2,config.principal_volume,engine=engine,use_dsp=config.emision_use_dsp,
                              send_to_broadcast=True,config=config,earliest_pcm_at=hold_until_tail,
                              prepared_audio=lambda candidate: pcm if path==candidate else None,
                              on_error=opened_error,drain_on_natural_end=True,**w._event_track_fades(path))
        self.spare_token,self.stop=self.spare._play_token,self.spare.stop_requested
        self.started.set()
        return True

    def finished(self, deck_num, token, defer):
        if (deck_num,token)==(self.spare.deck_num,self.spare_token):
            self.early_end=True
            return True
        if (deck_num,token)!=(self.voice.deck_num,self.voice_token):
            return False
        with self.lock:
            accepted = self.claimed and not self.cancelled and self.spare._play_token==self.spare_token
        if not accepted:
            self.abort()
            return False
        w=self.w
        w._hourly_local_ingress_trial=None
        for index,row in enumerate(w._pending_scheduled_events):
            if row is self.event:
                del w._pending_scheduled_events[index]
                break
        w._automatic_time_playback=None
        w._protected_hourly_voice=None
        w.audio_engine.player_principal=self.spare
        w._playing_start_dt=None
        w._playing_duration_sec=0.
        w._mark_hidden_event()
        w._send_event_metadata(self.event)
        w._prepare_programme_return()
        logging.getLogger('programme').warning('Relevo local preparado tras la locución, sin repetir el evento.')
        if self.early_end:
            defer(lambda: w._on_deck_track_finished(self.spare.deck_num,self.spare_token))
        return True


def sync(w, config):
    trial = getattr(w,'_hourly_local_ingress_trial',None)
    if trial is not None:
        voice,spare=trial.voice,trial.spare
        if ((voice.is_playing and not trial.valid()) or voice._play_token!=trial.voice_token
                or spare._play_token!=trial.spare_token or trial.cancelled):
            trial.abort()
        return
    pending=w._pending_scheduled_events
    protected=getattr(w,'_protected_hourly_voice',None)
    if not pending or protected is None:
        return
    voice,token=protected
    event=pending[0]
    path=event.get('param')
    if (event.get('action')!='Reproducir Archivo de Audio...' or event.get('kind','Normal')!='Normal'
            or not event.get('_after_hourly_voice') or not safe_local_audio(path)
            or any(event.get(key) for key in ('immediate','block','m3u_principal','_informativo_due',
                   '_publicidad','_promo_quantity','_enlatado_show','_manual_dispatch','_podcast_wait','disabled'))
            or not context_allows(w,event,voice,token)):
        return
    engine=w.audio_engine
    if (engine.player_sintonias.is_playing or engine.player_intro.is_playing or w._silence_timer.isActive()
            or getattr(w,'_event_m3u_remaining',None) or w._overlay_decks):
        return
    spare=next((d for d in engine.principal_decks if d is not voice and not d.is_playing),None)
    prep=getattr(w,'_scheduled_audio_prep',None)
    if spare is None or prep is None or voice._timeline is None:
        return
    pcm=prep.take(path,pcm_only=True)
    if pcm is None or len(pcm[0])/pcm[1]<.5:
        return
    trial=Reservation(w,event,voice,spare)
    w._hourly_local_ingress_trial=trial
    if not trial.stage(path,pcm,config):
        w._hourly_local_ingress_trial=None
