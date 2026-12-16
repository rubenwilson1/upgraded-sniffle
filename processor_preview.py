"""Preview only. WAV-only preview; no audio devices, encoder or programme routes."""
import argparse
import json
from pathlib import Path
import tempfile
import sys
import wave

from processor_preview_engine import render

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QMessageBox,
    QCheckBox, QSlider, QDoubleSpinBox, QVBoxLayout, QWidget)

TITLE = 'Servicios de Radio Procesor'
# Starting point for the isolated preview. No user-selectable sound families.
# Keep the previous preview's first sound unchanged until factory tuning is agreed.
PREVIEW_START = {'shape': 'Dance', 'bands': (3, 2, 1.5, 2), 'gain': 0, 'protect': True}

CEILING_DEFAULT = -0.5
CEILING_MIN, CEILING_MAX = -3.0, 0.0


def _read_extensions(store):
    try:
        value = json.loads(Path(store).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def read_ceiling(store):
    value = _read_extensions(store).get('ceiling_db', CEILING_DEFAULT)
    if type(value) not in (int, float) or not CEILING_MIN <= value <= CEILING_MAX:
        return CEILING_DEFAULT
    return float(value)


def write_ceiling(store, value, extended_gain=None):
    if type(value) not in (int, float) or not CEILING_MIN <= value <= CEILING_MAX:
        raise ValueError('El techo de protección debe estar entre -3,0 y 0,0 dB.')
    data = {'ceiling_db': float(value)}
    if extended_gain is not None:
        data['extended_gain_db'] = extended_gain
    payload = json.dumps(data).encode('utf-8')
    stream = QSaveFile(str(store))
    if (not stream.open(QIODevice.OpenModeFlag.WriteOnly)
            or stream.write(payload) != len(payload) or not stream.commit()):
        raise OSError('No se guardaron los ajustes ampliados del Procesor.')


def read_output_settings(store, extensions):
    settings = read_settings(store)
    aux = _read_extensions(extensions)
    gain = aux.get('extended_gain_db')
    if (type(gain) in (int, float) and 24 < abs(gain) <= 36
            and settings['gain'] == (-24 if gain < 0 else 24)):
        settings['gain'] = gain
    value = aux.get('ceiling_db', CEILING_DEFAULT)
    settings['ceiling_db'] = value if type(value) in (int, float) and CEILING_MIN <= value <= CEILING_MAX else CEILING_DEFAULT
    return settings


def read_settings(store):
    try:
        saved = json.loads(store.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return dict(PREVIEW_START)
    if (not isinstance(saved, dict) or set(saved) != {'bands', 'gain', 'protect'}
            or not isinstance(saved['bands'], list) or len(saved['bands']) != 4
            or not all(type(x) in (int, float) and -12 <= x <= 12 for x in saved['bands'])
            or not (type(saved['gain']) in (int, float) and -36 <= saved['gain'] <= 36)
            or type(saved['protect']) is not bool):
        raise ValueError('Los ajustes de Procesor no son válidos.')
    return {**saved, 'shape': PREVIEW_START['shape']}


class ProcessorDialog(QDialog):
    def __init__(self, store, library=None, *, parent=None, preview_enabled=None, on_preview_toggle=None,
                 master_enabled=None, on_master_toggle=None, on_live_change=None, ceiling_store=None,
                 initial_settings=None):
        super().__init__(parent)
        self.store = store
        self.library = library
        self.ceiling_store = Path(ceiling_store) if ceiling_store is not None else None
        self.on_live_change = on_live_change
        self.setWindowTitle(TITLE)
        self.setAccessibleName(TITLE)
        layout = QVBoxLayout(self)
        heading = QLabel(TITLE)
        emphasis = heading.font()
        emphasis.setBold(True)
        emphasis.setPointSize(emphasis.pointSize() + 3)
        heading.setFont(emphasis)
        layout.addWidget(heading)
        intro = QLabel('Una sola configuración. No cambia la emisión ni reproduce audio por sí sola.' if preview_enabled is None else 'Una sola configuración. Se aplica en cada salida donde actives su casilla de Servicios de Radio Procesor; la preescucha independiente tiene su casilla abajo. Los cambios se oyen al momento; guarda los ajustes para conservarlos.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        if master_enabled is not None:
            self.master_toggle = QCheckBox('&Activar Servicios de Radio Procesor')
            self.master_toggle.setAccessibleName('Activar Servicios de Radio Procesor')
            self.master_toggle.setAccessibleDescription('Interruptor general. Al desactivarlo, el audio pasa limpio en todas las salidas aunque sus casillas estén marcadas.')
            self.master_toggle.setChecked(master_enabled)
            if on_master_toggle is not None:
                self.master_toggle.toggled.connect(on_master_toggle)
            layout.addWidget(self.master_toggle)
        settings = QGroupBox('Ajustes de sonido')
        settings.setEnabled(master_enabled is not False)
        if master_enabled is not None:
            self.master_toggle.toggled.connect(settings.setEnabled)
        form = QFormLayout(settings)
        self.rows = []
        for label, bound in [('Graves', 24), ('Cuerpo', 24), ('Medios', 24),
                             ('Agudos', 24), ('Ganancia de salida', 72)]:
            # Values in half-decibel steps. The spin box gives exact value + unit by keyboard.
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(-bound, bound)
            slider.setAccessibleName(label + ', barra')
            slider.setAccessibleDescription('Cada paso corresponde a medio decibelio; el campo siguiente muestra el valor exacto.')
            value = QDoubleSpinBox()
            value.setRange(-bound/2, bound/2)
            value.setSingleStep(.5)
            value.setDecimals(1)
            value.setSuffix(' dB')
            value.setAccessibleName(label + ', valor en decibelios')
            slider.valueChanged.connect(lambda n, target=value: target.setValue(n/2))
            value.valueChanged.connect(lambda n, target=slider: target.setValue(round(2*n)))
            value.valueChanged.connect(lambda _n: self._live_change())
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.addWidget(slider, 1)
            row_layout.addWidget(value)
            form.addRow(label, row)
            self.rows.append((slider, value))
        self.protect = QCheckBox('&Protección de picos')
        self.protect.setAccessibleName('Protección de picos')
        self.protect.toggled.connect(lambda _checked: self._live_change())
        form.addRow(self.protect)
        self.ceiling = QDoubleSpinBox()
        self.ceiling.setRange(CEILING_MIN, CEILING_MAX)
        self.ceiling.setSingleStep(.1)
        self.ceiling.setDecimals(1)
        self.ceiling.setSuffix(' dB')
        self.ceiling.setValue(read_ceiling(self.ceiling_store) if self.ceiling_store is not None else CEILING_DEFAULT)
        self.ceiling.setAccessibleName('Techo de la protección de picos, en decibelios')
        self.ceiling.setAccessibleDescription('Lo más alto que deja pasar la protección. 0 es el máximo digital; valores más bajos suenan más controlados.')
        self.ceiling.valueChanged.connect(lambda _n: self._live_change())
        self.ceiling.setEnabled(self.protect.isChecked())
        self.protect.toggled.connect(self.ceiling.setEnabled)
        form.addRow('Techo de protección', self.ceiling)
        warning = QLabel('Sin protección, un nivel demasiado alto puede saturar la salida.')
        warning.setWordWrap(True)
        form.addRow(warning)
        layout.addWidget(settings)
        if preview_enabled is not None:
            self.preview_toggle = QCheckBox('Aplicar Servicios de Radio Procesor a la &preescucha independiente')
            self.preview_toggle.setAccessibleName('Aplicar Servicios de Radio Procesor a la preescucha independiente')
            self.preview_toggle.setChecked(preview_enabled)
            self.preview_toggle.toggled.connect(on_preview_toggle)
            layout.addWidget(self.preview_toggle)

        self.status = QLabel('')
        self.status.setAccessibleName('Estado de la configuración')
        layout.addWidget(self.status)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
        self.save_button = close.button(QDialogButtonBox.StandardButton.Save)
        self.save_button.setText('&Guardar ajustes')
        self.save_button.clicked.connect(self.save_current)
        close.button(QDialogButtonBox.StandardButton.Close).setText('&Cerrar')
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self._loading = True
        self.load(initial_settings)
        self._loading = False
        self.rows[0][1].setFocus()
        self.resize(660, 440)

    def load(self, initial_settings=None):
        try:
            data = initial_settings if initial_settings is not None else (
                read_output_settings(self.store, self.ceiling_store)
                if self.ceiling_store is not None else read_settings(self.store))
        except (OSError, ValueError):
            data = PREVIEW_START
            self.status.setText('No se pudieron leer los ajustes de prueba. Se muestran los valores iniciales.')
        for (_, ctrl), value in zip(self.rows, [*data['bands'], data['gain']]):
            ctrl.setValue(value)
        self.protect.setChecked(data['protect'])
        self.ceiling.setValue(data.get('ceiling_db', CEILING_DEFAULT))

    def settings(self):
        values = [ctrl.value() for _, ctrl in self.rows]
        return {'shape': PREVIEW_START['shape'], 'bands': values[:-1], 'gain': values[-1],
                'protect': self.protect.isChecked(), 'ceiling_db': float(self.ceiling.value())}

    def _live_change(self):
        if self.on_live_change is not None and not self._loading:
            self.on_live_change(self.settings())

    def save_current(self):
        stream = QSaveFile(str(self.store))
        data = self.settings()
        del data['shape']
        ceiling = data.pop('ceiling_db')
        extended_gain = None
        if self.ceiling_store is not None and abs(data['gain']) > 24:
            # Keep the entire legacy config readable by 503-dev on rollback.
            extended_gain = data['gain']
            data['gain'] = -24 if extended_gain < 0 else 24
        payload = json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8')
        if (not stream.open(QIODevice.OpenModeFlag.WriteOnly)
                or stream.write(payload) != len(payload) or not stream.commit()):
            QMessageBox.warning(self, 'No se ha guardado', 'No se pudieron guardar los ajustes de prueba.')
            return
        if self.ceiling_store is not None:
            try:
                write_ceiling(self.ceiling_store, ceiling, extended_gain)
            except (OSError, ValueError):
                QMessageBox.warning(self, 'No se ha guardado', 'No se pudo guardar el techo de protección.')
                return
        self.status.setText('Ajustes de prueba guardados.')

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    bundled = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
    library = 'multiband.dll' if sys.platform == 'win32' else 'libmultiband.so'
    p.add_argument('--library', type=Path, default=bundled / library)
    p.add_argument('--input', type=Path)
    p.add_argument('--output', type=Path)
    a = p.parse_args(argv)
    if (a.input is None) != (a.output is None):
        p.error('--input and --output are both required for a command-line render')
    if a.input is not None:
        try:
            clips = render(a.library, a.input, a.output, PREVIEW_START)
        except FileExistsError:
            p.exit(1, 'No se ha guardado: el archivo de destino ya existe. Elige un nombre nuevo.\n')
        except (OSError, ValueError, wave.Error, AttributeError, RuntimeError) as exc:
            p.exit(1, 'No se ha podido procesar el WAV: ' + str(exc) + '\n')
        print('Muestras recortadas:', clips)
        return 0
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory(prefix='procesor-preview-') as tmp:
        dialog = ProcessorDialog(Path(tmp) / 'ajustes.json', a.library)
        dialog.exec()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
