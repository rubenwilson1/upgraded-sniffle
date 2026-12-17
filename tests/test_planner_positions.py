from datetime import datetime, timedelta
import unittest

from native_scheduler import order_by_priority
from planner_positions import apply_frozen_ranks, first_free, rank_due, reservation_context, rules_at


class PlannerPositionOrder(unittest.TestCase):
    stamp = datetime(2026, 12, 17, 18, 0, 0)

    def event(self, name, priority='Baja', *, position=None, second=0, **fields):
        rule = {'time': f'18:00:{second:02d}', 'days': [3]}
        if position is not None:
            rule['planner_position'] = position
        return dict(name=name, priority=priority, schedules=[rule], **fields)

    def test_stable_order_without_positions(self):
        a, b = self.event('A'), self.event('B', 'Alta')
        self.assertEqual(rank_due([(a, self.stamp), (b, self.stamp)], order_by_priority), {})
        self.assertEqual(order_by_priority([a, b]), [b, a])

    def test_exact_cohort_and_rank_survives_dequeue(self):
        a = self.event('A', position=2)
        b = self.event('B', 'Alta')
        c = self.event('C')
        x = self.event('Otro segundo', 'Alta', second=1)
        events = [a, b, c, x]
        ranks = rank_due([(ev, self.stamp + timedelta(seconds=ev is x)) for ev in events], order_by_priority)
        keyed = {id(events[i]): rank for i, rank in ranks.items()}
        self.assertEqual(apply_frozen_ranks(order_by_priority(events), keyed), [b, x, a, c])
        self.assertEqual(apply_frozen_ranks(order_by_priority([a, c, x]), keyed), [x, a, c])

    def test_explicit_low_first_and_excludes_other_sources_and_immediate(self):
        a = self.event('Publicidad', position=1)
        b = self.event('Informativo', 'Alta')
        ads = self.event('Publicidad', position=1, _publicidad=True)
        news = self.event('Informativo', position=1, _informativo=True)
        urgent = self.event('Urgente', immediate=True, position=1)
        eff = [a, b, ads, news, urgent]
        ranks = rank_due([(ev, self.stamp) for ev in eff], order_by_priority)
        self.assertEqual(set(ranks), {0, 1})
        self.assertLess(ranks[0][1], ranks[1][1])

    def test_reservation_context_includes_date_exceptions_and_no_overlap(self):
        peer = self.event('Peer', position=3)
        single_date = self.event('Solo una fecha', position=1, emission_dates=['2026-12-24'])
        self.assertEqual(reservation_context([peer], [], '18:00:00', [3], []), ((0, 3),))
        self.assertIsNone(reservation_context([peer], [], '18:00:00', [3, 4], []))
        self.assertIsNone(reservation_context([peer, single_date], [], '18:00:00', [3], []))
        self.assertEqual(reservation_context([peer, single_date], [], '18:00:00', [], ['2026-12-24']),
                         ((0, 3), (1, 1)))
        self.assertIsNone(reservation_context([peer], peer['schedules'], '18:00:00', [3], []))

    def test_conflicting_existing_positions_do_not_offer_or_apply_new_ones(self):
        peer = self.event('Ya guardado', position=1)
        conflicting = self.event('Mismo puesto', position=1)
        self.assertIsNone(reservation_context([peer, conflicting], [], '18:00:00', [3], []))
        peer['schedules'].append({'time': '18:00:00', 'days': [3], 'planner_position': 2})
        self.assertIsNone(reservation_context([peer], [], '18:00:00', [3], []))
        third = self.event('Tercero', position=3)
        self.assertEqual(rank_due([(peer, self.stamp), (third, self.stamp)], order_by_priority), {})

    def test_dates_override_days_and_positions_do_not_shift_on_conflict(self):
        a = self.event('A', position=2, emission_dates=['2026-12-18'])
        self.assertFalse(rules_at(a, self.stamp))
        self.assertTrue(rules_at(a, self.stamp + timedelta(days=1)))
        b = self.event('B', 'Alta', position=2)
        c = self.event('C', position=2)
        self.assertEqual(rank_due([(b, self.stamp), (c, self.stamp)], order_by_priority), {})
        self.assertEqual(first_free(2, [1, 2, 3, 4]), 5)
