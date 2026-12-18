"""Editor de boletines para Configuración > Locuciones > Informativo."""
from copy import deepcopy
from datetime import date, time
import os
from uuid import uuid4

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget)

import informativo
from publicidad_ui import Table, _clock_numbers

AUDIO = 'Reproducir Archivo de Audio...'
RSS = 'Reproducir podcast (RSS)'
FOLDER = 'carpeta'
ROT = 'rotación'


def _source_kind(event):
    if event.get('action') == RSS:
        return RSS
    path = event.get('param') or ''
    if event.get('_informativo_source_kind') == FOLDER:
        return FOLDER
    if path.lower().endswith('.rot') or event.get('_informativo_source_kind') == ROT:
        return ROT
    return AUDIO


class BulletinDialog(QDialog):
    def __init__(self, parent, event=None):
        super().__init__(parent)
        self.old = deepcopy(event or {})
        self.rows = informativo.normalized_slots(self.old) if event else []
        self.setWindowTitle('Editar informativo' if event else 'Añadir informativo')
        self.resize(640, 540)
        root = QVBoxLayout(self)
        form = QFormLayout()
        root.addLayout(form)
        self.name = QLineEdit(self.old.get('name', ''), self)
        self.name.setAccessibleName('Nombre del informativo')
        form.addRow('Nombre:', self.name)
        self.kind = QComboBox(self)
        self.kind.setAccessibleName('Fuente del informativo')
        self.kind.addItem('Archivo de audio o lista M3U', AUDIO)
        self.kind.addItem('Podcast (RSS)', RSS)
        self.kind.addItem('Carpeta (una pista al azar)', FOLDER)
        self.kind.addItem('Archivo de rotación (.rot)', ROT)
        self.kind.setCurrentIndex(self.kind.findData(_source_kind(self.old)))
        form.addRow('Fuente:', self.kind)
        self.source = QLineEdit(self.old.get('param', ''), self)
        self.source.setAccessibleName('Ruta o dirección del informativo')
        path = QHBoxLayout()
        path.addWidget(self.source, 1)
        browse = QPushButton('Examinar archivo…', self)
        path.addWidget(browse)
        browse.clicked.connect(self._browse)
        form.addRow('Ruta o dirección:', path)
        self.download = QCheckBox('Descargar el episodio por adelantado', self)
        self.download.setChecked(bool(self.old.get('podcast_download')))
        form.addRow(self.download)
        def source_changed(*_):
            kind = self.kind.currentData()
            labels = {FOLDER: 'Examinar carpeta…', ROT: 'Examinar .rot…'}
            label = labels.get(kind, 'Examinar archivo…')
            browse.setText(label)
            browse.setAccessibleName('Examinar archivo de rotación (.rot)…' if kind == ROT else label)
            browse.setVisible(kind != RSS)
            self.download.setVisible(kind == RSS)
        self.kind.currentIndexChanged.connect(source_changed)
        source_changed()
        self.dates = QLineEdit(', '.join(self.old.get('emission_dates', [])), self)
        self.dates.setAccessibleName('Fechas concretas opcionales, formato AAAA-MM-DD, separadas por comas')
        form.addRow('Fechas concretas (opcional):', self.dates)
        self.enabled = QCheckBox('Emitir este informativo', self)
        self.enabled.setChecked(not self.old.get('disabled', False))
        form.addRow(self.enabled)
        self.immediate = QCheckBox('Inmediato, sin cortar la locución horaria', self)
        self.immediate.setChecked(bool(self.old.get('immediate')))
        form.addRow(self.immediate)
        self.wait_m, self.wait_s = QSpinBox(self), QSpinBox(self)
        for field, key, maximum, caption in ((self.wait_m, 'wait_minutes', 60, 'Espera máxima, minutos'),
                                             (self.wait_s, 'wait_seconds', 59, 'Espera máxima, segundos')):
            field.setRange(0, maximum)
            field.setValue(int(self.old.get(key, 0)))
            field.setAccessibleName(caption)
            form.addRow(caption + ':', field)
        self.wait_m.valueChanged.connect(lambda n: self.wait_s.setMaximum(0 if n == 60 else 59))
        self.wait_s.setMaximum(0 if self.wait_m.value() == 60 else 59)
        note = QLabel('Cero no pone límite a la espera. Si hay fechas concretas, mandan sobre los días de la semana.', self)
        note.setWordWrap(True)
        root.addWidget(note)
        self.times = QListWidget(self)
        self.times.setAccessibleName('Pases del informativo')
        root.addWidget(self.times)
        actions = QHBoxLayout()
        for label, callback in (('Añadir horario…', lambda: self._schedule(-1)),
                                ('Editar horario…', lambda: self._schedule(self.times.currentRow()) if self.times.currentRow() >= 0 else None),
                                ('Quitar horario', self._remove_schedule)):
            button = QPushButton(label, self)
            button.clicked.connect(callback)
            actions.addWidget(button)
        root.addLayout(actions)
        self.times.itemDoubleClicked.connect(lambda *_: self._schedule(self.times.currentRow()))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.button(QDialogButtonBox.Ok).setText('Aceptar informativo')
        buttons.accepted.connect(self._accept_bulletin)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._refresh_times()

    def _browse(self):
        kind = self.kind.currentData()
        if kind == FOLDER:
            path = QFileDialog.getExistingDirectory(self, 'Elegir carpeta del informativo',
                                                     self.source.text().strip())
        elif kind == ROT:
            path, _ = QFileDialog.getOpenFileName(self, 'Elegir archivo de rotación del informativo', '',
                                                  'Archivos de rotación (*.rot)')
        else:
            path, _ = QFileDialog.getOpenFileName(self, 'Elegir archivo del informativo', '',
                'Audio y listas M3U (*.mp3 *.wav *.ogg *.flac *.aac *.m4a *.aiff *.opus *.m3u *.m3u8);;Todos los archivos (*)')
        if path:
            self.source.setText(path)

    def _refresh_times(self, row=0):
        self.times.clear()
        for rule in self.rows:
            days = ', '.join(informativo.DAYS[d] for d in rule['days'])
            self.times.addItem(rule['time'] + ('; ' + days if days else '; sin días semanales'))
        if self.rows:
            self.times.setCurrentRow(max(0, min(row, len(self.rows) - 1)))

    def _schedule(self, index):
        seed = {}
        if index >= 0:
            rule = self.rows[index]
            h, m, s = map(int, rule['time'].split(':'))
            seed = dict(hours=str(h), minutes=str(m), seconds=str(s), weekdays=[d+1 for d in rule['days']])
        def parse(fields):
            days = [d-1 for d in fields['weekdays']]
            if not days and not self.dates.text().strip():
                raise ValueError('Marca algún día o indica fechas concretas.')
            return [{'time': time(h,m,s).isoformat(), 'days': days}
                    for h in _clock_numbers(fields['hours'],23)
                    for m in _clock_numbers(fields['minutes'],59)
                    for s in _clock_numbers(fields['seconds'],59)]
        dialog = Table(self, 'Horario del informativo', (
            ('weekdays','Días de la semana',list(range(1,8))),
            ('hours','Horas (0 a 23, separadas por comas)',''),
            ('minutes','Minutos (0 a 59, separados por comas)','0'),
            ('seconds','Segundos (0 a 59, separados por comas)','0'),
        ), seed, parse)
        if dialog.exec() == QDialog.Accepted:
            start = index if index >= 0 else len(self.rows)
            self.rows[start:start+int(index >= 0)] = dialog.result_item
            self._refresh_times(start)

    def _remove_schedule(self):
        row = self.times.currentRow()
        if row >= 0:
            self.rows.pop(row)
            self._refresh_times(row)

    def _accept_bulletin(self):
        name, source = self.name.text().strip(), self.source.text().strip()
        try:
            dates = sorted({date.fromisoformat(v.strip()).isoformat() for v in self.dates.text().split(',') if v.strip()})
            if not name or not source or not self.rows or not (dates or all(rule['days'] for rule in self.rows)):
                raise ValueError()
        except ValueError:
            QMessageBox.warning(self, 'Informativo', 'Indica un nombre, una fuente y al menos un pase con días o fechas válidas.')
            return
        kind = self.kind.currentData()
        if kind == ROT and not source.lower().endswith('.rot'):
            QMessageBox.warning(self, 'Informativo', 'Elige un archivo de rotación con extensión .rot.')
            self.source.setFocus()
            return
        if kind == FOLDER and not (self.old.get('_informativo_source_kind') == FOLDER and source == self.old.get('param')) and not os.path.isdir(source):
            QMessageBox.warning(self, 'Informativo', 'Elige una carpeta accesible que contenga los archivos del informativo.')
            self.source.setFocus()
            return
        action = RSS if kind == RSS else AUDIO
        self.result_event = dict(self.old, id=self.old.get('id') or uuid4().hex,
            name=name, param=source, action=action, kind='Normal', m3u_principal=False, block=False,
            time=self.rows[0]['time'], times=sorted({r['time'] for r in self.rows}),
            schedules=deepcopy(self.rows), days=sorted({d for r in self.rows for d in r['days']}), emission_dates=dates,
            disabled=not self.enabled.isChecked(), immediate=self.immediate.isChecked(),
            wait_minutes=self.wait_m.value(), wait_seconds=self.wait_s.value(),
            podcast_download=action == RSS and self.download.isChecked())
        if kind in (FOLDER, ROT):
            self.result_event['_informativo_source_kind'] = kind
        else:
            self.result_event.pop('_informativo_source_kind', None)
        self.accept()
