import unittest

from enlatados import inventory, make_times


class ProgramasEnlatados(unittest.TestCase):
    def test_hand_ordered_h_show_keeps_thursday_after_wednesday(self):
        names = [f'{day} {number}.mp3' for day in ('lunes','martes','miércoles','jueves','viernes') for number in (1,2)]
        current = sorted(names)
        self.assertEqual(current[0], 'jueves 1.mp3')
        self.assertEqual(inventory(names, current), [(name,'ordered') for name in names])
        edited = [name for name in current if name != 'martes 2.mp3'] + ['extra.mp3','../fuera.mp3']
        self.assertEqual(inventory(names, edited)[3], ('martes 2.mp3','missing'))
        self.assertEqual(inventory(names, edited)[-1], ('extra.mp3','new'))
        self.assertEqual(inventory(names, current), [(name,'ordered') for name in names])

    def test_each_hour_minute_and_second_combination_is_a_separate_pass(self):
        times = make_times([0,4], '14, 12', '25, 55', '1, 0')
        self.assertEqual(len(times), 8)
        self.assertEqual(times[0], {'days':[0,4], 'time':'12:25:00'})
        self.assertEqual(times[-1]['time'], '14:55:01')
        for args in (([], '12','5','0'), ([0],'24','5','0'), ([0],'12','5','60')):
            with self.assertRaises(ValueError):
                make_times(*args)
