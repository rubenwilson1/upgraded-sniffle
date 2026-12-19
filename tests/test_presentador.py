import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import presentador as p


class PresentadorTests(unittest.TestCase):
    def rule(self, **kw):
        r = p.new_rule("Ana")
        r["schedules"] = [{"days": [0, 1, 2, 3, 4], "start": "08:00", "end": "12:00"}]
        r.update(kw)
        return r

    def test_schedule_inside_and_outside(self):
        r = self.rule()
        self.assertTrue(p.schedule_active(r, 0, 8 * 60))
        self.assertTrue(p.schedule_active(r, 4, 11 * 60 + 59))
        self.assertFalse(p.schedule_active(r, 4, 12 * 60))
        self.assertFalse(p.schedule_active(r, 5, 9 * 60))

    def test_overnight_schedule(self):
        r = self.rule(schedules=[{"days": [4], "start": "22:00", "end": "02:00"}])
        self.assertTrue(p.schedule_active(r, 4, 23 * 60))
        self.assertTrue(p.schedule_active(r, 5, 60))
        self.assertFalse(p.schedule_active(r, 4, 60))

    def test_no_schedule_means_inactive(self):
        self.assertFalse(p.schedule_active(p.new_rule("x"), 0, 600))

    def test_locution_priority_and_case(self):
        with tempfile.TemporaryDirectory() as d:
            own, spk = os.path.join(d, "own"), os.path.join(d, "spk")
            os.makedirs(own); os.makedirs(spk)
            open(os.path.join(spk, "Cancion A.MP3"), "wb").close()
            r = self.rule()
            r["songs"]["folder"] = spk
            self.assertEqual(p.find_song_locution(r, "/m/cancion a.mp3"), os.path.join(spk, "Cancion A.MP3"))
            open(os.path.join(own, "cancion a.wav"), "wb").close()
            r["songs"]["own_folder"] = own
            self.assertEqual(p.find_song_locution(r, "/m/Cancion A.flac"), os.path.join(own, "cancion a.wav"))
            self.assertIsNone(p.find_song_locution(r, "/m/otra.mp3"))

    def test_pick_exclusion_during_advertising(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "t.mp3"), "wb").close()
            r = self.rule()
            r["songs"]["folder"] = d
            self.assertIsNotNone(p.pick_song_presenter([r], "/x/t.mp3", 0, 600))
            self.assertIsNone(p.pick_song_presenter([r], "/x/t.mp3", 0, 600, advertising_active=True))
            r["songs"]["exclude_music_events"] = False
            self.assertIsNotNone(p.pick_song_presenter([r], "/x/t.mp3", 0, 600, advertising_active=True))
            self.assertIsNone(p.pick_song_presenter([r], "/x/t.mp3", 5, 600))
            r["enabled"] = False
            self.assertIsNone(p.pick_song_presenter([r], "/x/t.mp3", 0, 600))

    def test_normalize_keeps_data_and_clamps(self):
        raw = {"name": "Luis", "enabled": False, "schedules": [{"days": [0, 9, "x"], "start": "7:30", "end": "99:00"},
               {"days": [1], "start": "07:30", "end": "09:00"}], "songs": {"level": 250, "folder": "C:/a"}, "extra": 1}
        r = p.normalize_rule(raw)
        self.assertEqual(r["name"], "Luis")
        self.assertFalse(r["enabled"])
        self.assertEqual(r["schedules"], [{"days": [1], "start": "07:30", "end": "09:00"}])
        self.assertEqual(r["songs"]["level"], 100)
        self.assertEqual(r["songs"]["folder"], "C:/a")
        self.assertEqual(r["pause_call"]["minute"], 0)
        self.assertEqual(p.normalize_rule("basura")["name"], "")

    def test_clock_events(self):
        import datetime as dt
        r = self.rule()
        r["pause_call"]["minute"] = 20  # aviso a :18
        st = p.new_state()
        mon = lambda h, m: dt.datetime(2026, 12, 7, h, m, 0)  # lunes
        self.assertEqual(p.clock_events([r], mon(7, 59), st), [])  # fuera de horario
        self.assertEqual([k for _, k in p.clock_events([r], mon(8, 0), st)], ["shift_intro"])  # entra: sin vuelta a las :00
        self.assertEqual(p.clock_events([r], mon(8, 0), st), [])  # una sola vez
        self.assertEqual([k for _, k in p.clock_events([r], mon(8, 18), st)], ["pause_call"])
        self.assertEqual([k for _, k in p.clock_events([r], mon(8, 30), st)], ["pause_return"])
        self.assertEqual([k for _, k in p.clock_events([r], mon(9, 0), st)], ["pause_return"])
        self.assertEqual(p.clock_events([r], mon(9, 0), st), [])
        # ultimo aviso antes de las 12:00: despedida en lugar de aviso
        self.assertEqual([k for _, k in p.clock_events([r], mon(11, 18), st)], ["farewell"])
        self.assertEqual([k for _, k in p.clock_events([r], mon(10, 18), st)], ["pause_call"])

    def test_multiple_pause_minutes_only_last_is_farewell(self):
        import datetime as dt
        r = self.rule(schedules=[{"days":[0], "start":"08:00", "end":"12:00",
                                 "profile":{"pause_call_minutes":[55,25], "pause_call_minute":55}}])
        r = p.normalize_rule(r)
        profile = r['schedules'][0]['profile']
        self.assertEqual(profile['pause_call_minutes'], [25,55])
        self.assertEqual(profile['pause_call_minute'], 55)  # an older build retains its previous minute
        self.assertEqual(p.parse_pause_call_minutes('55, 25, 25'), [25,55])
        for bad in ('', '60', '25,,55', '-1', '25 y 55'):
            with self.assertRaises(ValueError):
                p.parse_pause_call_minutes(bad)
        state = p.new_state()
        def fired(h, m):
            return [kind for _,kind in p.clock_events([r],dt.datetime(2026,12,7,h,m),state)]
        self.assertEqual(fired(9,23), ['pause_call'])
        self.assertEqual(fired(9,23), [])
        self.assertEqual(fired(9,53), ['pause_call'])
        self.assertEqual(fired(11,23), ['pause_call'])
        self.assertEqual(fired(11,53), ['farewell'])
        self.assertEqual(fired(11,53), [])

    def test_clock_events_no_saluda_al_arrancar(self):
        import datetime as dt
        r = self.rule()
        st = p.new_state()
        self.assertEqual(p.clock_events([r], dt.datetime(2026, 12, 7, 9, 10), st), [])
        self.assertEqual(p.clock_events([r], dt.datetime(2026, 12, 7, 9, 11), st), [])

    def test_interactive_every_n_and_pick_file(self):
        with tempfile.TemporaryDirectory() as d:
            for n in ("a.wav", "b.wav", "c.txt"):
                open(os.path.join(d, n), "wb").close()
            r = self.rule()
            r["interactive"].update(folder=d, every=3)
            st = p.new_state()
            self.assertEqual([p.song_interactive_due(r, st) for _ in range(6)], [False, False, True, False, False, True])
            seq = [os.path.basename(p.pick_file(d, st, "x", randomize=False)) for _ in range(3)]
            self.assertEqual(seq, ["a.wav", "b.wav", "a.wav"])
            seen = {p.pick_file(d, st, "y") for _ in range(6)}
            self.assertEqual(len(seen), 2)
            self.assertIsNone(p.pick_file(os.path.join(d, "nada"), st, "z"))

    def test_interactive_uses_shift_folders_and_stays_due_until_playback(self):
        with tempfile.TemporaryDirectory() as d:
            voice = os.path.join(d, "mensaje.wav")
            open(voice, "wb").close()
            r = self.rule(content_per_shift=True)
            slot = r["schedules"][0]
            slot["profile"] = {"sections": {"interactive": {"folders": [d]}},
                               "controls": {"interactive": {"every": 2}}}
            r = p.normalize_rule(r)
            slot = r["schedules"][0]
            self.assertEqual(r["interactive"]["folder"], "")
            state = p.new_state()
            tick = lambda: p.song_interactive_due(r, state, slot=slot, weekday=0, minutes=600, consume=False)
            self.assertFalse(tick())
            self.assertTrue(tick())
            self.assertTrue(tick())  # a presentation can play without consuming the message
            self.assertEqual(p.pick_rule_voice(r, "interactive", state, "x", 0, 600, slot=slot), voice)
            state["songs_since"][r["name"]] = 0
            self.assertFalse(tick())

    def test_render_with_background(self):
        import numpy as np, soundfile as sf
        with tempfile.TemporaryDirectory() as d:
            v, b, o = (os.path.join(d, n) for n in ("v.wav", "b.wav", "o.wav"))
            sf.write(v, np.full((22050, 1), 0.5, dtype=np.float32), 22050)
            sf.write(b, np.full((96000, 2), 0.8, dtype=np.float32), 48000)
            self.assertTrue(p.render_with_background(v, b, o))
            data, rate = sf.read(o, always_2d=True)
            self.assertEqual(rate, 22050)
            self.assertAlmostEqual(len(data) / rate, 2.5, places=1)
            mid = data[int(0.5 * rate)]
            self.assertAlmostEqual(float(mid[0]), 0.5 + 0.2, delta=0.01)  # voz + fondo al 25%
            self.assertFalse(p.render_with_background(v, os.path.join(d, "no.wav"), o))

    def test_songs_every_n(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "a.wav"), "wb").close()
            r = self.rule()
            r["songs"].update(folder=d, every=3)
            st = p.new_state()
            res = [p.pick_song_presenter([r], "/m/a.mp3", 0, 600, state=st) is not None for _ in range(6)]
            self.assertEqual(res, [False, False, True, False, False, True])
            r["songs"]["every"] = 1
            self.assertIsNotNone(p.pick_song_presenter([r], "/m/a.mp3", 0, 600, state=st))
            self.assertEqual(p.normalize_rule({"songs": {"every": "x"}})["songs"]["every"], 1)

    def test_autointro_migration_and_all_day(self):
        s = {"rules": [{"name": "a"}, {"name": "b", "schedules": []}]}
        self.assertEqual(p.migrate_autointro_rules(s), 1)
        self.assertEqual(s["rules"][1]["schedules"], [])
        a = s["rules"][0]
        for wd in range(7):
            for m in (0, 720, 1438, 1439):
                self.assertTrue(p.schedule_active(a, wd, m))
        self.assertFalse(p.schedule_active(s["rules"][1], 0, 600))
        self.assertEqual(p.migrate_autointro_rules(s), 0)

    def test_auto_pisadores(self):
        import datetime as dt
        prof = p.normalize_auto_pisador({"name": "p", "every_minutes": 10, "schedules": [{"days": [0], "start": "08:00", "end": "12:00"}]})
        none = p.normalize_auto_pisador({"name": "q", "every_minutes": 1})
        st = p.new_state()
        t = lambda h, m: dt.datetime(2026, 12, 7, h, m)
        self.assertEqual(p.auto_pisadores_due([prof, none], t(9, 0), st, 1000), [])  # primera pasada: empieza a contar
        self.assertEqual(p.auto_pisadores_due([prof, none], t(9, 5), st, 1000 + 300), [])
        self.assertEqual(p.auto_pisadores_due([prof, none], t(9, 10), st, 1000 + 600), [prof])  # q sin franjas nunca
        self.assertEqual(p.auto_pisadores_due([prof, none], t(9, 11), st, 1000 + 660), [])
        self.assertEqual(p.auto_pisadores_due([prof], t(12, 0), st, 1000 + 4000), [])  # fuera de franja: reinicia
        self.assertEqual(p.auto_pisadores_due([prof], t(9, 0), st, 1000 + 9000), [])
        self.assertEqual(p.normalize_auto_pisador({"every_minutes": "x", "volume": 500})["volume"], 100)

    def test_locucion_no_es_la_propia_cancion(self):
        with tempfile.TemporaryDirectory() as d:
            musica = os.path.join(d, "musica"); voz = os.path.join(d, "voz")
            os.makedirs(musica); os.makedirs(voz)
            cancion = os.path.join(musica, "Tema.mp3")
            open(cancion, "wb").close()
            r = {"songs": {"own_folder": musica, "folder": voz}}
            self.assertIsNone(p.find_song_locution(r, cancion))
            loc = os.path.join(voz, "Tema.mp3")
            with open(loc, "wb") as fh:
                fh.write(b"locucion corta")
            self.assertEqual(p.find_song_locution(r, cancion), loc)
            # Copia de la canción (mismo nombre y tamaño) en otra carpeta: tampoco vale.
            with open(cancion, "wb") as fh:
                fh.write(b"locucion corta")
            self.assertIsNone(p.find_song_locution(r, cancion))


if __name__ == "__main__":
    unittest.main()


class PresentadorFranjasCarpetasTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        d = self._tmp.name
        self.manana, self.tarde, self.default = (os.path.join(d, k) for k in ("manana", "tarde", "default"))
        for k in (self.manana, self.tarde, self.default):
            os.makedirs(k)
        open(os.path.join(self.manana, "m1.mp3"), "wb").close()
        open(os.path.join(self.manana, "m2.mp3"), "wb").close()
        open(os.path.join(self.tarde, "t1.mp3"), "wb").close()
        open(os.path.join(self.default, "d1.mp3"), "wb").close()

    def tearDown(self):
        self._tmp.cleanup()

    def section(self, **kw):
        s = {"folder": self.default, "random": True,
             "slots": [{"days": [0, 1, 2, 3, 4, 5, 6], "start": "06:00", "end": "12:00", "folders": [self.manana]},
                       {"days": [0, 1, 2, 3, 4, 5, 6], "start": "12:00", "end": "20:00", "folders": [self.tarde]}]}
        s.update(kw)
        return s

    def test_slot_folders_por_hora(self):
        s = self.section()
        self.assertEqual(p.slot_folders(s, 2, 8 * 60), [self.manana])
        self.assertEqual(p.slot_folders(s, 2, 15 * 60), [self.tarde])
        self.assertEqual(p.slot_folders(s, 2, 23 * 60), [])
        self.assertIsNone(p.slot_folders(self.section(slots=[]), 2, 8 * 60))

    def test_pick_usa_carpeta_de_la_franja(self):
        s = self.section()
        manana_pick = p.pick_section_voice(s, p.new_state(), "k", 2, 8 * 60)
        self.assertEqual(os.path.dirname(manana_pick), self.manana)
        self.assertIn(os.path.basename(manana_pick), ("m1.mp3", "m2.mp3"))
        state2 = p.new_state()
        self.assertEqual(p.pick_section_voice(s, state2, "k", 2, 15 * 60), os.path.join(self.tarde, "t1.mp3"))

    def test_franja_sin_audio_usa_la_carpeta_por_defecto(self):
        vacia = os.path.join(self._tmp.name, "vacia")
        os.makedirs(vacia)
        s = self.section(slots=[{"days": [0, 1, 2, 3, 4, 5, 6], "start": "06:00", "end": "12:00", "folders": [vacia]}])
        self.assertEqual(p.pick_section_voice(s, p.new_state(), "k", 2, 8 * 60), os.path.join(self.default, "d1.mp3"))
        # Sin franja activa a esta hora también suena la carpeta por defecto.
        self.assertEqual(p.pick_section_voice(s, p.new_state(), "k", 2, 23 * 60), os.path.join(self.default, "d1.mp3"))

    def test_sin_franjas_comportamiento_de_siempre(self):
        s = self.section(slots=[])
        self.assertEqual(p.pick_section_voice(s, p.new_state(), "k", 2, 8 * 60), os.path.join(self.default, "d1.mp3"))

    def test_varias_carpetas_en_una_franja_y_sin_repetir(self):
        s = self.section(slots=[{"days": [0, 1, 2, 3, 4, 5, 6], "start": "06:00", "end": "12:00",
                                 "folders": [self.manana, self.tarde]}])
        state = p.new_state()
        first = p.pick_section_voice(s, state, "k", 2, 8 * 60)
        self.assertIsNotNone(first)
        for _ in range(10):
            nxt = p.pick_section_voice(s, state, "k", 2, 8 * 60)
            self.assertNotEqual(nxt, first)
            first = nxt

    def test_normalize_rule_conserva_las_franjas(self):
        raw = p.new_rule("Ana")
        raw["interactive"]["slots"] = [{"days": [1, "x", 9], "start": "06:00", "end": "12:00",
                                        "folders": [self.manana, "", self.manana]}]
        r = p.normalize_rule(raw)
        slots = r["interactive"]["slots"]
        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0]["days"], [1])
        self.assertEqual(slots[0]["folders"], [self.manana])
        self.assertEqual(r["farewell"]["slots"], [])


class PresentadorParrillaPerfilesTests(unittest.TestCase):
    """Parrilla enlazada: el perfil de la franja del locutor manda en los
    mensajes (antes que las franjas del apartado)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = self.tmp.name
        self.default = os.path.join(base, "defecto")
        self.slotsec = os.path.join(base, "apartado")
        self.perfil = os.path.join(base, "perfil")
        self.musica = os.path.join(base, "musica")
        for d, names in ((self.default, ["d1.mp3"]), (self.slotsec, ["a1.mp3"]),
                         (self.perfil, ["p1.mp3", "p2.mp3"]), (self.musica, ["m1.mp3", "m2.mp3"])):
            os.makedirs(d)
            for n in names:
                open(os.path.join(d, n), "wb").close()

    def tearDown(self):
        self.tmp.cleanup()

    def _rule(self, profile=None, section_slots=None):
        rule = p.new_rule("Ana")
        sched = {"days": [0, 1, 2, 3, 4, 5, 6], "start": "06:00", "end": "12:00"}
        if profile is not None:
            sched["profile"] = profile
        rule["schedules"] = [sched]
        rule["interactive"]["folder"] = self.default
        if section_slots:
            rule["interactive"]["slots"] = section_slots
        return p.normalize_rule(rule)

    def test_perfil_manda_sobre_franjas_del_apartado(self):
        rule = self._rule(profile={"sections": {"interactive": {"folders": [self.perfil]}}, "music_folders": []},
                          section_slots=[{"days": list(range(7)), "start": "06:00", "end": "12:00", "folders": [self.slotsec]}])
        voice = p.pick_rule_voice(rule, "interactive", p.new_state(), "k", 2, 8 * 60)
        self.assertEqual(os.path.dirname(voice), self.perfil)

    def test_perfil_sin_apartado_usa_las_franjas_del_apartado(self):
        rule = self._rule(profile={"sections": {"shift_intro": {"folders": [self.perfil]}}, "music_folders": []},
                          section_slots=[{"days": list(range(7)), "start": "06:00", "end": "12:00", "folders": [self.slotsec]}])
        voice = p.pick_rule_voice(rule, "interactive", p.new_state(), "k", 2, 8 * 60)
        self.assertEqual(os.path.dirname(voice), self.slotsec)

    def test_sin_perfil_comportamiento_de_siempre(self):
        rule = self._rule()
        voice = p.pick_rule_voice(rule, "interactive", p.new_state(), "k", 2, 8 * 60)
        self.assertEqual(voice, os.path.join(self.default, "d1.mp3"))

    def test_perfil_vacio_en_la_carpeta_cae_a_la_carpeta_por_defecto(self):
        rule = self._rule(profile={"sections": {"interactive": {"folders": [os.path.join(self.tmp.name, "vacia")]}}, "music_folders": []})
        os.makedirs(os.path.join(self.tmp.name, "vacia"))
        voice = p.pick_rule_voice(rule, "interactive", p.new_state(), "k", 2, 8 * 60)
        self.assertEqual(voice, os.path.join(self.default, "d1.mp3"))

    def test_fuera_de_horario_no_aplica_el_perfil(self):
        rule = self._rule(profile={"sections": {"interactive": {"folders": [self.perfil]}}, "music_folders": []})
        voice = p.pick_rule_voice(rule, "interactive", p.new_state(), "k", 2, 23 * 60)
        self.assertEqual(voice, os.path.join(self.default, "d1.mp3"))

    def test_normalize_rule_conserva_el_perfil(self):
        raw = self._rule()
        raw["schedules"][0]["profile"] = {"sections": {"interactive": {"folders": [self.perfil, "", self.perfil]}},
                                          "music_folders": [self.musica], "music_shuffle": False}
        r = p.normalize_rule(raw)
        prof = r["schedules"][0]["profile"]
        self.assertEqual(prof["sections"]["interactive"]["folders"], [self.perfil])
        self.assertEqual(prof["music_folders"], [self.musica])
        self.assertFalse(prof["music_shuffle"])


class PresentadorCarpetaReferenciaTests(unittest.TestCase):
    def test_solo_archivo_resuelto_y_franja_activa(self):
        with tempfile.TemporaryDirectory() as root:
            def sample(rel):
                file = os.path.join(root, rel)
                os.makedirs(os.path.dirname(file), exist_ok=True)
                with open(file, 'wb') as out:
                    out.write(b'fixture')
                return file
            a = sample('dia/album/Tema.mp3')
            duplicate = sample('dia-otro/Tema.mp3')
            b = sample('noche/Tema.mp3')
            row = sample('dia/lista.rot')
            day = {'profile': {'music_folders': [os.path.join(root, 'dia')]}}
            night = {'profile': {'music_folders': [os.path.join(root, 'noche')]}}
            self.assertTrue(p.matches_song_music_folders(a, day))
            self.assertFalse(p.matches_song_music_folders(a, night))
            self.assertTrue(p.matches_song_music_folders(b, night))
            self.assertFalse(p.matches_song_music_folders(b, day))
            self.assertFalse(p.matches_song_music_folders(duplicate, day))
            self.assertFalse(p.matches_song_music_folders(row, day))
            self.assertFalse(p.matches_song_music_folders(a, {'profile': {}}))
            self.assertFalse(p.matches_song_music_folders('https://example.invalid/Tema.mp3', day))
