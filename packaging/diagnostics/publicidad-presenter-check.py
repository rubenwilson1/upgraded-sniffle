import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import datetime as dt
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication
import main_app as m, presentador as p
from stream_encoder import encoder_manager
print("Publicidad: creating QApplication", flush=True)
app=QApplication([]);print("Publicidad: creating radio window", flush=True)
w=m.RadioAutomationMainWindow();e=w.audio_engine
w.clock_timer.stop();w._presenter_timer.stop();encoder_manager.stop_auto_connect();encoder_manager.encoders=[]
rule=p.new_rule('Test');slot=dict(days=[0],start='08:00',end='20:00');rule['schedules']=[slot];e.presenter_settings['rules']=[rule]
now=[dt.datetime(2026,12,14,11,59)];m.native_clock.now=lambda:now[0];turn=w._presenter_shift_owner([rule],now[0]);w._publicidad_runtime=SimpleNamespace(state={})
assert not w._presenter_intro('song',e.player_principal,e.player_principal._play_token)
called=[];w._presenter_clip=lambda *a,**k:called.append(a[1]);w._auto_pisadores_tick=lambda:None
w._presenter_tick();now[0]=dt.datetime(2026,12,14,12,30);w._presenter_tick();assert called==[] and w._pause_return_due is None
w._presenter_pending=dict(owner=None,turn=turn[2],path='not-a-real-file');w._start_presenter_voice();assert w._presenter_pending is None
rule['songs']['exclude_music_events']=False;now[0]=dt.datetime(2026,12,14,13,0);w._presenter_tick();assert w._pause_return_due is not None
assert not w._presenter_muted_for_ads(turn);w._publicidad_runtime.state=None;rule['songs']['exclude_music_events']=True;assert not w._presenter_muted_for_ads(turn)
print('PASS main Presenter checkbox: song, clock, pending and unmute without replay or air')
e.shutdown()
