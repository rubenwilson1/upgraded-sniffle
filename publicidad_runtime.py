"""Dispatch only advertising owned by this controller; the player is supplied by its caller."""
from collections import deque

from publicidad import detector_ad_request, filler_handoff


class AdvertisingRuntime:
    def __init__(self, play, interrupt, clock, *, prepare=None, hourly_active=None):
        self.play = play
        self.interrupt = interrupt
        self.clock = clock
        self.prepare = prepare
        self.hourly_active = hourly_active or (lambda: False)
        self.pending = deque()
        self.requested = False
        self.state = None
        self.current = None
        self.actions = deque()

    def offer(self, schedule, block):
        self.pending.append((dict(schedule), block, self.clock()))

    def trigger(self, action, now, *, hourly_voice, exclusions):
        if self.state is not None:
            return False
        descriptors = [row[0] for row in self.pending]
        _, chosen = detector_ad_request(action, descriptors, hourly_voice=False,
                                        now=now, exclusions=exclusions,
                                        elapsed=lambda candidate: next(self.clock()-t for desc,_,t in self.pending if desc is candidate))
        if chosen is None:
            self.requested = False
            return False
        if hourly_voice:
            self.requested = True
            return False
        index = next(i for i,(desc,_,_) in enumerate(self.pending) if desc is chosen)
        _, block, _ = self.pending[index]
        if not block['sequence']:
            del self.pending[index]
            self.requested = False
            return False
        del self.pending[index]
        self.requested = False
        self.state = {'actual_start':None, 'close_at':block['close_at'], 'spots_completed':0}
        self.block = block
        self.sequence = deque(block['sequence'])
        self._next(now)
        return True

    def started(self, token):
        if self.current and self.current[0] == token and self.state['actual_start'] is None:
            self.state['actual_start'] = self.clock()

    def finished(self, token, now):
        if not self.current or self.current[0] != token:
            return
        _, kind = self.current
        self.current = None
        if kind == 'cuña':
            self.state['spots_completed'] += 1
        self._next(now)

    def _play(self, kind, filepath):
        if self.prepare and kind != 'cierre' and self.state.get('actual_start') is not None:
            from publicidad import closing_timer
            room = closing_timer(self.state['close_at'], actual_start=self.state['actual_start'], monotonic_now=self.clock())
            if room is not None:
                if room <= 0:
                    return
                filepath = self.prepare(filepath, room)
        self.current = self.play(filepath), kind

    def timer(self, now):
        if self.state and self.state.get('closed') and self.current is None:
            self._next(now)
        elif self.state and not self.state.get('closed') and self.state['actual_start'] is not None:
            from publicidad import closing_timer
            if closing_timer(self.state['close_at'], actual_start=self.state['actual_start'], monotonic_now=self.clock()) == 0:
                self._close(now)

    def _close(self, now):
        self.state['closed'] = True
        if self.current:
            self.interrupt(self.current[0])
            self.current = None
        self.sequence.clear()
        self.actions = deque(self.block.get('closing', ()))
        self._next(now)

    def _next(self, now):
        if self.state.get('closed'):
            if self.hourly_active():
                return
            if self.actions:
                self._play('cierre', self.actions.popleft())
            else:
                self.state = None
            return
        self.timer(now)
        if not self.state or self.state.get('closed'):
            return
        if self.sequence:
            kind, path = self.sequence.popleft()
            self._play(kind,path)
            return
        decision, payload = filler_handoff(self.state,self.block.get('fillers',()),now,monotonic_now=self.clock())
        if decision == 'play':
            self._play('relleno',payload[0])
        elif decision == 'none':
            self.state = None
