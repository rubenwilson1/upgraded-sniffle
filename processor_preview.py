"""Preview only. WAV-only preview; no audio devices, encoder or programme routes."""
import argparse
import json
from pathlib import Path
import tempfile
import sys
import wave

from processor_equalizer_ui import EqualizerPage, equalizer_path, read_equalizer
from processor_preview_engine import (compression_settings, DEFAULT_COMPRESSION,
                                      RATIO_RANGE, THRESHOLD_RANGE_DBFS, render)

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QMessageBox,
    QCheckBox, QSlider, QDoubleSpinBox, QGridLayout, QVBoxLayout, QWidget)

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


def write_ceiling(store, value, extended_gain=None, *, compressor=None, compressor_enabled=True):
    if type(value) not in (int, float) or not CEILING_MIN <= value <= CEILING_MAX:
        raise ValueError('El techo de protección debe estar entre -3,0 y 0,0 dB.')
    data = {'ceiling_db': float(value)}
    if extended_gain is not None:
        data['extended_gain_db'] = extended_gain
    dynamics = compression_settings(compressor)
    if dynamics != DEFAULT_COMPRESSION:
        data['compressor'] = dynamics
    if compressor_enabled is False:
        data['compressor_enabled'] = False
    _write_extensions(store, data)


def _write_extensions(store, data):
    payload = json.dumps(data).encode('utf-8')
    stream = QSaveFile(str(store))
    if (not stream.open(QIODevice.OpenModeFlag.WriteOnly)
            or stream.write(payload) != len(payload) or not stream.commit()):
        raise OSError('No se guardaron los ajustes ampliados del Procesor.')


def write_compression(store, values, enabled=True):
    # Save only the compressor's settings. Do not commit unsaved gain/realce
    # from the neighbouring tab or discard a damaged file silently.
    try:
        data = json.loads(Path(store).read_text(encoding='utf-8'))
    except FileNotFoundError:
        data = {}
    if not isinstance(data, dict):
        raise ValueError('El archivo de ajustes ampliados del Procesor no es válido.')
    canonical = compression_settings(values)
    if canonical != values:
        raise ValueError('Los ajustes del compresor multibanda no son válidos.')
    data['compressor'] = canonical
    if enabled is False:
        data['compressor_enabled'] = False
    else:
        data.pop('compressor_enabled', None)
    _write_extensions(store, data)


def read_output_settings(store, extensions):
    settings = read_settings(store)
    aux = _read_extensions(extensions)
    gain = aux.get('extended_gain_db')
    if (type(gain) in (int, float) and 24 < abs(gain) <= 36
            and settings['gain'] == (-24 if gain < 0 else 24)):
        settings['gain'] = gain
    value = aux.get('ceiling_db', CEILING_DEFAULT)
    settings['ceiling_db'] = value if type(value) in (int, float) and CEILING_MIN <= value <= CEILING_MAX else CEILING_DEFAULT
    settings['compressor'] = compression_settings(aux.get('compressor'))
    settings['compressor_enabled'] = aux.get('compressor_enabled') is not False
    eq_enabled, eq_bands = read_equalizer(equalizer_path(extensions))
    if eq_enabled:
        settings['equalizer'] = eq_bands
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


BAND_NAMES = ('Graves', 'Cuerpo', 'Medios', 'Agudos')


class MultibandPage(QWidget):
    def __init__(self, changed, parent=None):
        super().__init__(parent)
        self.setAccessibleName('Compresor multibanda')
        layout = QVBoxLayout(self)
        explanation = QLabel('El umbral indica a partir de qué nivel comprime cada banda. '
                             'La relación 1:1 no comprime. El realce está en Ecualizador. '
                             'Los cambios válidos se guardan automáticamente.')
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        self.enable = QCheckBox('&Activar el compresor multibanda')
        self.enable.setAccessibleName('Activar el compresor multibanda')
        self.enable.setAccessibleDescription('Desmarcada, el compresor no actúa y se conservan los umbrales y relaciones. El cambio se guarda al momento.')
        self.enable.setChecked(True)
        self.enable.toggled.connect(lambda _checked: changed())
        layout.addWidget(self.enable)
        fields = QGridLayout()
        fields.addWidget(QLabel('Banda'), 0, 0)
        fields.addWidget(QLabel('Umbral'), 0, 1)
        fields.addWidget(QLabel('Relación'), 0, 2)
        self.bands = []
        for row, band in enumerate(BAND_NAMES, start=1):
            fields.addWidget(QLabel(band), row, 0)
            threshold = QDoubleSpinBox()
            threshold.setRange(*THRESHOLD_RANGE_DBFS)
            threshold.setDecimals(1)
            threshold.setSingleStep(.5)
            threshold.setSuffix(' dBFS')
            threshold.setAccessibleName(f'{band}, umbral de compresión en dBFS')
            ratio = QDoubleSpinBox()
            ratio.setRange(*RATIO_RANGE)
            ratio.setDecimals(1)
            ratio.setSingleStep(.1)
            ratio.setSuffix(':1')
            ratio.setAccessibleName(f'{band}, relación de compresión')
            for col, control in enumerate((threshold, ratio), start=1):
                # Ignore partial text while the user is typing a number.
                control.setKeyboardTracking(False)
                control.valueChanged.connect(lambda _value: changed())
                fields.addWidget(control, row, col)
            self.bands.append((threshold, ratio))
        layout.addLayout(fields)
        self.status = QLabel('Guardado automático')
        self.status.setWordWrap(True)
        self.status.setAccessibleName('Estado del guardado del compresor multibanda')
        layout.addWidget(self.status)
        layout.addStretch()

    def values(self):
        return tuple((threshold.value(), ratio.value()) for threshold, ratio in self.bands)

    def is_enabled(self):
        return self.enable.isChecked()

    def load(self, values, enabled=True):
        self.enable.setChecked(enabled is not False)
        for (threshold, ratio), (threshold_db, ratio_value) in zip(self.bands, compression_settings(values)):
            threshold.setValue(threshold_db)
            ratio.setValue(ratio_value)


class ProcessorDialog(QDialog):
    def __init__(self, store, library=None, *, parent=None, preview_enabled=None, on_preview_toggle=None,
                 master_enabled=None, on_master_toggle=None, on_live_change=None, ceiling_store=None,
                 initial_settings=None, sample_rate=44100, embedded=False):
        super().__init__(parent)
        self.store = store
        self.library = library
        self.ceiling_store = Path(ceiling_store) if ceiling_store is not None else None
        self._compression_store = self.ceiling_store or Path(store).with_name(Path(store).stem + '-compresion.json')
        self.on_live_change = on_live_change
        self.setWindowTitle(TITLE)
        self.setAccessibleName(TITLE)
        layout = QVBoxLayout(self)
        heading = QLabel("Ecualizador")
        emphasis = heading.font()
        emphasis.setBold(True)
        emphasis.setPointSize(emphasis.pointSize() + 3)
        heading.setFont(emphasis)
        layout.addWidget(heading)
        intro = QLabel('Una sola configuración. No cambia la emisión ni reproduce audio por sí sola.' if preview_enabled is None else 'Una sola configuración. Se aplica en cada salida donde actives su casilla de Servicios de Radio Procesor; la preescucha independiente tiene su casilla abajo. Los cambios se oyen al momento. Se guardan al aceptar la configuración.')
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
        settings = QGroupBox('Realce de bandas y ganancia de salida')
        self._gain_controls = settings
        settings.setEnabled(master_enabled is not False)
        if master_enabled is not None:
            self.master_toggle.toggled.connect(settings.setEnabled)
        form = QFormLayout(settings)
        self._gain_form = form
        self.rows = []
        for label, bound in [*((f'Realce de {band.lower()}', 24) for band in BAND_NAMES),
                             ('Ganancia de salida', 72)]:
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
        warning = QLabel('Un nivel demasiado alto puede saturar la salida digital.')
        warning.setWordWrap(True)
        form.addRow(warning)
        layout.addWidget(settings)
        if preview_enabled is not None:
            self.preview_toggle = QCheckBox('Aplicar Servicios de Radio Procesor a la &preescucha independiente')
            self.preview_toggle.setAccessibleName('Aplicar Servicios de Radio Procesor a la preescucha independiente')
            self.preview_toggle.setChecked(preview_enabled)
            if on_preview_toggle is not None:
                self.preview_toggle.toggled.connect(on_preview_toggle)
            layout.addWidget(self.preview_toggle)

        layout.addStretch(1)
        self.status = QLabel('')
        self.status.setAccessibleName('Estado de la configuración')
        layout.addWidget(self.status)
        if not embedded:
            close = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Close)
            self.save_button = close.button(QDialogButtonBox.StandardButton.Save)
            self.save_button.setText('&Guardar ajustes')
            self.save_button.clicked.connect(self.save_current)
            close.button(QDialogButtonBox.StandardButton.Close).setText('&Cerrar')
            close.rejected.connect(self.reject)
            layout.addWidget(close)
        self._loading = True
        self.multiband = MultibandPage(self._change_compression, self)
        self._legacy_protect = PREVIEW_START['protect']
        self._legacy_ceiling = CEILING_DEFAULT
        self.load(initial_settings)
        self._saved_controls = self.output_control_values()
        if initial_settings is not None:
            try:
                on_disk = read_output_settings(self.store,self._compression_store)
                self._saved_controls = (*on_disk['bands'],on_disk['gain'])
            except (OSError,ValueError):
                pass  # Do not overwrite a damaged file unless a control is changed.
        self.equalizer = EqualizerPage(equalizer_path(self._compression_store), sample_rate,
                                       self._equalizer_changed, self)
        layout.insertWidget(layout.indexOf(settings), self.equalizer)
        self._equalizer_changed()
        self._loading = False
        self.rows[0][1].setFocus()
        self.resize(660, 440)

    def load(self, initial_settings=None):
        try:
            data = initial_settings if initial_settings is not None else read_output_settings(self.store, self._compression_store)
        except (OSError, ValueError):
            data = PREVIEW_START
            self.status.setText('No se pudieron leer los ajustes de prueba. Se muestran los valores iniciales.')
        for (_, ctrl), value in zip(self.rows, [*data['bands'], data['gain']]):
            ctrl.setValue(value)
        # Keep these legacy values on disk for rollback. They do not affect audio.
        self._legacy_protect = data['protect']
        self._legacy_ceiling = data.get('ceiling_db', CEILING_DEFAULT)
        self.multiband.load(data.get('compressor'), data.get('compressor_enabled', True))
        self._saved_compression = (self.multiband.values(), self.multiband.is_enabled())

    def settings(self):
        values = [ctrl.value() for _, ctrl in self.rows]
        result = {'shape': PREVIEW_START['shape'], 'bands': values[:-1], 'gain': values[-1],
                  'protect': self._legacy_protect, 'ceiling_db': self._legacy_ceiling,
                  'compressor': self.multiband.values(), 'compressor_enabled': self.multiband.is_enabled()}
        if self.equalizer.enabled:
            result['equalizer'] = self.equalizer.bands
        return result

    def _equalizer_changed(self):
        configurable = self.equalizer.enabled
        self._gain_controls.setTitle('Salida digital' if configurable else 'Realce de bandas y ganancia de salida')
        for row, (slider, spin) in enumerate(self.rows[:-1]):
            self._gain_form.setRowVisible(row, not configurable)
            slider.setEnabled(not configurable)
            spin.setEnabled(not configurable)
        self._live_change()

    def _live_change(self):
        if self.on_live_change is not None and not self._loading:
            self.on_live_change(self.settings())

    def _change_compression(self):
        if self._loading:
            return
        values = self.multiband.values()
        enabled = self.multiband.is_enabled()
        if (values, enabled) == self._saved_compression:
            return
        try:
            write_compression(self._compression_store, values, enabled)
        except (OSError, ValueError):
            # If we cannot save, leave the audio and controls at the last
            # saved values instead of silently applying a transient change.
            self._loading = True
            try:
                self.multiband.load(*self._saved_compression)
            finally:
                self._loading = False
            self.multiband.status.setText('No se pudo guardar. El ajuste no se aplicó.')
            return
        self._saved_compression = (values, enabled)
        self._live_change()
        self.multiband.status.setText('Ajuste guardado.' if enabled else 'Compresor desactivado. Guardado.')

    def output_control_values(self):
        return tuple(ctrl.value() for _,ctrl in self.rows)

    def save_output_if_changed(self):
        return self.output_control_values() == self._saved_controls or self.save_current()

    def save_current(self):
        stream = QSaveFile(str(self.store))
        data = self.settings()
        del data['shape']
        ceiling = data.pop('ceiling_db')
        compressor = data.pop('compressor')
        compressor_enabled = data.pop('compressor_enabled', True)
        data.pop('equalizer', None)  # Saved independently by the equalizer tab.
        extended_gain = None
        if self.ceiling_store is not None and abs(data['gain']) > 24:
            # Keep the entire legacy config readable by 503-dev on rollback.
            extended_gain = data['gain']
            data['gain'] = -24 if extended_gain < 0 else 24
        payload = json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8')
        if (not stream.open(QIODevice.OpenModeFlag.WriteOnly)
                or stream.write(payload) != len(payload) or not stream.commit()):
            QMessageBox.warning(self.parentWidget() or self, 'No se ha guardado', 'No se pudieron guardar los ajustes del Procesor.')
            return False
        if self.ceiling_store is not None:
            try:
                write_ceiling(self.ceiling_store, ceiling, extended_gain, compressor=compressor, compressor_enabled=compressor_enabled)
            except (OSError, ValueError):
                QMessageBox.warning(self.parentWidget() or self, 'No se ha guardado', 'No se pudieron guardar los datos de compatibilidad del Procesor.')
                return False
        self._saved_controls = self.output_control_values()
        self.status.setText('Ajustes del Procesor guardados.')
        return True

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
