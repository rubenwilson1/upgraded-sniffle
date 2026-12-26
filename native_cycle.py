"""Motor del ciclo completo en C++ (H6b): colas + receptores + remoto + destinos
en un solo artefacto nativo. SIN enganchar a produccion: lo valida
native_audio/test_cycle_driver.py contra la cadena NativeRemoteMix + NativeEngine.
Los VST siguen en Python y entran como ganchos por destino."""
import ctypes
import os
import sys
from pathlib import Path
import numpy as np
from remote_audio import normalize_remote_buffer_ms, effective_remote_silence

_F = ctypes.POINTER(ctypes.c_float)
_SZ = ctypes.c_size_t
_D = ctypes.c_double
_I = ctypes.c_int
_U = ctypes.c_uint
_U64 = ctypes.c_uint64
_HOOK = ctypes.CFUNCTYPE(None, ctypes.c_void_p, _F, _SZ)

_SIG = {
    "srb_cyc_abi": (_I, []),
    "srb_cyc_create": (ctypes.c_void_p, [_SZ, _D]),
    "srb_cyc_destroy": (None, [ctypes.c_void_p]),
    "srb_cyc_add_source": (_I, [ctypes.c_void_p, ctypes.c_char_p, _U]),
    "srb_cyc_set_source_flags": (None, [ctypes.c_void_p, _I, _U]),
    "srb_cyc_submit": (_I, [ctypes.c_void_p, _I, _I, _F]),
    "srb_cyc_attach_queue": (_I, [ctypes.c_void_p, _I, _I, ctypes.c_void_p]),
    "srb_cyc_clear_source": (None, [ctypes.c_void_p, _I]),
    "srb_cyc_source_queued": (_SZ, [ctypes.c_void_p, _I, _I]),
    "srb_cyc_add_dest": (_I, [ctypes.c_void_p, ctypes.c_char_p, _I, _D, _I, _I, _I, _I, _I, _I]),
    "srb_cyc_dest_index": (_I, [ctypes.c_void_p, ctypes.c_char_p]),
    "srb_cyc_attach_output": (_I, [ctypes.c_void_p, _I, ctypes.c_void_p]),
    "srb_cyc_attach_server": (_I, [ctypes.c_void_p, ctypes.c_void_p]),
    "srb_cyc_output_drops": (ctypes.c_ulonglong, [ctypes.c_void_p, _I]),
    "srb_cyc_set_route": (None, [ctypes.c_void_p, _I, _I, _I]),
    "srb_cyc_set_hook": (None, [ctypes.c_void_p, _I, _HOOK, ctypes.c_void_p]),
    "srb_cyc_set_post_hook": (None, [ctypes.c_void_p, _I, _HOOK, ctypes.c_void_p]),
    "srb_cyc_set_server_hook": (None, [ctypes.c_void_p, _HOOK, ctypes.c_void_p]),
    "srb_cyc_attach_receiver": (_I, [ctypes.c_void_p, _I, ctypes.c_void_p]),
    "srb_cyc_receiver_config": (None, [ctypes.c_void_p, _I, _I, _I, _I, _D, _U64, _I, _D, _D, _D, _D]),
    "srb_cyc_receiver_buffer": (None, [ctypes.c_void_p, _I, _SZ]),
    "srb_cyc_receiver_reset": (None, [ctypes.c_void_p, _I]),
    "srb_cyc_receiver_receive": (_I, [ctypes.c_void_p, _I, _F, _SZ]),
    "srb_cyc_receiver_stopping": (None, [ctypes.c_void_p, _I, _I]),
    "srb_cyc_receiver_state": (None, [ctypes.c_void_p, _I, ctypes.POINTER(_SZ), ctypes.POINTER(_I), ctypes.POINTER(_D)]),
    "srb_cyc_receiver_queued": (_SZ, [ctypes.c_void_p, _I]),
    "srb_cyc_server_config": (None, [ctypes.c_void_p, _I, ctypes.POINTER(ctypes.c_char_p), _I, _U64]),
    "srb_cyc_duck_config": (None, [ctypes.c_void_p, _I, _D, _D, _D, _I, _D, _D, _D, _D, _D, _D]),
    "srb_cyc_duck_voice": (None, [ctypes.c_void_p, _I, _I]),
    "srb_cyc_duck_state": (None, [ctypes.c_void_p, ctypes.POINTER(_D), ctypes.POINTER(_D), ctypes.POINTER(_D)]),
    "srb_cyc_duck_set_state": (None, [ctypes.c_void_p, _D, _D, _D]),
    "srb_cyc_set_params": (None, [ctypes.c_void_p, _I, _I, ctypes.c_char_p, _I, _D, _D, _D, _D,
                                  _U64, ctypes.POINTER(_I), ctypes.POINTER(_D),
                                  ctypes.POINTER(_D), ctypes.POINTER(_I),
                                  ctypes.POINTER(_I), _I]),
    "srb_cyc_pump_start": (_I, [ctypes.c_void_p]),
    "srb_cyc_pump_stop": (None, [ctypes.c_void_p]),
    "srb_cyc_pump_running": (_I, [ctypes.c_void_p]),
    "srb_cyc_run": (_U64, [ctypes.c_void_p, _I, _I, ctypes.c_char_p, _I, _D, _D, _D, _F, _D,
                           _U64, ctypes.POINTER(_I), ctypes.POINTER(_D), ctypes.POINTER(_D),
                           ctypes.POINTER(_I), ctypes.POINTER(_I), _I,
                           ctypes.POINTER(_F), _I, _F]),
}

RECEIVER_COUNT = 10
KIND_PHYSICAL, KIND_MASTER, KIND_RECORD, KIND_ENCODER = 0, 1, 2, 3


def _load():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    name = "srb_audio.dll" if sys.platform == "win32" else "libsrb_audio.dylib" if sys.platform == "darwin" else "libsrb_audio.so"
    for path in (root / name, root / "native_audio" / name):
        try:
            lib = ctypes.CDLL(str(path))
            for fn, (res, args) in _SIG.items():
                f = getattr(lib, fn)
                f.restype, f.argtypes = res, args
            if lib.srb_cyc_abi() != 2:
                continue
            return lib
        except (OSError, AttributeError):
            continue
    return None


class NativeCycleDriver:
    """Un ciclo nativo entero por bloque: extrae de las colas, mezcla y compone."""

    @classmethod
    def open(cls, block, rate):
        lib = _load()
        if lib is None:
            return None
        try:
            return cls(lib, block, rate)
        except Exception:
            return None

    def __init__(self, lib, block, rate):
        self._l, self.block, self.rate = lib, block, rate
        self._pump_mmcss_request = None
        self._pump_mmcss_set = getattr(lib, 'srb_cyc_pump_set_mmcss', None)
        self._pump_mmcss_state = getattr(lib, 'srb_cyc_pump_mmcss_state', None)
        if self._pump_mmcss_set is not None:
            self._pump_mmcss_set.argtypes = [ctypes.c_void_p, ctypes.c_int]
            self._pump_mmcss_set.restype = None
        if self._pump_mmcss_state is not None:
            self._pump_mmcss_state.argtypes = [ctypes.c_void_p]
            self._pump_mmcss_state.restype = ctypes.c_int
        self._h = lib.srb_cyc_create(block, float(rate))
        if not self._h:
            raise RuntimeError("no se pudo crear el motor de ciclo nativo")
        self._sources = {}
        self._pending_routes = {}
        self._dests = {}
        self._dest_level_cache = {}
        self._set_dest_volume_fn = getattr(lib, "srb_cyc_set_dest_volume", None)
        if self._set_dest_volume_fn is not None:
            self._set_dest_volume_fn.restype = None
            self._set_dest_volume_fn.argtypes = [ctypes.c_void_p, _I, _D, _I]
        self._cbs = []
        self._hook_failed = False
        self._duck_env_ref = None
        self._server_on = False
        # Sincronizacion por cambio (H11e): el shim pide config cada ciclo; solo
        # se cruza a C++ cuando el valor cambio. Caches por instancia (un driver
        # reconstruido empieza vacio).
        self._flags_cache = {}
        self._rcv_cfg_cache = [None] * RECEIVER_COUNT
        self._rcv_buf_cache = [None] * RECEIVER_COUNT
        self._rcv_stop_cache = [None] * RECEIVER_COUNT
        self._server_cfg_key = None
        # Borradores persistentes de salida (H11f): un array por destino reutilizado
        # cada ciclo; solo se copian los producidos (el consumidor se queda la copia).
        self._out_bufs = None
        self._out_ptr = None
        self._slot_key = None
        self._slot_arr = None
        self._server_buf = np.zeros((self.block, 2), dtype=np.float32)

    def close(self):
        h, self._h = self._h, None
        if h:
            self._l.srb_cyc_destroy(h)

    def add_source(self, sid, flags=0):
        if sid in self._sources:
            return self._sources[sid]
        slot = self._l.srb_cyc_add_source(self._h, sid.encode("utf-8"), flags)
        if slot < 0:
            raise RuntimeError(f"no se pudo dar de alta la fuente {sid}")
        self._sources[sid] = slot
        self._flags_cache[sid] = flags
        for didx, allowed in self._pending_routes.pop(sid, ()):
            self._l.srb_cyc_set_route(self._h, didx, slot, allowed)
        return slot

    def source_ids(self):
        return list(self._sources)

    def set_source_flags(self, sid, flags):
        if self._flags_cache.get(sid) == flags:
            return
        self._l.srb_cyc_set_source_flags(self._h, self._sources[sid], flags)
        self._flags_cache[sid] = flags

    def set_dest_level(self, name, volume, mute_on_mic):
        """Volumen y silenciar-con-micro en caliente, sin reconstruir el driver
        (reconstruir corta el audio de todas las salidas). Solo cruza a C++
        cuando el valor cambio."""
        fn = self._set_dest_volume_fn
        if fn is None or name not in self._dests:
            return
        key = (round(float(volume), 6), bool(mute_on_mic))
        if self._dest_level_cache.get(name) == key:
            return
        fn(self._h, self._dests[name], float(volume), 1 if mute_on_mic else 0)
        self._dest_level_cache[name] = key

    def attach_output(self, name, queue):
        """Acopla la cola de salida fisica (NativeBusQueue): tras componer el
        destino, el driver empuja el bloque a la cola el mismo."""
        handle = getattr(queue, "handle", None)
        if handle is None:
            raise TypeError("attach_output necesita una NativeBusQueue")
        if not self._l.srb_cyc_attach_output(self._h, self._dests[name], handle):
            raise ValueError("destino invalido")

    def output_drops(self, name):
        """Descartes por cola llena desde la ultima lectura (se reinician)."""
        return int(self._l.srb_cyc_output_drops(self._h, self._dests[name]))

    def duck_config(self, voice_enabled, threshold, hold_ms, manual_floor, manual_active,
                    manual_times, auto_floor, auto_times, now):
        """Config del duck interno para ESTE ciclo (como _ducking_envelope):
        con ella activa, run calcula el duck con los bloques dry del ciclo."""
        md, mu = manual_times
        ad, au = auto_times
        self._l.srb_cyc_duck_config(self._h, 1 if voice_enabled else 0, float(threshold),
                                    float(hold_ms), float(manual_floor), 1 if manual_active else 0,
                                    float(md), float(mu), float(auto_floor), float(ad), float(au),
                                    float(now))

    def duck_voice(self, sid, active):
        """Marca una fuente como medida para la voz este ciclo (mic con bandera activa)."""
        if sid in self._sources:
            self._l.srb_cyc_duck_voice(self._h, self._sources[sid], 1 if active else 0)

    def duck_state(self):
        """(manual_gain, auto_gain, voice_until) actuales del driver."""
        m, a, u = _D(), _D(), _D()
        self._l.srb_cyc_duck_state(self._h, ctypes.byref(m), ctypes.byref(a), ctypes.byref(u))
        return m.value, a.value, u.value

    def duck_set_state(self, manual_gain, auto_gain, voice_until):
        """Siembra la rampa del driver (al crear el driver, desde los campos Python)."""
        self._l.srb_cyc_duck_set_state(self._h, float(manual_gain), float(auto_gain), float(voice_until))

    def attach_receiver(self, i, queue):
        """Acopla la cola nativa del receptor i (0..9): el driver la drena el
        mismo cada ciclo, como el shim con drain_frames."""
        handle = getattr(queue, "handle", None)
        if handle is None:
            raise TypeError("attach_receiver necesita una cola nativa (NativeAudioQueue)")
        if not self._l.srb_cyc_attach_receiver(self._h, i, handle):
            raise ValueError("receptor invalido")

    def attach_queue(self, sid, queue, layer=0):
        """Acopla la cola nativa de la fuente a una capa: si un ciclo no recibe
        bloque por submit, el driver lee de la cola y rellena con ceros,
        igual que main_app._pop_frames. La cola sigue siendo de la app."""
        handle = getattr(queue, "handle", None)
        if handle is None:
            raise TypeError("attach_queue necesita una cola nativa (NativeAudioQueue)")
        if not self._l.srb_cyc_attach_queue(self._h, self._sources[sid], layer, handle):
            raise ValueError("fuente o capa invalida")

    def submit(self, sid, block, layer=0):
        data = np.require(block, dtype=np.float32, requirements=["C", "A"])
        if data.shape != (self.block, 2):
            raise ValueError("bloque con forma distinta")
        if not self._l.srb_cyc_submit(self._h, self._sources[sid], layer, data.ctypes.data_as(_F)):
            raise RuntimeError(f"no se pudo encolar {sid}")
        self._keep = data

    def queued(self, sid, layer=0):
        return self._l.srb_cyc_source_queued(self._h, self._sources[sid], layer)

    def add_dest(self, name, kind, volume=1.0, mute_on_mic=False, preview=False, variant=0,
                 minus2=False, routes=None, encoder_mode=0):
        if name in self._dests:
            return self._dests[name]
        idx = self._l.srb_cyc_add_dest(self._h, name.encode("utf-8"), kind, float(volume),
                                       int(bool(mute_on_mic)), int(bool(preview)), int(variant),
                                       int(bool(minus2)), 1 if routes is None else 0,
                                       int(encoder_mode))
        if idx < 0:
            raise RuntimeError(f"no se pudo dar de alta el destino {name}")
        self._dests[name] = idx
        self._out_bufs = None  # nuevo destino: los borradores se reconstruyen en run
        if routes is not None:
            for sid, allowed in routes.items():
                slot = self._sources.get(sid)
                if slot is None:
                    # la fuente aun no existe (driver recien creado): se aplica al darla de alta
                    self._pending_routes.setdefault(sid, []).append((idx, 1 if allowed else 0))
                else:
                    self._l.srb_cyc_set_route(self._h, idx, slot, 1 if allowed else 0)
        return idx

    def dest_index(self, name):
        return self._dests[name]

    def mask_of(self, names):
        mask = 0
        for name in names:
            mask |= 1 << self._dests[name]
        return mask

    def _make_hook(self, fn):
        def tramp(user, data, frames):
            try:
                view = np.ctypeslib.as_array(data, shape=(int(frames), 2))
                out = fn(view.copy())
                out = np.require(out, dtype=np.float32, requirements=["C"])
                if out.shape != view.shape:
                    raise ValueError("VST devolvió una forma distinta")
                view[:] = out
            except Exception:
                self._hook_failed = True
                try:
                    np.ctypeslib.as_array(data, shape=(int(frames) * 2,))[:] = 0
                except Exception:
                    pass
        cb = _HOOK(tramp)
        self._cbs.append(cb)
        return cb

    def set_hook(self, name, fn):
        cb = self._make_hook(fn)
        self._l.srb_cyc_set_hook(self._h, self._dests[name], cb, None)

    def set_encoder_post_hook(self, name, fn):
        """Processing after programme remote audio but before independent monitor."""
        self._l.srb_cyc_set_post_hook(self._h, self._dests[name], self._make_hook(fn), None)

    def set_server_hook(self, fn):
        """Gancho VST del envío al servidor (modo bomba): fn(bloque (frames,2))
        devuelve el bloque procesado; None retira el gancho."""
        if fn is None:
            self._l.srb_cyc_set_server_hook(self._h, _HOOK(), None)
            return
        cb = self._make_hook(fn)
        self._l.srb_cyc_set_server_hook(self._h, cb, None)

    def server_config(self, enabled, source_ids=(), remote_indices=()):
        """remote_indices: indices de receptor (0..9) seleccionados (remote:i+1)."""
        remote_mask = 0
        for i in remote_indices:
            remote_mask |= 1 << i
        key = (bool(enabled), tuple(source_ids), remote_mask)
        self._server_on = bool(enabled)
        if self._server_cfg_key == key:
            return
        arr = (ctypes.c_char_p * max(1, len(source_ids)))(
            *[s.encode("utf-8") for s in source_ids]) if source_ids else None
        self._l.srb_cyc_server_config(self._h, int(key[0]), arr, len(source_ids), remote_mask)
        self._server_cfg_key = key

    def receiver_config(self, i, receiver, monitor_names=()):
        buffer_ms = getattr(receiver, "buffer_ms", None)
        if buffer_ms is not None and self._rcv_buf_cache[i] != buffer_ms:
            frames = int(self.rate * normalize_remote_buffer_ms(buffer_ms) // 1000)
            self._l.srb_cyc_receiver_buffer(self._h, i, frames)
            self._rcv_buf_cache[i] = buffer_ms
        monitor_mask = self.mask_of(monitor_names)
        silence_enabled, silence_db, silence_seconds = effective_remote_silence(receiver)
        key = (bool(receiver.enabled), bool(receiver.muted), bool(receiver.automatic_active),
               float(receiver.volume), monitor_mask, bool(silence_enabled),
               float(silence_db), float(silence_seconds),
               float(receiver.fade_in), float(receiver.fade_out))
        if self._rcv_cfg_cache[i] == key:
            return
        self._l.srb_cyc_receiver_config(
            self._h, i, int(key[0]), int(key[1]), int(key[2]), key[3], key[4],
            int(key[5]), key[6], key[7], key[8], key[9])
        self._rcv_cfg_cache[i] = key

    def receiver_receive(self, i, block):
        """block: (n, 2) fotogramas crudos; n puede diferir del bloque (ritmo de red)."""
        data = np.require(block, dtype=np.float32, requirements=["C", "A"])
        if data.ndim != 2 or data.shape[1] != 2:
            raise ValueError("bloque remoto con forma distinta")
        if not self._l.srb_cyc_receiver_receive(self._h, i, data.ctypes.data_as(_F), data.shape[0]):
            raise RuntimeError("no se pudo encolar el bloque remoto")
        self._keep = data

    def receiver_queued(self, i):
        """Buffered PCM after the receiver's native ingress queue."""
        return self._l.srb_cyc_receiver_queued(self._h, i)

    def receiver_state(self, i):
        """(silence_frames, silent, fade_gain) del receptor, para avisos de accesibilidad."""
        sf, sil, fg = _SZ(), _I(), _D()
        self._l.srb_cyc_receiver_state(self._h, i, ctypes.byref(sf), ctypes.byref(sil), ctypes.byref(fg))
        return sf.value, bool(sil.value), fg.value

    def receiver_stopping(self, i, stopping):
        stopping = bool(stopping)
        if self._rcv_stop_cache[i] == stopping:
            return
        self._l.srb_cyc_receiver_stopping(self._h, i, int(stopping))
        self._rcv_stop_cache[i] = stopping

    def set_params(self, *, tok_active=False, event_active=False, event_source=None,
                   mic_open=False, pisador_duck=1.0, previous_gain=1.0, toks_gain=1.0,
                   duck_scalar=1.0, auto_mask=0, transitions=None, slot_order=None):
        """Config por valor para la bomba (H12): el driver la copia bajo mutex y
        la aplica cada ciclo de la bomba. Sin keepalive: todo se copia en C++."""
        has_env = (_I * RECEIVER_COUNT)()
        env_elapsed = (_D * RECEIVER_COUNT)()
        env_duration = (_D * RECEIVER_COUNT)()
        env_entering = (_I * RECEIVER_COUNT)()
        # Las envolventes se barren cada sincronizacion (ceros = sin transicion),
        # con la misma semantica que el modo directo.
        if transitions:
            now = transitions.get("now", 0.0)
            for i, env in transitions.items():
                if i == "now":
                    continue
                start, duration, entering = env
                has_env[i] = 1
                env_elapsed[i] = max(0.0, now - start)
                env_duration[i] = float(duration)
                env_entering[i] = int(bool(entering))
        has_env_ptr = has_env
        if slot_order is None:
            slot_arr = None
            nslots = -1  # todas las ranuras; una lista vacia significa ninguna
        else:
            slots = tuple(slot_order)[:RECEIVER_COUNT]
            slot_arr = (_I * max(1, len(slots)))(*slots)
            nslots = len(slots)
        self._l.srb_cyc_set_params(
            self._h, int(bool(tok_active)), int(bool(event_active)),
            event_source.encode("utf-8") if event_source else None, int(bool(mic_open)),
            float(pisador_duck), float(previous_gain), float(toks_gain), float(duck_scalar),
            int(auto_mask), has_env_ptr, env_elapsed, env_duration, env_entering,
            slot_arr, nslots)

    def attach_server(self, queue):
        """Acopla la cola del envio al servidor (NativeBusQueue): el driver
        empuja la mezcla del servidor cada ciclo el mismo."""
        handle = getattr(queue, "handle", None)
        if handle is None:
            raise TypeError("attach_server necesita una NativeBusQueue")
        if not self._l.srb_cyc_attach_server(self._h, handle):
            raise ValueError("driver invalido")

    def set_pump_mmcss(self, enabled):
        """Apply the existing Windows preference on the audio thread, without a restart."""
        enabled = bool(enabled)
        if self._pump_mmcss_set is not None and enabled != self._pump_mmcss_request:
            self._pump_mmcss_set(self._h, enabled)
            self._pump_mmcss_request = enabled

    def pump_mmcss_state(self):
        return int(self._pump_mmcss_state(self._h)) if self._pump_mmcss_state is not None else None

    def pump_start(self):
        """Arranca la bomba nativa (hilo C++ con reloj propio). True si corre."""
        return bool(self._l.srb_cyc_pump_start(self._h))

    def pump_stop(self):
        self._l.srb_cyc_pump_stop(self._h)

    def pump_running(self):
        return bool(self._l.srb_cyc_pump_running(self._h))

    def run(self, *, tok_active=False, event_active=False, event_source=None, mic_open=False,
            pisador_duck=1.0, previous_gain=1.0, toks_gain=1.0, duck_gain=1.0,
            auto_mask=0, transitions=None, slot_order=range(RECEIVER_COUNT)):
        """Ejecuta un ciclo y devuelve {nombre: bloque} de los destinos producidos."""
        self._hook_failed = False
        duck_env = None
        duck_scalar = 1.0
        if isinstance(duck_gain, np.ndarray):
            env = np.require(duck_gain, dtype=np.float32, requirements=["C", "A"]).reshape(-1)
            if len(env) != self.block:
                raise ValueError("envolvente de ducking con longitud distinta")
            duck_env = env.ctypes.data_as(_F)
            self._duck_env_ref = env
        else:
            duck_scalar = float(duck_gain)
        has_env = (_I * RECEIVER_COUNT)()
        env_elapsed = (_D * RECEIVER_COUNT)()
        env_duration = (_D * RECEIVER_COUNT)()
        env_entering = (_I * RECEIVER_COUNT)()
        if transitions:
            now = transitions.get("now", 0.0)
            for i, env in transitions.items():
                if i == "now":
                    continue
                start, duration, entering = env
                has_env[i] = 1
                env_elapsed[i] = max(0.0, now - start)
                env_duration[i] = float(duration)
                env_entering[i] = int(bool(entering))
        slots = tuple(slot_order)
        if slots != self._slot_key:
            self._slot_arr = (_I * max(1, len(slots)))(*slots)
            self._slot_key = slots
        if self._out_bufs is None or len(self._out_bufs) != len(self._dests):
            self._out_bufs = [np.empty((self.block, 2), dtype=np.float32) for _ in self._dests]
            self._out_ptr = (_F * len(self._dests))(
                *[a.ctypes.data_as(_F) for a in self._out_bufs]) if self._dests else None
        mask = self._l.srb_cyc_run(
            self._h, int(bool(tok_active)), int(bool(event_active)),
            event_source.encode("utf-8") if event_source else None, int(bool(mic_open)),
            float(pisador_duck), float(previous_gain), float(toks_gain), duck_env, duck_scalar,
            auto_mask, has_env, env_elapsed, env_duration, env_entering,
            self._slot_arr, len(slots), self._out_ptr, len(self._dests),
            self._server_buf.ctypes.data_as(_F))
        if self._hook_failed:
            raise RuntimeError("un gancho VST falló durante el ciclo nativo")
        result = {name: self._out_bufs[idx].copy()
                  for name, idx in self._dests.items() if mask & (1 << idx)}
        if self._server_on:
            result["server"] = self._server_buf.copy()
        return result
