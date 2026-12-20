"""Keyboard-accessible settings for automatic local recordings."""
from PySide6.QtCore import QDate
from PySide6.QtWidgets import (QCheckBox, QDateEdit, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)
from recording_schedule import WEEKDAYS, settings, validated_row


class RecordingWindowEditor(QDialog):
    def __init__(self, parent, row):
        super().__init__(parent)
        self.setWindowTitle('Editar horario de grabación' if row else 'Añadir horario de grabación')
        row = row or {}
        self.result_row = None
        form = QFormLayout(self)
        self.name = QLineEdit(row.get('name', ''), self)
        self.start = QLineEdit(row.get('start', ''), self)
        self.end = QLineEdit(row.get('end', ''), self)
        for label, field in (('Nombre', self.name), ('Hora de inicio (HH:MM)', self.start), ('Hora de fin (HH:MM)', self.end)):
            field.setAccessibleName(label)
            form.addRow(label, field)
        self.active = QCheckBox('Horario activo', self)
        self.active.setChecked(row.get('active', True))
        form.addRow(self.active)
        self.continuous = QCheckBox('Grabar sin interrupción entre dos fechas', self)
        self.continuous.setChecked('start_date' in row)
        self.continuous.setAccessibleDescription('Usa la hora de inicio del primer día y la hora de fin del último día. No se repite cada día.')
        form.addRow(self.continuous)
        self.range_start = QDateEdit(QDate.currentDate(), self)
        self.range_end = QDateEdit(QDate.currentDate(), self)
        for field, name, key in ((self.range_start, 'Fecha inicial de grabación', 'start_date'),
                                 (self.range_end, 'Fecha final de grabación', 'end_date')):
            field.setCalendarPopup(True)
            field.setDisplayFormat('dd/MM/yyyy')
            field.setAccessibleName(name)
            if key in row:
                field.setDate(QDate.fromString(row[key], 'yyyy-MM-dd'))
            form.addRow(name + ':', field)
        date_range_note = QLabel('Usa las horas de inicio y fin que figuran arriba. El intervalo no se repite cada día.', self)
        date_range_note.setWordWrap(True)
        form.addRow(date_range_note)
        week_page = QWidget(self)
        week = QVBoxLayout(week_page)
        week.setContentsMargins(0, 0, 0, 0)
        bulk = QHBoxLayout()
        self.mark_days = QPushButton('Marcar todos', self)
        self.clear_days = QPushButton('Desmarcar todos', self)
        self.mark_days.setAccessibleName('Marcar todos los días de la semana')
        self.clear_days.setAccessibleName('Desmarcar todos los días de la semana')
        bulk.addWidget(self.mark_days)
        bulk.addWidget(self.clear_days)
        week.addLayout(bulk)
        self.days = []
        for i, label in enumerate(WEEKDAYS):
            check = QCheckBox(label, self)
            check.setAccessibleName('Grabar los ' + label.lower())
            check.setChecked(i in row.get('days', ()))
            week.addWidget(check)
            self.days.append(check)
        def mark_days(checked):
            for day in self.days:
                day.setChecked(checked)
        self.mark_days.clicked.connect(lambda: mark_days(True))
        self.clear_days.clicked.connect(lambda: mark_days(False))
        form.addRow('Repetir cada semana:', week_page)
        single_date = QWidget(self)
        box = QHBoxLayout(single_date)
        box.setContentsMargins(0, 0, 0, 0)
        self.pick_date = QDateEdit(QDate.currentDate(), self)
        self.pick_date.setCalendarPopup(True)
        self.pick_date.setDisplayFormat('dd/MM/yyyy')
        self.pick_date.setAccessibleName('Fecha concreta de grabación')
        add = QPushButton('Añadir fecha', self)
        remove = QPushButton('Quitar fecha seleccionada', self)
        box.addWidget(self.pick_date)
        box.addWidget(add)
        box.addWidget(remove)
        form.addRow('Fecha concreta:', single_date)
        self.dates = QListWidget(self)
        self.dates.setAccessibleName('Fechas concretas de grabación')
        self.dates.addItems(row.get('dates', ()))
        self.dates.setSortingEnabled(True)
        form.addRow(self.dates)
        def add_date():
            value = self.pick_date.date().toString('yyyy-MM-dd')
            existing = [self.dates.item(i) for i in range(self.dates.count()) if self.dates.item(i).text() == value]
            if not existing:
                self.dates.addItem(value)
                existing = [self.dates.item(i) for i in range(self.dates.count()) if self.dates.item(i).text() == value]
            self.dates.setCurrentItem(existing[0])
            self.dates.setFocus()
        def remove_date():
            if self.dates.currentRow() >= 0:
                self.dates.takeItem(self.dates.currentRow())
                if not self.dates.count():
                    self.pick_date.setFocus()
        add.clicked.connect(add_date)
        remove.clicked.connect(remove_date)
        remove.setEnabled(False)
        self.dates.currentRowChanged.connect(lambda index: remove.setEnabled(index >= 0))
        note = QLabel('Se graba en los días marcados y también en las fechas concretas. Si la hora de fin es menor que la de inicio, termina al día siguiente.', self)
        note.setWordWrap(True)
        form.addRow(note)
        def update_mode(continuous):
            for field in (self.range_start, self.range_end, date_range_note):
                form.setRowVisible(field, continuous)
            for field in (week_page, single_date, self.dates, note):
                form.setRowVisible(field, not continuous)
        def change_mode(continuous):
            update_mode(continuous)
            self.adjustSize()
        self.continuous.toggled.connect(change_mode)
        update_mode(self.continuous.isChecked())
        done = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        done.accepted.connect(self._save)
        done.rejected.connect(self.reject)
        form.addRow(done)
        self.name.setFocus()

    def _save(self):
        row = dict(name=self.name.text(), start=self.start.text().strip(),
                   end=self.end.text().strip(), active=self.active.isChecked())
        if self.continuous.isChecked():
            row.update(start_date=self.range_start.date().toString('yyyy-MM-dd'),
                       end_date=self.range_end.date().toString('yyyy-MM-dd'))
        else:
            row.update(days=[i for i, field in enumerate(self.days) if field.isChecked()],
                       dates=[self.dates.item(i).text() for i in range(self.dates.count())])
        try:
            self.result_row = validated_row(row)
        except ValueError as error:
            QMessageBox.warning(self, self.windowTitle(), str(error))
            return
        self.accept()


class RecordingSchedulePanel(QWidget):
    def __init__(self, parent, stored):
        super().__init__(parent)
        draft = settings(stored)
        self.rows = draft['windows']
        layout = QVBoxLayout(self)
        self.enabled = QCheckBox('Activar grabación automática', self)
        self.enabled.setChecked(draft['enabled'])
        layout.addWidget(self.enabled)
        note = QLabel('Graba la mezcla local por horario, sin depender del Planificador. Las franjas superpuestas se graban juntas. Una grabación manual no se detiene al terminar el horario.', self)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.listing = QListWidget(self)
        self.listing.setAccessibleName('Horarios de grabación automática')
        layout.addWidget(self.listing)
        buttons = QHBoxLayout()
        for label, action in (('Añadir horario', 'add'), ('Editar horario', 'edit'), ('Quitar horario', 'remove')):
            button = QPushButton(label, self)
            buttons.addWidget(button)
            if action != 'add':
                button.setEnabled(False)
                self.listing.currentRowChanged.connect(lambda row, button=button: button.setEnabled(row >= 0))
            button.clicked.connect(lambda checked=False, action=action: self.change(action))
        layout.addLayout(buttons)
        self.listing.itemActivated.connect(lambda *_: self.change('edit'))
        self.refresh(0)

    def refresh(self, selected):
        self.listing.clear()
        for row in self.rows:
            state = 'Activo' if row['active'] else 'Desactivado'
            if 'start_date' in row:
                first, last = (QDate.fromString(row[key], 'yyyy-MM-dd').toString('dd/MM/yyyy')
                               for key in ('start_date', 'end_date'))
                self.listing.addItem(f"{row['name']}. {state}. Del {first} a las {row['start']} al {last} a las {row['end']}.")
            else:
                sources = ', '.join([*(WEEKDAYS[d] for d in row['days']), *row['dates']])
                self.listing.addItem(f"{row['name']}. {state}. {row['start']} a {row['end']}. {sources}")
        if self.rows:
            self.listing.setCurrentRow(min(selected, len(self.rows)-1))

    def change(self, action):
        index = self.listing.currentRow()
        if action != 'add' and index < 0:
            return
        if action == 'remove':
            self.rows.pop(index)
        else:
            editor = RecordingWindowEditor(self, self.rows[index] if action == 'edit' else None)
            if editor.exec() != QDialog.Accepted:
                return
            if action == 'edit':
                self.rows[index] = editor.result_row
            else:
                index = len(self.rows)
                self.rows.append(editor.result_row)
        self.refresh(index)
        self.listing.setFocus()

    def value(self):
        return settings(dict(enabled=self.enabled.isChecked(), windows=self.rows))
