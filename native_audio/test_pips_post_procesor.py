"""Option A, offline engine stage. No Python app settings are affected."""
import ctypes as c
from unittest import TestCase
import numpy as np
from native_engine import NativeEngine, _F
from native_mixer import _lib
from processor_preview_engine import BlockProcessor


class TestPipsAfterProcesor(TestCase):
    def test_two_encoders_flat_and_record_with_routing_controls(self):
        n,rate=1024,44100
        driver=NativeEngine.open(n,rate)
        if driver is None:self.skipTest('Native audio engine unavailable')
        l=driver._l
        if not hasattr(l,'srb_eng_lab_stage_signal_after_procesor'):self.skipTest('Lab API unavailable')
        opt=l.srb_eng_lab_stage_signal_after_procesor;opt.argtypes=(c.c_void_p,c.c_int,c.c_int);opt.restype=c.c_int
        clips=l.srb_eng_lab_pre_clip_count;clips.argtypes=(c.c_void_p,c.c_int);clips.restype=c.c_size_t
        settings=dict(shape='Dance',bands=(3,2,1.5,2),gain=0)
        names=['record','a-encoder','a-record','a-no-signal','flat','muted','monitor-only','over']
        copies={name:BlockProcessor(_lib,rate,settings) for name in names if name not in ('flat','over','monitor-only')}
        reference=BlockProcessor(_lib,rate,settings)
        seen={name:[] for name in names}
        e=l.srb_eng_create(n)
        try:
            sid=l.srb_eng_add_source(e,b'local',0);tok=l.srb_eng_add_source(e,b'deck_90_Toks',0)
            targets={}
            for name in names:
                kind=3 if name=='a-encoder' else 0 if name in ('muted','monitor-only') else 2
                i=l.srb_eng_add_dest(e,name.encode(),kind,1.,name=='muted',0,0,name=='monitor-only',int(name!='a-no-signal'))
                targets[name]=i
                if name in ('a-encoder','a-record','a-no-signal','muted','over'):
                    self.assertTrue(opt(e,i,tok))
                if name=='a-no-signal':l.srb_eng_set_route(e,i,tok,0)
                if name=='monitor-only':self.assertFalse(opt(e,i,tok))
                if name in copies:
                    def pass_dsp(x,key=name):
                        seen[key].append(x.copy());return copies[key].process(x)
                    (l.srb_eng_set_post_hook if name=='a-encoder' else l.srb_eng_set_hook)(e,i,driver._make_hook(pass_dsp),None)
                if name=='over':l.srb_eng_set_hook(e,i,driver._make_hook(lambda data:np.full_like(data,.97)),None)
            t=np.arange(n)/rate
            local=np.column_stack((.24*np.sin(2*np.pi*317*t),.20*np.sin(2*np.pi*701*t))).astype(np.float32)
            pulse=np.repeat((.20*np.sin(2*np.pi*1000*t)).astype(np.float32)[:,None],2,axis=1)
            l.srb_eng_begin(e,0,0,0,1,-1,1,1,1,None,1)
            l.srb_eng_put(e,sid,0,local.ctypes.data_as(_F));l.srb_eng_put(e,tok,0,pulse.ctypes.data_as(_F))
            baseline=reference.process(local)
            outputs={}
            for name,i in targets.items():
                l.srb_eng_finalize(e,i,int(name=='a-encoder'))
                dst=np.zeros_like(local)
                l.srb_eng_pull(e,i,dst.ctypes.data_as(_F),len(dst));outputs[name]=dst
            for name in ('a-encoder','a-record'):
                np.testing.assert_array_equal(seen[name][0],local)
                np.testing.assert_array_equal(outputs[name],baseline+pulse)
                self.assertEqual(clips(e,targets[name]),0)
            np.testing.assert_array_equal(seen['record'][0],local+pulse)
            np.testing.assert_array_equal(outputs['flat'],local+pulse)
            np.testing.assert_array_equal(outputs['a-no-signal'],baseline)
            np.testing.assert_array_equal(outputs['muted'],np.zeros_like(local))
            np.testing.assert_array_equal(outputs['monitor-only'],np.zeros_like(local))
            self.assertEqual(clips(e,targets['over']),int(np.count_nonzero(.97+pulse>1)))
            self.assertGreater(clips(e,targets['over']),0)  # no pretending an unsafe sum fits
        finally:
            l.srb_eng_destroy(e)
            reference.close()
            for x in copies.values():x.close()
