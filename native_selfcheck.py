"""Autocomprobacion del motor C++ (argumento --selfcheck).

Recorre la cadena nativa completa con audio sintetico y compara contra las
referencias: mezcla esperada en NumPy, duck_control, y el comportamiento de
colas y bomba ya validado en las suites. Pensada para correr en el equipo del
usuario: da una prueba numerica de que la biblioteca nativa funciona en su
maquina sin depender del oido. Uso: python native_selfcheck.py (o el gancho
de arranque de la app con el argumento --selfcheck).
"""
import sys
import time

import numpy as np

FRAMES, RATE = 512, 48000
ATOL = 1e-5


def _sine(freq, cycles, offset=0.0, amp=0.3):
    t = (np.arange(FRAMES) + offset) / RATE
    mono = (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    return np.stack([mono, mono], axis=1)


def _seccion(nombre, fn, emit):
    try:
        detalle = fn()
    except Exception as exc:
        emit(f"{nombre}: FALLO ({type(exc).__name__}: {exc})")
        return False
    emit(f"{nombre}: OK ({detalle})" if detalle else f"{nombre}: OK")
    return True


def _s2_mezcla():
    from native_cycle import NativeCycleDriver, KIND_MASTER, KIND_PHYSICAL
    drv = NativeCycleDriver.open(FRAMES, RATE)
    if drv is None:
        raise RuntimeError("no se pudo abrir el driver")
    try:
        drv.add_source("deck_1", 0)
        drv.add_source("line_1", 0)
        drv.add_dest("master", KIND_MASTER)
        drv.add_dest("salida", KIND_PHYSICAL, volume=0.8,
                     routes={"deck_1": True, "line_1": True})
        dif_m = dif_s = 0.0
        for k in range(50):
            a = _sine(440, FRAMES, k * FRAMES, 0.30)
            b = _sine(880, FRAMES, k * FRAMES, 0.20)
            drv.submit("deck_1", a)
            drv.submit("line_1", b)
            got = drv.run()
            esperado = a + b
            dif_m = max(dif_m, float(np.abs(got["master"] - esperado).max()))
            dif_s = max(dif_s, float(np.abs(got["salida"] - esperado * 0.8).max()))
        if dif_m > ATOL or dif_s > ATOL:
            raise RuntimeError(f"diferencia master={dif_m:g} salida={dif_s:g}")
        return f"50 ciclos, diferencia maxima {max(dif_m, dif_s):.2e}"
    finally:
        drv.close()


def _s3_duck():
    from native_cycle import NativeCycleDriver, KIND_PHYSICAL
    from native_engine import NativeEngine
    from native_mixer import duck_control, voice_rms
    drv = NativeCycleDriver.open(FRAMES, RATE)
    if drv is None:
        raise RuntimeError("no se pudo abrir el driver")
    try:
        deck, mic = "deck_1", "mic_1"
        drv.add_source(deck, NativeEngine._flags(deck, (deck,), {deck}, None))
        drv.add_source(mic, NativeEngine._flags(mic, (deck,), set(), None))
        drv.add_dest("salida", KIND_PHYSICAL, routes={deck: True})
        st = (1.0, 1.0, 0.0)
        deck_b = np.full((FRAMES, 2), 0.5, dtype=np.float32)
        mic_b = np.full((FRAMES, 2), 0.9, dtype=np.float32)
        dif = 0.0
        for ciclo in range(40):
            now = ciclo * FRAMES / RATE
            drv.submit(deck, deck_b)
            drv.submit(mic, mic_b, layer=1)
            drv.duck_config(True, 0.1, 300.0, 0.5, False, (200.0, 200.0),
                            0.2, (100.0, 100.0), now)
            drv.duck_voice(mic, True)
            got = drv.run()["salida"]
            voice = voice_rms(mic_b) >= 0.1
            gain, m_, a_, u_ = duck_control(FRAMES, RATE, st, now, True, voice,
                                            300.0, 0.5, False, (200.0, 200.0),
                                            0.2, (100.0, 100.0))
            st = (m_, a_, u_)
            dif = max(dif, float(np.abs(got - deck_b * gain).max()))
        if dif > ATOL:
            raise RuntimeError(f"diferencia {dif:g}")
        return f"40 ciclos con duck, diferencia maxima {dif:.2e}"
    finally:
        drv.close()


def _s4_pipe():
    import native_mixer
    from native_cycle import NativeCycleDriver, KIND_PHYSICAL
    bus = native_mixer.NativeBusQueue(native_mixer._lib, FRAMES, 64)
    pb = native_mixer.NativePlaybackQueue(64)
    pipe = native_mixer.NativePipe(bus, pb)
    drv = NativeCycleDriver.open(FRAMES, RATE)
    if drv is None:
        raise RuntimeError("no se pudo abrir el driver")
    try:
        drv.add_source("deck_1", 0)
        drv.add_dest("salida", KIND_PHYSICAL, routes={"deck_1": True})
        drv.attach_output("salida", bus)
        esperado = []
        for k in range(1, 21):
            bloque = np.full((FRAMES, 2), 0.01 * k, dtype=np.float32)
            drv.submit("deck_1", bloque)
            drv.run()
            esperado.append(bloque)
        time.sleep(0.4)
        got = np.zeros((20 * FRAMES, 2), dtype=np.float32)
        leidos = pb.render(got)
        if leidos != 20 * FRAMES:
            raise RuntimeError(f"el pipe reenvio {leidos} muestras de {20 * FRAMES}")
        esperado = np.concatenate(esperado)
        dif = float(np.abs(got - esperado).max())
        if dif > 0:
            raise RuntimeError(f"contenido distinto ({dif:g})")
        if pipe.take_overflow() != 0:
            raise RuntimeError("overflow inesperado")
        return "20 bloques reenviados en orden, bit a bit"
    finally:
        pipe.close()
        drv.close()
        bus.close()
        del pb


def _s5_bomba():
    import native_mixer
    from native_cycle import NativeCycleDriver, KIND_PHYSICAL
    drv = NativeCycleDriver.open(FRAMES, RATE)
    if drv is None:
        raise RuntimeError("no se pudo abrir el driver")
    q = native_mixer.NativeBusQueue(native_mixer._lib, FRAMES, 256)
    try:
        drv.add_source("mic_1", 0)
        drv.add_dest("salida", KIND_PHYSICAL, routes={"mic_1": True})
        drv.attach_output("salida", q)
        drv.set_params()
        total = 30
        enviados = 0
        for k in range(1, total + 1):  # prellenar lo que quepa
            try:
                drv.submit("mic_1", np.full((FRAMES, 2), 0.01 * k, dtype=np.float32))
                enviados += 1
            except RuntimeError:
                break
        if not drv.pump_start():
            raise RuntimeError("la bomba no arranco")
        t0 = time.monotonic()
        recibidos = []
        try:
            limite = t0 + 5.0
            while len(recibidos) < total and time.monotonic() < limite:
                if enviados < total and drv.queued("mic_1") < 8:
                    k = enviados + 1
                    try:
                        drv.submit("mic_1", np.full((FRAMES, 2), 0.01 * k, dtype=np.float32))
                        enviados += 1
                    except RuntimeError:
                        pass
                try:
                    bloque = q.get(timeout=0.2)
                except Exception:
                    continue
                if bloque is not None and np.abs(bloque).max() > 0:
                    recibidos.append(bloque)
        finally:
            drv.pump_stop()
        elapsed = time.monotonic() - t0
        if drv.pump_running():
            raise RuntimeError("la bomba no se detuvo")
        if len(recibidos) != total:
            raise RuntimeError(f"{len(recibidos)} bloques de {total} en {elapsed:.2f} s")
        dif = 0.0
        for k, bloque in enumerate(recibidos, start=1):
            dif = max(dif, float(np.abs(bloque - 0.01 * k).max()))
        if dif > 0:
            raise RuntimeError(f"contenido distinto ({dif:g})")
        return (f"{total} bloques en {elapsed:.2f} s "
                f"(~{total * FRAMES / RATE:.2f} s teoricos), en orden, bit a bit")
    finally:
        drv.close()
        q.close()


def run(progress=None):
    """Ejecuta la autocomprobacion. Devuelve (ok, informe de texto)."""
    lineas = []
    def emit(msg):
        lineas.append(msg)
        if progress:
            progress(msg)
    emit("Autocomprobacion del motor C++")
    import native_mixer
    from native_cycle import NativeCycleDriver  # noqa: F401
    if native_mixer._lib is None:
        emit("S1 biblioteca nativa: FALLO (libsrb_audio no cargada)")
        emit("RESULTADO: FALLO")
        return False, "\n".join(lineas)
    faltan = [n for n in ("srb_cyc_pump_start", "srb_cyc_set_params",
                          "srb_pipe_create", "srb_portaudio_output_render")
              if not hasattr(native_mixer._lib, n)]
    ok = True
    if faltan:
        emit(f"S1 biblioteca nativa: FALLO (faltan simbolos: {', '.join(faltan)})")
        ok = False
    else:
        emit("S1 biblioteca nativa: OK (libsrb_audio cargada, bomba y pipe presentes)")
    if ok:
        ok &= _seccion("S2 mezcla del driver", _s2_mezcla, emit)
        ok &= _seccion("S3 ducking interno", _s3_duck, emit)
        ok &= _seccion("S4 colas y reenvio (pipe)", _s4_pipe, emit)
        ok &= _seccion("S5 bomba nativa", _s5_bomba, emit)
    emit("RESULTADO: TODO CORRECTO" if ok else "RESULTADO: FALLO")
    return ok, "\n".join(lineas)


if __name__ == "__main__":
    ok, informe = run(print)
    sys.exit(0 if ok else 1)
