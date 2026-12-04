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

## Plan de UI: grabar y detener (pedido de Rubén, 4 dic, voz)
- Hoy existe: tecla R (atajo global, `_toggle_recording`, main_app.py ~6611) y la entrada "Iniciar / Detener Grabación (R)" solo en el menú contextual de la lista de deck. No hay botón ni entrada en los menús; el estado solo se anuncia por voz ("Grabación local iniciada/guardada").
- Pedido: un único botón que cambie entre "Grabar" y "Detener grabación", accesible con NVDA.
- Propuesta: (1) entrada de menú en Herramientas con el mismo texto cambiante y atajo R (no toca el foco ni el orden de tabulación); (2) botón en la ventana principal con nombre accesible que cambia con el estado, y anuncio del cambio. Si se añade el botón, el ciclo de Tab pasa de 3 a 4 paradas: decisión de Rubén. El foco inicial sigue en Principal.
- En la UI Qt/C++ futura: misma lógica, `QPushButton` + `setAccessibleName` actualizado al cambiar de estado.
- Decisión de Rubén (4 dic): botón único Grabar / Detener grabación en la ventana principal (también para quien ve) más entrada en Herramientas. Hecho en Python (arreglos-acumulado): `btn_record` es la 4.ª parada de Tab (Principal, Sintonías, Auxiliar, Grabar), con nombre accesible que cambia con el estado; el foco inicial sigue en Principal. Sin probar con PySide6/NVDA.
- CORRECCIÓN de Rubén (4 dic, 22:43): el botón Grabar / Detener grabación NO es parada de Tab. Visible para el ratón (`Qt::NoFocus`), el Tab sigue con 3 paradas (Principal, Sintonías, Auxiliar). Se usa con la tecla R y la entrada de Herramientas. En la UI Qt: `QPushButton` con `setFocusPolicy(Qt::NoFocus)`, nombre accesible que cambia con el estado.
- Feedback de Rubén (4 dic, 22:51): al abrir minimizado NVDA leía "Auxiliar, N pistas". Causa: la restauración de sesión llamaba a `_playlist_replace` por cada lista, que anunciaba "<deck>, N pistas", "Detenido - Reproductor Sintonías/Auxiliar" y movía el foco (acababa en Auxiliar). Arreglado en Python con la marca `_restoring_session`: al arrancar no se anuncia nada ni se mueve el foco. Cargar una lista a mano sigue anunciando. En la UI Qt: restaurar la sesión sin voz y sin foco; el foco inicial lo pone la ventana en Principal, y minimizado no se anuncia nada.

## Plan: parámetros del plugin activo (idea de Andrés, aceptada por Rubén, 4 dic)
- Atajo tipo Alt+Shift+P: muestra los parámetros del plugin VST activo y permite editarlos de forma accesible (NVDA); lo editado debe llegar de verdad al plugin, en VST y VST3.
- Estado hoy (leído del código, sin probar): `vst_host/main.cpp` (154 líneas) carga solo el punto de entrada VST2 (`VSTPluginMain`/`main`) y declara `setParameter`/`getParameter` pero no los usa: no hay protocolo de parámetros entre el programa y el host, ni diálogo. El selector de archivos acepta `*.vst3`, pero el host no tiene `GetPluginFactory`, así que VST3 no está soportado hoy.
- Fase VST (C++): (1) protocolo del host con órdenes listar parámetros (índice, nombre, valor normalizado, texto de valor), leer y fijar; (2) VST2 con `getParameterName/Display/Label` y `setParameter`; (3) VST3 con `IEditController` (`getParameterInfo`, `getParamStringByValue`, `setParamNormalized`) y paso del cambio al procesador (`IParameterChanges`) para que llegue al audio; (4) comprobación: leer de vuelta el valor tras fijarlo y verificar que el audio cambia (prueba con un plugin de prueba propio, no solo nombres).
- UI Qt: diálogo de parámetros con lista (nombre y valor hablado), edición con flechas (paso fino con Ctrl, grande con Shift) y campo de texto; anuncia "nombre, valor"; Escape cierra; el foco vuelve a donde estaba. Atajo Alt+Shift+P solo con plugin activo; si no hay plugin dice "Sin plugin activo". Sin parada nueva en Tab.
- Guardado: los valores editados se guardan por plugin en el perfil y se aplican al cargar.
