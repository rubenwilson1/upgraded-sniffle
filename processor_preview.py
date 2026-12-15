"""Preview only. WAV-only preview; no audio devices, encoder or programme routes."""
import argparse
import json
from pathlib import Path
import tempfile
import sys
import wave

from processor_preview_engine import render

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QCheckBox, QSlider, QDoubleSpinBox, QVBoxLayout, QWidget)

TITLE = 'Servicios de Radio Procesor'
# Starting point for the isolated preview. No user-selectable sound families.
# Keep the previous preview's first sound unchanged until factory tuning is agreed.
PREVIEW_START = {'shape': 'Dance', 'bands': (3, 2, 1.5, 2), 'gain': 0, 'protect': True}


def read_settings(store):
    try:
        saved = json.loads(store.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return dict(PREVIEW_START)
    if (not isinstance(saved, dict) or set(saved) != {'bands', 'gain', 'protect'}
            or not isinstance(saved['bands'], list) or len(saved['bands']) != 4
            or not all(type(x) in (int, float) and -12 <= x <= 12 for x in saved['bands'])
            or not (type(saved['gain']) in (int, float) and -24 <= saved['gain'] <= 24)
            or type(saved['protect']) is not bool):
        raise ValueError('Los ajustes de Procesor no son válidos.')
    return {**saved, 'shape': PREVIEW_START['shape']}


class ProcessorDialog(QDialog):
    def __init__(self, store, library=None, *, parent=None, preview_enabled=None, on_preview_toggle=None):
        super().__init__(parent)
        self.store = store
        self.library = library
        self.setWindowTitle(TITLE)
        self.setAccessibleName(TITLE)
        layout = QVBoxLayout(self)
        heading = QLabel(TITLE)
        emphasis = heading.font()
        emphasis.setBold(True)
        emphasis.setPointSize(emphasis.pointSize() + 3)
        heading.setFont(emphasis)
        layout.addWidget(heading)
        intro = QLabel('Prueba con archivos WAV. No cambia la emisión ni reproduce audio por sí sola.' if preview_enabled is None else 'Una sola configuración. Se aplica en cada salida donde actives su casilla de Servicios de Radio Procesor; la preescucha independiente tiene su casilla abajo. Guarda los cambios para la siguiente preescucha.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        settings = QGroupBox('Ajustes de sonido')
        form = QFormLayout(settings)
        self.rows = []
        for label, bound in [('Graves', 24), ('Cuerpo', 24), ('Medios', 24),
                             ('Agudos', 24), ('Ganancia de salida', 48)]:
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
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.addWidget(slider, 1)
            row_layout.addWidget(value)
            form.addRow(label, row)
            self.rows.append((slider, value))
        self.protect = QCheckBox('&Protección de picos')
        self.protect.setAccessibleName('Protección de picos')
        form.addRow(self.protect)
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

        if library is not None:
            export = QPushButton('Procesar archivo &WAV…')
            export.clicked.connect(self.export_file)
            layout.addWidget(export)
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
        self.load()
        self.rows[0][1].setFocus()
        self.resize(660, 440)

    def load(self):
        try:
            data = read_settings(self.store)
        except (OSError, ValueError):
            data = PREVIEW_START
            self.status.setText('No se pudieron leer los ajustes de prueba. Se muestran los valores iniciales.')
        for (_, ctrl), value in zip(self.rows, [*data['bands'], data['gain']]):
            ctrl.setValue(value)
        self.protect.setChecked(data['protect'])

    def settings(self):
        values = [ctrl.value() for _, ctrl in self.rows]
        return {'shape': PREVIEW_START['shape'], 'bands': values[:-1], 'gain': values[-1], 'protect': self.protect.isChecked()}

    def save_current(self):
        stream = QSaveFile(str(self.store))
        data = self.settings()
        del data['shape']
        payload = json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8')
        if (not stream.open(QIODevice.OpenModeFlag.WriteOnly)
                or stream.write(payload) != len(payload) or not stream.commit()):
            QMessageBox.warning(self, 'No se ha guardado', 'No se pudieron guardar los ajustes de prueba.')
            return
        self.status.setText('Ajustes de prueba guardados.')

    def export_file(self):
        source, _ = QFileDialog.getOpenFileName(self, 'Elegir archivo de entrada', '', 'Archivos WAV (*.wav)')
        if not source:
            return
        target, _ = QFileDialog.getSaveFileName(self, 'Guardar una copia procesada',
            str(Path(source).with_name(Path(source).stem + '-procesado.wav')), 'Archivos WAV (*.wav)')
        if not target:
            return
        try:
            clips = render(self.library, source, target, self.settings())
        except FileExistsError:
            QMessageBox.warning(self, 'No se ha guardado', 'El archivo de destino ya existe. Elige un nombre nuevo.')
        except (FileNotFoundError, OSError, ValueError, wave.Error, AttributeError, RuntimeError) as exc:
            QMessageBox.warning(self, 'No se ha guardado', 'No se pudo procesar el archivo. ' + str(exc))
        else:
            status = 'Copia procesada guardada. El archivo de entrada no ha cambiado.'
            if clips:
                status += f' Se recortaron {clips} muestras por superar el rango PCM.'
            self.status.setText(status)
            QMessageBox.information(self, 'Copia guardada', status)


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
