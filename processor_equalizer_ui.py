"""Profile-scoped equalizer controls; the multiband compressor is separate."""
import json
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QGridLayout, QLabel, QPushButton,
                               QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from processor_preview_engine import DEFAULT_EQ, EQ_MAX_BANDS, EQ_MAX_GAIN_DB, normalize_eq


def equalizer_path(extensions):
    path = Path(extensions)
    return path.with_name(path.stem + '-ecualizador.json')


def read_equalizer(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        result = normalize_eq(data['bands'])
        if result and type(data['enabled']) is bool:
            return data['enabled'], result
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return False, DEFAULT_EQ


def write_equalizer(path, enabled, bands):
    if not normalize_eq(bands):
        raise ValueError('Los ajustes del ecualizador no son válidos.')
    data = json.dumps({'enabled': enabled, 'bands': bands}).encode('utf-8')
    stream = QSaveFile(str(path))
    if (not stream.open(QIODevice.OpenModeFlag.WriteOnly) or stream.write(data) != len(data) or not stream.commit()):
        raise OSError('No se pudieron guardar los ajustes del ecualizador.')


def _db(low, high, name):
    ctrl = QDoubleSpinBox()
    ctrl.setRange(low, high)
    ctrl.setDecimals(1)
    ctrl.setSingleStep(.5)
    ctrl.setSuffix(' dB')
    ctrl.setKeyboardTracking(False)
    ctrl.setAccessibleName(name)
    return ctrl


class EqualizerSetup(QDialog):
    def __init__(self, bands, max_frequency, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Ajustes del ecualizador')
        self.setAccessibleName('Ajustes del ecualizador')
        self.max_frequency = max_frequency
        self.draft = list(bands)
        self.fields = []
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.count = QSpinBox()
        self.count.setRange(1, EQ_MAX_BANDS)
        self.count.setValue(len(bands))
        self.count.setKeyboardTracking(False)
        self.count.setAccessibleName('Número de bandas del ecualizador')
        form.addRow('Número de bandas', self.count)
        layout.addLayout(form)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setAccessibleName('Frecuencias y recorrido de las bandas')
        self.body = QWidget()
        self.grid = QGridLayout(self.body)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(self.body)
        layout.addWidget(scroll)
        self.status = QLabel('El recorrido es cuánto puedes bajar o subir cada banda.')
        self.status.setWordWrap(True)
        self.status.setAccessibleName('Estado de los ajustes del ecualizador')
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Aplicar')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Cancelar')
        buttons.accepted.connect(self.accept_band_settings)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.redraw(len(bands))
        self.count.valueChanged.connect(self.redraw)
        self.resize(635, 395)

    def read_fields(self):
        return [(freq.value(), low.value(), high.value(), self.draft[i][3])
                for i, (freq, low, high) in enumerate(self.fields)]

    def redraw(self, count):
        self.draft[:len(self.fields)] = self.read_fields()
        while self.grid.count():
            old = self.grid.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        self.fields = []
        for col, label in enumerate(('Banda', 'Frecuencia central', 'Recorrido mínimo', 'Recorrido máximo')):
            self.grid.addWidget(QLabel(label), 0, col)
        for i in range(count):
            if i >= len(self.draft):
                self.draft.append((min(1000, self.max_frequency), -12.0, 12.0, 0.0))
            center, low_db, high_db, _ = self.draft[i]
            name = f'Banda {i+1}'
            center_control = QSpinBox()
            center_control.setRange(1, max(self.max_frequency, center))
            center_control.setSuffix(' Hz')
            center_control.setKeyboardTracking(False)
            center_control.setAccessibleName(f'{name}, frecuencia central en hercios')
            center_control.setValue(center)
            low = _db(-EQ_MAX_GAIN_DB, 0, f'{name}, recorrido mínimo en decibelios')
            high = _db(0, EQ_MAX_GAIN_DB, f'{name}, recorrido máximo en decibelios')
            low.setValue(low_db)
            high.setValue(high_db)
            self.grid.addWidget(QLabel(name), i+1, 0)
            for col, widget in enumerate((center_control, low, high), 1):
                self.grid.addWidget(widget, i+1, col)
            self.fields.append((center_control, low, high))

    def accept_band_settings(self):
        values = self.read_fields()
        for i, (center, low, high, gain) in enumerate(values):
            if center > self.max_frequency:
                self.status.setText(f'Banda {i+1}: la frecuencia supera el límite de {self.max_frequency} Hz para la frecuencia de muestreo actual.')
                self.fields[i][0].setFocus()
                return
            if not low <= gain <= high:
                self.status.setText(f'Banda {i+1}: el recorrido no incluye su ganancia actual. Cambia primero la ganancia o amplía el recorrido.')
                self.fields[i][1 if gain < low else 2].setFocus()
                return
        self.result_bands = normalize_eq(values)
        self.accept()


class EqualizerPage(QWidget):
    def __init__(self, path, rate, changed, parent=None):
        super().__init__(parent)
        self.path = path
        self.max_frequency = (int(rate) - 1) // 2
        self.changed = changed
        self.enabled, self.bands = read_equalizer(path)
        self.setAccessibleName('Modo del ecualizador')
        layout = QVBoxLayout(self)
        note = QLabel('El modo configurable sustituye los cuatro realces fijos. '
                      'Al desactivarlo recuperas el ecualizador fijo. El compresor no cambia.')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.toggle = QCheckBox('&Usar ecualizador configurable')
        self.toggle.setAccessibleName('Usar ecualizador configurable')
        self.toggle.setChecked(self.enabled)
        self.toggle.toggled.connect(self.set_active)
        layout.addWidget(self.toggle)
        setup = QPushButton('&Ajustes del ecualizador')
        setup.clicked.connect(self.open_setup)
        layout.addWidget(setup)
        scroll = QScrollArea()
        self.gain_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setAccessibleName('Ganancias de las bandas del ecualizador configurable')
        self.body = QWidget()
        self.form = QFormLayout(self.body)
        scroll.setWidget(self.body)
        layout.addWidget(scroll)
        self.status = QLabel('')
        if self.enabled and any(row[0] > self.max_frequency for row in self.bands):
            self.status.setText('Las bandas fuera del rango de muestreo actual no se aplican. Revísalas en Ajustes del ecualizador.')
        self.status.setWordWrap(True)
        self.status.setAccessibleName('Estado del ecualizador')
        layout.addWidget(self.status)
        self.redraw()
        self.gain_scroll.setVisible(self.enabled)

    def redraw(self):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.gains = []
        for i, (center, low, high, gain) in enumerate(self.bands):
            name = f'Banda {i+1}, {center} Hz'
            control = _db(low, high, f'{name}, ganancia en decibelios')
            control.setValue(gain)
            control.valueChanged.connect(lambda value, row=i: self.set_gain(row, value))
            self.form.addRow(name, control)
            self.gains.append(control)
        self.gain_scroll.setMaximumHeight(min(285, max(85, self.body.sizeHint().height() + 8)))

    def set_active(self, enabled):
        if not self.commit(enabled, self.bands):
            self.toggle.blockSignals(True)
            self.toggle.setChecked(self.enabled)
            self.toggle.blockSignals(False)

    def set_gain(self, row, gain):
        bands = list(self.bands)
        bands[row] = (*bands[row][:3], gain)
        if not self.commit(self.enabled, tuple(bands)):
            control = self.gains[row]
            control.blockSignals(True)
            control.setValue(self.bands[row][3])
            control.blockSignals(False)

    def open_setup(self):
        dialog = EqualizerSetup(self.bands, self.max_frequency, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and self.commit(self.enabled, dialog.result_bands):
            self.redraw()

    def commit(self, enabled, bands):
        if enabled and any(row[0] > self.max_frequency for row in bands):
            self.status.setText('Hay frecuencias fuera del rango de muestreo actual. Revísalas en Ajustes del ecualizador.')
            return False
        try:
            write_equalizer(self.path, enabled, bands)
        except (OSError, ValueError):
            self.status.setText('No se pudieron guardar los ajustes. No se aplicó el cambio.')
            return False
        self.enabled, self.bands = enabled, bands
        self.gain_scroll.setVisible(enabled)
        self.changed()
        self.status.setText('Ajuste guardado.')
        return True
