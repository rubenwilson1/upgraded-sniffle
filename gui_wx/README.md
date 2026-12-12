# Prueba wxWidgets: editor de eventos

Prueba de concepto pedida el 10-12-2026 tras la recomendación de Jesús
Loncón de usar wxWidgets para la interfaz en C++ de Broadcaster. No
sustituye a la aplicación actual (Python) ni al prototipo Qt, que queda
como referencia sin seguir ampliándose.

## Qué prueba

Que el editor de eventos se puede usar completo con teclado y NVDA en
Windows: abrir, moverse con Tab entre campos, usar los mnemónicos
(Alt+letra), cambiar combos y casillas, y guardar. wxWidgets usa los
controles nativos de Windows, así que la accesibilidad depende del propio
control y de la etiqueta `wxStaticText` asociada, sin capas extra.

Campos incluidos: nombre, categoría, acción, parámetro, descarga de
podcast (solo habilitada con la acción RSS), tipo Normal/Superpuesto,
activado, inmediato, prioridad (Alta/Baja) y grabación. Regla ya acordada
respetada: al marcar «Inmediato» la prioridad se oculta; los inmediatos no
llevan prioridad.

Fuera de alcance: horarios, bloqueo, tonos de conexión, fechas puntuales
y el resto de campos avanzados del editor completo.

## Cómo construirla

Requiere wxWidgets 3.2 o superior. Si no está, CMake omite la prueba sin
romper nada más.

- Windows: instalar wxWidgets (paquete oficial o `vcpkg install
  wxwidgets`) y compilar `gui_wx/CMakeLists.txt`.
- `srb_wx_event_editor --selftest` genera
  `srb_wx_event_editor_selftest.txt` con el estado de cada campo y sale
  con código 0, para verificación sin pantalla.
- Sin argumentos abre el diálogo de alta para la prueba manual con NVDA.

## Qué falta para decidir

1. Compilación en Windows y pase real con NVDA (esta prueba existe para
   eso; el sandbox no tiene wxWidgets instalado, así que el código está
   escrito pero no compilado aquí).
2. Comparación con el mismo flujo en el prototipo Qt.
3. Si pasa, estimar pantalla por pantalla qué más haría falta portar.
