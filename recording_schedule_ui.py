"""Keyboard-accessible settings for automatic local recordings."""
from uuid import uuid4

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)
from recording_schedule import WEEKDAYS, settings, validated_row
from recording_actions import ACTIONS, action_groups, as_grid, clock_grid, flatten_groups, validated_action


class RecordingWindowEditor(QDialog):
    def __init__(self, parent, row, is_action=False, *, group_name=None):
        super().__init__(parent)
        self.is_action = is_action
        self.group_name = group_name
        kind = ('horario de la regla' if group_name is not None else 'regla de grabación') if is_action else 'franja de grabación'
        self.setWindowTitle(('Editar ' if row else 'Añadir ') + kind)
        row = row or {}
        self.result_row = None
        form = QFormLayout(self)
        self.name = QLineEdit(row.get('name', ''), self)
        self.start = QLineEdit(row.get('start', ''), self)
        self.end = QLineEdit(row.get('end', ''), self)
        self.action = QComboBox(self)
        self.action.setAccessibleDescription('Acción de la regla: elige iniciar o detener la grabación automática.')
        if group_name is not None:
            self.action.addItem('Selecciona una acción', None)
        for value, label in ACTIONS:
            self.action.addItem(label, value)
        self.action.setCurrentIndex(max(0, self.action.findData(row.get('action'))))
        self.times = QLineEdit(', '.join(row.get('times', ())), self)
        self.times.setAccessibleDescription('Separa las horas con comas. Formato de 24 horas, por ejemplo 09:15, 11:45.')
        fields = (('Acción', self.action), ('Horas (HH:MM), separadas por comas', self.times)) if is_action else (('Hora de inicio (HH:MM)', self.start), ('Hora de fin (HH:MM)', self.end))
        self.hours = self.minutes = None
        grid = as_grid(row.get('times', ())) if group_name is not None else None
        if grid is not None:
            self.hours, self.minutes = QLineEdit(grid[0], self), QLineEdit(grid[1], self)
            self.times.hide()
            fields = (('Acción', self.action), ('Horas de 0 a 23, separadas por comas', self.hours),
                      ('Minutos de 0 a 59, separados por comas', self.minutes))
        for field in (self.start, self.end) if is_action else (self.action, self.times):
            field.hide()
        if group_name is not None:
            self.name.hide()
        for label, field in fields if group_name is not None else (('Nombre', self.name), *fields):
            field.setAccessibleName(label)
            form.addRow(label, field)
        self.active = QCheckBox('Regla activa' if is_action else 'Franja activa', self)
        self.active.setChecked(row.get('active', True))
        if group_name is None:
            form.addRow(self.active)
        else:
            self.active.hide()
        self.continuous = QCheckBox('Grabar sin interrupción entre dos fechas', self)
        self.continuous.setChecked('start_date' in row)
        self.continuous.setAccessibleDescription('Usa la hora de inicio del primer día y la hora de fin del último día. No se repite cada día.')
        if not is_action:
            form.addRow(self.continuous)
        else:
            self.continuous.hide()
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
        note = QLabel('La acción se aplica en los días marcados y también en las fechas concretas.' if is_action else
                      'Se graba en los días marcados y también en las fechas concretas. Si la hora de fin es menor que la de inicio, termina al día siguiente.', self)
        note.setWordWrap(True)
        form.addRow(note)
        def update_mode(continuous):
            for field in (self.range_start, self.range_end, date_range_note):
                form.setRowVisible(field, continuous and not is_action)
            for field in (week_page, single_date, self.dates, note):
                form.setRowVisible(field, not continuous)
        def change_mode(continuous):
            update_mode(continuous)
            self.adjustSize()
        self.continuous.toggled.connect(change_mode)
        update_mode(self.continuous.isChecked())
        done = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        done.button(QDialogButtonBox.Ok).setText('Aceptar')
        done.button(QDialogButtonBox.Cancel).setText('Cancelar')
        done.accepted.connect(self._save)
        done.rejected.connect(self.reject)
        form.addRow(done)
        (self.action if group_name is not None else self.name).setFocus()

    def _save(self):
        row = dict(name=self.group_name or self.name.text(), start=self.start.text().strip(),
                   end=self.end.text().strip(), active=self.active.isChecked())
        if self.is_action:
            row.update(action=self.action.currentData(), times=self.times.text())
        if self.continuous.isChecked() and not self.is_action:
            row.update(start_date=self.range_start.date().toString('yyyy-MM-dd'),
                       end_date=self.range_end.date().toString('yyyy-MM-dd'))
        else:
            row.update(days=[i for i, field in enumerate(self.days) if field.isChecked()],
                       dates=[self.dates.item(i).text() for i in range(self.dates.count())])
        try:
            if self.hours is not None:
                row['times'] = clock_grid(self.hours.text(), self.minutes.text())
            self.result_row = validated_action(row) if self.is_action else validated_row(row)
        except ValueError as error:
            QMessageBox.warning(self, self.windowTitle(), str(error))
            return
        self.accept()


class RecordingRuleEditor(QDialog):
    """One named programme with separate start/stop schedules."""
    def __init__(self, parent, group=None):
        super().__init__(parent)
        self.setWindowTitle('Editar regla de grabación' if group else 'Añadir regla de grabación')
        group = group or {}
        self.group_id = group.get('group_id') or uuid4().hex
        self.slots = [dict(slot) for slot in group.get('slots', ())]
        self.result_group = None
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(group.get('name', ''), self)
        self.name.setAccessibleName('Nombre de la regla de grabación')
        form.addRow('Nombre de la regla:', self.name)
        self.active = QCheckBox('Regla activa', self)
        self.active.setFocusPolicy(Qt.StrongFocus)
        self.active.setChecked(group.get('active', True))
        form.addRow(self.active)
        layout.addLayout(form)
        self.listing = QListWidget(self)
        self.listing.setAccessibleName('Horarios y acciones de esta regla')
        self.listing.setMinimumWidth(460)
        self.listing.setWordWrap(True)
        self.listing.setTextElideMode(Qt.ElideNone)
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.listing)
        buttons = QHBoxLayout()
        row_buttons = []
        for label, action in (('Añadir horario', 'add'), ('Editar horario', 'edit'), ('Quitar horario', 'remove')):
            button = QPushButton(label, self)
            buttons.addWidget(button)
            row_buttons.append(button)
            button.clicked.connect(lambda checked=False, action=action: self.change(action))
            if action != 'add':
                button.setEnabled(False)
                self.listing.currentRowChanged.connect(lambda row, button=button: button.setEnabled(row >= 0))
        layout.addLayout(buttons)
        self.listing.itemActivated.connect(lambda *_: self.change('edit'))
        hint = QLabel('Cada horario tiene su propia acción, días o fechas. Si marcas días y añades fechas, se aplican ambos. No se añade un inicio ni una parada automáticamente.', self)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        done = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        done.button(QDialogButtonBox.Ok).setText('Aceptar')
        done.button(QDialogButtonBox.Cancel).setText('Cancelar')
        # Intro on the name field must not accept a rule with no schedules.
        done.accepted.connect(self._save)
        done.rejected.connect(self.reject)
        layout.addWidget(done)
        focus_order = (self.name, self.active, self.listing, *row_buttons,
                       done.button(QDialogButtonBox.Ok), done.button(QDialogButtonBox.Cancel))
        for control in focus_order:
            control.setFocusPolicy(Qt.StrongFocus)
        for before, after in zip(focus_order, focus_order[1:]):
            QWidget.setTabOrder(before, after)
        self.refresh(0)
        self.name.setFocus()

    def refresh(self, selected):
        self.listing.clear()
        for slot in self.slots:
            sources = ', '.join([*(WEEKDAYS[d] for d in slot['days']), *slot['dates']])
            grid = as_grid(slot['times'])
            times = f'Horas: {grid[0]}. Minutos: {grid[1]}.' if grid else ', '.join(slot['times'])
            self.listing.addItem(f"{dict(ACTIONS)[slot['action']]}. {times} {sources}")
        if self.listing.count():
            self.listing.setCurrentRow(min(selected, self.listing.count() - 1))

    def change(self, action):
        index = self.listing.currentRow()
        if action != 'add' and index < 0:
            return
        if action == 'remove':
            self.slots.pop(index)
        else:
            editor = RecordingWindowEditor(self, None if action == 'add' else self.slots[index],
                                           is_action=True, group_name=self.name.text().strip() or 'Regla de grabación')
            if editor.exec() != QDialog.Accepted:
                return
            if action == 'add':
                index = len(self.slots)
                self.slots.append(editor.result_row)
            else:
                self.slots[index] = editor.result_row
        self.refresh(index)
        self.listing.setFocus()

    def _save(self):
        name = self.name.text().strip()
        if not name or not self.slots:
            QMessageBox.warning(self, self.windowTitle(), 'Indica un nombre y añade al menos un horario con su acción.')
            return
        self.result_group = dict(name=name, active=self.active.isChecked(), group_id=self.group_id,
                                 slots=self.slots)
        self.accept()


class RecordingSchedulePanel(QWidget):
    def __init__(self, parent, stored, stored_actions=None):
        super().__init__(parent)
        draft = settings(stored)
        self.rows = draft['windows']
        self.rules = action_groups(stored_actions)
        layout = QVBoxLayout(self)
        self.enabled = QCheckBox('Activar grabación automática', self)
        self.enabled.setChecked(draft['enabled'])
        layout.addWidget(self.enabled)
        note = QLabel('Graba la mezcla local por horario, sin depender del Planificador. Las reglas indican cuándo iniciar o detener, sin usar el divisor de archivos. No detienen grabaciones iniciadas a mano. Las franjas anteriores conservan su comportamiento. Para tomas largas por acciones, usa MP3: un solo WAV clásico tiene un límite de tamaño.', self)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.listing = QListWidget(self)
        self.listing.setAccessibleName('Horarios de grabación automática')
        layout.addWidget(self.listing)
        buttons = QHBoxLayout()
        for label, action in (('Añadir regla', 'add_rule'), ('Añadir franja clásica', 'add_window'),
                              ('Editar', 'edit'), ('Desactivar', 'toggle'), ('Quitar', 'remove')):
            button = QPushButton(label, self)
            buttons.addWidget(button)
            if action == 'toggle':
                self.toggle = button
            if not action.startswith('add_'):
                button.setEnabled(False)
                self.listing.currentRowChanged.connect(lambda row, button=button: button.setEnabled(row >= 0))
            button.clicked.connect(lambda checked=False, action=action: self.change(action))
        layout.addLayout(buttons)
        self.listing.itemActivated.connect(lambda *_: self.change('edit'))
        self.listing.currentRowChanged.connect(self._update_toggle)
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
        for row in self.rules:
            state = 'Activa' if row['active'] else 'Desactivada'
            slots = row['slots']
            if len(slots) == 1:
                slot = slots[0]
                sources = ', '.join([*(WEEKDAYS[d] for d in slot['days']), *slot['dates']])
                detail = f"{dict(ACTIONS)[slot['action']]}. {', '.join(slot['times'])}. {sources}"
            else:
                detail = f"{len(slots)} horarios con sus acciones"
            self.listing.addItem(f"{row['name']}. {state}. {detail}")
        if self.listing.count():
            self.listing.setCurrentRow(min(selected, self.listing.count()-1))

    def _update_toggle(self, index):
        if index < 0:
            return
        rows = self.rows + self.rules
        text = 'Desactivar' if rows[index]['active'] else 'Activar'
        self.toggle.setText(text)
        self.toggle.setAccessibleName(text + ' la regla o franja seleccionada')

    def change(self, action):
        index = self.listing.currentRow()
        adding = action.startswith('add_')
        if not adding and index < 0:
            return
        is_rule = action == 'add_rule' if adding else index >= len(self.rows)
        rows = self.rules if is_rule else self.rows
        offset = len(self.rows) if is_rule else 0
        local = index - offset
        if action == 'remove':
            rows.pop(local)
        elif action == 'toggle':
            rows[local]['active'] = not rows[local]['active']
        else:
            existing = None if adding else rows[local]
            editor = RecordingRuleEditor(self, existing) if is_rule else RecordingWindowEditor(self, existing)
            if editor.exec() != QDialog.Accepted:
                return
            value = editor.result_group if is_rule else editor.result_row
            if adding:
                index = offset + len(rows)
                rows.append(value)
            else:
                rows[local] = value
        self.refresh(index)
        self.listing.setFocus()

    def value(self):
        return settings(dict(enabled=self.enabled.isChecked(), windows=self.rows))

    def action_value(self):
        return flatten_groups(self.rules)
