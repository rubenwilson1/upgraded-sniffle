"""Motor de los bloques de Publicidad: cuñas, jingles, tonos y rellenos hasta el cierre.

El llamante da play/interrupt/clock; el bloque suena como evento oculto en el
deck principal y el programa se reanuda solo cuando el bloque termina.
"""
from collections import deque

from publicidad import closing_seconds, closing_timer, detector_ad_request, filler_handoff


class AdvertisingRuntime:
    def __init__(self, play, interrupt, clock, *, play_window=None, hourly_active=None, completed=None):
        self.play = play
        self.interrupt = interrupt
        self.clock = clock
        self.play_window = play_window
        self.hourly_active = hourly_active or (lambda: False)
        self.completed = completed
        self.pending = deque()
        self.requested = False
        self.state = None
        self.current = None
        self.actions = deque()
        self.block = None
        self.sequence = deque()

    def offer(self, schedule, block, *, front=False):
        insert = self.pending.appendleft if front else self.pending.append
        insert((dict(schedule), block, self.clock()))

    def pending_candidate(self, action, now, *, exclusions, expired=None):
        """Peek at the eligible runtime block without starting it or consuming it."""
        descriptors = [row[0] for row in self.pending if expired is None or not expired(row[0])]
        _, chosen = detector_ad_request(action, descriptors, hourly_voice=False,
                                        now=now, exclusions=exclusions,
                                        elapsed=lambda candidate: next(self.clock() - t for desc, _, t in self.pending if desc is candidate))
        return chosen

    def trigger(self, action, now, *, hourly_voice, exclusions, expired=None):
        if self.state is not None:
            return False
        if expired is not None:
            self.pending = deque(row for row in self.pending if not expired(row[0]))
        chosen = self.pending_candidate(action, now, exclusions=exclusions)
        if chosen is None:
            self.requested = False
            return False
        if hourly_voice:
            self.requested = True
            return False
        index = next(i for i, (desc, _, _) in enumerate(self.pending) if desc is chosen)
        _, block, _ = self.pending[index]
        del self.pending[index]
        self.requested = False
        if not block['sequence'] and not block.get('closing'):
            return False
        self.state = {'actual_start': None, 'close_at': block.get('close_at'), 'spots_completed': 0,
                      'spots_remaining': bool(block['sequence']), 'position_actions_pending': False}
        self.block = block
        self.sequence = deque(block['sequence'])
        self._next(now)
        return True

    def abort(self):
        """Detiene el bloque en curso y descarta los pendientes (Publicidad desactivada)."""
        self.pending.clear()
        self.requested = False
        self.abandon_current()

    def abandon_current(self):
        """Release a replaced block without losing other eligible passes."""
        if self.current:
            self.interrupt(self.current[0])
        self.current = None
        self.sequence.clear()
        self.actions.clear()
        self.state = None
        self.block = None

    def started(self, token, at=None):
        if self.current and self.current[0] == token and self.state:
            if self.state['actual_start'] is None:
                self.state['actual_start'] = self.clock() if at is None else at
            if self.current[1] == 'cuña':
                self.state['spot_aired'] = True

    def finished(self, token, now):
        if not self.current or self.current[0] != token or not self.state:
            return
        _, kind = self.current
        self.current = None
        if kind == 'cuña':
            self.state['spots_completed'] += 1
        self._next(now)

    cross_kinds = frozenset(('cuña', 'jingle', 'apertura'))

    def cross_candidate(self, token):
        """Only adjacent audio; never look past a tone, filler or closing."""
        if (not self.state or self.state.get('closed') or not self.current
                or self.current[0] != token or self.current[1] not in self.cross_kinds
                or not self.sequence or self.sequence[0][0] not in self.cross_kinds):
            return None
        return self.sequence[0]

    def cross_next(self, token, candidate, play):
        if candidate is None or self.cross_candidate(token) != candidate:
            return False
        room = closing_timer(self.state['close_at'], actual_start=self.state['actual_start'], monotonic_now=self.clock())
        if room == 0:
            return False
        self.sequence.popleft()
        try:
            next_token = play(candidate[1], room)
        except Exception:
            self.sequence.appendleft(candidate)
            raise
        if next_token is None:
            self.sequence.appendleft(candidate)
            return False
        if self.current[1] == 'cuña':
            self.state['spots_completed'] += 1
        self.state['spots_remaining'] = bool(self.sequence)
        self.current = (next_token, candidate[0])
        return True

    def timer(self, now):
        """Tick periódico mientras hay bloque; devuelve False cuando terminó."""
        if not self.state:
            return False
        if not self.state.get('closed'):
            left = closing_timer(self.state['close_at'], actual_start=self.state['actual_start'], monotonic_now=self.clock())
            if left == 0:
                self._close(now)
                return self.state is not None
        if self.current is None:
            self._next(now)
        return self.state is not None

    def _play(self, kind, filepath):
        room = None
        if self.play_window and kind != 'cierre':
            # Antes del primer audio toda la duración está libre. La cuenta atrás
            # sigue empezando en started(), no al abrir ni al preparar el archivo.
            if self.state['actual_start'] is None:
                room = closing_seconds(self.state['close_at']) or None
            else:
                room = closing_timer(self.state['close_at'], actual_start=self.state['actual_start'], monotonic_now=self.clock())
            if room is not None:
                if room <= 0:
                    return
                self.current = (self.play_window(filepath, room), kind)
                return
        self.current = (self.play(filepath), kind)

    def _close(self, now):
        self.state['closed'] = True
        if self.current:
            self.interrupt(self.current[0])
            self.current = None
        self.sequence.clear()
        self.actions = deque(self.block.get('closing', ()))
        self._next(now)

    def _completed(self, now):
        state, block = self.state, self.block
        self.state, self.block = None, None
        if self.completed is not None and state and state.get("actual_start") is not None:
            self.completed(state, block, now)

    def _next(self, now):
        if self.state.get('closed'):
            if self.hourly_active():
                return
            if self.actions:
                self._play('cierre', self.actions.popleft())
            else:
                self._completed(now)
            return
        left = closing_timer(self.state['close_at'], actual_start=self.state['actual_start'], monotonic_now=self.clock())
        if left == 0:
            self._close(now)
            return
        if self.sequence:
            kind, path = self.sequence.popleft()
            self.state['spots_remaining'] = bool(self.sequence)
            self._play(kind, path)
            return
        active = self.current[1] if self.current else None
        decision, payload = filler_handoff(self.state, self.block.get('fillers', ()), now,
                                           block=self.block.get('name'), general=self.block.get('general', ()),
                                           monotonic_now=self.clock(), active_kind=active)
        if decision == 'play':
            self._play('relleno', payload[0])
        elif decision == 'close':
            self._close(now)
        elif decision == 'none':
            if left is None and self.state.get('spot_aired') and self.block.get('closing'):
                self._close(now)
            else:
                self._completed(now)
        # 'wait' y 'continue': el temporizador reintenta hasta el cierre
