# Motor C++ del bus maestro (rama motor-cpp)

Estado: H1 en curso. Nada de esto esta probado en Windows ni con audio real.

## Lectura de BroadcastMasterBus._mix_loop_impl (main_app.py, ~280 lineas)
El bucle hace, por bloque de 1024 muestras:
1. Reloj (BroadcastClock) y extraccion de bloques de fuentes locales, secas, variantes y remotas.
2. Estado remoto: silencio, fundidos, rutas por receptor, envolventes de transicion.
3. Ducking (_ducking_envelope), ganancia del pisador, fundido TOKS.
4. mix_sources: rutas (programme_routes), ganancias (programme_gain), suma (mix_programme / native_mix_add).
5. VST (cadenas Python con puente externo), recorte, volumen por salida, mute con microfono abierto.
6. Salidas fisicas, grabacion, codificadores.

## Que ya es nativo
programme_routes/gain/mix_programme, native_mix_add, scale_audio, clip_audio, gain_clip_inplace, colas, peak_level.
Son los nucleos numericos. Lo que queda en Python es orquestacion con mucho estado vivo
(receptores remotos, codificadores, grabadora, VST, callbacks de accesibilidad).

## Plan H1 (banco de paridad)
- Extraer el calculo por salida (rutas + ganancias + suma + volumen + mute) a una funcion pura
  mix_output(blocks, routes, gains, ...) sin dependencias de main_app.
- Banco: entradas sinteticas deterministas, referencia Python (numpy) frente a C++, muestra a muestra.
- Despues H2: bus C++ con hilo propio que usa esa funcion; flag SRB_NATIVE_BUS=0 conserva el bucle Python.
- VST, accesibilidad y UI se quedan en Python.

## Estado (4 dic)
- H1: mezcla por salida (bus.cpp, srb_bus_mix_output), paridad con referencia Python.
- H2/H2b/H2c: bus con capas, modo por salida, ducking, pisador, fundidos; enganchado en BroadcastMasterBus
  (native_bus.py), encendido por defecto, SRB_NATIVE_BUS=0 vuelve a Python, cae solo si falla.
  Sigue en Python: remoto, VST, codificadores, grabacion.
- H3a: remote_router.cpp = estado por receptor remoto (silencio, fundidos, ganancia de ruteo), con paridad
  frente a RemoteAudioRouter en NumPy puro (test_remote_router.py). Aun NO enganchado.
- Siguiente: H3b mezcla remota dentro del bus (jitter, ruteo a destinos, monitor, servidor), luego VST/grabacion/codificadores.
