"""Pestañas de Publicidad y Rellenos dentro de Configuración > Locuciones."""
from copy import deepcopy
import os
from datetime import datetime, date, time
import re
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QGridLayout, QGroupBox, QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)
import publicidad
from programme_exclusions import ExclusionsDialog, excluded, programme_status, weekly_slots


def windows(text):
    result = []
    for entry in text.split(';'):
        days, span = entry.strip().split('@', 1)
        start, end = span.strip().split('-', 1)
        valid_days = [int(n)-1 for n in days.split(',')]
        if not all(0 <= d <= 6 for d in valid_days):
            raise ValueError('Días: 1 (lunes) a 7 (domingo).')
        result.append(dict(days=valid_days, start=time.fromisoformat(start).isoformat(), end=time.fromisoformat(end).isoformat()))
    return result


def describe_windows(items):
    return '; '.join(','.join(str(d+1) for d in x['days'])+'@'+x['start']+'-'+x['end'] for x in items)


class WeekdayChecks(QGroupBox):
    def __init__(self, selected, parent=None):
        super().__init__('Días de la semana', parent)
        self.setAccessibleName('Días de la semana')
        layout = QGridLayout(self)
        self.checks = []
        for number, day in enumerate(publicidad.DAY_NAMES, 1):
            label = day.capitalize()
            check = QCheckBox(label, self)
            check.setAccessibleName(label)
            check.setChecked(number in selected)
            layout.addWidget(check, (number - 1) // 4, (number - 1) % 4)
            self.checks.append(check)

    def days(self):
        return [number for number, check in enumerate(self.checks, 1) if check.isChecked()]


def _clock_numbers(text, maximum):
    values = [part.strip() for part in text.split(',')]
    if any(not re.fullmatch(r'[0-9]{1,2}', part) or int(part) > maximum for part in values):
        raise ValueError('Lista de horas o minutos no válida')
    return sorted({int(value) for value in values})


def _schedule_values(rows):
    seed = rows[0]
    fields = ('name', 'days', 'immediate', 'wait_minutes', 'wait_seconds')
    if any(any(row.get(key) != seed.get(key) for key in fields) for row in rows):
        raise ValueError('El grupo contiene ajustes distintos')
    days = seed['days']
    weekdays = [int(day) for day in (days.split(',') if isinstance(days, str) else days)]
    clock = [time.fromisoformat(row['time']) for row in rows]
    if any(at.tzinfo is not None or at.microsecond for at in clock):
        raise ValueError('Hora no compatible con el editor')
    hours, minutes = sorted({at.hour for at in clock}), sorted({at.minute for at in clock})
    seconds = sorted({at.second for at in clock})
    if ({(at.hour, at.minute, at.second) for at in clock} !=
            {(h, m, sec) for h in hours for m in minutes for sec in seconds}
            or len(clock) != len(hours) * len(minutes) * len(seconds)):
        raise ValueError('El grupo ya no contiene todas las combinaciones')
    return dict(seed, weekdays=weekdays,
                hours=','.join(map(str, hours)), minutes=','.join(map(str, minutes)),
                seconds=','.join(map(str, seconds)))


def _schedule_groups(rows):
    """La 530 todavía lee cada pase del grupo como un horario individual."""
    buckets = {}
    for index, row in enumerate(rows):
        group = row.get('_editor_schedule_group')
        key = group if isinstance(group, str) and group else index
        buckets.setdefault(key, []).append(index)
    result = []
    for indices in buckets.values():
        try:
            _schedule_values([rows[index] for index in indices])
        except (AttributeError, KeyError, TypeError, ValueError):
            result.extend([index] for index in indices)
        else:
            result.append(indices)
    return sorted(result, key=lambda indices: indices[0])


def _schedule_rows(values, group):
    if not values['name'] or not values['weekdays']:
        raise ValueError('Falta el nombre o algún día')
    hours = _clock_numbers(values['hours'], 23)
    minutes = _clock_numbers(values['minutes'], 59)
    seconds = _clock_numbers(values['seconds'], 59)
    shared = {key: values[key] for key in ('name', 'immediate', 'wait_minutes', 'wait_seconds')}
    shared['days'] = ','.join(map(str, values['weekdays']))
    return [dict(shared, time=time(hour, minute, second).isoformat(), _editor_schedule_group=group)
            for hour in hours for minute in minutes for second in seconds]


_AUDIO_FILTER = 'Audio (*.mp3 *.wav *.ogg *.flac *.aac *.m4a *.wma *.opus *.alac *.aiff *.aif);;Todos los archivos (*)'


def _path_controls(field, label, mode, *, append=False, file_filter=None):
    """Keep text edition and add the native picker just after it in tab order."""
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    browse = QPushButton('Examinar...')
    browse.setAccessibleName('Examinar: ' + label)
    def pick():
        current = field.text().strip()
        if append:
            current = current.split('|')[-1].strip()
        folder = mode() if callable(mode) else mode
        if folder:
            selected = QFileDialog.getExistingDirectory(field, 'Elegir carpeta: ' + label, current)
        else:
            initial = current if os.path.isdir(current) else os.path.dirname(current)
            chosen_filter = file_filter() if callable(file_filter) else file_filter
            selected, _ = QFileDialog.getOpenFileName(field, 'Elegir archivo: ' + label, initial, chosen_filter or _AUDIO_FILTER)
        if selected and append:
            previous = [part.strip() for part in field.text().split('|') if part.strip()]
            if os.path.normcase(os.path.normpath(selected)) not in {os.path.normcase(os.path.normpath(p)) for p in previous}:
                field.setText(' | '.join([*previous, selected]))
        elif selected:
            field.setText(selected)
        browse.setFocus()
    browse.clicked.connect(pick)
    layout.addWidget(field)
    layout.addWidget(browse)
    return layout, browse


def _spot_windows_for_rollback(slots):
    """Old builds can use the programmed minute as a narrow compatibility window."""
    result = []
    for hour in slots['hours']:
        for minute in slots['minutes']:
            end = (hour * 60 + minute + 1) % 1440
            result.append(dict(days=slots['days'], start=time(hour, minute).isoformat(),
                               end=time(end // 60, end % 60).isoformat()))
    return result


class Table(QDialog):
    def __init__(self, parent, label, fields, item, parse):
        super().__init__(parent)
        self.setWindowTitle(label)
        self.fields, self.parse = {}, parse
        form = QFormLayout(self)
        for key, caption, default in fields:
            if key == "weekdays":
                field = WeekdayChecks(item.get(key, default), self)
            elif type(default) is bool:
                field = QCheckBox(self)
                field.setChecked(item.get(key,default))
            elif isinstance(default, tuple):
                field = QComboBox(self)
                for shown, stored in default:
                    field.addItem(shown, stored)
                field.setCurrentIndex(max(0, field.findData(item.get(key))))
            else:
                if type(default) is int:
                    field=QSpinBox(self)
                    field.setRange(0,60 if key=='wait_minutes' else 59)
                    field.setValue(item.get(key,default))
                else:
                    field = QLineEdit(str(item.get(key, default)), self)
            field.setAccessibleName(caption)
            self.fields[key] = field
            if isinstance(field, WeekdayChecks):
                form.addRow(field)
            else:
                form.addRow(caption+':', field)
        if {'immediate','wait_minutes','wait_seconds'} <= self.fields.keys():
            immediate, minute, second = (self.fields[key] for key in ('immediate','wait_minutes','wait_seconds'))
            def refresh(*_):
                minute.setEnabled(not immediate.isChecked())
                second.setEnabled(not immediate.isChecked() and minute.value() < 60)
                if minute.value() == 60: second.setValue(0)
            immediate.toggled.connect(refresh)
            minute.valueChanged.connect(refresh)
            refresh()
            note=QLabel('Al superar el máximo, el bloque se descarta. Cero deja la espera sin límite, igual que en el Planificador.',self)
            note.setWordWrap(True)
            form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def add_browse(self, key, label, mode, *, append=False, file_filter=None):
        field = self.fields[key]
        form = self.layout()
        row, _ = form.getWidgetPosition(field)
        form.removeWidget(field)
        controls, browse = _path_controls(field, label, mode, append=append, file_filter=file_filter)
        form.setLayout(row, QFormLayout.FieldRole, controls)
        # Reinsert the same field and button into the keyboard order.
        self.setTabOrder(field, browse)
        following = list(self.fields)[list(self.fields).index(key) + 1:]
        if following:
            next_field = self.fields[following[0]]
            if isinstance(next_field, WeekdayChecks):
                next_field = next_field.checks[0]
            self.setTabOrder(browse, next_field)
        return browse

    def _validate(self):
        def field_value(field):
            if isinstance(field, WeekdayChecks):
                return field.days()
            if isinstance(field, QCheckBox):
                return field.isChecked()
            if isinstance(field, QComboBox):
                return field.currentData()
            if isinstance(field, QSpinBox):
                return field.value()
            return field.text().strip()
        try:
            self.result_item = self.parse({key: field_value(field) for key, field in self.fields.items()})
        except (ValueError, TypeError):
            QMessageBox.warning(self, self.windowTitle(), 'Revisa los valores. Usa los formatos indicados junto a cada campo.')
            return
        self.accept()


_JINGLE_PLACEMENTS = {
    'opening': 'Al abrir el bloque',
    'before-position': 'Antes de una posición',
    'after-position': 'Después de una posición',
    'after-last-spot': 'Después de la última cuña',
    'before-tone': 'Antes de un tono',
    'after-tone': 'Después de un tono',
}


_SAVED_PLACEMENTS = {'legacy-opening': 'Apertura guardada', 'legacy-second': 'Posición 1 guardada (cuenta como posición)'}


class JingleEditor(QDialog):
    def __init__(self, parent, item, actions):
        super().__init__(parent)
        self.setWindowTitle('Editar jingle de Publicidad' if item else 'Añadir jingle de Publicidad')
        self.resize(630,320)
        self.result_item = None
        self.original = dict(item)
        form = QFormLayout(self)
        self.name = QLineEdit(item.get('name', ''), self)
        self.name.setAccessibleName('Nombre del jingle')
        form.addRow('Nombre:', self.name)
        self.source = QComboBox(self)
        self.source.setAccessibleName('Origen del jingle')
        self.source.addItem('Archivo fijo', 'file')
        self.source.addItem('Carpetas aleatorias', 'folders')
        self.source.setCurrentIndex(0 if item.get('file') else 1)
        form.addRow('Origen:', self.source)
        self.file = QLineEdit(item.get('file', ''), self)
        self.file.setAccessibleName('Archivo del jingle')
        file_picker, _ = _path_controls(self.file, 'Archivo del jingle', False)
        form.addRow('Archivo:', file_picker)
        self.folders = QLineEdit(' | '.join(item.get('folders', ())), self)
        self.folders.setAccessibleName('Carpetas aleatorias del jingle')
        folder_picker, _ = _path_controls(self.folders, 'Carpetas aleatorias del jingle', True, append=True)
        form.addRow('Carpetas:', folder_picker)
        self.placement = QComboBox(self)
        self.placement.setAccessibleName('Ubicación del jingle en el bloque')
        for key, caption in _JINGLE_PLACEMENTS.items():
            self.placement.addItem(caption, key)
        anchor = item.get('anchor') or 'opening'
        if self.placement.findData(anchor) < 0:
            self.placement.addItem(_SAVED_PLACEMENTS.get(anchor, 'Ubicación anterior guardada'), anchor)
        self.placement.setCurrentIndex(self.placement.findData(anchor))
        form.addRow('Ubicación:', self.placement)
        self.position = QSpinBox(self)
        self.position.setRange(1, 2147483647)
        self.position.setValue(item.get('target', 1) if isinstance(item.get('target'), int) else 1)
        self.position.setAccessibleName('Número de posición')
        form.addRow('Posición:', self.position)
        self.tone = QComboBox(self)
        self.tone.setEditable(True)
        self.tone.setAccessibleName('Secuencia del tono')
        self.tone.addItems(list(dict.fromkeys(action['value'] for action in actions if action.get('value'))))
        self.tone.setEditText(str(item['target']) if item.get('target') and item.get('anchor', '').endswith('-tone') else '')
        form.addRow('Tono:', self.tone)
        self.note = QLabel('Los jingles no cambian la numeración guardada de las cuñas ni de sus acciones.', self)
        self.note.setWordWrap(True)
        form.addRow(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        def refresh():
            form.setRowVisible(file_picker, self.source.currentData() == 'file')
            form.setRowVisible(folder_picker, self.source.currentData() == 'folders')
            anchor = self.placement.currentData()
            form.setRowVisible(self.position, anchor.endswith('-position'))
            form.setRowVisible(self.tone, anchor.endswith('-tone'))
        self.source.currentIndexChanged.connect(refresh)
        self.placement.currentIndexChanged.connect(refresh)
        refresh()

    def _validate(self):
        name = self.name.text().strip()
        anchor = self.placement.currentData()
        target = self.position.value() if anchor.endswith('-position') else self.tone.currentText().strip() if anchor.endswith('-tone') else None
        folders = list(dict.fromkeys(folder.strip() for folder in self.folders.text().split('|') if folder.strip()))
        file = self.file.text().strip()
        fixed = self.source.currentData() == 'file'
        if not name or not (file if fixed else folders) or (anchor.endswith('-tone') and not target):
            QMessageBox.warning(self, self.windowTitle(), 'Indica un nombre, un origen y, si aplica, el tono.')
            return
        self.result_item = dict(self.original, name=name, anchor=anchor, target=target)
        if anchor == 'after-position' and (self.original.get('anchor'), self.original.get('target')) != (anchor, target):
            self.result_item['includes_legacy_second'] = True
        self.result_item.pop('folders', None)
        self.result_item.pop('file', None)
        if fixed:
            self.result_item['file'] = file
        else:
            self.result_item['folders'] = folders
        self.accept()


class PublicidadPanel(QWidget):
    """Edita la configuración viva; cada cambio se guarda al momento con on_change."""
    def __init__(self, parent, config, on_change, mode='publicidad', *, enabled=True, on_enabled=None):
        super().__init__(parent)
        self.mode = mode
        self.on_change = on_change
        self.on_enabled = on_enabled
        self.draft = config if isinstance(config, dict) else {'spots': [], 'times': [], 'block': {'actions': []}}
        self.draft.setdefault('fillers', [])
        self.draft.setdefault('general', [])
        self.draft['general']=self.draft['general'][:1]
        root = QVBoxLayout(self)
        if mode == 'publicidad':
            self.enabled_box = QCheckBox('Activar Publicidad', self)
            self.enabled_box.setChecked(bool(enabled))
            self.enabled_box.toggled.connect(self._enabled_toggled)
            root.addWidget(self.enabled_box)
            root.addWidget(QLabel('Con Publicidad activada, cada horario suena en antena con sus cuñas, jingles, acciones y rellenos. La vista previa solo simula el orden.', self))
            duration_bar = QHBoxLayout()
            self.duration_status = QLabel(self)
            duration_bar.addWidget(self.duration_status, 1)
            set_duration = QPushButton('Ajustar duración del bloque…', self)
            set_duration.clicked.connect(self._edit_duration)
            duration_bar.addWidget(set_duration)
            root.addLayout(duration_bar)
            self.exclusions_status = QLabel(self)
            self.exclusions_status.setWordWrap(True)
            root.addWidget(self.exclusions_status)
        else:
            root.addWidget(QLabel('Rellenos de los bloques de Publicidad. Suenan solo cuando falta tiempo en el bloque y coinciden día, hora, fecha y bloque; si no aplica ninguno, suena el relleno general, y si no hay, silencio.', self))
        tabs = QTabWidget(self); tabs.setAccessibleName('Apartados de Publicidad'); root.addWidget(tabs)
        self.pages = {}
        sections = (('spots','Cuñas'),('times','Horarios de publicidad'),('actions','Acciones')) if mode == 'publicidad' else (('fillers','Rellenos'),)
        for key,label in sections:
            page = QWidget(tabs); layout = QVBoxLayout(page)
            listing = QListWidget(page); listing.setAccessibleName(label); layout.addWidget(listing)
            row=QHBoxLayout(); layout.addLayout(row)
            for action, title in (('add','Añadir'),('edit','Editar'),('remove','Quitar')):
                b=QPushButton(title,page);b.setAccessibleName(f'{title}: {label}');row.addWidget(b)
                b.clicked.connect(lambda checked=False, k=key, a=action:self.modify(k,a))
            tabs.addTab(page,label); self.pages[key]=listing
        if mode == 'publicidad':
            page=QWidget(tabs); layout=QVBoxLayout(page)
            note=QLabel('Elige un archivo o carpetas para cada jingle y colócalo en el bloque.', page)
            note.setWordWrap(True)
            layout.addWidget(note)
            self.jingle_list = QListWidget(page)
            self.jingle_list.setAccessibleName('Gestor único de jingles de Publicidad')
            layout.addWidget(self.jingle_list)
            row=QHBoxLayout();layout.addLayout(row)
            for mode,label in (('add','Añadir jingle'),('edit','Editar jingle'),('remove','Quitar jingle')):
                button=QPushButton(label,page);row.addWidget(button)
                button.clicked.connect(lambda checked=False, mode=mode:self._change_jingle(mode))
            self.jingle_list.itemActivated.connect(lambda _:self._change_jingle('edit'))
            self._refresh_jingles()
            tabs.addTab(page,'Jingles')
            page=QWidget(tabs);layout=QVBoxLayout(page)
            self.preview_at=QLineEdit(datetime.now().isoformat(timespec='minutes'),page);self.preview_at.setAccessibleName('Fecha y hora ficticias, formato ISO');layout.addWidget(self.preview_at)
            b=QPushButton('Calcular orden de prueba',page);b.clicked.connect(self.render_preview);layout.addWidget(b)
            lab=QPushButton('Ensayar lista única de posiciones',page);lab.clicked.connect(self._positions_lab);layout.addWidget(lab)
            self.hourly_voice=QCheckBox('Simular una locución horaria activa',page);layout.addWidget(self.hourly_voice)
            self.playlist_playing=QCheckBox('Simular una canción de la playlist sonando',page);layout.addWidget(self.playlist_playing)
            self.output=QListWidget(page);self.output.setAccessibleName('Orden de emisión simulado');layout.addWidget(self.output)
            tabs.addTab(page,'Vista previa')
            exclusions=QPushButton('Gestionar exclusiones de Publicidad',self);exclusions.clicked.connect(self._exclusions);root.addWidget(exclusions)
        else:
            page=QWidget(tabs);layout=QVBoxLayout(page)
            self.sync=QListWidget(page);self.sync.setAccessibleName('Sincronización de rellenos con los horarios de publicidad');layout.addWidget(self.sync)
            note=QLabel('Cada horario de publicidad con el relleno que estaría activo a su hora. Los horarios se editan en Publicidad.',page);note.setWordWrap(True);layout.addWidget(note)
            tabs.addTab(page,'Sincronización con horarios')
            page=QWidget(tabs);form=QFormLayout(page)
            self.general_field=QLineEdit((self.draft.get('general') or [''])[0],page)
            self.general_field.setAccessibleName('Carpeta del relleno general')
            self.general_field.textChanged.connect(self._general_changed)
            controls, browse = _path_controls(self.general_field, 'Carpeta del relleno general', True)
            form.addRow('Carpeta del relleno general (se usa solo si falta tiempo y ningún relleno específico aplica; vacío = silencio):', controls)
            page.setTabOrder(self.general_field, browse)
            tabs.addTab(page,'Relleno general')
        self.refresh()

    def _enabled_toggled(self, checked):
        if self.on_enabled is not None:
            self.on_enabled(bool(checked))

    def _changed(self):
        if self.on_change is not None:
            self.on_change()

    def _general_changed(self,text):
        folder=text.strip()
        self.draft['general']=[folder] if folder else []
        self.refresh()
        self._changed()

    def _jingle_rows(self):
        block = self.draft['block']
        legacy = [(key, item) for key, _, _ in publicidad.LEGACY_JINGLES
                  if (item := publicidad.legacy_jingle(block, key)) is not None]
        return legacy + list(enumerate(block.get('jingles', ())))

    def _refresh_jingles(self, selected=0):
        self.jingle_list.clear()
        rows = self._jingle_rows()
        for key, entry in rows:
            anchor = entry.get('anchor')
            placement = _JINGLE_PLACEMENTS.get(anchor, _SAVED_PLACEMENTS.get(anchor, 'Ubicación guardada'))
            self.jingle_list.addItem(f"{entry.get('name', '')}, {placement} {entry.get('target') or ''}, {publicidad.jingle_caption(entry)}")
        if rows:
            self.jingle_list.setCurrentRow(max(0, min(selected, len(rows)-1)))

    def _change_jingle(self, mode):
        row = self.jingle_list.currentRow()
        rows = self._jingle_rows()
        if mode != 'add' and not 0 <= row < len(rows):
            return
        key, old = rows[row] if mode != 'add' else (None, {})
        block = self.draft['block']
        if mode == 'remove':
            if isinstance(key, str):
                block.pop(key, None)
                block.pop(key + '_jingle', None)
            else:
                block['jingles'].pop(key)
        else:
            editor=JingleEditor(self, old, block.get('actions', ()))
            if editor.exec() != QDialog.Accepted:
                return
            replacement = editor.result_item
            if isinstance(key, str) and replacement['anchor'] == old['anchor']:
                # Retain the old timing/numbering; an older build can still
                # read the configured fixed file. New source is read once.
                block[key + '_jingle'] = replacement
                if replacement.get('file'):
                    block[key] = replacement['file']
            elif isinstance(key, int):
                block['jingles'][key] = replacement
            else:
                if key is not None:
                    block.pop(key, None)
                    block.pop(key + '_jingle', None)
                block.setdefault('jingles', []).append(replacement)
                row = len(self._jingle_rows()) - 1
        self._refresh_jingles(row)
        self._changed()

    def _refresh_duration(self):
        if self.mode != 'publicidad':
            return
        block = self.draft['block']
        try:
            closing = publicidad.block_closing_time(block)
        except (TypeError, ValueError):
            closing = None
        configured = block.get('duration_seconds')
        if closing and type(configured) is int and 0 < configured <= 59999:
            text = f'Duración del bloque: {closing} desde el primer audio.'
        elif closing:
            text = f'Duración del bloque: {closing}, indicada en Acciones.'
        else:
            text = 'Duración del bloque: sin límite configurado.'
        self.duration_status.setText(text)
        self.duration_status.setAccessibleName(text)

    def _edit_duration(self):
        block = self.draft['block']
        current = block.get('duration_seconds', 0)
        current = current if type(current) is int and 0 < current <= 59999 else 0
        minutes, seconds = divmod(current, 60)
        dialog = QDialog(self)
        dialog.setWindowTitle('Ajustar duración del bloque de publicidad')
        form = QFormLayout(dialog)
        mins, secs = QSpinBox(dialog), QSpinBox(dialog)
        for field, label, maximum, value in ((mins, 'Duración del bloque, minutos', 999, minutes),
                                             (secs, 'Duración del bloque, segundos', 59, seconds)):
            field.setRange(0, maximum)
            field.setValue(value)
            field.setAccessibleName(label)
            form.addRow(label, field)
        note = QLabel('El tiempo cuenta desde el primer audio, no desde la hora programada. Al llegar a cero se funde el audio y se ejecutan las acciones de cierre que hayas guardado, si las hay. 00:00 deja la duración en manos de Acciones. Si no hay temporizador, las acciones de cierre se ejecutan al final del bloque. Se aplica al próximo bloque.', dialog)
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog)
        buttons.button(QDialogButtonBox.Ok).setText('Guardar duración')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        dialog.resize(492, dialog.sizeHint().height())
        if dialog.exec() != QDialog.Accepted:
            return
        duration = mins.value() * 60 + secs.value()
        if duration == current:
            return
        if duration:
            block['duration_seconds'] = duration
        else:
            block.pop('duration_seconds', None)
        self._refresh_duration()
        self._changed()

    def _exclusions(self):
        dialog=ExclusionsDialog(self, 'Publicidad', self.draft['block'].get('exclusions',{}),
                                recurring=weekly_slots(self.draft['times']))
        if dialog.exec()==QDialog.Accepted and dialog.changed:
            self.draft['block']['exclusions']=dialog.result_config
            self.refresh()
            self._changed()

    def items(self,key):
        return self.draft['block']['actions'] if key=='actions' else self.draft[key]

    def refresh(self):
        self._refresh_duration()
        if self.mode == 'publicidad':
            text = programme_status(self.draft['block'].get('exclusions',{}), weekly_slots(self.draft['times']))
            self.exclusions_status.setText(text)
            self.exclusions_status.setAccessibleName(text)
            self.exclusions_status.setVisible(bool(text))
        if self.mode != 'publicidad':
            self.sync.clear()
            for line in publicidad.filler_sync(self.draft['times'],self.draft['fillers'],self.draft.get('general',[])):self.sync.addItem(line)
            if not self.sync.count():self.sync.addItem('No hay horarios de publicidad definidos todavía.')
        for key,listing in self.pages.items():
            row=listing.currentRow();listing.clear()
            if key == 'times':
                times = self.items(key)
                for group in _schedule_groups(times):
                    first = times[group[0]]
                    if len(group) == 1:
                        detail = str(first.get('time', ''))
                    else:
                        values = _schedule_values([times[i] for i in group])
                        detail = (f"horas {values['hours']}, minutos {values['minutes']}, "
                                  f"segundos {values['seconds']}, {len(group)} pases por día")
                    listing.addItem(f"{first.get('name', '')}: {detail}")
            else:
                for item in self.items(key):
                    listing.addItem(item.get('name') or ('; '.join(str(x) for x in item.values())))
            if listing.count(): listing.setCurrentRow(max(0,min(row,listing.count()-1)))

    def _modify_schedule(self, action):
        from uuid import uuid4
        items = self.draft['times']
        index = self.pages['times'].currentRow()
        if action != 'add' and index < 0:
            return
        indices = [] if action == 'add' else _schedule_groups(items)[index]
        if action == 'remove':
            for i in reversed(indices):
                items.pop(i)
        else:
            old = {}
            if indices:
                try:
                    old = _schedule_values([items[i] for i in indices])
                except (AttributeError, KeyError, TypeError, ValueError):
                    # Un valor ilegible se puede reemplazar; nunca se cambia al abrir.
                    old = dict(items[indices[0]])
            fields = (
                ('name', 'Nombre del horario', ''),
                ('weekdays', 'Días de la semana', list(range(1, 8))),
                ('hours', 'Horas (0 a 23, separadas por comas)', ''),
                ('minutes', 'Minutos (0 a 59, separados por comas)', ''),
                ('seconds', 'Segundos (0 a 59, separados por comas)', '0'),
                ('immediate', 'Sacar el bloque en inmediato', False),
                ('wait_minutes', 'Espera máxima en Retardado, minutos', 0),
                ('wait_seconds', 'Espera máxima en Retardado, segundos', 0),
            )
            group = uuid4().hex
            dialog = Table(self, 'Horarios de publicidad', fields, old,
                           lambda values: _schedule_rows(values, group))
            note = QLabel('Habrá un pase por cada combinación de hora, minuto y segundo, en los días marcados.', dialog)
            note.setWordWrap(True)
            dialog.layout().insertRow(5, note)
            if dialog.exec() != QDialog.Accepted:
                return
            start = indices[0] if indices else len(items)
            for i in reversed(indices):
                items.pop(i)
            items[start:start] = dialog.result_item
        self.refresh()
        self._changed()

    def modify(self,key,action):
        if key == 'times':
            return self._modify_schedule(action)
        items=self.items(key);index=self.pages[key].currentRow()
        if action!='add' and index<0:return
        if action=='remove':
            items.pop(index);self.refresh();self._changed();return
        old=dict(items[index]) if action=='edit' else {}
        if key=='spots':
            old_data = dict(old)
            is_legacy = bool(old_data) and 'scheduled_slots' not in old_data
            slots = old_data.get('scheduled_slots', {})
            old['source_kind'] = 'folder' if old.get('kind') == 'folder' else 'file'
            old['date_limited'] = bool(old.get('starts') or old.get('expires'))
            old['pick_slots'] = not is_legacy
            old['weekdays'] = [d + 1 for d in slots.get('days', range(7))]
            for key_name in ('hours', 'minutes'):
                old[key_name] = ','.join(map(str, slots.get(key_name, ())))
            fields = [('name', 'Nombre', ''), ('source_kind', 'Fuente de la cuña', (('Archivo de audio (pista)', 'file'), ('Carpeta de audios', 'folder'))),
                      ('path', 'Ruta del archivo o carpeta', ''), ('priority', 'Prioridad (el número menor sale antes)', '0'),
                      ('date_limited', 'Limitar vigencia por fechas', False),
                      ('starts', 'Fecha inicial (AAAA-MM-DD, opcional)', ''),
                      ('expires', 'Fecha de caducidad (AAAA-MM-DD, opcional)', '')]
            if is_legacy:
                fields.append(('pick_slots', 'Elegir pases por día, hora y minuto en vez de la franja anterior', False))
            fields += [('weekdays', 'Días de la semana', list(range(1, 8))),
                       ('hours', 'Horas del pase (0 a 23, separadas por comas)', ''),
                       ('minutes', 'Minutos del pase (0 a 59, separados por comas)', '')]
            def parse(value):
                first, last = (value['starts'], value['expires']) if value['date_limited'] else ('', '')
                if not value['name'] or not value['path'] or (first and last and date.fromisoformat(first) > date.fromisoformat(last)):
                    raise ValueError()
                for d in (first, last):
                    if d:
                        date.fromisoformat(d)
                source = value['source_kind']
                if source not in ('file','folder'):
                    raise ValueError()
                from uuid import uuid4
                identity = old_data.get('id') if old_data.get('path') == value['path'] else None
                data = dict(old_data, name=value['name'], path=value['path'], starts=first, expires=last,
                            id=identity or uuid4().hex, kind=source,
                            priority=int(value['priority']))
                if value.get('pick_slots', True):
                    if not value['weekdays']:
                        raise ValueError('Marca algún día')
                    new_slots = dict(days=[d - 1 for d in value['weekdays']], hours=_clock_numbers(value['hours'], 23),
                                     minutes=_clock_numbers(value['minutes'], 59))
                    data.update(scheduled_slots=new_slots, windows=_spot_windows_for_rollback(new_slots))
                return data
        elif key=='fillers':
            if old:
                old['windows'] = describe_windows(old['windows'])
                old['folders'] = ' | '.join(old['folders'])
                old['blocks'] = ' | '.join(old.get('blocks', ()))
                old['dates'] = ', '.join(old.get('dates', ()))
            fields=(('name','Nombre del relleno',''),('folders','Carpetas de música, separadas por barra vertical',''),
                    ('windows','Días 1 a 7 y horas (ejemplo: 1,2@08:00-12:00; vacío = siempre)',''),
                    ('dates','Fechas de emisión (AAAA-MM-DD, o MM-DD para cada año; separadas por coma; vacío = todas)',''),
                    ('blocks','Solo en estos bloques (nombres de horario separados por barra vertical; vacío = todos)',''))
            def parse(value):
                dirs=[d.strip() for d in value['folders'].split('|') if d.strip()]
                if not value['name'] or not dirs:raise ValueError()
                blocks=[b.strip() for b in value.get('blocks','').split('|') if b.strip()]
                dates=[d.strip() for d in value.get('dates','').replace(';',',').split(',') if d.strip()]
                for d in dates:
                    if re.fullmatch(r'\d{2}-\d{2}',d):date.fromisoformat('2024-'+d)
                    elif date.fromisoformat(d).isoformat()!=d:raise ValueError()
                return dict(value,folders=list(dict.fromkeys(dirs)),windows=windows(value['windows']) if value['windows'].strip() else [],
                            blocks=list(dict.fromkeys(blocks)),dates=sorted(set(dates)))
        else:
            if old.get('after')=='closing':old['after']='cierre'
            tone_types=(('DTMF','DTMF'),('MF','MF'))
            saved_kind=str(old.get('kind','DTMF')).strip().upper()
            if saved_kind not in ('DTMF','MF'):
                tone_types=((f'{saved_kind or "Sin tipo"} (tipo no reconocido)',saved_kind),)+tone_types
            old['kind']=saved_kind
            fields=(('kind','Tipo de tono',tone_types),('value','Secuencia del tono',''),('after','Después de la posición o cierre','1'),('time','Cierre desde el inicio real del bloque (MM:SS, opcional)',''))
            def parse(value):
                import re
                k=value['kind'].upper(); after=value['after'].lower()
                if k not in ('DTMF','MF') or not value['value']:raise ValueError()
                destination='closing' if after=='cierre' else int(after)
                if destination!='closing' and (destination<1 or value['time']):raise ValueError()
                if value['time'] and not re.fullmatch(r'\d+:[0-5]\d',value['time']):raise ValueError()
                return dict(value,kind=k,after=destination)
        dialog=Table(self,self.pages[key].accessibleName(),fields,old,parse)
        if key == 'spots':
            source = dialog.fields['source_kind']
            source.setAccessibleDescription('Elige un archivo fijo o una carpeta de la que sale una cuña al azar. Examinar abre el selector correspondiente.')
            dialog.add_browse('path', 'Archivo o carpeta de la cuña', lambda: source.currentData() == 'folder')
            form = dialog.layout()
            date_box = dialog.fields['date_limited']
            def date_visibility(visible):
                for field in ('starts', 'expires'):
                    form.setRowVisible(dialog.fields[field], visible)
            date_box.toggled.connect(date_visibility)
            date_visibility(date_box.isChecked())
            if is_legacy:
                pick_slots = dialog.fields['pick_slots']
                legacy_note = QLabel('Franja guardada: ' + describe_windows(old_data.get('windows', ())), dialog)
                legacy_note.setWordWrap(True)
                form.insertRow(form.getWidgetPosition(pick_slots)[0], legacy_note)
                def slots_visibility(visible):
                    legacy_note.setVisible(not visible)
                    for field in ('weekdays', 'hours', 'minutes'):
                        form.setRowVisible(dialog.fields[field], visible)
                pick_slots.toggled.connect(slots_visibility)
                slots_visibility(pick_slots.isChecked())
        elif key == 'fillers':
            dialog.add_browse('folders', 'Carpetas de música del relleno', True, append=True)
        if key=='actions' and 'after' in dialog.fields and 'time' in dialog.fields:
            # El tiempo solo aplica a la última posición del bloque: fuera de ella queda deshabilitado (Rubén, dic 2026).
            after_field, time_field = dialog.fields['after'], dialog.fields['time']
            kind_field, value_field = dialog.fields['kind'], dialog.fields['value']
            def sync_tone(*_):
                if kind_field.currentData()=='MF':
                    hint='Frecuencias de 5 a 100 Hz, separadas por punto y coma. Ejemplo: 25;55.'
                else:
                    hint='Dígitos del 0 al 9, letras A a D, asterisco y almohadilla. Ejemplo: 45.'
                value_field.setPlaceholderText(hint)
                value_field.setAccessibleDescription(hint)
            kind_field.currentIndexChanged.connect(sync_tone)
            sync_tone()
            def sync_time(*_):
                time_field.setEnabled(after_field.text().strip().casefold()=='cierre')
            after_field.textChanged.connect(sync_time)
            sync_time()
        if dialog.exec()==QDialog.Accepted:
            if action=='add':items.append(dialog.result_item)
            else:items[index]=dialog.result_item
            self.refresh()
            self._changed()

    def _positions_lab(self):
        from publicidad_positions import snapshot_legacy
        from publicidad_positions_lab import PositionsLab
        try:
            when = datetime.fromisoformat(self.preview_at.text())
            layout = snapshot_legacy(self.draft, when)
        except ValueError:
            self.output.clear()
            self.output.addItem('La fecha y hora de la prueba no son válidas.')
            return
        dialog = PositionsLab(layout, when)
        dialog.setParent(self, dialog.windowFlags())
        dialog.exec()

    def render_preview(self):
        self.output.clear()
        try:
            now=datetime.fromisoformat(self.preview_at.text())
            block=self.draft['block']
            if excluded(now,block.get('exclusions',{})):
                self.output.addItem('Publicidad desactivada por exclusión de día, fecha u hora.');return
            steps,pending=publicidad.preview(block,self.draft['spots'],now)
        except ValueError:
            self.output.addItem('La fecha y hora de la prueba no son válidas.');return
        for row in self.draft['times']:
            if row['time'] == now.time().isoformat() and str(now.weekday()+1) in row['days'].split(','):
                caption = publicidad.first_action(row, hourly_voice=self.hourly_voice.isChecked(), busy=True,
                                                   playlist_playing=self.playlist_playing.isChecked())
                self.output.addItem(row['name'] + ': ' + caption)
        if not steps:self.output.addItem('No hay cuñas aptas; no se emiten jingles ni tonos.')
        for kind,position,name,value in steps:
            if kind == 'cierre':
                timing = f'a los {position} desde el inicio real; corta la cuña si sigue sonando' if position else 'al cierre, sin cronómetro'
                self.output.addItem(f'Cierre {timing}: {name}, {value}')
            else:
                self.output.addItem(f'{kind.capitalize()} {position}: {name}, {value}')
        names = [row['name'] for row in self.draft['times']
                 if row['time'] == now.time().isoformat() and str(now.weekday()+1) in row['days'].split(',')]
        folders = publicidad.filler_folders(self.draft['fillers'],now,names[0] if names else None,self.draft.get('general',[]))
        if folders:
            self.output.addItem('Relleno después de la última cuña, con tantas pistas como hagan falta hasta el cierre: ' + ', '.join(folders))
        for action in pending:
            self.output.addItem(f"Acción sin posición disponible: {action['kind']}, después de {action['after']}")
