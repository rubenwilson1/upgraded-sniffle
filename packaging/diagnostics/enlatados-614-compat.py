"""Round-trip the real Enlatados editor and ConfigManager between source trees.

Run seed with 614, rename and edit-passes with the proposed compatibility
tree, then verify again with 614. Use a new disposable directory, never an application profile.
"""
from argparse import ArgumentParser
from datetime import datetime
import os
from pathlib import Path
import sys
from unittest.mock import patch
import wave

p=ArgumentParser()
p.add_argument('step',choices=('seed','open','rename','edit-passes','rollback'))
p.add_argument('fixture',type=Path)
p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[2])
a=p.parse_args()
box=a.fixture.resolve()
if a.step=='seed':
    box.mkdir(parents=False,exist_ok=False)
    (box/'disposable-enlatados-fixture').touch()
assert (box/'disposable-enlatados-fixture').is_file()
appdata=box/'sandbox'
appdata.mkdir(exist_ok=True)
os.environ.update(LOCALAPPDATA=str(appdata),APPDATA=str(appdata),SRB_MAIN_DATA_DIR=str(appdata))
sys.argv[:]=[sys.argv[0],'--profile','EnlatadosCompatLab']
sys.path.insert(0,str(a.source.resolve()))
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
import accessibility_manager
with patch.object(accessibility_manager.AccessibilityManager,'_init_speech',lambda self: None):
    import main_app as m
from enlatados import due, media, next_folder_selection, selected_folder_audio, settings
from enlatados_folder_state import FolderMonitor
from enlatados_ui import ProgramaEnlatadoDialog, ProgramasEnlatadosPanel

app=QApplication([])
engine=m.MultiDeckAudioEngine()
profile=str(box/'roundtrip-radio-config.json')
root=box/'audio'
left=str(Path('alfa')/'episodio.wav')
right=str(Path('beta')/'episodio.wav')
base='raiz.wav'
name='Subcarpetas, prueba'
try:
    if a.step=='seed':
        for index, filename in enumerate((left,right,base),1):
            path=root/filename
            path.parent.mkdir(parents=True,exist_ok=True)
            with wave.open(str(path),'wb') as stream:
                stream.setparams((1,2,44100,0,'NONE','not compressed'))
                stream.writeframes(bytes([0,index])*22050)
        record=dict(id='nested-lab',name=name,folder=str(root),folder_mode='ordered',folder_order=[left,right,base],
            schedule_groups=[dict(weekdays=[1,2,3],hours='18',minutes='00',seconds='00')],
            dated_schedule_groups=[dict(date='12-26',hours='19',minutes='00',seconds='00',folder=str(root),folder_file=right)],
            next_folder_file=dict(folder=str(root),token='lab-next-only',file=left))
        engine.system_settings['enlatados']=settings(dict(programmes=[record]))
        assert m.ConfigManager.save(engine,playlist_items=['[SILENCIO: 7]'],path=profile)
    original=Path(profile).read_bytes()
    playlist=m.ConfigManager.load(engine,path=profile)
    assert playlist==['[SILENCIO: 7]']
    config=settings(engine.system_settings.get('enlatados'))
    monitor=FolderMonitor()
    panel=ProgramasEnlatadosPanel(config=config,folder_monitor=monitor)
    edited_name=name+' renombrado'
    record=config['programmes'][0]
    def drive(dialog):
        paths=[dialog.folder_list.item(i).data(Qt.UserRole) for i in range(dialog.folder_list.count())]
        assert paths==([right,left,base] if a.step=='rollback' else [left,right,base]), paths
        if a.step=='rename':
            dialog.name.setText(edited_name)
            dialog.accept()
        elif a.step=='edit-passes':
            dialog.folder_list.setCurrentRow(1)
            assert dialog.move_up.isEnabled()
            dialog.move_up.click()
            assert dialog.folder_list.currentItem().data(Qt.UserRole)==right
            assert dialog.pick_next.isEnabled()
            dialog.pick_next.click()
            dialog.accept()
        else:
            dialog.reject()
        return dialog.result()
    with patch.object(ProgramaEnlatadoDialog,'exec',drive):
        panel._edit(True)
    if a.step in ('rename','edit-passes'):
        config=panel.value()
        saved=config['programmes'][0]
        assert saved['name']==edited_name
        for key in ('schedule_groups','dated_schedule_groups'):
            assert saved[key]==record[key],(key,record[key],saved.get(key))
        if a.step=='rename':
            assert saved['next_folder_file']==record['next_folder_file']
        else:
            assert saved['next_folder_file']['token']!=record['next_folder_file']['token']
        engine.system_settings['enlatados']=config
        assert m.ConfigManager.save(engine,playlist_items=playlist,path=profile)
        assert Path(profile).read_bytes()!=original
        assert m.ConfigManager.load(engine,path=profile)==playlist
        config=settings(engine.system_settings.get('enlatados'))
    else:
        assert Path(profile).read_bytes()==original
    saved=config['programmes'][0]
    assert saved['name']==(edited_name if a.step in ('rename','edit-passes','rollback') else name)
    stamps=[datetime(2026,12,21,18),datetime(2026,12,22,18),datetime(2026,12,23,18),datetime(2026,12,26,19)]
    items=[media(row,slot,folder_monitor=monitor)[0] for _,row,slot in due(config,stamps,stamps[-1])]
    paths=[str(Path(item[1]).relative_to(root)) for item in items]
    edited=a.step in ('edit-passes','rollback')
    assert paths==([right,left,base,right] if edited else [left,right,base,right]),paths
    next_one=next_folder_selection(saved)
    expected=right if edited else left
    assert next_one['folder']==str(root) and next_one['file']==expected
    assert (next_one['token']=='lab-next-only') is not edited
    assert selected_folder_audio(saved,next_one['file'])[1]==str(root/expected)
    assert next_folder_selection(saved,consumed=next_one['token']) is None
    print('PASS-614-COMPAT',a.step,'ordered/dated',paths,'one-shot',next_one['file'],'playlist',playlist,flush=True)
finally:
    engine.shutdown()
