# Validación aislada: posiciones del Planificador

No usar el perfil al aire, sus encoders ni su recepción remota. Mantener intacta la versión instalada. La prueba automatizada puede correrse desde una copia de código en Windows sin publicar nada:

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p "test_planner_positions.py" -v
python -m unittest discover -s tests -p "test_event_priority_dispatch.py" -v
python -m unittest native_audio.test_scheduler_position_dialog -v
```

Estas pruebas comprueban el orden de tabulación, las flechas y el nombre y la descripción que Qt expone para el control. No comprueban lo que anuncia NVDA en Windows.

## Con NVDA real

1. Con NVDA en una sesión de escritorio Windows y un perfil vacío, crear tres eventos normales habilitados el mismo día, a la misma hora, minuto y segundo. Usar WAV locales distinguibles. Editar solo uno cada vez. En Gestionar horarios, comprobar por Tab y Mayús+Tab que se llega al control y se sale de él. Verificar que NVDA lee el nombre, el valor automático y el valor numérico.
2. Reservar 1 y 2 en dos eventos, después solicitar 1 en el tercero. Escuchar el aviso de que se guardará 3 y la confirmación. Aceptar ambos diálogos y guardar el evento. Cerrar y abrir la aplicación; comprobar que 1, 2 y 3 se conservan y nadie fue desplazado. Cambiar la edición de una posición y cancelar para probar que no cambia.
3. Asegurarse de que una Baja con posición 1 entra antes de una Alta del mismo segundo. Confirmar el orden por los WAV y el registro. Incluir otro evento a un segundo distinto y un pase inmediato en pruebas separadas; deben conservar sus reglas. En días con grupos distintos y al editar un inmediato o superpuesto, la posición no debe estar disponible.
4. Para la versión empaquetada, repetir en un perfil de prueba tras actualizar desde la 532 y comprobar que el instalador anterior permite volver. No conectar el laboratorio a la emisión ni anunciar prueba en aire. Guardar por separado resultados Windows, resultados NVDA y cualquier prueba de audio real.
