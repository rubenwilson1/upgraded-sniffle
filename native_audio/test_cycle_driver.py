"""H6b: el motor de ciclo completo en C++ (NativeCycleDriver: colas + receptores +
remoto + destinos) contra la cadena ya validada NativeRemoteMix + NativeEngine,
y comportamiento de colas (FIFO, ausencia de bloque)."""
import os, sys, time, unittest
import numpy as np
ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
from remote_audio import RemoteAudioRouter
from native_remote import NativeRemoteMix
from native_engine import NativeEngine
from native_cycle import NativeCycleDriver, KIND_MASTER, KIND_RECORD, KIND_ENCODER, KIND_PHYSICAL
from native_mixer import scale_audio, scale_envelope, remote_jitter_plan, remote_fade, resample_stereo
from native_audio.test_cycle_soak import python_remote_cycle

FRAMES, RATE = 512, 48000
DUCK_SOURCES = ("deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías", "deck_3_Auxiliar", "relay")
SIDS = ["deck_1_Principal", "deck_3_Auxiliar", "mic_1", "line_1", "relay", "hora"]
ENCODERS = ["encoder:1", "encoder:2"]
ENCODER_ROUTES = {"mic_1": True, "line_1": True}
OUT_ROUTES = {"mic_1": True, "line_1": True, "deck_1_Principal": True,
              "deck_3_Auxiliar": True, "relay": True, "hora": True}


class JitterRef:
    """Replica de main_app._pop_remote_frames para un receptor."""

    def __init__(self):
        self.buf = np.zeros((0, 2), dtype=np.float32)
        self.primed = False
        self.last = None

    def push(self, chunk):
        self.buf = np.concatenate([self.buf, chunk]) if len(self.buf) else chunk.copy()

    def pop(self):
        available = len(self.buf)
        target = FRAMES * 4 + RATE * 150 // 1000
        status, count = remote_jitter_plan(available, target, FRAMES, self.primed)
        if status == 0:
            return None
        if status < 0:
            self.primed = False
            last, self.last = self.last, None
            if last is None:
                return None
            out = np.zeros((FRAMES, 2), dtype=np.float32)
            remote_fade(out, min(FRAMES, max(1, RATE // 200)), last)
            return out
        self.primed = True
        raw, self.buf = self.buf[:count].copy(), self.buf[count:]
        out = resample_stereo(raw, FRAMES) if count != FRAMES else raw
        if self.last is None:
            remote_fade(out, min(len(out), max(1, RATE // 200)))
        self.last = out[-1].copy()
        return out


def _flags(sid, toks_music):
    return NativeEngine._flags(sid, DUCK_SOURCES, toks_music, None)


def _setup_driver(drv, toks_music):
    for sid in SIDS:
        drv.add_source(sid, _flags(sid, toks_music))
    drv.add_dest("master", KIND_MASTER, routes=ENCODER_ROUTES)
    drv.add_dest("recording", KIND_RECORD)
    for n in ENCODERS:
        drv.add_dest(n, KIND_ENCODER, routes=ENCODER_ROUTES, encoder_mode=1)
    drv.add_dest("principal", KIND_PHYSICAL, volume=0.8, routes=OUT_ROUTES)
    drv.add_dest("monitor", KIND_PHYSICAL, volume=0.6, mute_on_mic=True, preview=True)


def _reference_cycle(eng, wet, dry, ro_ref, mo_ref, toks_music, tok_active, event_active,
                     pisador, toks_gain, duck, mic_open):
    outputs = [("principal", 0.8, False, False, 0, False, dict(OUT_ROUTES), None),
               ("monitor", 0.6, True, True, 0, False, None, None)]
    encoders = [(n, True, 1, None) for n in ENCODERS]
    return eng.cycle(wet, dry, ENCODER_ROUTES,
                     duck_sources=DUCK_SOURCES, toks_music_sources=toks_music,
                     toks_intro_source=None, tok_active=tok_active, event_active=event_active,
                     event_source="deck_1_Principal" if event_active else None,
                     pisador_duck=pisador, previous_gain=1.0, toks_gain=toks_gain,
                     duck_gain=duck, remote_outputs=ro_ref, monitor_remote_outputs=mo_ref,
                     record_active=True, record_hook=None, master_hook=None,
                     encoders=encoders, outputs=outputs, mic_open=mic_open)


class CycleDriverTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.drv = NativeCycleDriver.open(FRAMES, RATE)
        cls.nrm = NativeRemoteMix.open(FRAMES, RATE)
        cls.eng = NativeEngine.open(FRAMES, RATE)
        if cls.drv is None or cls.nrm is None or cls.eng is None:
            raise unittest.SkipTest("sin biblioteca nativa")

    @classmethod
    def tearDownClass(cls):
        if cls.drv:
            cls.drv.close()
        if cls.nrm:
            cls.nrm.close()

    def test_fifo_y_ausencia(self):
        drv = NativeCycleDriver.open(FRAMES, RATE)
        eng = NativeEngine.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("master", KIND_MASTER)
        a = np.full((FRAMES, 2), 0.11, dtype=np.float32)
        b = np.full((FRAMES, 2), -0.07, dtype=np.float32)
        drv.submit(sid, a)
        drv.submit(sid, b)  # dos bloques encolados: deben salir en orden
        self.assertEqual(drv.queued(sid), 2)
        for esperado in (a, b, None):
            got = drv.run()
            wet = {} if esperado is None else {sid: esperado}
            ref = eng.cycle(wet, {}, {}, duck_sources=(), toks_music_sources=set(),
                            toks_intro_source=None, tok_active=False, event_active=False,
                            event_source=None, pisador_duck=1.0, previous_gain=1.0, toks_gain=1.0,
                            duck_gain=1.0, remote_outputs={}, monitor_remote_outputs={},
                            record_active=False, record_hook=None, master_hook=None,
                            encoders=[], mic_open=False)
            np.testing.assert_allclose(got["master"], ref["master"], atol=1e-6)
        self.assertEqual(drv.queued(sid), 0)
        drv.close()

    def test_volumen_en_caliente_sin_reconstruir(self):
        """Cambiar el volumen de un destino se aplica en el siguiente ciclo SIN
        reconstruir el driver: reconstruir por un deslizador de volumen cortaba
        el audio de todas las salidas (microcortes al mover el volumen)."""
        drv = NativeCycleDriver.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("principal", KIND_PHYSICAL, volume=1.0, routes={sid: True})
        block = np.full((FRAMES, 2), 0.5, dtype=np.float32)
        handle = drv._h
        for volume, esperado in ((1.0, 0.5), (0.25, 0.125), (0.5, 0.25)):
            drv.set_dest_level("principal", volume, False)
            drv.submit(sid, block)
            got = drv.run()
            self.assertAlmostEqual(float(np.abs(got["principal"]).max()), esperado, places=6)
        self.assertEqual(drv._h, handle)
        drv.close()

    def test_gancho_master(self):
        """El gancho VST de un destino transforma su bloque, como en NativeEngine."""
        drv = NativeCycleDriver.open(FRAMES, RATE)
        eng = NativeEngine.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("master", KIND_MASTER)
        drv.set_hook("master", lambda b: b * 0.5)
        block = np.full((FRAMES, 2), 0.4, dtype=np.float32)
        drv.submit(sid, block)
        got = drv.run()
        ref = eng.cycle({sid: block}, {}, {}, duck_sources=(), toks_music_sources=set(),
                        toks_intro_source=None, tok_active=False, event_active=False,
                        event_source=None, pisador_duck=1.0, previous_gain=1.0, toks_gain=1.0,
                        duck_gain=1.0, remote_outputs={}, monitor_remote_outputs={},
                        record_active=False, record_hook=None, master_hook=lambda b: b * 0.5,
                        encoders=[], mic_open=False)
        np.testing.assert_allclose(got["master"], ref["master"], atol=1e-6)
        drv.close()

    def test_gancho_fallido(self):
        """Un gancho que lanza: run() avisa, el bloque sale en cero y el driver se recupera."""
        drv = NativeCycleDriver.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("master", KIND_MASTER)

        def roto(b):
            raise ValueError("plugin caido")

        drv.set_hook("master", roto)
        drv.submit(sid, np.full((FRAMES, 2), 0.4, dtype=np.float32))
        with self.assertRaises(RuntimeError):
            drv.run()
        # Gancho con forma incorrecta: tambien es fallo.
        drv.set_hook("master", lambda b: b[:, :1])
        drv.submit(sid, np.full((FRAMES, 2), 0.4, dtype=np.float32))
        with self.assertRaises(RuntimeError):
            drv.run()
        # El fallo no queda pegado: con un gancho sano, el siguiente ciclo funciona.
        drv.set_hook("master", lambda b: b)
        drv.submit(sid, np.full((FRAMES, 2), 0.4, dtype=np.float32))
        got = drv.run()
        np.testing.assert_allclose(got["master"], 0.4, atol=1e-6)
        drv.close()

    def test_cola_acoplada(self):
        """H11a: una fuente con cola nativa acoplada se lee sola, con ceros si falta."""
        from native_mixer import NativeAudioQueue
        drv = NativeCycleDriver.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("master", KIND_MASTER)
        q = NativeAudioQueue()
        drv.attach_queue(sid, q, 0)
        # Cola vacia: bloque de ceros (como _pop_frames).
        got = drv.run()
        np.testing.assert_allclose(got["master"], 0.0, atol=0)
        # Trozo corto: completa con ceros.
        q.append(np.full((FRAMES // 2, 2), 0.25, dtype=np.float32))
        got = drv.run()
        esperado = np.zeros((FRAMES, 2), dtype=np.float32)
        esperado[:FRAMES // 2] = 0.25
        np.testing.assert_allclose(got["master"], esperado, atol=1e-6)
        # Dos bloques completos: salen en orden, sin submit.
        q.append(np.full((FRAMES, 2), 0.5, dtype=np.float32))
        q.append(np.full((FRAMES, 2), -0.5, dtype=np.float32))
        np.testing.assert_allclose(drv.run()["master"], 0.5, atol=1e-6)
        np.testing.assert_allclose(drv.run()["master"], -0.5, atol=1e-6)
        # Un submit tiene prioridad sobre la cola ese ciclo.
        q.append(np.full((FRAMES, 2), 0.9, dtype=np.float32))
        drv.submit(sid, np.full((FRAMES, 2), -0.9, dtype=np.float32))
        np.testing.assert_allclose(drv.run()["master"], -0.9, atol=1e-6)
        np.testing.assert_allclose(drv.run()["master"], 0.9, atol=1e-6)
        drv.close()

    def test_timed_ingress_matches_outgoing_sample_in_either_source_order(self):
        from native_mixer import NativeAudioQueue
        for reverse in (False,True):
            with self.subTest(reverse=reverse):
                drv = NativeCycleDriver.open(FRAMES,RATE)
                sids = ('deck_1_Principal','deck_5_Principal B')
                for sid in sids[::(-1 if reverse else 1)]:
                    drv.add_source(sid,_flags(sid,set()))
                drv.add_dest('master',KIND_MASTER)
                drv.add_dest('dry_mix',KIND_MASTER,variant=1)
                queues = [(NativeAudioQueue(),NativeAudioQueue()) for _ in sids]
                for sid, pair in zip(sids,queues):
                    for layer,q in enumerate(pair):
                        drv.attach_queue(sid,q,layer)
                for layer,(old,new) in enumerate(zip(*queues)):
                    old.append(np.full((FRAMES*3,2),.2+layer*.1,dtype=np.float32))
                    self.assertEqual(old.write_cursor(),FRAMES*3)
                    self.assertTrue(new.gate_after(old,FRAMES+137,FRAMES*4))
                    new.append(np.full((FRAMES*2,2),.4,dtype=np.float32))
                try:
                    before,mixed,after = (drv.run() for _ in range(3))
                    for layer,out in enumerate(('master','dry_mix')):
                        base = .2+layer*.1
                        np.testing.assert_allclose(before[out],base,atol=1e-6)
                        np.testing.assert_allclose(mixed[out][:137],base,atol=1e-6)
                        np.testing.assert_allclose(mixed[out][137:],base+.4,atol=1e-6)
                        np.testing.assert_allclose(after[out],base+.4,atol=1e-6)
                finally:
                    drv.close()

    def test_timed_ingress_releases_if_reference_stops(self):
        from native_mixer import NativeAudioQueue
        old,new = NativeAudioQueue(),NativeAudioQueue()
        drv = NativeCycleDriver.open(FRAMES,RATE)
        sid = 'deck_1_Principal'
        drv.add_source(sid,_flags(sid,set()))
        drv.add_dest('master',KIND_MASTER)
        drv.attach_queue(sid,new)
        self.assertTrue(new.gate_after(old,600,FRAMES*2))
        new.append(np.full((FRAMES,2),.4,dtype=np.float32))
        del old
        try:
            np.testing.assert_allclose(drv.run()['master'],0,atol=1e-6)
            np.testing.assert_allclose(drv.run()['master'],.4,atol=1e-6)
        finally:
            drv.close()

    def test_cola_acoplada_capas(self):
        """H11a: cada capa puede tener su cola; master usa la 0, dry_mix la 1."""
        from native_mixer import NativeAudioQueue
        drv = NativeCycleDriver.open(FRAMES, RATE)
        sid = "mic_1"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("master", KIND_MASTER, routes={sid: True})
        drv.add_dest("dry_mix", KIND_MASTER, variant=1, routes={sid: True})
        qw, qd = NativeAudioQueue(), NativeAudioQueue()
        drv.attach_queue(sid, qw, 0)
        drv.attach_queue(sid, qd, 1)
        qw.append(np.full((FRAMES, 2), 0.4, dtype=np.float32))
        qd.append(np.full((FRAMES, 2), 0.1, dtype=np.float32))
        got = drv.run()
        np.testing.assert_allclose(got["master"], 0.4, atol=1e-6)
        np.testing.assert_allclose(got["dry_mix"], 0.1, atol=1e-6)
        drv.close()

    def test_receptor_acoplado(self):
        """H11b: el receptor con cola acoplada drena igual que receiver_receive."""
        from native_mixer import NativeAudioQueue
        da = NativeCycleDriver.open(FRAMES, RATE)
        db = NativeCycleDriver.open(FRAMES, RATE)
        for d in (da, db):
            d.add_dest("principal", KIND_PHYSICAL)
            r = RemoteAudioRouter().receivers[0]
            r.buffer_ms = None  # objetivo antiguo (4 bloques + 150 ms)
            r.enabled = True
            r.muted = False
            r.automatic_active = True
            r.volume = 0.8
            r.monitor_destinations = set()
            for d2 in (da, db):
                d2.receiver_config(0, r, [])
        q = NativeAudioQueue()
        da.attach_receiver(0, q)
        rng = np.random.default_rng(7)
        trozos = [rng.uniform(-1, 1, (n, 2)).astype(np.float32) for n in (3000, 1701, 4096, 999, 12000)]
        salidas_a, salidas_b = [], []
        mask_a, mask_b = da.mask_of(["principal"]), db.mask_of(["principal"])
        for t in trozos:
            q.append(t)
            db.receiver_receive(0, t)
            salidas_a.append(da.run(auto_mask=mask_a)["principal"])
            salidas_b.append(db.run(auto_mask=mask_b)["principal"])
        # Unos ciclos mas sin alimentar: el jitter drena igual en ambos.
        for _ in range(40):
            salidas_a.append(da.run(auto_mask=mask_a)["principal"])
            salidas_b.append(db.run(auto_mask=mask_b)["principal"])
        for k, (a, b) in enumerate(zip(salidas_a, salidas_b)):
            np.testing.assert_allclose(a, b, atol=0, err_msg=f"ciclo {k}")
        # Y el contenido no es todo ceros (el receptor llego a sonar).
        self.assertTrue(any(np.abs(x).max() > 0.01 for x in salidas_a))
        da.close(); db.close()

    def test_monitor_sin_ranuras_no_suena(self):
        """Con la lista de ranuras monitorizadas vacia no se monitoriza ningun receptor
        (antes una lista vacia se leia como todas y el monitor no se podia desactivar)."""
        def ciclo(slot_order):
            d = NativeCycleDriver.open(FRAMES, RATE)
            d.add_dest("principal", KIND_PHYSICAL)
            r = RemoteAudioRouter().receivers[0]
            r.buffer_ms = None  # objetivo antiguo (4 bloques + 150 ms)
            r.enabled = True
            r.muted = True
            r.automatic_active = False
            r.volume = 1.0
            r.monitor_destinations = {"principal"}
            d.receiver_config(0, r, ["principal"])
            rng = np.random.default_rng(3)
            pico = 0.0
            for _ in range(30):
                d.receiver_receive(0, rng.uniform(-0.5, 0.5, (FRAMES, 2)).astype(np.float32))
                out = d.run(auto_mask=d.mask_of(["principal"]), slot_order=slot_order)
                pico = max(pico, float(np.abs(out["principal"]).max()))
            d.close()
            return pico
        self.assertLess(ciclo(()), 1e-6)
        self.assertGreater(ciclo((0,)), 0.01)
        self.assertGreater(ciclo(tuple(range(10))), 0.01)

    def test_buffer_por_receptor_nativo(self):
        """El ajuste Búfer del receptor (ms) manda en el objetivo del ciclo nativo."""
        def primer_sonido(buffer_ms):
            d = NativeCycleDriver.open(FRAMES, RATE)
            d.add_dest("principal", KIND_PHYSICAL)
            r = RemoteAudioRouter().receivers[0]
            r.buffer_ms = None  # objetivo antiguo (4 bloques + 150 ms)
            r.enabled = True
            r.muted = False
            r.automatic_active = False
            r.volume = 1.0
            r.monitor_destinations = {"principal"}
            if buffer_ms is not None:
                r.buffer_ms = buffer_ms
            d.receiver_config(0, r, ["principal"])
            rng = np.random.default_rng(5)
            primero = None
            for n in range(400):
                d.receiver_receive(0, rng.uniform(-0.5, 0.5, (FRAMES, 2)).astype(np.float32))
                out = d.run(auto_mask=d.mask_of(["principal"]), slot_order=(0,))
                if primero is None and float(np.abs(out["principal"]).max()) > 0.01:
                    primero = n
            d.close()
            return primero
        opt_in = primer_sonido(50)
        corto = primer_sonido(150)
        largo = primer_sonido(1500)
        self.assertEqual(opt_in, (RATE * 50 // 1000 + FRAMES - 1) // FRAMES - 1)
        self.assertIsNotNone(corto)
        self.assertLess(opt_in, corto)
        self.assertTrue(largo is None or largo > corto)

    def test_receptores_de_perfil_arrancan_a_200_ms_en_ruta_automatica(self):
        router = RemoteAudioRouter()
        profile = router.export_config()
        for row in profile["receivers"]:
            row["buffer_ms"] = 500
        router.load_config(profile)
        drv = NativeCycleDriver.open(FRAMES, RATE)
        self.addCleanup(drv.close)
        drv.add_dest("principal", KIND_PHYSICAL)
        for i, receiver in enumerate(router.receivers):
            receiver.enabled = True
            receiver.muted = False
            receiver.automatic_active = True
            self.assertEqual(receiver.buffer_ms, 200)
            drv.receiver_config(i, receiver, [])
        block = np.full((FRAMES, 2), 0.05, dtype=np.float32)
        levels = []
        ticks = (RATE * receiver.buffer_ms // 1000 + FRAMES - 1) // FRAMES
        for _ in range(ticks + 1):
            for i in range(len(router.receivers)):
                drv.receiver_receive(i, block)
            out = drv.run(auto_mask=drv.mask_of(["principal"]), slot_order=())
            levels.append(float(np.abs(out["principal"]).max()))
        self.assertEqual(levels[:ticks-1], [0.0] * (ticks - 1))
        self.assertGreater(levels[ticks-1], 0.1)

    def test_salida_acoplada(self):
        """H11c: el destino con cola acoplada recibe el bloque y cuenta descartes."""
        from native_mixer import NativeBusQueue, _lib as mixer_lib
        drv = NativeCycleDriver.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("principal", KIND_PHYSICAL)
        # open() solo habilita en Windows (produccion); en el sandbox se
        # construye directa sobre la misma biblioteca.
        q = NativeBusQueue(mixer_lib, FRAMES, 3)
        drv.attach_output("principal", q)
        bloques = [np.full((FRAMES, 2), v, dtype=np.float32) for v in (0.1, 0.2, 0.3, 0.4, 0.5)]
        for b in bloques:
            drv.submit(sid, b)
            drv.run()
        # Capacidad 3 sin consumir: entran 3, se descartan los 2 mas viejos.
        self.assertEqual(drv.output_drops("principal"), 2)
        self.assertEqual(drv.output_drops("principal"), 0)  # se reinicia al leer
        recibidos = []
        while True:
            try:
                recibidos.append(q.get_nowait())
            except Exception:
                break
        self.assertEqual(len(recibidos), 3)
        np.testing.assert_allclose(recibidos[0], 0.3, atol=1e-6)
        np.testing.assert_allclose(recibidos[2], 0.5, atol=1e-6)
        drv.close()

    def test_salidas_grabacion_y_encoder(self):
        """Fase a: attach_output tambien sirve para destinos de grabacion y
        codificador (el drenaje los lee con get, como las salidas fisicas)."""
        from native_mixer import NativeBusQueue, _lib as mixer_lib
        drv = NativeCycleDriver.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("recording", KIND_RECORD, routes={sid: True})
        drv.add_dest("encoder:1", KIND_ENCODER, routes={sid: True}, encoder_mode=1)
        q_rec = NativeBusQueue(mixer_lib, FRAMES, 8)
        q_enc = NativeBusQueue(mixer_lib, FRAMES, 8)
        drv.attach_output("recording", q_rec)
        drv.attach_output("encoder:1", q_enc)
        bloques = [np.full((FRAMES, 2), v, dtype=np.float32) for v in (0.25, -0.25)]
        for b in bloques:
            drv.submit(sid, b)
            drv.run()
        np.testing.assert_allclose(q_rec.get(timeout=1.0), 0.25, atol=1e-6)
        np.testing.assert_allclose(q_rec.get(timeout=1.0), -0.25, atol=1e-6)
        np.testing.assert_allclose(q_enc.get(timeout=1.0), 0.25, atol=1e-6)
        np.testing.assert_allclose(q_enc.get(timeout=1.0), -0.25, atol=1e-6)
        drv.close()

    def test_duck_interno(self):
        """H11d: el driver calcula el duck el mismo (voz desde los dry del ciclo),
        bit a bit como duck_control de native_mixer con la misma secuencia."""
        from native_mixer import duck_control, voice_rms
        drv = NativeCycleDriver.open(FRAMES, RATE)
        deck_sid = "deck_1_Principal"
        drv.add_source(deck_sid, _flags(deck_sid, {deck_sid}))
        drv.add_source("mic_1", _flags("mic_1", set()))
        drv.add_dest("principal", KIND_PHYSICAL, routes={deck_sid: True})
        st = (1.0, 1.0, 0.0)
        deck = np.full((FRAMES, 2), 0.5, dtype=np.float32)
        mic = np.full((FRAMES, 2), 0.9, dtype=np.float32)
        for ciclo in range(40):
            now = ciclo * FRAMES / RATE
            drv.submit(deck_sid, deck)
            drv.submit("mic_1", mic, layer=1)
            drv.duck_config(True, 0.1, 300.0, 0.5, False, (200.0, 200.0), 0.2,
                            (100.0, 100.0), now)
            drv.duck_voice("mic_1", True)
            got = drv.run()["principal"]
            voice = voice_rms(mic) >= 0.1
            gain, m_, a_, u_ = duck_control(FRAMES, RATE, st, now, True, voice, 300.0,
                                            0.5, False, (200.0, 200.0), 0.2, (100.0, 100.0))
            st = (m_, a_, u_)
            np.testing.assert_allclose(got, deck * gain, atol=1e-6,
                                       err_msg=f"ciclo {ciclo}")
        m_, a_, u_ = drv.duck_state()
        self.assertAlmostEqual(m_, st[0], places=12)
        self.assertAlmostEqual(a_, st[1], places=12)
        self.assertAlmostEqual(u_, st[2], places=12)
        # Sin voz la rampa sube de vuelta (hold superado).
        drv.submit(deck_sid, deck)
        drv.submit("mic_1", np.zeros((FRAMES, 2), dtype=np.float32), layer=1)
        drv.duck_config(True, 0.1, 0.0, 0.5, False, (200.0, 200.0), 0.2,
                        (100.0, 100.0), now + 10.0)
        drv.duck_voice("mic_1", True)
        got = drv.run()["principal"]
        gain, *rest = duck_control(FRAMES, RATE, st, now + 10.0, True, False, 0.0,
                                   0.5, False, (200.0, 200.0), 0.2, (100.0, 100.0))
        np.testing.assert_allclose(got, deck * gain, atol=1e-6)
        drv.close()

    def test_duck_interno_manual(self):
        """H11d: duck manual (pisador) tambien lo aplica el driver."""
        from native_mixer import duck_control
        drv = NativeCycleDriver.open(FRAMES, RATE)
        deck_sid = "deck_1_Principal"
        drv.add_source(deck_sid, _flags(deck_sid, {deck_sid}))
        drv.add_dest("principal", KIND_PHYSICAL, routes={deck_sid: True})
        st = (1.0, 1.0, 0.0)
        deck = np.full((FRAMES, 2), -0.5, dtype=np.float32)
        for ciclo in range(30):
            now = ciclo * FRAMES / RATE
            drv.submit(deck_sid, deck)
            drv.duck_config(False, 0.1, 300.0, 0.25, True, (150.0, 150.0), 0.2,
                            (100.0, 100.0), now)
            got = drv.run()["principal"]
            gain, m_, a_, u_ = duck_control(FRAMES, RATE, st, now, False, False, 300.0,
                                            0.25, True, (150.0, 150.0), 0.2, (100.0, 100.0))
            st = (m_, a_, u_)
            np.testing.assert_allclose(got, deck * gain, atol=1e-6,
                                       err_msg=f"ciclo {ciclo}")
        drv.close()

    def test_bomba_nativa(self):
        """H12: la bomba ejecuta ciclos con su reloj y alimenta las colas."""
        from native_mixer import NativeAudioQueue, NativeBusQueue, _lib as mixer_lib
        drv = NativeCycleDriver.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("principal", KIND_PHYSICAL, routes={sid: True})
        q_in = NativeAudioQueue()
        drv.attach_queue(sid, q_in, 0)
        q_out = NativeBusQueue(mixer_lib, FRAMES, 64)
        drv.attach_output("principal", q_out)
        q_in.append(np.full((FRAMES * 200, 2), 0.5, dtype=np.float32))
        drv.set_params()
        self.assertTrue(drv.pump_start())
        self.assertTrue(drv.pump_running())
        recibidos = 0
        limite = time.monotonic() + 0.5
        while time.monotonic() < limite:
            bloque = q_out.get(timeout=0.2)
            np.testing.assert_allclose(bloque, 0.5, atol=1e-6)
            recibidos += 1
        drv.pump_stop()
        self.assertFalse(drv.pump_running())
        drv.close()
        # 10 ms por ciclo, medio segundo: unos 50 bloques (margen de planificacion).
        self.assertGreaterEqual(recibidos, 30)
        self.assertLessEqual(recibidos, 80)

    def test_native_pump_multimedia_setting_keeps_same_thread_and_pcm(self):
        import sys
        from native_mixer import NativeAudioQueue, NativeBusQueue, _lib as mixer_lib
        drv = NativeCycleDriver.open(FRAMES,RATE)
        source, sink = NativeAudioQueue(), NativeBusQueue(mixer_lib,FRAMES,64)
        sid = "deck_1_Principal"
        try:
            drv.add_source(sid,_flags(sid,set()))
            drv.add_dest("principal",KIND_PHYSICAL,routes={sid:True})
            drv.attach_queue(sid,source,0);drv.attach_output("principal",sink)
            source.append(np.full((FRAMES*240,2),.24,dtype=np.float32))
            drv.set_params();drv.set_pump_mmcss(False)
            self.assertTrue(drv.pump_start())
            self.assertIsNotNone(drv.pump_mmcss_state())
            handle=drv._h
            for request in (False, True, False, True, False):
                drv.set_pump_mmcss(request)
                desired=({1,2} if sys.platform=='win32' else {2}) if request else {0}
                until=time.monotonic()+.6
                while drv.pump_mmcss_state() not in desired and time.monotonic()<until:
                    np.testing.assert_allclose(sink.get(timeout=.2),.24,atol=1e-6)
                self.assertIn(drv.pump_mmcss_state(),desired)
                self.assertEqual(drv._h,handle)
                self.assertTrue(drv.pump_running())
                np.testing.assert_allclose(sink.get(timeout=.2),.24,atol=1e-6)
            drv.pump_stop()
            self.assertEqual(drv.pump_mmcss_state(),0)
        finally:
            drv.close()

    def test_servidor_acoplado(self):
        """H12: la mezcla del servidor tambien sale por cola acoplada."""
        from native_mixer import NativeBusQueue, _lib as mixer_lib
        drv = NativeCycleDriver.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("master", KIND_MASTER)
        drv.server_config(True, [sid], [])
        q = NativeBusQueue(mixer_lib, FRAMES, 4)
        drv.attach_server(q)
        drv.submit(sid, np.full((FRAMES, 2), 0.5, dtype=np.float32))
        drv.run()
        np.testing.assert_allclose(q.get(timeout=1.0), 0.5, atol=1e-6)
        drv.close()

    def test_servidor_aplica_el_pad_del_pisador(self):
        """La mezcla del servidor baja el programa local con el pisador: sin el
        pad aqui la emision no bajaba la musica bajo el presentador aunque los
        monitores si (fallo de diciembre de 2026)."""
        from native_mixer import NativeBusQueue, _lib as mixer_lib
        drv = NativeCycleDriver.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_source("deck_6_AutoIntro", _flags("deck_6_AutoIntro", set()))
        drv.add_dest("master", KIND_MASTER)
        drv.server_config(True, [sid, "deck_6_AutoIntro"], [])
        q = NativeBusQueue(mixer_lib, FRAMES, 4)
        drv.attach_server(q)
        drv.submit(sid, np.full((FRAMES, 2), 0.5, dtype=np.float32))
        drv.submit("deck_6_AutoIntro", np.full((FRAMES, 2), 0.25, dtype=np.float32))
        drv.run(pisador_duck=0.1)
        q.get(timeout=1.0)  # primer bloque: declic 1.0 -> 0.1 repartido en el bloque
        drv.submit(sid, np.full((FRAMES, 2), 0.5, dtype=np.float32))
        drv.submit("deck_6_AutoIntro", np.full((FRAMES, 2), 0.25, dtype=np.float32))
        drv.run(pisador_duck=0.1)
        # La musica baja al 10% (0.05); la voz del presentador pasa intacta (0.25).
        np.testing.assert_allclose(q.get(timeout=1.0), 0.05 + 0.25, atol=1e-6)
        drv.close()

    def test_gancho_servidor(self):
        """El gancho VST del envío al servidor transforma la mezcla antes de la
        cola; retirado sale intacta; uno que lanza avisa en run()."""
        from native_mixer import NativeBusQueue, _lib as mixer_lib
        drv = NativeCycleDriver.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("master", KIND_MASTER)
        drv.server_config(True, [sid], [])
        q = NativeBusQueue(mixer_lib, FRAMES, 4)
        drv.attach_server(q)
        drv.set_server_hook(lambda b: b * 0.5)
        drv.submit(sid, np.full((FRAMES, 2), 0.5, dtype=np.float32))
        drv.run()
        np.testing.assert_allclose(q.get(timeout=1.0), 0.25, atol=1e-6)
        # Retirado el gancho, la mezcla sale intacta.
        drv.set_server_hook(None)
        drv.submit(sid, np.full((FRAMES, 2), 0.5, dtype=np.float32))
        drv.run()
        np.testing.assert_allclose(q.get(timeout=1.0), 0.5, atol=1e-6)
        # Un gancho que lanza: run() avisa como con los ganchos de destino.
        def roto(b):
            raise ValueError("plugin caido")
        drv.set_server_hook(roto)
        drv.submit(sid, np.full((FRAMES, 2), 0.5, dtype=np.float32))
        with self.assertRaises(RuntimeError):
            drv.run()
        drv.close()

    def test_bomba_gancho_servidor(self):
        """Con la bomba en marcha, el gancho VST del servidor se aplica en el
        hilo C++ y la mezcla procesada llega a la cola de envío."""
        from native_mixer import NativeBusQueue, _lib as mixer_lib
        drv = NativeCycleDriver.open(FRAMES, RATE)
        sid = "deck_1_Principal"
        drv.add_source(sid, _flags(sid, set()))
        drv.add_dest("master", KIND_MASTER)
        drv.server_config(True, [sid], [])
        q = NativeBusQueue(mixer_lib, FRAMES, 8)
        drv.attach_server(q)
        drv.set_server_hook(lambda b: b * 0.5)
        for _ in range(200):  # ~2 s de audio: margen para máquinas lentas
            drv.submit(sid, np.full((FRAMES, 2), 0.4, dtype=np.float32))
        drv.set_params()
        self.assertTrue(drv.pump_start())
        try:
            np.testing.assert_allclose(q.get(timeout=5.0), 0.2, atol=1e-6)
        finally:
            drv.pump_stop()
        drv.close()

    def test_bomba_cierra_sin_parar(self):
        """H12: destruir el driver con la bomba encendida no cuelga ni rompe."""
        drv = NativeCycleDriver.open(FRAMES, RATE)
        drv.add_source("deck_1_Principal", _flags("deck_1_Principal", set()))
        drv.add_dest("master", KIND_MASTER)
        drv.set_params()
        self.assertTrue(drv.pump_start())
        drv.close()  # el destructor para la bomba el mismo

    def test_parity_larga(self):
        drv, nrm, eng = self.drv, self.nrm, self.eng
        toks_music = {"deck_1_Principal", "deck_3_Auxiliar"}
        _setup_driver(drv, toks_music)
        rng = np.random.default_rng(20261206)
        router = RemoteAudioRouter()
        for _r in router.receivers:
            _r.buffer_ms = None  # objetivo antiguo (4 bloques + 150 ms)
        router.server_enabled = True
        router.send_sources = {"deck_1_Principal", "mic_1", "remote:2"}
        out_names = ["principal", "monitor"]
        transitions = {}
        jit = [JitterRef() for _ in range(10)]
        stopping = set()
        cycles, max_diff = 300, 0.0
        for cycle in range(cycles):
            if cycle % 50 == 3:
                i = int(rng.integers(0, 10))
                r = router.receivers[i]
                r.enabled = bool(rng.random() < .7)
                r.muted = bool(rng.random() < .3)
                r.manual_active = not r.muted
                r.automatic_active = bool(rng.random() < .7)
                r.volume = float(rng.uniform(0, 1.3))
                r.monitor_destinations = {o for o in out_names + ENCODERS + ["recording"]
                                          if rng.random() < .4}
            if cycle % 80 == 10:
                sel = {sid for sid in SIDS if rng.random() < .5}
                sel |= {f"remote:{i+1}" for i in range(10) if rng.random() < .25}
                router.send_sources = sel
            router.server_enabled = not (cycle % 250 in range(120, 140))
            drv.server_config(router.server_enabled,
                              [k for k in router.send_sources if not k.startswith("remote:")],
                              [int(k.split(":")[1]) - 1 for k in router.send_sources
                               if k.startswith("remote:")])
            if cycle % 120 == 40:
                i = int(rng.integers(0, 10))
                transitions[i] = (time.monotonic(), float(rng.uniform(.02, .2)), bool(rng.random() < .5))
            transitions = {i: t for i, t in transitions.items()
                           if time.monotonic() - t[0] < t[1] * 2}
            event_active = cycle % 200 in range(60, 90)
            tok_active = cycle % 300 in range(100, 140)
            toks_gain = 0.4 if cycle % 300 in range(100, 160) else 1.0
            pisador = 0.35 if cycle % 400 in range(200, 230) else 1.0
            mic_open = cycle % 7 == 0
            duck = (rng.uniform(.2, 1, (FRAMES, 1)).astype(np.float32)
                    if cycle % 3 == 0 else (0.5 if cycle % 3 == 1 else 1.0))
            # Config de receptores: misma en el router de referencia y en el driver.
            for i in range(10):
                drv.receiver_config(i, router.receivers[i], router.receivers[i].monitor_destinations)
            # Bloques remotos con jitter: trozos crudos de tamano irregular, mismo
            # guion en ambos caminos; los receptores apagados tambien drenan.
            remote_blocks, prefade = {}, {}
            for i in range(10):
                if rng.random() < .85:
                    n = int(rng.choice([FRAMES, FRAMES - 64, FRAMES + 80, FRAMES * 2]))
                    chunk = (rng.standard_normal((n, 2)).astype(np.float32)
                             * rng.uniform(0, .4))
                    drv.receiver_receive(i, chunk)
                    jit[i].push(chunk)
                if rng.random() < .05:
                    (stopping.add if rng.random() < .5 else stopping.discard)(i)
                    drv.receiver_stopping(i, i in stopping)
                block = jit[i].pop()
                if not router.receivers[i].enabled:
                    continue
                if block is None:
                    router.advance_missing_audio(i, FRAMES, RATE)
                    continue
                prefade[f"remote:{i+1}"] = block
                silent = router.detect_silence(i, block, RATE)
                remote_blocks[f"remote:{i+1}"] = router.apply_fade(
                    i, block, RATE, audible=not silent and i not in stopping)
            # Fuentes locales: alguna ausente de vez en cuando.
            wet, dry = {}, {}
            for sid in SIDS:
                if rng.random() < .1:
                    continue
                wet[sid] = rng.standard_normal((FRAMES, 2)).astype(np.float32) * .3
                dry[sid] = rng.standard_normal((FRAMES, 2)).astype(np.float32) * .3
                drv.submit(sid, wet[sid], 0)
                drv.submit(sid, dry[sid], 1)
            automatic = set(out_names) | set(ENCODERS) | {"recording"}
            now = time.monotonic()
            slot_order = tuple(range(10))
            # Cadena de referencia (validada en el soak H6a).
            ro_ref, mo_ref = nrm.route_and_monitor(dict(remote_blocks), prefade, router.receivers,
                                                   automatic, toks_gain, transitions, now,
                                                   slot_order, event_active, RATE,
                                                   programme_listeners={"monitor", "monitor2"})
            ref = _reference_cycle(eng, wet, dry, ro_ref, mo_ref, toks_music, tok_active,
                                   event_active, pisador, toks_gain, duck, mic_open)
            # Motor de ciclo completo.
            # Mezcla del servidor (referencia: NativeRemoteMix.server con el guion de produccion).
            scalar_duck = np.isscalar(duck)
            unity_duck = scalar_duck and duck == 1.0
            server_sources = {}
            for sid, block in wet.items():
                if sid in DUCK_SOURCES and not unity_duck:
                    server_sources[sid] = (scale_audio(block, duck) if scalar_duck
                                           else scale_envelope(block, duck))
                else:
                    server_sources[sid] = block
            server_sources.update(remote_blocks)
            srv_ref = nrm.server(server_sources, router)
            got = drv.run(tok_active=tok_active, event_active=event_active,
                          event_source="deck_1_Principal" if event_active else None,
                          mic_open=mic_open, pisador_duck=pisador, toks_gain=toks_gain,
                          duck_gain=duck, auto_mask=drv.mask_of(automatic),
                          transitions={**transitions, "now": now}, slot_order=slot_order)
            srv_got = got.pop("server", np.zeros((FRAMES, 2), dtype=np.float32))
            self.assertEqual(set(ref), set(got), f"ciclo {cycle}: destinos distintos")
            for k in ref:
                d = float(np.abs(ref[k] - got[k]).max())
                max_diff = max(max_diff, d)
                self.assertLess(d, 1e-5, f"ciclo {cycle} destino {k}")
            d = float(np.abs(srv_ref - srv_got).max())
            max_diff = max(max_diff, d)
            self.assertLess(d, 1e-5, f"ciclo {cycle} servidor")
        print(f"\n[driver] {cycles} ciclos, diferencia maxima: {max_diff:.3e}")


if __name__ == "__main__":
    unittest.main()


class MonitorVolumenPropioTest(unittest.TestCase):
    """El monitor del receptor lo gobierna el volumen propio del receptor,
    no el volumen general de la salida (pedido de Ruben, dic 2026);
    silenciar-con-micro sigue cerrandolo."""

    def _pico(self, vol_receptor, vol_salida, mic_open=False, mute_on_mic=True):
        d = NativeCycleDriver.open(FRAMES, RATE)
        d.add_dest("monitor", KIND_PHYSICAL, volume=vol_salida, mute_on_mic=mute_on_mic)
        r = RemoteAudioRouter().receivers[0]
        r.buffer_ms = 50
        r.enabled = True
        r.muted = False
        r.automatic_active = False
        r.volume = vol_receptor
        r.monitor_destinations = {"monitor"}
        d.receiver_config(0, r, ["monitor"])
        bloque = np.full((FRAMES, 2), 0.4, dtype=np.float32)
        pico = 0.0
        for _ in range(30):
            d.receiver_receive(0, bloque)
            out = d.run(auto_mask=0, slot_order=(0,), mic_open=mic_open)
            pico = max(pico, float(np.abs(out["monitor"]).max()))
        d.close()
        return pico

    def test_volumen_propio_sin_volumen_general(self):
        # 0.4 x 0.5 = 0.20: sin el 0.6 del volumen general.
        self.assertAlmostEqual(self._pico(0.5, 0.6), 0.20, places=4)

    def test_volumen_general_cero_no_cierra_el_monitor(self):
        self.assertAlmostEqual(self._pico(0.5, 0.0), 0.20, places=4)

    def test_silenciar_con_micro_cierra_el_monitor(self):
        self.assertLess(self._pico(0.5, 0.6, mic_open=True, mute_on_mic=True), 1e-6)

    def test_sin_silenciar_con_micro_el_monitor_sigue(self):
        self.assertAlmostEqual(self._pico(0.5, 0.6, mic_open=True, mute_on_mic=False), 0.20, places=4)
