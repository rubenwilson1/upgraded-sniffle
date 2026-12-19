"""Gestor de promos independiente de Publicidad y Rellenos."""
from copy import deepcopy
from datetime import date
import os
from uuid import uuid4

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget,
    QMessageBox, QPushButton, QVBoxLayout, QWidget)

import promos
from publicidad_ui import Table, _schedule_groups, _schedule_rows, _schedule_values
from programme_exclusions import DateExclusionFields, ExclusionsDialog, describe_exclusion_dates, programme_status, weekly_slots


class PromosPanel(QWidget):
    def __init__(self, parent, config):
        super().__init__(parent)
        self.draft = promos.config_from(deepcopy(config))
        root = QVBoxLayout(self)
        self.enabled = QCheckBox('Emitir tandas de promos', self)
        self.enabled.setChecked(self.draft['enabled'])
        self.enabled.toggled.connect(lambda checked: self.draft.update(enabled=checked))
        root.addWidget(self.enabled)
        note = QLabel('Se reproducen solo promos, sin jingles ni relleno. Las carpetas aportan pistas al azar. Si hay menos pistas disponibles que la cantidad pedida, solo salen las disponibles, sin repetir en la tanda. Acepta Configuración para guardar.', self)
        note.setWordWrap(True)
        root.addWidget(note)
        self.items, self.schedules = QListWidget(self), QListWidget(self)
        for heading, listing, action in (('Promos disponibles', self.items, self._item),
                                          ('Horarios y cantidad por tanda', self.schedules, self._schedule)):
            label = QLabel(heading, self)
            label.setBuddy(listing)
            listing.setAccessibleName(heading)
            root.addWidget(label)
            root.addWidget(listing, 1)
            listing.itemDoubleClicked.connect(lambda *_, fn=action: fn('edit'))
            buttons = QHBoxLayout()
            for label, mode in (('Añadir…','add'), ('Editar…','edit'), ('Quitar','remove')):
                button = QPushButton(label, self)
                button.setAccessibleName(f'{label} {heading.lower()}')
                button.clicked.connect(lambda checked=False, fn=action, verb=mode: fn(verb))
                buttons.addWidget(button)
            root.addLayout(buttons)
        exclusions = QPushButton('Gestionar exclusiones de Promos', self)
        exclusions.clicked.connect(self._exclusions)
        root.addWidget(exclusions)
        self.exclusions_status = QLabel(self)
        self.exclusions_status.setWordWrap(True)
        root.addWidget(self.exclusions_status)
        self.refresh()

    def _exclusions(self):
        dialog = ExclusionsDialog(self, 'Promos', self.draft['exclusions'],
                                  recurring=weekly_slots(self.draft['schedules']))
        if dialog.exec() == QDialog.Accepted:
            self.draft['exclusions'] = dialog.result_config
            self.refresh()

    def refresh(self):
        text = programme_status(self.draft['exclusions'], weekly_slots(self.draft['schedules']))
        self.exclusions_status.setText(text)
        self.exclusions_status.setAccessibleName(text)
        self.exclusions_status.setVisible(bool(text))
        def promo_label(row):
            caption = ("Desactivada; " if not row.get('enabled', True) else '') + row['name']
            for key,prefix in (('starts','desde'),('expires','hasta')):
                if row.get(key):
                    try:
                        saved=promos.validity_date(row[key])
                        text=(describe_exclusion_dates({'annual_dates':[row[key]]}) if isinstance(saved,tuple)
                              else saved.strftime('%d/%m/%Y'))
                    except ValueError:
                        text = 'fecha no válida'
                    caption += f'; {prefix} {text}'
            return caption
        for listing, labels in ((self.items, [promo_label(row) for row in self.draft['items']]),
                                (self.schedules, [self._label(group) for group in _schedule_groups(self.draft['schedules'])])):
            previous = listing.currentRow()
            listing.clear()
            listing.addItems(labels)
            if listing.count():
                listing.setCurrentRow(min(max(0, previous), listing.count()-1))

    def _label(self, indices):
        rows = [self.draft['schedules'][index] for index in indices]
        item = rows[0]
        mode = 'Inmediato' if item.get('immediate') else 'Retardado'
        hours = item['time'] if len(rows) == 1 else f'{len(rows)} pases al día'
        return f"{item['name']}; {hours}; {item['quantity']} por tanda; {mode}"

    def _item(self, mode):
        index, items = self.items.currentRow(), self.draft['items']
        if mode != 'add' and index < 0:
            return
        if mode == 'remove':
            if QMessageBox.question(self, 'Promos', '¿Quitar esta promo?') == QMessageBox.Yes:
                items.pop(index)
                self.refresh()
            return
        old = items[index] if mode == 'edit' else {}
        def parse(values):
            path = os.path.normpath(values['path'])
            kind = values['kind']
            if not values['name'] or not os.path.isabs(path):
                raise ValueError()
            if kind == promos.FILE and os.path.splitext(path)[1].lower() not in promos.AUDIO_EXTENSIONS:
                raise ValueError()
            if kind == promos.ROT and not path.lower().endswith('.rot'):
                raise ValueError()
            if kind == promos.FOLDER and not (old.get('kind') == promos.FOLDER and old.get('path') == path) and not os.path.isdir(path):
                raise ValueError()
            if any(row is not old and os.path.normcase(os.path.normpath(row['path'])) == os.path.normcase(path) for row in items):
                raise ValueError()
            def active_date(toggle,fields):
                if not toggle.isChecked():
                    return []
                try:
                    return fields.value()[1]
                except ValueError as error:
                    raise ValueError(f'{toggle.text()}: {error}') from None
            starts = active_date(start_toggle,start_fields)
            expires = active_date(end_toggle,end_fields)
            if starts and expires:
                first,last=promos.validity_date(starts[0]),promos.validity_date(expires[0])
                if isinstance(first,date) and isinstance(last,date) and first>last:
                    raise ValueError('La caducidad no puede ser anterior al inicio.')
            result = dict(old, name=values['name'], path=path, enabled=values['enabled'])
            for key,values_for_date in (('starts',starts),('expires',expires)):
                if values_for_date:
                    result[key] = values_for_date[0]
                else:
                    result.pop(key,None)
            if kind != promos.FILE:
                result['kind'] = kind
            else:
                result.pop('kind', None)
            return result
        dialog = Table(self, 'Añadir promo' if mode == 'add' else 'Editar promo',
                       (('name','Nombre de la promo',''),
                        ('kind','Fuente de la promo',(('Archivo de audio', promos.FILE),
                                                      ('Carpeta (pistas al azar)', promos.FOLDER),
                                                      ('Archivo de rotación (.rot)', promos.ROT))),
                        ('path','Ruta de la promo',''), ('enabled','Promo disponible para emisión',True)), old, parse)
        form = dialog.layout()
        def date_block(title,context,key):
            toggle = QCheckBox('Activar '+title.lower(),dialog)
            toggle.setAccessibleName(toggle.text())
            toggle.setAccessibleDescription('Activa el límite. El año es opcional: vacío repite el día y el mes cada año.')
            toggle.setChecked(bool(old.get(key)))
            form.insertRow(form.rowCount()-1,toggle)
            group = QGroupBox(title,dialog)
            fields = QFormLayout(group)
            try:
                old_date=promos.validity_date(old.get(key))
            except ValueError:
                old_date=None
            data=({'annual_dates':[old[key]]} if isinstance(old_date,tuple)
                  else {'dates':[old[key]]} if old_date else {})
            date_fields=DateExclusionFields(group,fields,data,context=context)
            form.insertRow(form.rowCount()-1,group)
            toggle.toggled.connect(group.setEnabled)
            group.setEnabled(toggle.isChecked())
            return toggle,date_fields
        start_toggle,start_fields = date_block('Fecha de inicio','inicio','starts')
        end_toggle,end_fields = date_block('Fecha de caducidad','caducidad','expires')
        note = QLabel('Ambos días cuentan. Con año, la fecha es puntual; sin año, se repite cada año. Si una casilla está desmarcada, su límite no se aplica. Las versiones anteriores pueden no admitir la vigencia anual.',dialog)
        note.setWordWrap(True)
        form.insertRow(form.rowCount()-1,note)
        controls = [dialog.fields['enabled'],start_toggle,*start_fields.fields,end_toggle,*end_fields.fields,
                    dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)]
        for before,after in zip(controls,controls[1:]):
            dialog.setTabOrder(before,after)
        dialog.resize(560, dialog.sizeHint().height())
        source = dialog.fields['kind']
        def from_folder():
            return source.currentData() == promos.FOLDER
        browse = dialog.add_browse('path', 'Ruta de la promo', from_folder,
                                  file_filter=lambda: 'Rotaciones (*.rot)' if source.currentData() == promos.ROT else None)
        def sync_browse(*_):
            label = ('Examinar carpeta…' if from_folder() else 'Examinar .rot…' if source.currentData() == promos.ROT
                     else 'Examinar archivo…')
            browse.setText(label)
            browse.setAccessibleName(label)
        source.currentIndexChanged.connect(sync_browse)
        sync_browse()
        if dialog.exec() == QDialog.Accepted:
            if mode == 'edit':
                items[index] = dialog.result_item
            else:
                items.append(dialog.result_item)
            self.refresh()

    def _schedule(self, mode):
        index, rows = self.schedules.currentRow(), self.draft['schedules']
        if mode != 'add' and index < 0:
            return
        group = [] if mode == 'add' else _schedule_groups(rows)[index]
        if mode == 'remove':
            if QMessageBox.question(self, 'Promos', '¿Quitar este horario y todos sus pases?') == QMessageBox.Yes:
                for i in reversed(group):
                    rows.pop(i)
                self.refresh()
            return
        seed = _schedule_values([rows[i] for i in group]) if group else {}
        key = uuid4().hex
        def parse(values):
            if not values['quantity'].isascii() or not values['quantity'].isdecimal():
                raise ValueError()
            quantity = int(values['quantity'])
            if not 1 <= quantity <= 999:
                raise ValueError()
            return [dict(row, quantity=quantity) for row in _schedule_rows(values, key)]
        dialog = Table(self, 'Horario de promos', (
            ('name','Nombre del horario',''), ('weekdays','Días de la semana',list(range(1,8))),
            ('hours','Horas (0 a 23, separadas por comas)',''), ('minutes','Minutos (0 a 59, separados por comas)','0'),
            ('seconds','Segundos (0 a 59, separados por comas)','0'),
            ('quantity','Promos por tanda (1 a 999)','1'),
            ('immediate','Sacar la tanda en inmediato',False), ('wait_minutes','Espera máxima, minutos',0),
            ('wait_seconds','Espera máxima, segundos',0),
        ), seed, parse)
        # El editor de publicidad llama «bloque» a su ayuda; aquí es una tanda.
        for label in dialog.findChildren(QLabel):
            if label.text().startswith('Al superar el máximo'):
                label.setText('Al superar el máximo, la tanda se descarta. Cero deja la espera sin límite.')
        if dialog.exec() == QDialog.Accepted:
            start = group[0] if group else len(rows)
            for i in reversed(group):
                rows.pop(i)
            rows[start:start] = dialog.result_item
            self.refresh()
