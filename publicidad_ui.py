"""Pestañas de Publicidad y Rellenos dentro de Configuración > Locuciones."""
from copy import deepcopy
import os
from datetime import datetime, date, time
import re
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QGridLayout, QGroupBox, QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)
import publicidad
from programme_exclusions import ExclusionsDialog, excluded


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


def _path_controls(field, label, mode, *, append=False):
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
            selected, _ = QFileDialog.getOpenFileName(field, 'Elegir archivo: ' + label, initial, _AUDIO_FILTER)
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

    def add_browse(self, key, label, mode, *, append=False):
        field = self.fields[key]
        form = self.layout()
        row, _ = form.getWidgetPosition(field)
        form.removeWidget(field)
        controls, browse = _path_controls(field, label, mode, append=append)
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
        try:
            self.result_item = self.parse({k: v.days() if isinstance(v, WeekdayChecks) else v.isChecked() if isinstance(v,QCheckBox) else v.value() if isinstance(v,QSpinBox) else v.text().strip() for k,v in self.fields.items()})
        except (ValueError, TypeError):
            QMessageBox.warning(self, self.windowTitle(), 'Revisa los valores. Usa los formatos indicados junto a cada campo.')
            return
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
        self.jingles = {}
        if mode == 'publicidad':
            page=QWidget(tabs); form=QFormLayout(page)
            for key,label in (('opening','Jingle de inicio'),('opening2','Segundo inicio (posición 1)')):
                w = QLineEdit(self.draft['block'].get(key, ''), page)
                w.setAccessibleName(label)
                self.jingles[key] = w
                controls, browse = _path_controls(w, label, False)
                form.addRow(label + ':', controls)
                page.setTabOrder(w, browse)
                w.textChanged.connect(lambda text, k=key: (self.draft['block'].__setitem__(k, text), self._changed()))
            jingle_button=QPushButton('Jingles...',page);jingle_button.clicked.connect(self._manage_jingles);form.addRow(jingle_button)
            tabs.addTab(page,'Apertura')
            page=QWidget(tabs);layout=QVBoxLayout(page)
            self.preview_at=QLineEdit(datetime.now().isoformat(timespec='minutes'),page);self.preview_at.setAccessibleName('Fecha y hora ficticias, formato ISO');layout.addWidget(self.preview_at)
            b=QPushButton('Calcular orden de prueba',page);b.clicked.connect(self.render_preview);layout.addWidget(b)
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

    def _manage_jingles(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Gestor de jingles de Publicidad')
        dialog.resize(620,330)
        root=QVBoxLayout(dialog)
        listing=QListWidget(dialog)
        listing.setAccessibleName('Jingles y posiciones del bloque')
        root.addWidget(listing)
        working=deepcopy(self.draft['block'].get('jingles',[]))
        labels={'opening':'Al abrir','after-position':'Después de posición','after-last-spot':'Después de última cuña',
                'before-tone':'Antes de tono','after-tone':'Después de tono'}
        def refresh():
            listing.clear()
            for entry in working:
                listing.addItem(f"{entry['name']}, {labels[entry['anchor']]} {entry['target'] or ''}")
            if working:listing.setCurrentRow(0)
        def change(mode):
            row=listing.currentRow()
            if mode!='add' and row<0:return
            if mode=='remove':
                working.pop(row);refresh();return
            old=dict(working[row]) if mode=='edit' else {}
            if old:
                old['folders']=' | '.join(old['folders'])
                old['anchor']=labels[old['anchor']]
                old['target']=old['target'] or ''
            spec=(('name','Nombre del jingle',''),('folders','Carpetas aleatorias, separadas por barra vertical',''),
                  ('anchor','Ubicación (Al abrir, Después de posición, Después de última cuña, Antes de tono o Después de tono)','Al abrir'),
                  ('target','Número de posición o identificador de tono',''))
            def parse(value):
                key=next((key for key,text in labels.items() if value['anchor'].casefold()==text.casefold()),None)
                folders=[f.strip() for f in value['folders'].split('|') if f.strip()]
                if not key or not value['name'] or not folders:raise ValueError()
                target=None
                if key=='after-position':
                    target=int(value['target'])
                    if target<1:raise ValueError()
                elif key in ('before-tone','after-tone'):
                    target=value['target']
                    if not target:raise ValueError()
                return dict(name=value['name'],folders=folders,anchor=key,target=target)
            editor=Table(dialog,'Jingle',spec,old,parse)
            editor.add_browse('folders', 'Carpetas aleatorias del jingle', True, append=True)
            if editor.exec()==QDialog.Accepted:
                if mode=='add':working.append(editor.result_item)
                else:working[row]=editor.result_item
                refresh()
        row=QHBoxLayout();root.addLayout(row)
        for mode,label in (('add','Añadir jingle'),('edit','Editar jingle'),('remove','Quitar jingle')):
            button=QPushButton(label,dialog);row.addWidget(button)
            button.clicked.connect(lambda checked=False, mode=mode:change(mode))
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,dialog)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);root.addWidget(buttons)
        refresh()
        if dialog.exec()==QDialog.Accepted:
            self.draft['block']['jingles']=working
            self._changed()

    def _exclusions(self):
        dialog=ExclusionsDialog(self, 'Publicidad', self.draft['block'].get('exclusions',{}))
        if dialog.exec()==QDialog.Accepted:
            self.draft['block']['exclusions']=dialog.result_config
            self._changed()

    def items(self,key):
        return self.draft['block']['actions'] if key=='actions' else self.draft[key]

    def refresh(self):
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
            old['source_kind'] = 'carpeta' if old.get('kind') == 'folder' else 'pista'
            old['date_limited'] = bool(old.get('starts') or old.get('expires'))
            old['pick_slots'] = not is_legacy
            old['weekdays'] = [d + 1 for d in slots.get('days', range(7))]
            for key_name in ('hours', 'minutes'):
                old[key_name] = ','.join(map(str, slots.get(key_name, ())))
            fields = [('name', 'Nombre', ''), ('source_kind', 'Fuente (pista o carpeta)', 'pista'),
                      ('path', 'Ruta del archivo o carpeta', ''), ('priority', 'Prioridad (número)', '0'),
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
                source = value['source_kind'].casefold()
                if source not in ('pista','carpeta'):
                    raise ValueError()
                from uuid import uuid4
                identity = old_data.get('id') if old_data.get('path') == value['path'] else None
                data = dict(old_data, name=value['name'], path=value['path'], starts=first, expires=last,
                            id=identity or uuid4().hex, kind='folder' if source == 'carpeta' else 'file',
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
            fields=(('kind','Tipo (DTMF o MF)','DTMF'),('value','Secuencia de prueba',''),('after','Después de la posición o cierre','1'),('time','Cierre desde el inicio real del bloque (MM:SS, opcional)',''))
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
            dialog.add_browse('path', 'Archivo o carpeta de la cuña', lambda: source.text().strip().casefold() == 'carpeta')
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
            def sync_time(*_):
                time_field.setEnabled(after_field.text().strip().casefold()=='cierre')
            after_field.textChanged.connect(sync_time)
            sync_time()
        if dialog.exec()==QDialog.Accepted:
            if action=='add':items.append(dialog.result_item)
            else:items[index]=dialog.result_item
            self.refresh()
            self._changed()

    def render_preview(self):
        self.output.clear()
        try:
            now=datetime.fromisoformat(self.preview_at.text())
            block=dict(self.draft['block'], **{k:w.text() for k,w in self.jingles.items()})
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
