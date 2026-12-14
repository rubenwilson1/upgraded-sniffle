# Prueba wxWidgets: editor de eventos

wxWidgets es el toolkit acordado para la nueva interfaz C++ de Broadcaster
(recomendación de Jesús Loncón del 10-12-2026, confirmada por Rubén el
12-12-2026). Este editor de eventos es la primera pieza de esa interfaz.
No sustituye a la aplicación actual (Python) ni al prototipo Qt, que queda
solo como referencia sin seguir ampliándose.

## Criterio de aceptación

Que el editor de eventos se pueda usar completo con teclado y NVDA en
Windows: abrir, moverse con Tab entre campos, usar los mnemónicos
(Alt+letra), cambiar combos y casillas, y guardar. No es una comparativa
entre toolkits: wxWidgets ya está decidido para la interfaz nueva y este
pase es la condición para dar la pieza por buena. wxWidgets usa los
controles nativos de Windows, así que la accesibilidad depende del propio
control y de la etiqueta `wxStaticText` asociada, sin capas extra.

Campos incluidos: nombre, categoría, acción, parámetro, descarga de
podcast (solo habilitada con la acción RSS), tipo Normal/Superpuesto,
activado, inmediato, prioridad (Alta/Baja) y grabación. Regla ya acordada
respetada: al marcar «Inmediato» la prioridad se oculta; los inmediatos no
llevan prioridad.

Fuera de alcance: varias reglas horarias, días concretos, bloqueo, tonos de conexión, fechas puntuales
y el resto de campos avanzados del editor completo.

## Cómo construirla

En Windows usa wxWidgets de vcpkg; en Linux se ha probado con wxGTK 3.0.5. Se construye por separado de Broadcaster.

- Windows: instalar wxWidgets (paquete oficial o `vcpkg install wxwidgets:x64-windows-static`) y compilar `gui_wx/CMakeLists.txt`.
- `srb_wx_event_editor --selftest` genera
  `srb_wx_event_editor_selftest.txt` con el estado de cada campo y sale
  con código 0, para verificación sin pantalla.
- Sin argumentos abre el diálogo de alta para la prueba manual con NVDA.

## Qué falta para darla por buena

1. Compilación en Windows y pase real con NVDA (criterio de aceptación).
2. Estimar pantalla por pantalla qué piezas siguen tras el editor.

El ensayo aislado añade una sola hora de prueba válida todos los días. Guardar escribe un archivo temporal, lo vuelve a abrir y pregunta al planificador C++ si vence a la hora guardada. No intenta ejecutar la acción. Cancelar sale y el archivo temporal se elimina. No lee perfiles de emisión ni toca la instalación. `--roundtrip-test` comprueba alta, cambio de hora, reapertura, cancelación y evento desactivado; no sustituye la prueba con NVDA.
