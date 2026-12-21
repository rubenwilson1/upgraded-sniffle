"""Off-air test for moving the existing DSP call without changing its sound."""
import ctypes as c
import unittest
import queue
import threading

import numpy as np

from native_mixer import _lib
from processor_preview_engine import BlockProcessor, SHAPES, compression_settings, normalize_eq


class SnapshotPath(unittest.TestCase):
    def setUp(self):
        self.rate=44100
        self.frames=1024
        self.rng=np.random.default_rng(597)
        for name, args, result in (
                ('create',[c.c_int,c.c_size_t],c.c_void_p),
                ('destroy',[c.c_void_p],None),
                ('run',[c.c_void_p,c.c_void_p,c.c_size_t],None),
                ('publish',[c.c_void_p,c.c_int,c.c_void_p,c.c_void_p,c.c_void_p,c.c_int,c.c_double,c.c_double],c.c_int)):
            fn=getattr(_lib,'srb_mb_lab_live_'+name)
            fn.argtypes,fn.restype=args,result
            setattr(self,'_'+name,fn)
        self.handle=self._create(self.rate,self.frames)
        self.assertTrue(self.handle)
        self.addCleanup(self._destroy,self.handle)

    def prepare(self, settings, enabled):
        shape,drive,_=SHAPES[settings['shape']]
        dynamics=compression_settings(settings.get('compressor'))
        if settings.get('compressor_enabled',True) is False:
            dynamics=tuple((a,1.) for a,_ in dynamics)
        eq=normalize_eq(settings.get('equalizer'))
        frequencies,gains=zip(*[(f,g) for f,_,_,g in eq if f<self.rate/2 and g] or [(0.,0.)])
        size=sum(bool(f) for f in frequencies)
        bands=[value for i,((threshold,ratio),(_,_,attack,release)) in enumerate(zip(dynamics,shape))
               for value in (threshold,ratio,attack,release,0. if eq else settings['bands'][i])]
        return self._publish(self.handle,enabled,(c.c_double*20)(*bands),(c.c_double*size)(*frequencies[:size]),
                             (c.c_double*size)(*gains[:size]),size,drive,settings['gain'])

    def check_blocks(self, comparison, enabled, blocks):
        for _ in range(blocks):
            original=self.rng.uniform(-.9,.9,(self.frames,2)).astype(np.float32)
            got=original.copy()
            self._run(self.handle,got.ctypes.data,self.frames)
            np.testing.assert_array_equal(got,comparison.process(original) if enabled else original)

    def test_live_changes_preserve_pcm_state_eq_transition_and_bypass(self):
        first=dict(shape='Dance',bands=[3.,2.,1.5,2.],gain=3.5)
        equalized=dict(first,equalizer=((60,-12,12,6),(500,-12,12,-2),(44100,-12,12,1)))
        changed=dict(equalized,gain=-.5,compressor_enabled=False)
        edited=dict(changed,equalizer=((500,-12,12,5),(4000,-12,12,2)))
        restored=dict(edited,compressor_enabled=True,equalizer=[])
        ref=BlockProcessor(_lib,self.rate,first)
        self.addCleanup(ref.close)
        self.check_blocks(ref,False,1) # no accepted snapshot leaves PCM unchanged
        for settings,active in ((first,True),(equalized,True),(changed,True),(edited,False),
                                (changed,True),(edited,True),(restored,True)):
            self.assertEqual(self.prepare(settings,active),1)
            if active:ref.update_settings(settings)
            self.check_blocks(ref,active,12)
            self.assertEqual(self.prepare(dict(settings,gain=float('nan')),active),0)
            self.check_blocks(ref,active,2)

    def test_concurrent_gain_snapshots_are_applied_as_whole_blocks(self):
        first=dict(shape='Dance',bands=[3.,2.,1.5,2.],gain=0.)
        second=dict(first,gain=6.)
        ratio=10**(6/20)
        self.assertEqual(self.prepare(first,True),1)
        ref=BlockProcessor(_lib,self.rate,first)
        self.addCleanup(ref.close)
        blocks=self.rng.uniform(-.8,.8,(96,self.frames,2)).astype(np.float32)
        got=blocks.copy()
        expected=[ref.process(block) for block in blocks]
        start=threading.Barrier(2)
        error=queue.SimpleQueue()
        def writer():
            try:
                start.wait(timeout=4)
                for i in range(512):
                    if not self.prepare(second if i%2 else first,True):
                        raise RuntimeError('valid update refused')
            except Exception as e:
                error.put(e)
        worker=threading.Thread(target=writer,daemon=True)
        worker.start()
        start.wait(timeout=4)
        for block in got:
            self._run(self.handle,block.ctypes.data,self.frames)
        worker.join(4)
        self.assertFalse(worker.is_alive())
        self.assertTrue(error.empty())
        for actual,baseline in zip(got,expected):
            if not np.array_equal(actual,baseline):
                np.testing.assert_allclose(actual,baseline*ratio,rtol=2e-7,atol=1e-8)
        # After the publisher finishes, the final snapshot must take effect.
        last=blocks[-1].copy()
        self._run(self.handle,last.ctypes.data,self.frames)
        np.testing.assert_allclose(last,ref.process(blocks[-1])*ratio,rtol=2e-7,atol=1e-8)

if __name__=='__main__':
    unittest.main()
