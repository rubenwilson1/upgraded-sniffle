# Motor C++ del bus maestro (rama motor-cpp)

Nota (1.70.171-dev, 5 dic 2026): los interruptores SRB_NATIVE_PUMP, SRB_NATIVE_DEVICE,
SRB_NATIVE_AUDIO, SRB_NATIVE_CYCLE, SRB_NATIVE_BUS, SRB_NATIVE_ENGINE y SRB_NATIVE_REMOTE
ya no existen: el motor C++ va siempre encendido (aprobado por Ruben). Las menciones a
esos flags mas abajo son historia del desarrollo. Se conservan: el respaldo de emergencia
_npump_broken, el camino Python del servidor VST y las referencias NumPy de las pruebas.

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
- H3a: remote_router.cpp = estado por receptor remoto (silencio, fundidos, ganancia de ruteo), con paridad
  frente a RemoteAudioRouter en NumPy puro (test_remote_router.py). Enganchado a nivel de nucleo: los
  kernels receiver_state/remote_fade ya corren la ruta caliente de RemoteAudioRouter con reserva Python.
  El objeto Router completo (srb_rr_*) queda como artefacto de paridad, sin enganchar: no aporta sobre los
  kernels granulares ya activos.
- H3b/H3c: remote_mix.cpp (ruteo a destinos, monitor, servidor, plan de jitter) enganchado en el bucle via
  native_remote.py (SRB_NATIVE_REMOTE=0 lo desactiva, reserva Python automatica).

## Repaso de fases grabacion/codificadores/DSP (5 dic): ya nativas
- Grabacion local: cola (srb_recording_queue_*), escritor con division por tiempo (srb_recording_write/flush),
  input_stereo_gain. En Python: apertura de archivo (libsndfile), nombres, rotacion.
- Codificadores: pcm16le/encode_broadcast_pcm16le, NativeEncoderQueue.feed_pipe (C++ alimenta a ffmpeg),
  encoder_meter, encoder_handshake, send_encoded_stream, EncoderReconnectLoop. En Python: ciclo de vida de
  ffmpeg, sockets y dialogos Qt.
- DSP y detectores: puerta (process_noise_gate), delay (stereo_delay_into), reverb (reverb_*), chorus/flanger
  (modulated_delay_ring), DTMF/MF (TonePowerBank, dtmf_*, mf_*), jitter remoto (remote_jitter_plan,
  remote_fade, native_resample_stereo), reloj (BroadcastClock), reproductor (process_deck_audio, resample_*).
- dsp_processor.py es CODIGO MUERTO (nadie lo importa); pendiente decision de Ruben para borrarlo.
- Conclusion: el port por nucleos esta completo salvo VST (bloqueo legal + repo publico). Lo que queda en
  Python es orquestacion: el hilo del bucle, salidas fisicas (sounddevice), procesos ffmpeg, archivos, sockets.

## Plan H5: el ciclo completo vive en C++
- H5a: native_audio/engine.cpp = composicion del ciclo. Entrada por ciclo: bloques ya extraidos (wet/dry/
  variantes/remoto), listas de rutas resueltas por el kernel srb_programme_routes, ganancias, estado remoto
  (srb_rm) y configuracion de salidas. Salida: bloque final de cada destino (salidas fisicas, grabacion,
  encoder:<id>, mezcla maestra, servidor) con el orden exacto del bucle (sumas, remotos, monitor, ganancia
  final y recorte). Ganchos VST como punteros a funcion por etapa (nulos = sin VST); VST sigue en Python.
  Paridad: referencia Python extraida del bucle frente al kernel sobre ciclos aleatorios guionizados.
- H5b: enganche detras de SRB_NATIVE_ENGINE con reserva Python, como H2c/H3c.
- H5c: el motor tira el mismo de las colas de fuentes (extraccion nativa) y el hilo pasa a ser C++.
- NO tocar comportamiento en produccion hasta que cada subfase tenga paridad verde.

## Plan de UI: grabar y detener (pedido de Rubén, 4 dic, voz)
- Hoy existe: tecla R (atajo global, `_toggle_recording`, main_app.py ~6611) y la entrada "Iniciar / Detener Grabación (R)" solo en el menú contextual de la lista de deck. No hay botón ni entrada en los menús; el estado solo se anuncia por voz ("Grabación local iniciada/guardada").
- Pedido: un único botón que cambie entre "Grabar" y "Detener grabación", accesible con NVDA.
- Propuesta: (1) entrada de menú en Herramientas con el mismo texto cambiante y atajo R (no toca el foco ni el orden de tabulación); (2) botón en la ventana principal con nombre accesible que cambia con el estado, y anuncio del cambio. Si se añade el botón, el ciclo de Tab pasa de 3 a 4 paradas: decisión de Rubén. El foco inicial sigue en Principal.
- En la UI Qt/C++ futura: misma lógica, `QPushButton` + `setAccessibleName` actualizado al cambiar de estado.
- Decisión de Rubén (4 dic): botón único Grabar / Detener grabación en la ventana principal (también para quien ve) más entrada en Herramientas. Hecho en Python (arreglos-acumulado): `btn_record` es la 4.ª parada de Tab (Principal, Sintonías, Auxiliar, Grabar), con nombre accesible que cambia con el estado; el foco inicial sigue en Principal. Sin probar con PySide6/NVDA.
- CORRECCIÓN de Rubén (4 dic, 22:43): el botón Grabar / Detener grabación NO es parada de Tab. Visible para el ratón (`Qt::NoFocus`), el Tab sigue con 3 paradas (Principal, Sintonías, Auxiliar). Se usa con la tecla R y la entrada de Herramientas. En la UI Qt: `QPushButton` con `setFocusPolicy(Qt::NoFocus)`, nombre accesible que cambia con el estado.
- Feedback de Rubén (4 dic, 22:51): al abrir minimizado NVDA leía "Auxiliar, N pistas". Causa: la restauración de sesión llamaba a `_playlist_replace` por cada lista, que anunciaba "<deck>, N pistas", "Detenido - Reproductor Sintonías/Auxiliar" y movía el foco (acababa en Auxiliar). Arreglado en Python con la marca `_restoring_session`: al arrancar no se anuncia nada ni se mueve el foco. Cargar una lista a mano sigue anunciando. En la UI Qt: restaurar la sesión sin voz y sin foco; el foco inicial lo pone la ventana en Principal, y minimizado no se anuncia nada.

## Plan: parámetros del plugin activo (idea de Andrés, aceptada por Rubén, 4 dic)
- Atajo Alt+P (ajuste de Rubén; no Alt+Shift+P): muestra los parámetros del plugin VST activo y permite editarlos de forma accesible (NVDA); lo editado debe llegar de verdad al plugin, en VST y VST3.
- Estado hoy (leído del código, sin probar): `vst_host/main.cpp` (154 líneas) carga el plugin con JUCE (`AudioPluginFormatManager`; los .vst3 pasan por JUCE, los .dll con entrada VST2 por `runV2`). La conversación con el programa es solo audio: cabecera "VST1" más bloques por stdin/stdout. No hay órdenes de parámetros ni diálogo en el programa. Alt+P no está usado por ningún atajo actual (los menús usan &L, &C, &H, &A).
- Fase VST (C++): (1) ampliar el protocolo del host con mensajes de control (listar parámetros: índice, nombre, valor 0..1, texto del valor; leer; fijar). En JUCE: `plugin->getParameters()`, `getName`, `getText`, `getValue`, `setValueNotifyingHost`; (2) los cambios llegan al audio entre bloques, en el mismo hilo que `processBlock`; (3) VST2 por el camino `runV2` con `getParameterName/Display` y `setParameter`; (4) comprobación real: fijar, leer de vuelta, y verificar que el audio cambia con un plugin de prueba propio.
- UI Qt: diálogo de parámetros con lista (nombre y valor hablado), edición con flechas (fino con Ctrl, grande con Shift) y campo de texto; anuncia "nombre, valor"; Escape cierra y el foco vuelve a donde estaba. Alt+P solo con plugin activo; si no hay, dice "Sin plugin activo". Sin parada nueva en Tab.
- Guardado: los valores editados se guardan por plugin en el perfil y se aplican al cargar.

## Atajos Ctrl+AvPág / Ctrl+RePág (pedido de Rubén, 4 dic)
- En Principal, Sintonías y Auxiliar: Ctrl+AvPág = adelantar 5 s, Ctrl+RePág = retroceder 5 s dentro de la pista que suena. NO cambia de pista (eso es otra función, tecla N). AvPág/RePág sin Ctrl siguen moviendo el cursor de la lista.
- Hoy ningún otro atajo usaba Ctrl+AvPág/RePág.
- Python: `DeckListWidget.keyPressEvent` -> `_seek_deck_from_key` (main_app.py) -> `AudioPlayerDeck.seek_relative` (player.py). El bucle de audio aplica la petición: límites 0 y fin menos 1 s, recoloca el lector y recrea el DeckTimeline con el resto. Dice "Adelantar 5 segundos, mm:ss". Sin pista sonando: "<lista>: no hay pista sonando".
- Motor C++: añadir `seek(frames)` al reproductor de pista y al timeline nativo; mismos límites y mismo aviso. Hoy el DeckTimeline nativo (DLL) no tiene seek, por eso se recrea.
- Salto configurable: Opciones > Sistema, lista desplegable "Salto de adelantar y retroceder (Ctrl+AvPág / Ctrl+RePág)", valores de 1 a 30 s, por defecto 5. Se guarda en `system_settings["seek_seconds"]`; valores inválidos vuelven a 5. En la UI Qt: mismo campo en la página Sistema, con nombre accesible propio.
- Opciones > Sistema se divide en 2 pestañas internas (QTabWidget "Apartados de Sistema", Ctrl+Tab/Ctrl+AvPág entre pestañas): "Opciones de inicio y actualización" (todo lo que había en Sistema) y "Reproductores" (el desplegable del salto, 1 a 30 s). Mismo patrón que los demás apartados de Opciones. En Qt: mismo reparto, con nombres accesibles y foco inicial en el primer control de cada pestaña.

## Programación: anuncio al añadir evento (pedido de Rubén, 4 dic)
- Al aceptar el diálogo de evento solo se dice "Evento añadido" (antes añadía "para las <hora>", que NVDA leía como última hora del horario). Qt: mismo texto corto, sin hora.

## Ideas de Andrés: aclaraciones de Rubén (4 dic)
1. Cue points (corregido por Rubén): NO es el detector de silencio de final. Muchas canciones empiezan con silencio; al pulsar reproducir, la pista debe arrancar directamente en su punto de cue inicial, saltando el silencio del principio.
   - Hoy: `play_track(trim_silence=...)` (player.py) ya recorta el silencio inicial y final con el detector de silencio (ventanas de 10 ms, umbral `silence_db`, margen 30 ms) en Principal y en los pisadores, sujeto a `fade_settings["trim_silence"]` y a la exclusión por carpeta. Auxiliar se reproduce con `trim_silence=False`, y hay que revisar Sintonías: ahí no se recorta el inicio.
   - Decisión de Rubén: un ÚNICO detector de silencio para inicio y final, aplicado a TODOS los reproductores (Principal, pisadores, Auxiliar, Sintonías). Revisión del código actual (Python, rama arreglos-acumulado):
     - El detector (`play_track`, player.py) ya recorta inicio y final con la misma regla (ventanas 10 ms, umbral `silence_db`, margen 30 ms). Si toda la pista es silencio, no recorta.
     - Principal (`_play_deck`) y Sintonías (`playback_fade_options`): recortan ambos extremos, pero solo si `trim_silence` está activo, la carpeta no excluye el silencio y el tipo de pista es "Música".
     - Pisadores: recortan ambos extremos con la opción general, sin comprobar el tipo "Música" (criterio distinto).
     - Auxiliar: NO recorta nada (`trim_silence=False` fijo, además sin fundidos).
     - Principal arrancado por un evento de programación con archivo suelto: no recorta (solo recorta si el evento es una lista .m3u). Hora/tocks y locuciones: `trim_silence=False` fijo (intencional para locuciones; por confirmar).
     - No revisado: vista previa y pistas de evento superpuestas.
   - Confirmado por Rubén: el detector (inicio y final) se aplica también a Auxiliar y Sintonías, además de Principal y pisadores. Código aún sin cambiar.
   - Confirmado por Rubén: los eventos de programación con archivo suelto TAMBIÉN usan el detector. Cada evento cumple la configuración de la carpeta del archivo (`folder_rule`); si la carpeta no tiene configuración propia, se aplica la global (`fade_settings`). Misma regla para todos los reproductores.
   - Decidido por Rubén: el detector recorta TODO tipo de pista (se quita la condición "Música"), según la configuración global (`trim_silence`, `silence_db`). La configuración por carpeta puede EXCLUIR el detector (casilla "Excluir detector de silencio", `exclude_silence`, ya existe).
   - Incumple hoy (Python): (a) Principal, Sintonías (`playback_fade_options`) y fades de evento .m3u (`_event_track_fades`) exigen `track_type == "Música"`; (b) Auxiliar no recorta (`trim_silence=False`); (c) eventos con archivo suelto no recortan; (d) pisadores recortan todo tipo pero ignoran la exclusión por carpeta; (e) hora/tocks/locuciones fijos a no recortar (por confirmar si entran en "todo tipo"). La exclusión por carpeta sí se respeta en Principal, Sintonías y .m3u.
   - Plan C++: una función única `should_trim(path)` = opción global activa Y la carpeta no excluye; sin mirar el tipo; la usan todos los reproductores.
   - Comportamiento deseado: una sola función (opción general + exclusión por carpeta + umbral) usada por todos los reproductores y también en eventos con archivo suelto; Auxiliar incluido; decidir si el tipo "Música" sigue siendo la condición común (y pisadores la cumplen). En C++: detector único al abrir la pista, sin recorrer el archivo entero, y arranque/fin en esos frames; con el seek de Ctrl+AvPág como base.
2. Pendiente (idea de Andrés): parada con fundido. Al parar un reproductor (tecla S, botón o parada desde evento) la pista baja con un fade-out y luego para. Hoy la parada es en seco. Hará falta duración configurable (Opciones > Reproductores) y que el fundido no bloquee la UI ni el foco.
3. Pendiente: cambio manual de canción con el fundido cruzado ya configurado. Hoy el fundido cruzado solo se aplica en el paso automático; el cambio manual (N, Intro en otra pista) corta y arranca. Debe usar los mismos fundidos/solape configurados. En el motor C++ (bus.cpp) es una capa más con fade, ya cubierto por las capas y fundidos de H1/H2b.
- Estado: solo planificado, sin código. Sin compilar.

## Anuncios añadido/editado/eliminado y tecla Suprimir (pedido de Rubén, 4 dic)
- Programación (eventos): "Evento añadido" solo al crear, "Evento editado" al editar, "Evento eliminado" al borrar. Suprimir en la lista de eventos elimina el evento seleccionado (misma acción que el botón).
- Gestores de exclusiones de locuciones horarias y de tocks horarios (comparten código): lista de reglas ("Regla añadida/editada/eliminada") y lista de horarios de cada regla ("Horario añadido/editado/eliminado"), ambas con Suprimir.
- Python: clase `DeleteKeyList` (acepta ShortcutOverride para que el atajo global Suprimir no se lo quede). Qt: mismo patrón en las 3 listas; el texto anunciado es corto y sin horas.
- Suprimir con selección múltiple: en programación elimina todos los eventos marcados con Espacio (si no hay marcados, los seleccionados; si no, el actual) y dice "N eventos eliminados". En las listas de reglas y horarios de los gestores de horas, selección extendida y Suprimir borra todos los seleccionados. Qt: igual.
- Pegar eventos (Ctrl+V): se insertan justo debajo del evento seleccionado, en orden; sin selección, al final. Antes iban siempre al final de la lista.
- Gestores de horas (locuciones y tocks horarios): las listas de reglas y de horarios se marcan con Espacio (dice "<elemento>, seleccionado/deseleccionado"), Ctrl+A marca todos, y Suprimir borra los marcados (si no hay marcados, los seleccionados; si no, el actual). Python: `MarkableList`. Qt: mismo comportamiento con casillas accesibles.
- Implementado en Python (arreglos-acumulado): `MultiDeckAudioEngine.should_trim_silence(path)` = opción global activa Y la carpeta no excluye; sin condición de tipo. Lo usan Principal, Sintonías, Auxiliar, pisadores, eventos .m3u y eventos con archivo suelto. Hora, tocks y locuciones NO se tocan hasta que Rubén confirme. Los puntos a, b, c y d de "Incumple hoy" quedan corregidos; falta la prueba con audio real.

## Latencia de NVDA y menús bloqueados (pedido de Rubén, 4 dic; intermitente)
Causas probables en Python (sin poder medir sin NVDA):
1. `speak_player` llamaba a NVDA por RPC síncrono (testIfRunning + cancelSpeech + speakText) desde el hilo de la interfaz y desde hilos de trabajo, sin cola ni bloqueo. Si NVDA estaba ocupado leyendo un menú mientras un temporizador o evento hablaba, la interfaz se quedaba esperando y no atendía ni Escape. Corregido: cola y hilo propio "NVDASpeech"; un aviso con interrupción descarta los pendientes; si NVDA falla, vuelve a la ruta síncrona con los lectores de respaldo.
2. Guardado de sesión de reproductores cada 1 s en el hilo de interfaz: recorre las 3 listas y escribe con fsync cuando cambia algo (incluida la fila actual). Corregido: la escritura va en un hilo; al cerrar sigue siendo síncrona.
3. Atajos globales de una tecla (S, N, P, Q, H, B, Delete...) activos con un menú abierto. Corregido: se desactivan mientras haya un menú desplegado y se reactivan al cerrarlo.
Pendiente / no corregido: 6 temporizadores en la interfaz (100 ms tonos y pisadores, 250 ms botones, 500 ms reloj, 1 s sesión) y el filtro de eventos global `AccessibleForms` (Python en cada evento). En Qt/C++: voz de lector con hilo y cola propios desde el diseño, sin RPC en el hilo de interfaz; trabajo periódico en hilos; menús sin atajos de una tecla activos.

## Planificador: botones de días (pedido de Rubén, 4 dic)
- Se quitan los botones "Lunes a viernes" y "Fin de semana" de los diálogos de días del planificador (evento y regla de horario). Quedan "Todos los días" y "Desmarcar todos". Qt: igual.
- Casillas de los días de la semana desmarcadas por defecto al crear un evento o una regla de horario nuevos (editar conserva lo guardado). Hay que marcar al menos un día o una fecha para aceptar. Qt: igual.
- Evento nuevo: el campo "Nombre del evento" sale vacío (antes "Nuevo Evento"). El nombre es obligatorio (decidido por Rubén): sin nombre, aviso "Escriba un nombre para el evento.", el foco vuelve al campo y no se guarda; no se pone "Evento" por defecto. Qt: igual.
- Instalación limpia: la lista de encoders queda VACÍA (antes se creaba "Emisión Principal", servidor integrado, 127.0.0.1:8000 /live, MP3 128). Solo afecta cuando no existe encoders_config.json; los usuarios con encoders guardados no cambian. Qt: la pantalla de encoders debe soportar lista vacía (foco en "Añadir encoder", mensaje "No hay encoders").
- Horario de evento (añadir y editar): el campo Minutos es de texto y admite uno o varios minutos separados por coma ("15,45"), cada uno de 0 a 59, sin límite de cantidad; se ignoran repetidos y se ordenan. Cada minuto crea su propio horario (misma hora, segundos y días), así que el evento se dispara en cada uno. Al editar un horario con varios minutos, ese horario se sustituye por uno por minuto. Valor no válido: aviso "Escriba minutos entre 0 y 59, separados por coma. Ejemplo: 15,45." y el foco vuelve al campo. Anuncio: "N horarios: 15, 45 minutos" o "Horario añadido/editado". Qt: igual.
- Hora y minutos del horario de evento siempre con 2 dígitos (00, 01, 05, 20...): ambos campos son de texto (hora de 00 a 23; minutos de 00 a 59, varios separados por coma), se muestran con 2 dígitos y se exigen EXACTAMENTE 2 dígitos: un solo dígito se rechaza con aviso y el foco vuelve al campo (decidido por Rubén, no se normaliza). Segundos también: campo de texto con 2 dígitos, de 00 a 59 (decidido por Rubén). Qt: igual, con nombre accesible que dice "2 dígitos".

## Horas, minutos y segundos: campos de escritura con 2 dígitos exactos (pedido de Rubén, 4 dic)
- Regla: las horas del día, minutos y segundos se escriben (campo de texto, no selector con flechas) y exigen EXACTAMENTE 2 dígitos; aviso con ejemplo y foco al campo si falla. Nombre accesible con rango ("de 00 a 59").
- Convertidos en Python: horario del evento (hora, minutos con varios por coma, segundos); horarios de las exclusiones de locuciones y tocks horarios (hora y minuto; el minuto debe ser uno de los habilitados); minuto de inicio de cada pauta publicitaria (Opciones > Accesibilidad; se valida al aceptar Opciones).
- NO convertidos en esa primera pasada (resuelto en la siguiente sección): duraciones y demás campos de tiempo.
- Qt: mismo componente de entrada de 2 dígitos para todos.

## Campos de tiempo sin flechas, vacíos por defecto y duraciones de 2 dígitos (pedido de Rubén, 4 dic, confirmado "sí" para duraciones)
- Vacíos por defecto: al crear, los campos de hora, minuto, segundo y duraciones empiezan VACÍOS (sin 00 ni 0); al editar se rellenan con lo guardado. Aplicado al diálogo de horarios del evento y a las duraciones de eventos (bloqueo y espera).
- Duraciones convertidas a DigitsField (2 dígitos exactos, aviso y foco si falla, vacías al crear en eventos): duración del bloqueo (días, horas, minutos, segundos), espera del evento (minutos, segundos), avisos de fin de canción y de pauta, duración de cada pauta, preaviso e intervalo de pautas.
- Cambios de rango por el formato de 2 dígitos: días de bloqueo máximo 99 (antes 36500) y aviso de fin de canción máximo 99 s (antes 120 s). Si Rubén necesita más, hace falta otro formato.
- Resto de selectores numéricos de tiempo (fundidos, ducking, tonos DTMF/MF, detector de silencio, división de grabaciones, Chorus/Flanger, detector de tonos de línea, espera de conexión, adelanto de pista, retraso de AutoIntros): DECISIÓN de Rubén (4 dic): se quedan como estaban, selectores con flechas normales. NO pasarlos a texto ni quitarles flechas, Re Pág/Av Pág ni rueda.
- NO tocados por no ser de tiempo: volúmenes (%), umbrales (dBFS), frecuencias (Hz), probabilidad (%), número de línea/receptor, posición de rotación, puerto, cuenta de pautas.
- Qt: solo horas/minutos/segundos y duraciones (las listadas arriba) usan el componente de escritura de 2 dígitos, vacío al crear; el resto de campos numéricos quedan como selectores con flechas, igual que en la versión actual.

## Pistas M3U inaccesibles sin aviso (pedido de Rubén, 4 dic)
- Quitado el aviso hablado "Pista M3U inaccesible". Comportamiento que queda: la pista que no se puede abrir se salta en silencio y se intenta la siguiente de la lista; si ninguna se puede abrir, el evento sigue avisando "Error en evento: Lista vacía o inaccesible" (ese aviso se mantiene).
- Qt: igual; no anunciar pistas saltadas, solo el error cuando toda la lista falla.

## Aviso al ejecutar un evento manualmente (pedido de Rubén, 4 dic)
- Al pulsar "Ejecutar evento ahora" y lanzarse el evento, se anuncia "Evento ejecutado". Si falla, se mantiene el cuadro de error.
- Se mantiene el aviso "Error en evento: Lista vacía o inaccesible" cuando ninguna pista de la lista se puede abrir (Rubén pidió NO quitarlo).
- Qt: mismo aviso en la ejecución manual de eventos.

## Diálogo de parámetros VST accesible (pedido de Rubén, 5 dic)
- Entrada: Opciones > Plugins VST > Plugins, botón "Configurar parámetros del plugin seleccionado". Requiere el plugin cargado (procesamiento VST activo); si el puente es antiguo, avisa de actualizar los ejecutables VSTBridge.
- Diálogo por plugin: búsqueda por nombre arriba (Enter anuncia cuántos parámetros coinciden y lleva el foco al primero) y un deslizador (slider) por parámetro debajo, con el nombre y el valor en el nombre accesible.
- Teclado (regla de Rubén): flechas = pasos del 1% del rango; Re Pág/Av Pág = 10%; Inicio/Fin = mínimo/máximo. NVDA anuncia nombre y porcentaje al mover.
- Valores: normalizados 0..1; el plugin envía su propio texto de valor (display + unidad) y se usa en el nombre accesible cuando está disponible.
- Los cambios se aplican a todas las instancias cargadas del mismo plugin (emisión, grabación, servidor remoto, salidas, encoders) y se guardan por ruta del plugin en vst_settings["params"], reaplicándose al cargar.
- Protocolo puente (extensión binaria, magia "VPR1" sobre las mismas tuberías): comando 0=listar, 1=leer, 2=fijar (índice en cabecera, float para fijar); respuesta con entradas índice+valor+nombre+display+unidad en UTF-8. El host nuevo anuncia "SRBVST 2" por stderr al arrancar; sin ese banner Python no envía peticiones de parámetros (un host viejo las rechazaría cerrando el audio), así que el diálogo solo se abre con puente compatible.
- Host (vst_host/main.cpp): soporte añadido en la ruta JUCE (AudioProcessorParameter) y en la ruta VST2 (dispatch 6/7/8 + getParameter/setParameter). TODO queda en el repo PRIVADO; VST2 no va al público hasta revisión legal.
- Estado: protocolo Python probado con host falso (listar/leer/fijar, índice fuera de rango, audio intacto tras peticiones). SIN PROBAR: host C++ (sin compilar), diálogo en Qt real/Windows/NVDA, plugins VST reales.
- Qt (C++ definitivo): QDialog con QLineEdit de búsqueda y QSlider por parámetro (range 0-1000, singleStep 10, pageStep 100), nombre accesible "nombre: valor" actualizado al cambiar; misma lógica de aplicación a todas las instancias y persistencia.

## Presets de plugin VST (pedido de Rubén, 5 dic)
- El diálogo de parámetros añade arriba un cuadro combinado "Preset del plugin" con los presets del plugin (oculto si el plugin no tiene). Al cambiarlo se aplica a todas las instancias, se anuncia "Preset: nombre", y los deslizadores se recargan con los valores que el plugin fija con ese preset.
- Se guarda el preset elegido por plugin (vst_settings["programs"]) y al cargar se aplica ANTES que los valores de parámetros (el preset pisa los parámetros).
- Protocolo: comando 3=listar presets (cuenta + actual + nombres), 4=fijar preset (respuesta: índice actual + nombre). Host: ruta JUCE (getNumPrograms/getProgramName/getCurrentProgram/setCurrentProgram) y ruta VST2 (effSetProgram/effGetProgram/effGetProgramName, con effGetProgramNameIndexed para enumerar y nombre "Programa N" de reserva).
- Estado: protocolo Python probado con host falso (listar/fijar preset, fuera de rango, valores recargados, audio intacto); aplicación en cadena probada con puentes falsos. SIN PROBAR: host C++ (sin compilar), diálogo en Qt real/Windows/NVDA, plugins reales.
- Qt: QComboBox accesible de presets sobre los QSlider de parámetros; misma persistencia.

## Página de aceptación de términos en el instalador (5 dic 2026)
- installer.iss: LicenseFile=LICENCIA.txt y AppCopyright "Servicios de Radio". Inno Setup 6 muestra la página estándar de contrato (Acepto/No acepto, Siguiente bloqueado hasta aceptar), accesible con teclado y NVDA al ser controles nativos del asistente.
- LICENCIA.txt (UTF-8 con BOM): términos propietarios adaptados del LICENSE del repo (permiso de instalar/usar; prohibido copiar, redistribuir, modificar, descompilar; "tal cual").
- Estado: sin compilar; verificar en la próxima build que la página aparece en español antes de [Files].
- Lo mismo aplicado a bridge_installer.iss (instalador del puente remoto).

## Rendimiento y estabilidad dentro de Sistema (5 dic 2026)
- La pestaña "Rendimiento y estabilidad" (perfil de rendimiento, búfer, prioridad multimedia) ya no es pestaña superior: pasa a ser subpestaña de "Sistema", tras "Opciones de inicio y actualización" y "Reproductores".
- Qt: mover esa página al QTabWidget anidado de Sistema manteniendo el orden; sin cambios de foco ni de paradas de Tab.
- Estado: compila y 23 tests OK; SIN PROBAR en Qt real/Windows/NVDA (requiere prueba de Rubén).

## H3b: mezcla remota en C++ (5 dic 2026)
- remote_mix.cpp: ruteo por receptor a destinos (volumen acotado, ganancia toks, envolvente de evento con srb_transition), monitor por ranura (bloque ANTES del fundido, volumen SIN acotar, salta destinos ya enrutados salvo evento sonando), mezcla del servidor (suma con ganancia escalar o envolvente + saneado) y jitter por fuente (plan con srb_remote_jitter_plan, fundido de entrada/salida, última muestra, remuestreo).
- Destinos como índices 0..63 (máscaras uint64); quien llama mantiene la tabla nombre↔índice.
- test_remote_mix.py: paridad contra referencia NumPy del bucle de main_app (ruteo+monitor 40 casos, servidor 30, jitter 30). OK en Linux. Los 2 errores de test_mixer.py son por falta de PyAV en el sandbox, preexistentes.
- Aun NO enganchado al bucle (como H3a). Siguiente: H3c, enganchar H3a+H3b en native_bus con flag y vuelta a Python; luego VST/grabación/codificadores.

## H3c enganche de la mezcla remota (diciembre 2026)

native_remote.py (NativeRemoteMix) envuelve srb_rm_route/monitor/server y se crea en
BroadcastMasterBus (SRB_NATIVE_REMOTE=0 lo desactiva). En el ciclo del motor, el ruteo
por receptor, el monitor a destinos y la mezcla para el servidor van por C++ cuando la
biblioteca esta; si falla una vez, ese ciclo y los siguientes usan el bucle Python.
Jitter/lectura de red (remote_audio) sigue en Python. Orden de suma: destinos en orden
de bit ascendente y receptores 0..9 (dict/set de Python puede variar): diferencias de
redondeo ~1e-7. Test: native_audio/test_native_remote.py (paridad con el bucle Python
sobre 30 casos aleatorios, atol 1e-5).

## H5a composicion del ciclo (5 dic)

native_audio/engine.cpp: srb_eng_* compone los bloques finales de todos los destinos en una
pasada C++: seleccion de rutas (orden de insercion del ciclo, reglas relay/preview/remoto/
hardware), ganancias por fuente (pisador, duck escalar o envolvente, toks, previo), suma,
remoto por destino (cede con evento) + monitor manual, ganancia final y recorte, salidas
solo-monitor (-2), maestro (sin sumas remotas), grabacion y codificadores con los dos
ordenes VST (modo A: remoto antes de la cadena propia; modo B: cadena maestra antes del
remoto). Los ganchos VST son callbacks por destino. Sin enganchar a produccion: eso es H5b.
Paridad: native_audio/test_engine.py (25 configuraciones x 6 ciclos aleatorios contra una
referencia NumPy independiente del bucle, atol 1e-5; posiciones de gancho verificadas).
Correcciones de fidelidad que salieron en la paridad: el maestro no recibe sumas remotas y
su remote_here es el global; modo B tambien suma monitor y respeta el evento.

## H5b enganche del motor de ciclo (5 dic)

native_engine.py (NativeEngine) envuelve srb_eng_* y compone por ciclo la mezcla maestra,
la de grabacion y las de cada codificador conectado (con sus dos ordenes VST). Enganchado
en BroadcastMasterBus: si la biblioteca falta o algo falla (incluido un gancho VST), ese
ciclo y los siguientes usan el bucle Python. Apagado: SRB_NATIVE_ENGINE=0. Los VST siguen
en Python y entran como ganchos; las salidas fisicas siguen con el bus H2c (H5c las unira).
Test: native_audio/test_native_engine.py (30 casos aleatorios contra referencia NumPy del
tramo, atol 1e-5, mas prueba de reserva ante fallo de gancho).

## H5c salidas fisicas en el motor (5 dic)

NativeEngine.cycle acepta ahora salidas fisicas (volumen, mute con micro abierto, salidas
-2 solo-monitor, variantes delay/reverb/none con sustitucion de bloques, preview, rutas por
salida, gancho VST por salida) y el bucle las usa cuando el motor esta disponible; el bus
H2c queda de respaldo junto al camino Python. engine.cpp: capas 0..4 (wet, dry, delay,
reverb, none) y modo de variante 4. Correcciones que salieron en la paridad: regla de ruta
por defecto para fuentes registradas despues de crear el destino, y mic_open llega al motor.
Test ampliado: native_audio/test_native_engine.py cubre salidas fisicas (30 casos, atol 1e-5).

## H5d evaluacion: extraccion de fuentes en C++ (5 dic) — NO se hace

Tras H5b/H5c, la numerica del ciclo ya es toda nativa (bus, remoto, motor de destinos,
ducking, pisador, toks, jitter, opus, bridge, streaming). Lo que queda en Python en el bucle
es pegamento barato: pops de colas (nativas), consultas de estado, callbacks de silencio y
diagnostico. Mover la extraccion a C++ ahora: ganancia pequeña, riesgo real (manejos de cola
compartidos, interaccion con el jitter remoto, locks y callbacks de NVDA). DECISION: no.

## H6: el ciclo completo como artefacto C++ validado (siguiente)
- Construir un "motor" C++ que ejecute el ciclo entero desde las colas (reloj, extraccion,
  remoto, destinos, servidor, grabadora, codificadores) SIN enganchar a produccion.
- Validarlo con un simulador: mismas entradas guionizadas alimentan el bucle Python y el
  motor C++; comparar todas las salidas ciclo a ciclo en tiradas largas (miles de ciclos,
  silencios, huecos de jitter, eventos, ducking, VST simulados).
- Enganchar a produccion solo cuando la paridad larga sea solida, detras de flag, como H2c.
- Despues: E/S de dispositivos (PortAudio) y la app Qt segun el plan de UI.

## H6a: simulacion de larga duracion (soak)

`native_audio/test_cycle_soak.py` corre 1500 ciclos completos con
configuraciones que EVOLUCIONAN (receptores que llegan/salen, cambios de
volumen/dst/mute, eventos, toks, pisador, ducking, variantes, hooks) y
compara la cadena nativa (RemoteAudioRouter -> NativeRemoteMix ->
NativeEngine) contra la referencia Python+NumPy ciclo a ciclo.
Diferencia maxima: ~2e-7 en 1500 ciclos. La cadena nativa es fiel a
largo plazo, no solo en ciclos aislados.
Pendiente H6b: motor de ciclo en C++ consumiendo colas reales.

## Limpieza: dsp_processor.py eliminado

Modulo muerto (ningun import; los efectos DSP en vivo vienen de effects y
sus kernels nativos srb_fx_*). Borrado con autorizacion expresa de Ruben,
aplicado en arreglos-acumulado y fusionado a motor-cpp.

## H6b: motor de ciclo completo en C++ (sin enganchar)

`native_audio/cycle_driver.cpp` + envolvente `native_cycle.py`: un solo
artefacto C++ ejecuta el ciclo entero DESDE LAS COLAS: extraccion por fuente
(ausencia si la cola esta vacia, orden FIFO), estado de receptores (silencio
y fundidos via srb_rr), ruteo y monitor remotos (srb_rm) y composicion de
todos los destinos (srb_eng). Sin E/S ni reloj; los VST siguen como ganchos
externos. NO esta enganchado a produccion.
`native_audio/test_cycle_driver.py`: 300 ciclos con el mundo evolucionando
(receptores, eventos, ducking, fuentes ausentes) contra la cadena
NativeRemoteMix + NativeEngine: diferencia maxima 0.0 (bit a bit, mismas
piezas). Ademas prueba de colas: FIFO y fuente ausente.
Leccion: srb_eng guarda PUNTEROS a los bloques hasta finalize; el driver
conserva los bloques extraidos vivos todo el ciclo.
Pendiente H6c: mezcla del servidor (srb_rm_server) dentro del driver;
despues E/S de dispositivos (PortAudio).

## Limpieza 2: 5 modulos Python muertos eliminados

action_types.py, audio_devices.py, dtmf_generator.py, scheduler.py y
stream_handler.py: ninguno lo importa nadie (grafo estatico desde main_app,
todas las pruebas y los __main__ del bridge), sin referencias por cadena ni
en spec/docs/workflows, y ninguna prueba de paridad los usa. El bridge se
queda intacto: es un desplegable aparte con sus propias entradas y pruebas.
Autorizado por Ruben ("todo lo que ya no necesites de python desazte de ello").

## H6c: mezcla del servidor dentro del motor de ciclo

srb_cyc_server_config (fuentes locales seleccionadas + mascara de receptores)
y el ciclo produce ademas el bloque del servidor: wet pre-escalado por duck
(bit duck de flags, escalar o envolvente) + remotos con fundido, saneado con
srb_rm_server; ceros si el servidor esta apagado, como mix_for_server.
El VST del envio sigue fuera (gancho externo posterior). Paridad en
test_cycle_driver.py contra NativeRemoteMix.server con el guion de produccion:
diferencia maxima ~2e-7 en 300 ciclos (orden de suma de conjuntos Python).

## H7: revision de enganche + jitter real en el driver (H7a)

Revision de lo que separa el driver de produccion (_mix_loop_impl):
- EXTRACCION REMOTA: produccion usa buffer de jitter por fotogramas
  (_pop_remote_frames: plan, lectura de count fotogramas con remuestreo,
  huecos con fundido, priming). El driver tenia una FIFO de bloques:
  INSUFICIENTE. Corregido en H7a: buffer por fotogramas + srb_rm_remote_plan/
  remote_block/gap por receptor; los receptores apagados tambien drenan
  (descarte sin tocar estado), como el bucle.
- FUNDIDOS: el bucle aplica audible = no silencio y no parada pedida
  (remote_fading_out). El driver aplicaba siempre audible=1: corregido
  (srb_rr_detect_silence devuelve el estado; srb_cyc_receiver_stopping).
- BUG REAL cazado por la paridad: srb_rm_remote_block escribia en un vector
  sin dimensionar (comportamiento indefinido, salida en ceros).
- Lo que queda fuera del driver a proposito: reloj (BroadcastClock ya nativo,
  marca el paso quien llama), E/S de dispositivos (sounddevice alimenta y
  drena colas: puede quedarse en Python al enganchar), VST (ganchos),
  callbacks de accesibilidad de silencio (la envolvente puede consultar
  srb_rr_state antes/despues), ducking (duck_envelope/duck_control ya
  nativos: quien llama calcula y pasa la envolvente), grabadora y
  codificadores (srb_recording_*/NativeEncoderQueue ya nativos: consumen los
  destinos "recording" y "encoder:<id>" que produce el driver).
- Enganche (H8, ya hecho): shim en _mix_loop_impl con SRB_NATIVE_CYCLE
  (encendido por defecto desde el 5 dic 2026, reserva al bucle actual):
  extrae de las colas
  actuales, alimenta el driver, reparte salidas a las colas de reproduccion,
  grabadora y codificadores. Sin cambio de comportamiento por defecto.
Paridad: test_cycle_driver.py ahora alimenta con trozos de tamano irregular
y paradas; 300 ciclos contra la cadena validada + replica de
_pop_remote_frames: diferencia maxima ~2e-7.

## H8 — Enganche del ciclo completo (SRB_NATIVE_CYCLE)

`main_app._mix_loop_impl` delega el ciclo entero al driver C++
(`native_audio/cycle_driver.cpp`, envoltorio `native_cycle.py`). Esta
ENCENDIDO por defecto (decision de Ruben, 5 dic 2026); la variable de entorno
`SRB_NATIVE_CYCLE=0` lo apaga y devuelve el bucle a Python con los enganches
nativos anteriores (bus, remoto y motor por destinos). Si el driver falla en
cualquier punto de un ciclo, ese ciclo y los siguientes vuelven al bucle
Python automaticamente.

Con la variable activa, el driver ejecuta por ciclo: extraccion FIFO por
fuente, receptores remotos con jitter a nivel de fotograma (150 ms de margen,
igual que `_pop_remote_frames`), silencios y fundidos, mezcla remota y de
monitor por destino, servidor de envio, mezcla maestra, grabacion,
codificadores y salidas fisicas, con sus ganchos VST. Las funciones
`_native_cycle_setup` y `_native_cycle_step` de `main_app.py` lo configuran y
lo alimentan.

Detalles de comportamiento:
- La configuracion de destinos se compara por firma; solo se reconstruye el
  driver cuando cambia (codificadores, salidas, volumenes, ganchos VST).
  Reconstruir reinicia el jitter y los fundidos remotos: un cambio de
  configuracion puede dar un golpe breve en el audio remoto.
- Avisos de silencio ("silencio detectado" / "sonido recuperado") se emiten
  igual que en el bucle Python, a partir del estado del receptor en C++.
- El envio al servidor aplica el VST de envio despues de la mezcla, como el
  bucle Python.
- Si el driver falla en cualquier punto, el ciclo vuelve al bucle Python
  automaticamente (se registra el error y se desactiva el driver).
- La extraccion y el envio fisico (E/S de audio) siguen en Python; el driver
  solo compone bloques.

Verificacion: suites `tests/` y `native_audio/` en verde (224 pruebas
nativas, con los 2 errores conocidos de PyAV del sandbox). `main_app.py` no es
importable en el sandbox (no hay PySide6): el enganche se verifico por
inspeccion y por las suites de paridad del driver (300 ciclos bit exactos
frente a la referencia). Pendiente de prueba real en Windows con NVDA cuando
Ruben diga "compila".

## H9 — Auditoria del enganche, pruebas de ganchos VST y estado del resto del port

Auditoria ciclo a ciclo del bucle de mezcla con SRB_NATIVE_CYCLE=1 (que hace
cada efecto del bucle Python cuando el driver esta activo):

- Extraccion de fuentes: la hace Python (colas); el driver recibe los bloques.
- Receptores remotos: jitter, silencios, fundidos y "stopping" los hace el
  driver en C++ (paridad 300 ciclos bit exactos; `_pop_remote_frames` no tiene
  efectos laterales fuera del audio, comprobado por inspeccion).
- Mezclas remota/monitor/servidor por destino: driver en C++.
- Maestra, grabacion, codificadores y salidas fisicas: driver en C++, con
  ganchos VST por destino. Un gancho que falla deja su bloque en cero y run()
  lanza: el ciclo vuelve al bucle Python (nuevas pruebas en
  native_audio/test_cycle_driver.py: gancho aplicado, gancho que lanza, forma
  incorrecta y recuperacion en el ciclo siguiente).
- Avisos de silencio para NVDA: desde el estado del receptor en C++.
- Bus nativo por separado (_nbus): se salta con el driver activo (era trabajo
  doble: sus bloques no se usan en ese modo).
- E/S fisica (captura y salida a dispositivos), codificacion ffmpeg,
  escritura de grabacion en disco y puente VST: siguen en Python/sus
  procesos nativos actuales, por diseno.

Estado del resto del port (encuesta de VST, grabacion y codificadores):
- VST: el procesamiento real ya va en procesos puente nativos (vst_bridge);
  lo que queda en Python (vst_chain) es orquestacion e IPC: ganancia de
  entrada/salida y proteccion de picos ya usan kernels nativos (peak_level,
  vst_output, scale_audio). El host VST2 no entra en el repo publico hasta la
  revision legal.
- Grabacion local: cola y escritor nativos (NativeRecordingQueue,
  NativeRecordingWriter); el resto es apertura de archivo y hilo escritor.
- Codificadores: ffmpeg como proceso aparte, con cola, reconexion, saludo y
  medidor nativos (NativeEncoderQueue, EncoderReconnectLoop,
  encoder_handshake, encoder_meter); el resto es dialogo Qt y gestion.
- Conclusion: en el camino de audio en tiempo real ya no queda DSP pesado en
  Python fuera del bucle; lo pendiente es orquestacion, IPC e interfaz.

## H10 — Grabacion y Bridge: sin port nuevo; el DSP del motor esta completo

Revision del hilo escritor de grabacion y del Bridge para nuevas fases de port:

- Grabacion local: el camino caliente ya es nativo de punta a punta
  (NativeRecordingQueue en el hilo de mezcla, NativeRecordingWriter con
  lotes acotados llamando a sf_writef_float de libsndfile desde C++).
  El hilo escritor en Python itera una vez por lote (~185 ms de audio):
  su coste es despreciable y la rotacion de archivos abre via soundfile,
  inherentemente Python. Portarlo exigiria enlazar libsndfile en la
  biblioteca propia: cambio de build sin ganancia medible. No se hace.
- Bridge de distribucion: Opus ya tiene codificador/decodificador nativos
  (NativeRemoteOpusEncoder/Decoder) y el empaquetado de fotogramas es nativo
  (NativeDistributionFrames). Lo que queda en Python son sockets, TLS, HTTP y
  sesiones: E/S de red, sin DSP. Portarlo es riesgo alto sin ganancia en
  tiempo real. No se hace ahora.

Conclusion: la lista del port del motor (audio remoto, jitter, envio por
destino, monitor, servidor, VST, grabacion, codificadores) esta completa en
el lado DSP. El siguiente paso con valor real es compilar en Windows y
probar el motor de ciclo (encendido por defecto) con NVDA (cuando Ruben
diga "compila"), y despues
decidir si la orquestacion/IPC/interfaz que queda en Python merece fases
propias.

## H11 — Bomba C++ del hilo de mezcla ( Ruben aprobo 1.70.168 y pidio seguir )

Ruben probo la 1.70.168 con NVDA ("aprobado, el programa funciona
correctamente, continua portando a C++"). Siguiente frente: sacar del hilo de
mezcla el Python que queda (extraccion, reparto) con una bomba C++.

- H11a: colas acopladas al driver. Nuevo srb_cyc_attach_queue(h, src, capa,
  cola): si un ciclo no recibe bloque por submit, el driver lee el bloque de
  la cola nativa y rellena con ceros, con la misma semantica que
  main_app._pop_frames. Un submit tiene prioridad ese ciclo. Envoltorio
  NativeCycleDriver.attach_queue. Pruebas: cola vacia (ceros), trozo corto
  (relleno), orden FIFO, prioridad de submit y capas independientes
  (wet/dry_mix).
- Arreglo colateral real: AudioQueue nativa no tenia cerrojo; como ctypes
  suelta el GIL, append (red/reproductor) y read (mezcla) podian correr a la
  vez. Ahora tiene mutex propio (append/read/frames/chunks/drop/trim).
- Aun no enganchado a main_app: el shim H8 sigue usando submit. La bomba
  completa (extraccion + driver + reparto a colas fisicas dentro de C++)
  queda para H11b/H11c.

### H11b — Receptores con cola acoplada

srb_cyc_attach_receiver(h, i, cola): el driver drena la cola nativa del
receptor al empezar cada ciclo (todo lo que haya, como el shim con
drain_frames; el recorte de desbordamiento sigue en submit_audio). Prueba:
dos drivers alimentados por cola acoplada y por receiver_receive con los
mismos trozos irregulares dan salida identica bit a bit durante 45 ciclos.
Aun sin enganchar a main_app.

### H11c — Salidas fisicas acopladas y shim enganchado

srb_cyc_attach_output(h, dest, cola): tras componer el destino, el driver
empuja el bloque a la NativeBusQueue el mismo; srb_cyc_output_drops devuelve
(y reinicia) los descartes por cola llena, que el shim vuelca en
_physical_queue_drops y _output_stats como antes. Prueba: 5 bloques en cola
de 3 sin consumir, entran los 3 ultimos y se cuentan 2 descartes, FIFO.

El shim ya usa todo lo acoplado: en _native_cycle_setup acopla las colas
fisicas nativas; en _native_cycle_step acopla las colas nativas de fuentes
(wet 0, dry 1, delay 2, reverb 3, none 4) y de receptores, con cementerio de
colas reemplazadas (el driver puede seguir apuntando a una hasta el ciclo
siguiente). La extraccion Python solo saca las de reserva (AudioChunkBuffer)
y el reparto fisico no reencola lo que el driver ya entrego. El censo de
fuentes sale de los almacenes, no de los bloques extraidos (las acopladas no
aparecen ahi).

### H11d — Duck dentro del driver

La envolvente de duck (manual y por voz) la calcula el C++ con los bloques
dry de ESTE ciclo, sin pasar por Python: srb_cyc_duck_config fija la config
del ciclo (umbrales, suelos, tiempos, now), srb_cyc_duck_voice marca las
fuentes de voz activas, y dentro de run se mide srb_voice_rms de cada dry y
se avanza la misma maquina de estados srb_duck_control de mixer.cpp. El
resultado es envolvente por muestra si la rampa varia o escalar
min(manual, auto), exactamente como _ducking_envelope; eng_begin recibe el
puntero del borrador y srb_eng_set_duck lo anula cuando toca escalar. La
rampa vive en el driver: srb_cyc_duck_set_state la siembra al crear el
driver y srb_cyc_duck_state la devuelve para sincronizar los campos Python
(por si un ciclo cae al camino Python; ese ciclo iria con duck plano 1.0,
degradacion aceptada y documentada). Pruebas: 40 ciclos con voz + recuperacion
sin voz y 30 ciclos de duck manual, bit a bit contra duck_control de
native_mixer; el estado interno coincide con la referencia a 12 decimales.

Arreglo colateral: el borrador cycle_blocks reservaba para 2 capas por
fuente pero una fuente puede tener bloque en las 5 capas; si se pasaba, la
reubicacion del vector dejaba wet_ptrs colgando. Ahora reserva para kLayers
por fuente mas holgura.

### H11e — Sincronizacion por cambio

El shim pide la misma configuracion cada ciclo (banderas de fuentes, config y
parada de 10 receptores, mezcla del servidor): unas 30 llamadas ctypes por
ciclo que casi nunca cambian nada. Ahora el envoltorio NativeCycleDriver
guarda lo ultimo enviado y solo cruza a C++ cuando el valor cambio
(banderas por fuente, config y stopping por receptor, servidor por
habilitado+fuentes+mascara). Las caches viven por instancia: un driver
reconstruido empieza vacio y sincroniza todo la primera vez. Ademas, la
lectura de estados de silencio previos (10 llamadas por ciclo) solo se hace
cuando hay callback de avisos de silencio registrado. Sin cambio de
comportamiento: la primera llamada siempre cruza y los cambios se envian en
el mismo ciclo que antes. Pruebas nuevas con biblioteca falsa que graba las
llamadas: repeticiones no cruzan, cambios cruzan una vez, caches separadas
por receptor, _server_on se actualiza aunque la llamada se salte.

### H11f — Borradores persistentes en run

Cada ciclo reservaba dos arrays por destino (zeros + copia), uno para el
servidor y el array de orden de monitores. Ahora el envoltorio mantiene un
borrador por destino y solo copia los destinos producidos (el consumidor se
queda la copia; el borrador se sobrescribe el ciclo siguiente), el bloque del
servidor es persistente con copia solo cuando el envio esta activo, y el
array de orden de monitores se reconstruye solo si cambia. Las suites de
paridad (300 y 1500 ciclos contra la cadena Python) dan la misma diferencia
maxima que antes (~2e-7, ruido float32).

## H12 — Bomba nativa (hilo C++ con reloj propio): DISENO, aun sin codigo

Meta: que un hilo C++ de alta prioridad marque el ritmo del bloque
(frames/rate, como BroadcastClock pero sin GIL), ejecute srb_cyc_run y
alimente las colas acopladas; Python solo aporta configuracion (por cambio) y
consume salidas por colas. Nada de esto esta implementado todavia.

### Entradas por ciclo que hoy cruzan desde Python y destino propuesto

- toks_gain, previous_gain, pisador_duck (floats del estado de reproduccion
  de los decks): quedan como parametros por ciclo. Son 3 doubles; calcularlos
  exige estado de los reproductores que seguira en Python.
- duck config (umbrales, suelos, tiempos + now): por ciclo por el "now";
  el resto cambia solo con la config, candidato a setter por cambio + now
  como parametro.
- tok_active, event_active, event_source, mic_open (banderas de estado):
  setter por cambio (cambian con acciones del usuario o al empezar/dejar de
  sonar eventos, no cada bloque).
- auto_mask (destinos automaticos): setter por cambio (cambia con rutas,
  codificadores conectados o grabacion activa).
- transitions (remote_event_envelopes) + now: por ciclo mientras haya
  transicion; el elapsed avanza cada bloque. Ojo: el envio de ceros cuando
  no hay transiciones BORRA envolventes en el driver; con bomba nativa hace
  falta el mismo barrido o un mensaje explicito de "fin de transicion".
- slot_order: ya por cambio (H11f reusa el array).
- Banderas de fuentes, config/parada de receptores, servidor: ya por cambio
  (H11e).

### Consumidores Python de la salida y alimentacion propuesta

- Salidas fisicas: ya acopladas (H11c), las lee su hilo de sonido.
- Grabacion (recorder.write_audio): acoplar una NativeBusQueue al destino
  "recording"; el hilo de la grabadora (ya existe para codificar) la drena.
  Hoy escribe sincronamente en el hilo de mezcla: con cola se desacopla y el
  ciclo no espera al disco.
- Codificadores (enc.send_audio): igual, una cola por destino "encoder:id"
  y el hilo del codificador drena. Quita el envio de red del hilo de mezcla.
- Servidor (out["server"]): el driver ya lo compone; falta
  srb_cyc_attach_server(cola) homologo a attach_output, empujando a
  remote_send_queue (push_latest) sin pasar por el dict.
- Avisos de silencio y estadisticas: un vigilante Python a baja frecuencia
  (1-2 Hz) leyendo receiver_state/output_drops, no por ciclo.
- master: solo lo usa el camino de reserva Python; con bomba nativa no se
  necesita como salida.

### Reglas y riesgos anotados

- Sin llamadas a Python desde el hilo nativo salvo los ganchos VST, que HOY
  se ejecutan dentro de run via ctypes (adquieren el GIL). Con bomba nativa
  seguirian funcionando, pero acoplan el ritmo del hilo a Python; la opcion
  limpia a futuro es procesar VST en los drenajes de cada consumidor.
- La bomba debe compartir el mismo mutex del driver que los setters de
  configuracion (ya existe d->m).
- Apagado ordenado: primero parar la bomba, luego drenar colas, luego
  destruir (como stop() actual).
- Reserva: si la bomba nativa falla al arrancar, se sigue con el bucle
  Python actual sin cambios.
- Windows: el reloj usaria el mismo mecanismo de alta resolucion que
  BroadcastClock; NO verificable en el sandbox (sin Windows ni audio real).

## Fase a — Grabacion y codificadores alimentados por el driver

El driver empuja los bloques de los destinos "recording" y "encoder:<id>" a
NativeBusQueues acopladas (mismo attach_output de las salidas fisicas,
capacidad 8); un hilo de drenaje por destino llama a recorder.write_audio /
enc.send_audio FUERA del hilo de mezcla (mismo patron que los hilos de
salida fisica: get con timeout 0.1 y stop_event). El hilo de mezcla ya no
convierte ni encola para grabacion ni codificadores: solo compone. Si no hay
cola nativa (no Windows) o el destino no existe, todo sigue el camino
sincrono de antes. Los hilos de drenaje sobreviven reconstrucciones del
driver (las colas son persistentes por nombre y se reacoplan en cada setup);
stop() los une y cierra sus colas. Descartes por cola llena cuentan en
_physical_queue_drops; _output_stats solo para nombres que son salidas.
Prueba nueva: destinos KIND_RECORD y KIND_ENCODER con cola acoplada reciben
los bloques en orden via get. Suites completas verdes; el shim, verificado
por inspeccion (main_app no se importa en el sandbox).

### H12-b1 — Maquinaria de la bomba (sin enganchar al shim)

El cuerpo de srb_cyc_run se extrae a cycle_exec(CycParams): mismos
parametros, mismo comportamiento; srb_cyc_run es ahora un envoltorio fino.
Encima, la bomba: srb_cyc_set_params copia la config por valor bajo mutex
(sin punteros vivos), srb_cyc_pump_start lanza un hilo C++ que ejecuta un
ciclo por bloque con sleep_until sobre steady_clock (deriva cero por
acumulacion: se suma el tick al instante previsto), y srb_cyc_pump_stop lo
para. El duck interno toma su "now" del reloj de la bomba (epoca steady,
coherente dentro del driver; ver la nota de diseno sobre la siembra). El
destructor para la bomba el mismo. Salidas: solo las colas acopladas (la
bomba no rellena el dict Python). Ojo conocido (para b2): las envolventes
remotas llegan por set_params solo cuando cambian; a diferencia del modo
directo, no hay barrido de ceros por ciclo, y los fallos de ganchos VST no
tienen todavia via de aviso en modo bomba. Pruebas: bomba alimentando una
cola fisica a ~10 ms por bloque (30-80 bloques en medio segundo, valores
exactos), y cierre con la bomba encendida sin colgar.

### H12-b2-prep — Cola del servidor acoplada y barrido de envolventes

srb_cyc_attach_server(cola): la mezcla del servidor se empuja a una
NativeBusQueue cada ciclo (la misma remote_send_queue de la app), para que el
modo bomba no necesite el dict de salida. Y set_params ahora envia siempre el
array de envolventes (ceros = sin transicion): la bomba barre las
envolventes remotas cada sincronizacion, con la misma semantica que el modo
directo; el aviso de la nota de diseno queda resuelto. Prueba nueva: servidor
acoplado recibe el bloque por get. Suites verdes.

### H12-b2 — Bomba enganchada al shim detras de SRB_NATIVE_PUMP (apagada por defecto)

Con SRB_NATIVE_PUMP=1 y el driver activo, el bucle de mezcla deja de ejecutar
ciclos: la bomba C++ los corre con su reloj y el hilo Python solo sincroniza
(alimentacion compartida _native_cycle_feed — censo, banderas, acoples,
envios de reserva, receptores y servidor por cambio —, duck_config,
set_params con los escalares y envolventes del momento, descartes y avisos de
silencio). La alimentacion se factorizo fuera de _native_cycle_step para
compartirla entre modo directo y bomba, sin cambiar el modo directo.

Guardas: la bomba no arranca si el envio al servidor lleva VST activo (la
mezcla del servidor iria sin VST; se cae al modo directo), si no hay cola
nativa de envio, o si algo falla (un error la marca rota para la sesion y se
sigue en modo directo; al salir del modo bomba se resetea la retencion de
voz del duck, cuya epoca es la del reloj de la bomba). Un driver
reconstruido rearranca la bomba el mismo; al destruir el driver viejo, su
bomba se para antes de borrar nada, asi que el cementerio de colas sigue
siendo seguro. stop() para la bomba. El barrido de envolventes quedo
resuelto en b2-prep (set_params siempre envia el array). Limitacion conocida:
los fallos de ganchos VST dentro de la bomba no avisan (el gancho traga la
excepcion como siempre, pero nadie lee la bandera en modo bomba).

Sin verificar en Windows, NVDA ni audio real: el shim esta verificado por
inspeccion y ast.parse; la maquinaria, por las pruebas nativas.

## Fase c1: reenvio bus -> reproduccion nativo
srb_pipe_create/take_overflow/destroy (mixer.cpp): un hilo C++ mueve bloques de una NativeBusQueue a una NativePlaybackQueue, con el mismo comportamiento que put_nowait (descarta y cuenta overflow si no cabe). Quita el ultimo Python por bloque del camino de salida: antes el bucle fisico leia de la cola de bus y empujaba a la cola de reproduccion; ahora puede hacerlo el hilo C++ (el cableado en main_app.py queda para el siguiente paso). Prestamo de handles: cerrar el pipe antes que las colas. Probado: orden de bloques, descarte+overflow con cola llena, destroy sin cuelgue con take bloqueado, rechazo de objetos ajenos (4 pruebas nuevas).

## Fase c2: cableado del pipe en main_app.py
Detras de SRB_NATIVE_DEVICE (apagado por defecto): al abrir el stream de una salida fisica con cola nativa y cola de bus nativa, _output crea un NativePipe (guardado en self._output_pipes) y el bucle fisico pasa a modo vigilancia (llama _output(name, None) cada 0.1 s para reconfigurar el dispositivo, sin tocar bloques). El bloque en curso se empuja antes de crear el pipe para conservar el orden. En reconfiguracion/cierre el pipe se cierra ANTES de soltar la cola de reproduccion (el pipe toma prestados los handles). Si la creacion falla, la salida sigue con el bucle Python (sentinela None, sin reintentos por bloque). El overflow del pipe se suma a _output_stats[name]['overflow']. Verificado con ast.parse (main_app.py no importable sin PySide6); el comportamiento numerico del pipe esta cubierto por test_pipe.py.

## Fase c3 + panorama de la fase d (VST)
Investigacion de la cadena de entrada por bloque (RealtimeHardwarePassThrough._process_worker): TODAS las matematicas por muestra ya son nativas: ganancia de entrada (input_stereo_gain), puerta de ruido (process_noise_gate), chorus y flanger (modulated_delay_ring), retardo (stereo_delay_into), reverb (process_reverb), remuestreo (resample_stereo), entrega al bus (nbus.submit / NativeAudioQueue). Lo que queda en Python es pegamento a nivel de bloque (setattr de sample_rate, despacho de la cadena, dict de variantes): microsegundos, no critico. La E/S de dispositivo (fase c) queda completa a nivel de muestra: captura y reproduccion ya usan callbacks C directos a PortAudio y el reenvio bus->reproduccion tiene pipe nativo (c1/c2, detras de SRB_NATIVE_DEVICE).

Fase d (VST): el hospedaje YA es un proceso C++ aparte (vst_host/main.cpp, host JUCE con VST3 y VST2 redeclarado a mano, protocolo binario VPR1 por tuberias; vst_bridge.py solo empaqueta cabeceras por bloque, sin tocar muestras). Hospedar dentro de libsrb_audio (en proceso) eliminaria la IPC pero: (1) exige JUCE en la build del motor (cambio de workflow, sesion web de Ruben); (2) VST2 pendiente de revision legal y el repo es publico; (3) el puente aísla los fallos de los plugins del motor, ventaja real. Recomendacion: mantener el puente; no portar VST en proceso ahora.

Lo que queda del motor: (1) opcional, pegamento de entrada en C++ (bajo impacto); (2) fase e, retirada de fallbacks Python, BLOQUEADA hasta que las rutas nativas esten probadas en Windows por Ruben (SRB_NATIVE_PUMP y SRB_NATIVE_DEVICE estan apagadas por defecto y nunca han corrido en hardware real); (3) candidato util antes de e: un modo de autocomprobacion que pase bloques sinteticos por la cadena nativa completa (driver+bomba+pipe+efectos) y la compare con la cadena Python, para que las pruebas de Ruben en Windows den una prueba numerica sin depender del oido.

## Autocomprobacion del motor (native_selfcheck.py)
Argumento --selfcheck en el arranque (antes variable SRB_NATIVE_SELFCHECK; se cambio porque una variable de entorno podia heredarse entre procesos y mostrar el diagnostico en arranques normales): la app corre native_selfcheck.run() en segundo plano, escribe DATA_DIR/autocomprobacion_motor.txt y anuncia el resultado por voz + cuadro de dialogo accesible. Secciones: S1 biblioteca y simbolos (bomba/pipe), S2 mezcla del driver contra mezcla NumPy esperada (50 ciclos), S3 ducking interno contra duck_control (40 ciclos), S4 colas acopladas + pipe (20 bloques, orden y contenido bit a bit), S5 bomba nativa (30 bloques, conteo, orden, contenido y parada limpia). En el sandbox: todo correcto, diferencias 0.00e+00, bomba 0.33 s para 30 bloques (~0.32 teoricos). Activacion para la prueba de Ruben: un .bat que lanza el exe con --selfcheck. native_selfcheck va en hiddenimports del spec de PyInstaller.

## Nativo por defecto (fase e, primer paso acotado)
Ruben (5 dic, ~9:21): "sin respaldos... quiero que funcione nativamente el motor C++". Cambios: SRB_NATIVE_PUMP y SRB_NATIVE_DEVICE pasan a encendidos por defecto (=0 los apaga en emergencia). Si libsrb_audio no carga o el driver no abre, la app AVISA FUERTE al arrancar (voz + cuadro critico) en vez de degradar en silencio; el respaldo Python sigue corriendo debajo para no dejar la emisora en silencio. NO se borran aun los respaldos Python: ver el informe a main de 5 dic ~9:25 (el bucle de mezcla Python tambien ORQUESTA al driver -censo y envios-, asi que borrarlo no es un respaldo sino una portacion aparte; los fallbacks NumPy de efectos son la referencia de las pruebas de paridad).

## Backlog: comportamiento corregido respecto al original

- Eventos bloqueados por un evento con prioridad (Rubén, 6 dic 12:56): en la app actual
  (main_app.py, `_check_event_lock`, cola `_blocked_events`), al terminar el bloqueo se
  anuncia "Evento desbloqueado" y los eventos que quedaron bloqueados se ejecutan
  (el primero directo, el resto a la cola de pendientes). Rubén lo considera un fallo.
  Regla para el motor C++: al terminar el bloqueo, los eventos bloqueados NO se
  ejecutan; se descartan y se anuncian como descartados ("Evento X descartado por
  bloqueo"). Los eventos que vencen mientras dura el bloqueo no se guardan en ninguna
  cola. Pendiente de implementar cuando el shell ejecute eventos (hoy solo calcula
  cuáles vencen: srb_events_due); no afecta a nada publicado.
