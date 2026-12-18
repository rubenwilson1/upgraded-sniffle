"""Exclusiones independientes de Publicidad, Informativos y Promos."""
from datetime import date
import re

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPushButton, QVBoxLayout, QWidget)

DAYS = ('Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo')
SCOPED = 'scoped_v1'


def parse_dates(text):
    values = [part.strip() for part in text.replace(';', ',').split(',') if part.strip()]
    if any(date.fromisoformat(value).isoformat() != value for value in values):
        raise ValueError('Escribe fechas válidas con el formato AAAA-MM-DD.')
    return sorted(set(values))


def parse_hours(text):
    values = [part.strip() for part in text.replace(';', ',').split(',') if part.strip()]
    if any(not re.fullmatch(r'[0-9]{1,2}', value) or int(value) > 23 for value in values):
        raise ValueError('Escribe horas completas de 00 a 23, separadas por comas.')
    return sorted({int(value) for value in values})


def scoped_parts(config):
    authored = config.get(SCOPED)
    if isinstance(authored, dict) and isinstance(authored.get('legacy'), dict) and isinstance(authored.get('rules'), list):
        rules = authored['rules']
        if all(isinstance(row,dict) and (isinstance(row.get('days'),list) or isinstance(row.get('dates'),list))
               and (row.get('hours') is None or isinstance(row['hours'],list)) for row in rules):
            return (authored['legacy'], rules)
        # Corrupt authored data still keeps the conservative legacy projection.
    return (config, [])


def exclusion_reason(when, config):
    legacy, rules = scoped_parts(config)
    day, day_iso, hour = when.weekday(), when.date().isoformat(), when.hour
    if day in legacy.get('days', ()):
        return 'día de la semana'
    if day_iso in legacy.get('dates', ()):
        return 'fecha concreta'
    if hour in legacy.get('hours', ()):
        return 'exclusión antigua por hora'
    for rule in rules:
        matched = (day in rule.get('days', ()) or day_iso in rule.get('dates', ()))
        if matched and (rule.get('hours') is None or hour in rule['hours']):
            return 'día o fecha completos' if rule.get('hours') is None else 'hora de un día o fecha concretos'
    return ''


def excluded(when, config):
    return bool(exclusion_reason(when, config))


def make_config(legacy, rules):
    """Old readers skip the whole affected day, never airing a prohibited hour.

    The authored rules are below a versioned key only understood by new readers.
    Keeping a conservative projection in the old fields makes rollback safe,
    with the known tradeoff that the old version may omit extra passes.
    """
    old = {key: list(legacy.get(key, ())) for key in ('days', 'dates', 'hours')}
    if not rules:
        return old
    return dict(days=sorted(set(old['days']) | {day for row in rules for day in row.get('days', ())}),
                dates=sorted(set(old['dates']) | {day for row in rules for day in row.get('dates', ())}),
                hours=list(old['hours']), **{SCOPED: {'legacy': old, 'rules': [dict(row) for row in rules]}})


def weekly_slots(schedules):
    """Return the recurring (weekday, hour) pairs represented by scheduler rows."""
    result = set()
    for row in schedules:
        try:
            days = row.get('days', ())
            if isinstance(days, str):
                days = [int(day) - 1 for day in days.split(',') if day.strip()]
            hour = int(row['time'].partition(':')[0])
            if not 0 <= hour <= 23:
                continue
            result.update((day, hour) for day in days if type(day) is int and 0 <= day <= 6)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return result


def _recurring_mask(legacy, rules):
    return {(day, hour) for day in range(7) for hour in range(24)
            if day in legacy.get('days', ()) or hour in legacy.get('hours', ()) or
            any(day in rule.get('days', ()) and (rule.get('hours') is None or hour in rule['hours'])
                for rule in rules)}


def programme_status(config, recurring):
    legacy, rules = scoped_parts(config)
    recurring = set(recurring)
    if recurring and recurring <= _recurring_mask(legacy, rules):
        return 'Ningún pase recurrente disponible por las exclusiones.'
    if legacy.get('hours'):
        return 'Hay una exclusión antigua por horas activa.'
    return ''


def prevents_global_hours(rules):
    covered = _recurring_mask({}, rules)
    # No collection of newly authored rules may silently recreate a daily hour.
    return not any(all((day, hour) in covered for day in range(7)) for hour in range(24))


def _description(rule):
    if rule.get('days'):
        dates = ', '.join(DAYS[d] for d in rule['days'])
    else:
        dates = ', '.join(rule.get('dates', ()))
    hours = rule.get('hours')
    span = 'día completo' if hours is None else 'horas ' + ', '.join(f'{h:02d}:00' for h in hours)
    reason = rule.get('reason', '')
    return f'{dates}; {span}' + (f'; {reason}' if reason else '')


class ScopedRuleDialog(QDialog):
    def __init__(self, parent, row):
        super().__init__(parent)
        self.setWindowTitle('Regla de exclusión')
        form = QFormLayout(self)
        self.scope = QComboBox(self)
        self.scope.addItem('Días de la semana', 'days')
        self.scope.addItem('Fechas concretas', 'dates')
        self.scope.setAccessibleName('Aplicar exclusión a')
        self.scope.setCurrentIndex(int(bool(row.get('dates'))))
        form.addRow('Aplicar exclusión a', self.scope)
        self.day_group = QWidget(self)
        days = QHBoxLayout(self.day_group)
        self.days = []
        for index, name in enumerate(DAYS):
            field = QCheckBox(name, self.day_group)
            field.setChecked(index in row.get('days', ()))
            field.setAccessibleName(name)
            self.days.append(field)
            days.addWidget(field)
        form.addRow('Días escogidos', self.day_group)
        self.dates = QLineEdit(', '.join(row.get('dates', ())), self)
        self.dates.setAccessibleName('Fechas escogidas, AAAA-MM-DD separadas por comas')
        form.addRow('Fechas (AAAA-MM-DD)', self.dates)
        self.span = QComboBox(self)
        self.span.addItem('Día completo', 'full')
        self.span.addItem('Solo algunas horas', 'hours')
        self.span.setAccessibleName('Alcance dentro de los días escogidos')
        self.span.setCurrentIndex(int(row.get('hours') is not None))
        form.addRow('Alcance', self.span)
        self.hours = QLineEdit(', '.join(f'{hour:02d}' for hour in (row.get('hours') or ())), self)
        self.hours.setAccessibleName('Horas completas de los días escogidos, de 00 a 23')
        form.addRow('Horas completas (00 a 23)', self.hours)
        self.reason = QLineEdit(row.get('reason', ''), self)
        self.reason.setMaxLength(140)
        self.reason.setAccessibleName('Motivo, opcional')
        form.addRow('Motivo (opcional)', self.reason)
        self.summary = QLabel(self)
        self.summary.setWordWrap(True)
        form.addRow(self.summary)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.button(QDialogButtonBox.Ok).setText('Aplicar regla')
        buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        for field in self.days:
            field.toggled.connect(self.refresh)
        for field in (self.dates, self.hours, self.reason):
            field.textChanged.connect(self.refresh)
        for field in (self.scope, self.span):
            field.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def _row(self):
        tag = self.scope.currentData()
        scope = [i for i, field in enumerate(self.days) if field.isChecked()] if tag == 'days' else parse_dates(self.dates.text())
        if not scope:
            raise ValueError('Escoge al menos un día de la semana o una fecha concreta.')
        hours = None if self.span.currentData() == 'full' else parse_hours(self.hours.text())
        if hours == []:
            raise ValueError('Indica qué horas completas quieres excluir de esos días.')
        return {tag: scope, 'hours': hours, 'reason': self.reason.text().strip()}

    def refresh(self, *_):
        self.day_group.setEnabled(self.scope.currentData() == 'days')
        self.dates.setEnabled(self.scope.currentData() == 'dates')
        self.hours.setEnabled(self.span.currentData() == 'hours')
        try:
            text = 'Se excluirá: ' + _description(self._row())
        except ValueError as exc:
            text = str(exc)
        self.summary.setText(text)
        self.summary.setAccessibleName(text)

    def _validate(self):
        try:
            self.result_rule = self._row()
        except ValueError as exc:
            QMessageBox.warning(self, self.windowTitle(), str(exc))
            return
        self.accept()


class ExclusionsDialog(QDialog):
    def __init__(self, parent, feature, config, recurring=()):
        super().__init__(parent)
        self.setWindowTitle('Exclusiones de ' + feature)
        self.original = config
        legacy, rules = scoped_parts(config)
        self.rules = [dict(row) for row in rules]
        # Whole-day legacy rules can be edited normally using their old scope.
        for tag in ('days', 'dates'):
            if legacy.get(tag):
                self.rules.insert(0, {tag: list(legacy[tag]), 'hours': None, 'reason': ''})
        self.legacy_hours = list(legacy.get('hours', ()))
        self.recurring = set(recurring)
        self.changed = False
        layout = QVBoxLayout(self)
        note = QLabel('Elige primero los días o fechas. Después indica si se omite el día entero o solo algunas horas de esos días.', self)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.summary = QLabel(self)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.legacy_summary = QLabel(self)
        self.legacy_summary.setWordWrap(True)
        layout.addWidget(self.legacy_summary)
        self.remove_legacy = QPushButton('Quitar exclusión antigua por horas', self)
        self.remove_legacy.clicked.connect(self._remove_legacy)
        layout.addWidget(self.remove_legacy)
        self.items = QListWidget(self)
        self.items.setAccessibleName('Reglas de exclusión de ' + feature)
        layout.addWidget(self.items)
        row = QHBoxLayout()
        for label, callback in (('Añadir regla…', lambda: self._edit(-1)), ('Editar regla…', self._edit_current),
                                ('Quitar regla', self._remove)):
            button = QPushButton(label, self)
            button.clicked.connect(callback)
            row.addWidget(button)
        self.items.itemDoubleClicked.connect(lambda *_: self._edit_current())
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.button(QDialogButtonBox.Ok).setText('Guardar exclusiones')
        buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(650, 370)
        self.refresh()

    def refresh(self):
        current = self.items.currentRow()
        self.items.clear()
        self.items.addItems([_description(row) for row in self.rules])
        if self.items.count():
            self.items.setCurrentRow(min(max(current, 0), self.items.count()-1))
        legacy = 'Exclusión antigua activa todos los días: ' + ', '.join(f'{h:02d}:00' for h in self.legacy_hours)
        self.legacy_summary.setText(legacy)
        self.legacy_summary.setVisible(bool(self.legacy_hours))
        self.remove_legacy.setVisible(bool(self.legacy_hours))
        dead = self.recurring and self.recurring <= _recurring_mask({'hours': self.legacy_hours}, self.rules)
        text = 'Ninguna hora programada recurrente queda disponible.' if dead else ''
        self.summary.setText(text)
        self.summary.setAccessibleName(text)
        self.summary.setVisible(bool(text))

    def _remove_legacy(self):
        if QMessageBox.question(self, self.windowTitle(),
                'Quitar esta exclusión puede volver a habilitar los pases de esas horas en los días sin otra regla. ¿Quieres quitarla?',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.legacy_hours.clear()
        self.changed = True
        self.refresh()

    def _edit_current(self):
        index = self.items.currentRow()
        if index >= 0:
            self._edit(index)

    def _edit(self, index):
        dialog = ScopedRuleDialog(self, self.rules[index] if index >= 0 else {})
        if dialog.exec() != QDialog.Accepted:
            return
        candidate = list(self.rules)
        if index < 0:
            candidate.append(dialog.result_rule)
        else:
            candidate[index] = dialog.result_rule
        if not prevents_global_hours(candidate):
            QMessageBox.warning(self, self.windowTitle(), 'Las reglas combinadas excluyen alguna hora todos los días. Elige solo los días que correspondan.')
            return
        self.rules = candidate
        self.changed = True
        self.refresh()

    def _remove(self):
        index = self.items.currentRow()
        if index >= 0:
            self.rules.pop(index)
            self.changed = True
            self.refresh()

    def _validate(self):
        if not self.changed:
            self.result_config = self.original
            self.accept()
            return
        legacy = {'hours': self.legacy_hours}
        if self.recurring and self.recurring <= _recurring_mask(legacy, self.rules):
            if QMessageBox.question(self, self.windowTitle(),
                    'Estas exclusiones dejan sin pases recurrentes al gestor. ¿Guardar de todos modos?',
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        if any(row.get('hours') is not None for row in self.rules):
            if QMessageBox.question(self, self.windowTitle(),
                    'En versiones antiguas de Broadcaster, las horas de estas reglas se protegerán excluyendo esos días completos. ¿Guardar las reglas?',
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        self.result_config = make_config(legacy, self.rules)
        self.accept()
