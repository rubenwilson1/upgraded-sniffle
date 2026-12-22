from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from enlatados import media, next_folder_selection, selected_folder_audio
from enlatados_folder_state import FolderMonitor,snapshot


class LiveEnlatadosFolders(unittest.TestCase):
    def test_same_name_replacement_keeps_slot_then_stable_delete_advances_next(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            names=['lunes 1.mp3','lunes 2.mp3','martes 1.mp3']
            for name in names:
                (root/name).write_bytes(b'original')
            show=dict(folder=str(root),folder_mode='ordered',folder_order=names)
            observe=FolderMonitor()
            observe.observe(tmp,snapshot(tmp),0.)
            a=root/names[0]
            replacement=root/'replacement.tmp'
            replacement.write_bytes(b'episodio nuevo')
            replacement.replace(a)
            observe.observe(tmp,snapshot(tmp),3.)
            self.assertEqual(Path(media(show,0,folder_monitor=observe)[0][1]).read_bytes(),b'episodio nuevo')
            a.unlink()
            observe.observe(tmp,snapshot(tmp),4.)
            self.assertEqual([name for name,_ in observe.visible(tmp,names)],names[1:])
            self.assertIsNone(media(show,0,folder_monitor=observe)[0])
            self.assertEqual(Path(media(show,1,folder_monitor=observe)[0][1]).name,names[1])
            a.write_bytes(b'otro episodio')
            observe.observe(tmp,snapshot(tmp),13.)
            self.assertEqual(Path(media(show,0,folder_monitor=observe)[0][1]).read_bytes(),b'otro episodio')
            a.unlink()
            observe.observe(tmp,snapshot(tmp),16.)
            observe.observe(tmp,snapshot(tmp),32.)
            self.assertEqual(Path(media(show,0,folder_monitor=observe)[0][1]).name,names[1])
            self.assertEqual(Path(media(show,1,folder_monitor=observe)[0][1]).name,names[2])
            self.assertIsNone(media(show,dict(folder=tmp,folder_file=names[0]),folder_monitor=observe)[0])
            self.assertEqual(show['folder_order'],names)

    def test_verified_rename_keeps_position_but_a_new_different_file_is_not_a_replacement(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            first=root/'primero.mp3'; second=root/'segundo.mp3'; renamed=root/'primero renombrado.mp3'
            first.write_bytes(b'first');second.write_bytes(b'second')
            names=[first.name,second.name]
            monitor=FolderMonitor();monitor.observe(tmp,snapshot(tmp),0.)
            recorded=snapshot(tmp)[first.name.casefold()][1]
            self.assertIsNotNone(recorded)
            first.rename(renamed)
            after=snapshot(tmp)
            self.assertEqual(recorded,after[renamed.name.casefold()][1])
            monitor.observe(tmp,after,4.)
            self.assertEqual(monitor.ordered(tmp,names),[renamed.name,second.name])
            renewed=root/'renamed.tmp';renewed.write_bytes(b'actualiza nombre confirmado');renewed.replace(renamed)
            monitor.observe(tmp,snapshot(tmp),6.)
            self.assertEqual(monitor.ordered(tmp,names),[renamed.name,second.name])
            renamed.unlink();different=root/'nuevo.mp3';different.write_bytes(b'unrelated new item')
            monitor.observe(tmp,snapshot(tmp),70.)
            self.assertEqual(monitor.ordered(tmp,names),[first.name,second.name,different.name])
            monitor.observe(tmp,snapshot(tmp),80.)
            self.assertEqual(monitor.ordered(tmp,names),[first.name,second.name,different.name])
            monitor.observe(tmp,None,95.)
            self.assertEqual(monitor.ordered(tmp,names),names)
            monitor.observe(tmp,snapshot(tmp),96.)
            self.assertEqual(monitor.ordered(tmp,names),[first.name,second.name,different.name])
            monitor.observe(tmp,snapshot(tmp),113.)
            self.assertEqual(monitor.ordered(tmp,names),[second.name,different.name])

    def test_nested_order_dated_and_next_with_live_updates(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            first=root/'lunes'/'episodio.wav'
            second=root/'martes'/'2026'/'episodio.wav'
            for f in (first,second):
                f.parent.mkdir(parents=True)
                f.write_bytes(b'file')
            slash=second.relative_to(root).as_posix()
            windows=slash.replace('/',chr(92))
            show=dict(folder=tmp,folder_mode='ordered',folder_order=[windows,'lunes/episodio.wav'],
                      next_folder_file=dict(folder=tmp,file=windows,token='unique'))
            w=set();monitor=FolderMonitor();monitor.observe(tmp,snapshot(tmp,watch=w),0.)
            self.assertEqual(w,{str(root),str(first.parent),str(second.parent.parent),str(second.parent)})
            self.assertEqual(Path(media(show,0,folder_monitor=monitor)[0][1]),second)
            self.assertEqual(Path(media(show,1,folder_monitor=monitor)[0][1]),first)
            date=dict(folder=tmp,folder_file=windows)
            self.assertEqual(Path(media(show,date,folder_monitor=monitor)[0][1]),second)
            self.assertEqual(Path(selected_folder_audio(show,next_folder_selection(show)['file'])[1]),second)
            self.assertIsNone(next_folder_selection(show,'unique'))
            new=second.parent/'nuevo.flac';new.write_bytes(b'new file')
            monitor.observe(tmp,snapshot(tmp),1.)
            self.assertEqual([Path(name).name for name,_ in monitor.visible(tmp,show['folder_order'])],
                             ['episodio.wav','episodio.wav','nuevo.flac'])
            second.unlink();monitor.observe(tmp,snapshot(tmp),2.)
            self.assertIsNone(media(show,date,folder_monitor=monitor)[0])
            self.assertIsNone(media(show,0,folder_monitor=monitor)[0])
            self.assertEqual(show['folder_order'],[windows,'lunes/episodio.wav'])
            monitor.observe(tmp,snapshot(tmp),18.)
            self.assertEqual(Path(media(show,0,folder_monitor=monitor)[0][1]),first)
