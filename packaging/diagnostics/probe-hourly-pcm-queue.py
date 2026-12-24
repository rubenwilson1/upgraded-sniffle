from pathlib import Path

# Run the existing strict PCM test with observations at the producer and router.
base = Path(__file__).with_name('publicidad-receptor-pcm.py').read_text(encoding='utf-8')
anchor = '    class Sink:\n'
assert base.count(anchor)==1
inject = '''    from player import VirtualAudio
    probe=[]; ingress=[]; route=[]
    old_read=VirtualAudio.read
    stimulus=float(os.environ.get('TAIL_STALL','0'))
    def slowed(self,pos,n):
        if self.spec.get('kind')=='PIPS' and not probe and self.total-pos <= n:
            probe.append((time.perf_counter(), self.total-pos, n))
            if stimulus: time.sleep(stimulus)
        return old_read(self,pos,n)
    VirtualAudio.read=slowed
    original_submit=bus.submit_audio
    def submit(sid,pcm,*aa,**kk):
        result=original_submit(sid,pcm,*aa,**kk)
        if sid.startswith('deck_') and probe:
            ingress.append((time.perf_counter(), sid, len(pcm), bus.source_buffer_frames(sid)))
        return result
    bus.submit_audio=submit
    old_play=e.player_principal.play_track
    if os.environ.get('TEST_DRAIN')=='1':
        def play(path,*aa,**kk):
            if 'PIPS' in path: kk['drain_on_natural_end']=True
            return old_play(path,*aa,**kk)
        e.player_principal.play_track=play
    on_done=w._on_deck_track_finished
    e.signal_bridge.track_finished.disconnect(on_done)
    def finished(deck,token):
        tok=getattr(w,'_hourly_tok_playback',None)
        if tok and tok[0].deck_num==deck and tok[1]==token:
            route.append((time.perf_counter(),'Qt finished',bus.source_buffer_frames(tok[0].source_id),tok[0]._submitted_media))
        return on_done(deck,token)
    e.signal_bridge.track_finished.connect(finished)
    dclass=type(bus._ndriver)
    if hasattr(dclass,'set_params'):
        set_params=dclass.set_params
        seen=[None]
        def record(self,*args,**kw):
            current=bool(kw.get('tok_active'))
            if current!=seen[0]:
                seen[0]=current
                tok=getattr(bus,'hourly_tok_exclusive',None)
                route.append((time.perf_counter(),f'native tok_active={current}',bus.source_buffer_frames(tok[0].source_id) if tok else None,tok[0]._submitted_media if tok else None))
            return set_params(self,*args,**kw)
        dclass.set_params=record
'''
base=base.replace(anchor,inject+anchor).replace("os.environ.get('SRB_TEST_SOURCE',str(Path(__file__).resolve().parents[2]))","os.environ['SRB_TEST_SOURCE']")
anchor='        if with_pips:\n            # Ten-ms measurement bins'
assert base.count(anchor)==1
base=base.replace(anchor,'''        assert probe and any(x[1]=='Qt finished' for x in route), (probe, route)
        if os.environ.get('TEST_DRAIN')=='1':
            assert all(q==0 for _,label,q,_ in route if label=='Qt finished'), route
        origin=probe[0][0]
        def relative(ts): return round((ts-origin)*1000,2)
        print('Tail stimulus', stimulus,'drain',os.environ.get('TEST_DRAIN'),'last read',probe[0][1:],'ingress', [(relative(ts),sid,n,q) for ts,sid,n,q in ingress], 'route', [(relative(ts),event,q,position) for ts,event,q,position in route],flush=True)
        if with_pips:
            # Ten-ms measurement bins''')
exec(compile(base, 'observed-publicidad-receptor-pcm.py', 'exec'))
