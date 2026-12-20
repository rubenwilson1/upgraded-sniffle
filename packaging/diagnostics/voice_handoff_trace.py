"""Collect clocks from the existing synthetic voice fixtures. No product changes."""
from bisect import bisect_right
from functools import wraps
import json
from pathlib import Path
import time


class VoiceHandoffTrace:
    def __init__(self, label):
        self.label = label
        self.origin = time.perf_counter()
        self.events = []
        self.blocks = []
        self.frames = 0
        self.ui_polls = []
        self.blocker = object()

    def now(self):
        return round((time.perf_counter() - self.origin)*1000, 2)

    def mark(self, name, *details):
        self.events.append((self.now(), name, *details))

    def install(self, main):
        import player
        hooks = {
            '_on_deck_track_finished': 'qt.finished',
            '_execute_scheduled_event': 'queue.execute',
            '_execute_event_action': 'action.execute',
            '_pending_event_dispatch_blocker': 'queue.blocker',
            '_start_automatic_hourly_announcement': 'voice.start',
        }
        cls = main.RadioAutomationMainWindow
        def instrument(fn, label):
            @wraps(fn)
            def wrapped(obj, *args, **kw):
                if label == 'queue.blocker':
                    result = fn(obj, *args, **kw)
                    if self.blocker != result:
                        self.blocker = result
                        self.mark(label, result)
                    return result
                detail = (args[:2] if label == 'qt.finished' else
                          (args[0].get('name'), bool(args[0].get('_after_hourly_voice'))) if args and isinstance(args[0],dict) else ())
                self.mark(label, *detail)
                return fn(obj, *args, **kw)
            return wrapped
        for fn,label in hooks.items():
            setattr(cls,fn,instrument(getattr(cls,fn),label))
        play = player.AudioPlayerDeck.play_track
        @wraps(play)
        def timed_play(deck,path,*a,**kw):
            name = Path(path).name
            self.mark('deck.play', deck.deck_num,name)
            prepared = kw.get('prepared_audio')
            if callable(prepared):
                def timed_prepared(candidate):
                    result = prepared(candidate)
                    self.mark('decoder.prepared',Path(candidate).name,result is not None)
                    return result
                kw['prepared_audio'] = timed_prepared
            try:
                return play(deck,path,*a,**kw)
            finally:
                self.mark('deck.play.return',deck.deck_num,name)
        player.AudioPlayerDeck.play_track = timed_play

    def reset_blocks(self):
        self.blocks.clear()
        self.frames = 0

    def block(self,n):
        self.blocks.append((self.frames, self.now()))
        self.frames+=n

    def poll_ui(self, app):
        self.ui_polls.append(self.now())
        app.processEvents()

    def dump(self, fs, voice_end, next_start):
        blocks=list(self.blocks)
        starts=[row[0] for row in blocks]
        def translate(frame):
            if frame is None or not blocks:
                return None
            index=max(0,bisect_right(starts,int(frame))-1)
            base,stamp=blocks[index]
            return round(stamp+1000*(frame-base)/fs,2)
        edge=[translate(x) for x in (voice_end,next_start)]
        distances=[(round(b-a,2),a,b) for a,b in zip(self.ui_polls,self.ui_polls[1:])
                   if edge[0] is None or (a>=edge[0]-500 and a<=max(x for x in edge if x is not None)+200)]
        delivery=[(round(b[1]-a[1],2),a[1],b[1]) for a,b in zip(blocks,blocks[1:])
                  if edge[0] is None or (a[1]>=edge[0]-500 and a[1]<=max(x for x in edge if x is not None)+200)]
        audible_gap = round((next_start-voice_end)*1000/fs,2) if voice_end is not None and next_start is not None else None
        data = dict(case=self.label, gap_pcm_ms=audible_gap, edge_monotonic_ms=edge,
                    events=self.events[-45:], ui_pause_ms=sorted(distances,reverse=True)[:3],
                    sink_pause_ms=sorted(delivery,reverse=True)[:3])
        print('HANDOFF-DIAG '+json.dumps(data,default=str),flush=True)
        return data
