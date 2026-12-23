"""Exclusiones independientes de Publicidad, Informativos y Promos."""
from datetime import date
import re

from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPushButton, QVBoxLayout, QWidget)

DAYS = ('Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo')
SCOPED = 'scoped_v1'
SCOPED_ANNUAL = 'scoped_v2'
PUBLICIDAD_MINUTE_DATES = 'publicidad_minute_dates_v1'
MONTHS = ('enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio',
          'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre')


def _annual_date(month, day):
    # A leap year accepts 29 February without moving it in other years.
    return date(2000, month, day).isoformat()[5:]


def _valid_annual_date(value):
    try:
        return isinstance(value,str) and len(value)==5 and date.fromisoformat('2000-'+value).isoformat()[5:]==value
    except ValueError:
        return False


def _project_annual_dates(rules, today):
    # Fallback for old builds that know only dated exclusions. New builds
    # always evaluate the month and day against the occurrence's own year.
    for value in {day for row in rules for day in row.get('annual_dates', ())}:
        for year in range(today.year,min(9999,today.year+2)+1):
            try:
                yield date.fromisoformat(f'{year:04d}-{value}').isoformat()
            except ValueError:  # 29 February in a non-leap year
                continue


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



def parse_minutes(text):
    values = [part.strip() for part in text.split(',')]
    if not all(re.fullmatch(r'[0-9]{1,2}', value) and int(value) < 60 for value in values):
        raise ValueError('Escribe minutos de 00 a 59, separados por comas.')
    return sorted({int(value) for value in values})


def publicidad_minute_rules(config):
    rows = config.get(PUBLICIDAD_MINUTE_DATES, ())
    if not isinstance(rows, list):
        return []
    def valid(row):
        if not isinstance(row, dict):
            return False
        dates, minutes = row.get('dates'), row.get('minutes')
        if not isinstance(dates, list) or len(dates) != 1 or not isinstance(dates[0], str):
            return False
        try:
            if date.fromisoformat(dates[0]).isoformat() != dates[0]:
                return False
        except ValueError:
            return False
        return (isinstance(minutes, list) and bool(minutes)
                and all(type(minute) is int and 0 <= minute < 60 for minute in minutes))
    return [row for row in rows if valid(row)]


def publicidad_minute_excluded(scheduled_at, config):
    """Only the scheduled minute, never the actual time of a delayed pass."""
    if scheduled_at is None:
        return False
    day = scheduled_at.date().isoformat()
    return any(day in row['dates'] and scheduled_at.minute in row['minutes']
               for row in publicidad_minute_rules(config))


def scoped_parts(config):
    def authored_part(version, annual=False):
        authored = config.get(version)
        if not isinstance(authored,dict) or not isinstance(authored.get('legacy'),dict) or not isinstance(authored.get('rules'),list):
            return None
        def allowed(row):
            return ((isinstance(row.get('days'),list) or isinstance(row.get('dates'),list)
                     or (annual and isinstance(row.get('annual_dates'),list)
                         and bool(row['annual_dates']) and all(map(_valid_annual_date,row['annual_dates']))))
                    and (row.get('hours') is None or isinstance(row['hours'],list)))
        rules = authored['rules']
        if all(isinstance(row,dict) and allowed(row) for row in rules):
            return authored['legacy'],rules
        return None
    # The next older representation remains a conservative rollback copy.
    return authored_part(SCOPED_ANNUAL,True) or authored_part(SCOPED) or (config, [])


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
        matched = (day in rule.get('days', ()) or day_iso in rule.get('dates', ())
                   or day_iso[5:] in rule.get('annual_dates', ()))
        if matched and (rule.get('hours') is None or hour in rule['hours']):
            return 'día o fecha completos' if rule.get('hours') is None else 'hora de un día o fecha concretos'
    return ''


def excluded(when, config):
    return bool(exclusion_reason(when, config))


def make_config(legacy, rules, *, today=None):
    """Keep a legacy rollback copy without changing the author's exact rules."""
    old = {key: list(legacy.get(key, ())) for key in ('days', 'dates', 'hours')}
    if not rules:
        return old
    authored = {'legacy': old, 'rules': [dict(row) for row in rules]}
    has_annual = any(row.get('annual_dates') for row in rules)
    if not has_annual:
        compat = authored
    else:
        dates = set(old['dates']) | set(_project_annual_dates(rules, today or date.today()))
        compat = {'legacy': dict(old, dates=sorted(dates)),
                  'rules': [dict(row) for row in rules if not row.get('annual_dates')]}
    result = dict(days=sorted(set(old['days']) | {day for row in rules for day in row.get('days', ())}),
                  dates=sorted(set(compat['legacy']['dates']) | {day for row in rules for day in row.get('dates', ())}),
                  hours=list(old['hours']), **{SCOPED: compat})
    if has_annual:
        result[SCOPED_ANNUAL] = authored
    return result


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
        dates = describe_exclusion_dates(rule)
    if 'minutes' in rule:
        span = 'minutos ' + ', '.join(f'{minute:02d}' for minute in rule['minutes']) + ' de cada hora'
        reason = rule.get('reason', '')
        return f'{dates}; {span}' + (f'; {reason}' if reason else '')
    hours = rule.get('hours')
    span = 'día completo' if hours is None else 'horas ' + ', '.join(f'{h:02d}:00' for h in hours)
    reason = rule.get('reason', '')
    return f'{dates}; {span}' + (f'; {reason}' if reason else '')


class DateExclusionFields:
    """The same date inputs and validation for each exclusion manager."""
    def __init__(self, parent, form, row, *, absolute=False, context='', allow_empty=True):
        self.form = form
        self.absolute = absolute
        self.allow_empty = allow_empty
        def date_field(label, length, hint, maximum):
            field = QLineEdit(parent)
            field.setMaxLength(length)
            field.setValidator(QIntValidator(1,maximum,field))
            field.setAccessibleName(label + (' de '+context if context else ''))
            field.setAccessibleDescription(hint)
            field.setPlaceholderText('DD' if label=='Día' else 'MM' if label=='Mes' else 'AAAA')
            form.addRow(label,field)
            return field
        self.day = date_field('Día',2,'Día del mes en dos cifras, de 01 a 31.',31)
        self.month = date_field('Mes',2,'Mes en dos cifras, de 01 a 12.',12)
        self.year = date_field('Año',4,'Año de cuatro cifras.',9999) if absolute else date_field('Año (opcional)',4,'Deja el año vacío para repetir cada año.',9999)
        original = next(iter(row.get('dates',())),None)
        repeated = next(iter(row.get('annual_dates',())),None)
        if original or repeated:
            chosen = date.fromisoformat(original or '2000-'+repeated)
            self.day.setText(f'{chosen.day:02d}')
            self.month.setText(f'{chosen.month:02d}')
            if original:
                self.year.setText(f'{chosen.year:04d}')
        self.fields = (self.day,self.month,self.year)

    def show_fields(self,visible):
        for field in self.fields:
            self.form.setRowVisible(field,visible)

    def value(self):
        if self.absolute and self.allow_empty and not any(field.text() for field in self.fields):
            return 'dates',[]
        if not self.month.hasAcceptableInput() or not self.day.hasAcceptableInput():
            raise ValueError('Escribe el día y el mes.')
        month,day = int(self.month.text()),int(self.day.text())
        year = self.year.text()
        if self.absolute and not year:
            raise ValueError('Para fijar una fecha de inicio o caducidad, escribe el año con cuatro cifras.')
        if year and (len(year)!=4 or not self.year.hasAcceptableInput()):
            raise ValueError('Escribe el año con cuatro cifras.' if self.absolute else
                             'Escribe el año con cuatro cifras, o déjalo vacío para repetir cada año.')
        try:
            if not year:
                tag, scope = 'annual_dates', [_annual_date(month,day)]
            else:
                tag, scope = 'dates', [date(int(year),month,day).isoformat()]
        except ValueError:
            raise ValueError('Ese día no existe para el mes y el año elegidos.') from None
        return tag,scope


def describe_exclusion_dates(rule):
    if rule.get('annual_dates'):
        return ', '.join(f'{int(value[3:])} de {MONTHS[int(value[:2])-1]} de cada año'
                         for value in rule['annual_dates'] if _valid_annual_date(value))
    return ', '.join(rule.get('dates', ()))


class ScopedRuleDialog(QDialog):
    def __init__(self, parent, row, *, date_fields=False, allow_minutes=False):
        super().__init__(parent)
        self.date_fields = date_fields
        self.allow_minutes = allow_minutes and date_fields
        self.setWindowTitle('Regla de exclusión')
        if date_fields:
            self.setMinimumWidth(425)
        form = QFormLayout(self)
        self.scope = QComboBox(self)
        self.scope.addItem('Días de la semana', 'days')
        self.scope.addItem('Una fecha' if date_fields else 'Fechas concretas', 'dates')
        self.scope.setAccessibleName('Aplicar exclusión a')
        self.scope.setCurrentIndex(int(bool(row.get('dates') or row.get('annual_dates'))))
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
        if self.date_fields:
            self.date = DateExclusionFields(self,form,row)
            self.date_help = QLabel('Para repetir cada año, deja el año vacío.',self)
            self.date_help.setWordWrap(True)
            form.addRow(self.date_help)
            for field in self.date.fields:
                field.textChanged.connect(self.refresh)
        else:
            self.dates = QLineEdit(', '.join(row.get('dates', ())), self)
            self.dates.setAccessibleName('Fechas escogidas, AAAA-MM-DD separadas por comas')
            form.addRow('Fechas (AAAA-MM-DD)', self.dates)
            self.dates.textChanged.connect(self.refresh)
        self.span = QComboBox(self)
        self.span.addItem('Día completo', 'full')
        self.span.addItem('Solo algunas horas', 'hours')
        if self.allow_minutes:
            self.span.addItem('Solo algunos minutos de cada hora', 'minutes')
        self.span.setAccessibleName('Alcance dentro de los días escogidos')
        self.span.setCurrentIndex(2 if self.allow_minutes and 'minutes' in row else int(row.get('hours') is not None))
        form.addRow('Alcance', self.span)
        self.hours = QLineEdit(', '.join(f'{hour:02d}' for hour in (row.get('hours') or ())), self)
        self.hours.setAccessibleName('Horas completas de los días escogidos, de 00 a 23')
        form.addRow('Horas completas (00 a 23)', self.hours)
        if self.allow_minutes:
            self.minutes = QLineEdit(', '.join(f'{minute:02d}' for minute in row.get('minutes', ())), self)
            self.minutes.setAccessibleName('Minutos de cada hora (00 a 59, separados por comas)')
            form.addRow('Minutos de cada hora (00 a 59)', self.minutes)
            self.minutes.textChanged.connect(self.refresh)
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
        for field in (self.hours, self.reason):
            field.textChanged.connect(self.refresh)
        for field in (self.scope, self.span):
            field.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def _row(self):
        tag = self.scope.currentData()
        if tag == 'days':
            scope = [i for i, field in enumerate(self.days) if field.isChecked()]
        elif not self.date_fields:
            scope = parse_dates(self.dates.text())
        else:
            tag,scope = self.date.value()
        if not scope:
            raise ValueError('Escoge al menos un día de la semana o una fecha concreta.')
        if self.span.currentData() == 'minutes':
            if tag != 'dates':
                raise ValueError('Para excluir minutos, elige Una fecha y escribe el año.')
            return {tag: scope, 'minutes': parse_minutes(self.minutes.text()), 'reason': self.reason.text().strip()}
        hours = None if self.span.currentData() == 'full' else parse_hours(self.hours.text())
        if hours == []:
            raise ValueError('Indica qué horas completas quieres excluir de esos días.')
        return {tag: scope, 'hours': hours, 'reason': self.reason.text().strip()}

    def refresh(self, *_):
        self.day_group.setEnabled(self.scope.currentData() == 'days')
        show_date = self.scope.currentData() == 'dates'
        if self.date_fields:
            self.date.form.setRowVisible(self.day_group,not show_date)
            self.date.form.setRowVisible(self.date_help,show_date)
            self.date.show_fields(show_date)
        else:
            self.dates.setEnabled(show_date)
        self.hours.setEnabled(self.span.currentData() == 'hours')
        if self.allow_minutes:
            minute_mode = self.span.currentData() == 'minutes'
            self.date.form.setRowVisible(self.minutes, minute_mode)
            self.date.form.setRowVisible(self.hours, not minute_mode)
            year_label = self.date.form.labelForField(self.date.year)
            year_label.setText('Año' if minute_mode else 'Año (opcional)')
            self.date.year.setAccessibleName(year_label.text())
            self.date.year.setAccessibleDescription('Año obligatorio de cuatro cifras.' if minute_mode
                                                   else 'Deja el año vacío para repetir cada año.')
            self.date_help.setText('Escribe el año para que solo se aplique en esa fecha.' if minute_mode
                                   else 'Para repetir cada año, deja el año vacío.')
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
    def __init__(self, parent, feature, config, recurring=(), *, date_fields=True, legacy_consumer=True, allow_minutes=False):
        super().__init__(parent)
        self.setWindowTitle('Exclusiones de ' + feature)
        self.original = config
        self.date_fields = date_fields
        self.legacy_consumer = legacy_consumer
        self.allow_minutes = allow_minutes
        legacy, rules = scoped_parts(config)
        self.rules = [dict(row) for row in rules]
        if self.allow_minutes:
            self.rules.extend(dict(row) for row in publicidad_minute_rules(config))
        # Whole-day legacy rules can be edited normally using their old scope.
        for tag in ('days', 'dates'):
            if legacy.get(tag):
                self.rules.insert(0, {tag: list(legacy[tag]), 'hours': None, 'reason': ''})
        if date_fields:
            editable = []
            for row in self.rules:
                base = {key: value for key,value in row.items() if key not in ('days','dates','annual_dates')}
                if row.get('days'):
                    editable.append(dict(base,days=row['days']))
                for tag in ('dates','annual_dates'):
                    editable.extend(dict(base, **{tag:[value]}) for value in row.get(tag,()))
            self.rules = editable
        self.legacy_hours = list(legacy.get('hours', ()))
        self._original_ordinary = [dict(row) for row in self.rules if 'minutes' not in row]
        self._original_legacy_hours = list(self.legacy_hours)
        self.recurring = set(recurring)
        self.changed = False
        layout = QVBoxLayout(self)
        note = QLabel('Elige primero los días o fechas. Después indica si se omite el día entero o solo algunas horas de esos días.', self)
        if self.allow_minutes:
            note.setText(note.text() + ' Para una fecha con año también puedes excluir solo algunos minutos de cada hora.')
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
        dialog = ScopedRuleDialog(self, self.rules[index] if index >= 0 else {}, date_fields=self.date_fields, allow_minutes=self.allow_minutes)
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
        compatibility = []
        minute_rules = [row for row in self.rules if 'minutes' in row]
        ordinary_rules = [row for row in self.rules if 'minutes' not in row]
        ordinary_changed = ordinary_rules != self._original_ordinary or self.legacy_hours != self._original_legacy_hours
        if ordinary_changed and ordinary_rules and not self.legacy_consumer:
            compatibility.append('Las versiones anteriores a esta no aplican las exclusiones de este gestor.')
        if ordinary_changed and self.legacy_consumer and any(row.get('annual_dates') for row in ordinary_rules):
            last_year = min(9999,date.today().year+2)
            compatibility.append(f'En versiones antiguas, las fechas anuales se protegerán como días completos hasta {last_year}, inclusive.')
        if ordinary_changed and self.legacy_consumer and any(row.get('hours') is not None and not row.get('annual_dates') for row in ordinary_rules):
            compatibility.append('En versiones antiguas, las demás reglas por horas excluirán esos días completos.')
        if compatibility and QMessageBox.question(self,self.windowTitle(),
                ' '.join(compatibility)+' ¿Guardar las reglas?',
                QMessageBox.Yes | QMessageBox.No,QMessageBox.No) != QMessageBox.Yes:
            return
        self.result_config = (dict(self.original) if self.allow_minutes and not ordinary_changed
                              else make_config(legacy, ordinary_rules))
        if self.allow_minutes:
            self.result_config.pop(PUBLICIDAD_MINUTE_DATES, None)
            if minute_rules:
                self.result_config[PUBLICIDAD_MINUTE_DATES] = minute_rules
        self.accept()
