"""Editor de prueba, sin conexiones al planificador ni al bus de emisión."""
from copy import deepcopy
from datetime import datetime, date, time
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)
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


class Table(QDialog):
    def __init__(self, parent, label, fields, item, parse):
        super().__init__(parent)
        self.setWindowTitle(label)
        self.fields, self.parse = {}, parse
        form = QFormLayout(self)
        for key, caption, default in fields:
            if type(default) is bool:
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

    def _validate(self):
        try:
            self.result_item = self.parse({k: v.isChecked() if isinstance(v,QCheckBox) else v.value() if isinstance(v,QSpinBox) else v.text().strip() for k,v in self.fields.items()})
        except (ValueError, TypeError):
            QMessageBox.warning(self, self.windowTitle(), 'Revisa los valores. Usa los formatos indicados junto a cada campo.')
            return
        self.accept()


class PublicidadDialog(QDialog):
    def __init__(self, parent=None, draft=None):
        super().__init__(parent)
        self.setWindowTitle('Publicidad, vista de prueba')
        self.resize(790, 490)
        self.draft = deepcopy(draft or {'spots': [], 'times': [], 'block': {'actions': []}})
        self.draft.setdefault('fillers', [])
        root = QVBoxLayout(self)
        root.addWidget(QLabel('Prueba de configuración. La publicidad no se añade a la playlist.', self))
        tabs = QTabWidget(self); tabs.setAccessibleName('Apartados de Publicidad'); root.addWidget(tabs)
        self.pages = {}
        for key,label in (('spots','Cuñas'),('times','Horarios de publicidad'),('actions','Acciones'),('fillers','Rellenos')):
            page = QWidget(tabs); layout = QVBoxLayout(page)
            listing = QListWidget(page); listing.setAccessibleName(label); layout.addWidget(listing)
            row=QHBoxLayout(); layout.addLayout(row)
            for action, title in (('add','Añadir'),('edit','Editar'),('remove','Quitar')):
                b=QPushButton(title,page);b.setAccessibleName(f'{title}: {label}');row.addWidget(b)
                b.clicked.connect(lambda checked=False, k=key, a=action:self.modify(k,a))
            tabs.addTab(page,label); self.pages[key]=listing
        page=QWidget(tabs); form=QFormLayout(page)
        self.jingles = {}
        for key,label in (('opening','Jingle de inicio'),('opening2','Segundo inicio (posición 1)')):
            w=QLineEdit(self.draft['block'].get(key,''),page);w.setAccessibleName(label);form.addRow(label+':',w);self.jingles[key]=w
        tabs.addTab(page,'Apertura')
        page=QWidget(tabs);layout=QVBoxLayout(page)
        self.preview_at=QLineEdit(datetime.now().isoformat(timespec='minutes'),page);self.preview_at.setAccessibleName('Fecha y hora ficticias, formato ISO');layout.addWidget(self.preview_at)
        b=QPushButton('Calcular orden de prueba',page);b.clicked.connect(self.render_preview);layout.addWidget(b)
        self.hourly_voice=QCheckBox('Simular una locución horaria activa',page);layout.addWidget(self.hourly_voice)
        self.playlist_playing=QCheckBox('Simular una canción de la playlist sonando',page);layout.addWidget(self.playlist_playing)
        self.output=QListWidget(page);self.output.setAccessibleName('Orden de emisión simulado');layout.addWidget(self.output)
        tabs.addTab(page,'Vista previa')
        exclusions=QPushButton('Gestionar exclusiones de Publicidad',self);exclusions.clicked.connect(self._exclusions);root.addWidget(exclusions)
        close=QPushButton('Cerrar',self);close.clicked.connect(self.reject);root.addWidget(close)
        self.refresh()

    def _exclusions(self):
        dialog=ExclusionsDialog(self, 'Publicidad', self.draft['block'].get('exclusions',{}))
        if dialog.exec()==QDialog.Accepted:
            self.draft['block']['exclusions']=dialog.result_config

    def items(self,key):
        return self.draft['block']['actions'] if key=='actions' else self.draft[key]

    def refresh(self):
        for key,listing in self.pages.items():
            row=listing.currentRow();listing.clear()
            for item in self.items(key):
                listing.addItem(item.get('name') or ('; '.join(str(x) for x in item.values())))
            if listing.count(): listing.setCurrentRow(max(0,min(row,listing.count()-1)))

    def modify(self,key,action):
        items=self.items(key);index=self.pages[key].currentRow()
        if action!='add' and index<0:return
        if action=='remove':
            items.pop(index);self.refresh();return
        old=dict(items[index]) if action=='edit' else {}
        if key=='spots':
            if old: old['windows']=describe_windows(old['windows'])
            fields=(('name','Nombre',''),('path','Archivo',''),('starts','Fecha inicial (AAAA-MM-DD, opcional)',''),
                    ('expires','Fecha de caducidad (AAAA-MM-DD, opcional)',''),('priority','Prioridad (número)','0'),
                    ('windows','Días 1 a 7 y horas (ejemplo: 1,2@08:00-12:00)',''))
            def parse(value):
                first,last=value['starts'],value['expires']
                if not value['name'] or not value['path'] or (first and last and date.fromisoformat(first)>date.fromisoformat(last)):raise ValueError()
                for d in (first,last):
                    if d:date.fromisoformat(d)
                return dict(value,priority=int(value['priority']),windows=windows(value['windows']))
        elif key=='times':
            fields=(('name','Nombre del horario',''),('days','Días (1 lunes a 7 domingo, separados por coma)','1,2,3,4,5,6,7'),('time','Hora de comienzo (HH:MM:SS)',''),('immediate','Sacar el bloque en inmediato',False),('wait_minutes','Espera máxima en Retardado, minutos',0),
                    ('wait_seconds','Espera máxima en Retardado, segundos',0))
            def parse(value):
                days=[int(x) for x in value['days'].split(',')];assert_day=bool(days) and all(1<=d<=7 for d in days)
                if not assert_day or not value['name']:raise ValueError()
                return dict(value,time=time.fromisoformat(value['time']).isoformat())
        elif key=='fillers':
            if old:
                old['windows'] = describe_windows(old['windows'])
                old['folders'] = ' | '.join(old['folders'])
            fields=(('name','Nombre del relleno',''),('folders','Carpetas de música, separadas por barra vertical',''),
                    ('windows','Días 1 a 7 y horas (ejemplo: 1,2@08:00-12:00)',''))
            def parse(value):
                dirs=[d.strip() for d in value['folders'].split('|') if d.strip()]
                if not value['name'] or not dirs:raise ValueError()
                return dict(value,folders=list(dict.fromkeys(dirs)),windows=windows(value['windows']))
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
        if dialog.exec()==QDialog.Accepted:
            if action=='add':items.append(dialog.result_item)
            else:items[index]=dialog.result_item
            self.refresh()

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
        folders = publicidad.filler_folders(self.draft['fillers'],now)
        if folders:
            self.output.addItem('Relleno después de la última cuña, con tantas pistas como hagan falta hasta el cierre: ' + ', '.join(folders))
        for action in pending:
            self.output.addItem(f"Acción sin posición disponible: {action['kind']}, después de {action['after']}")
