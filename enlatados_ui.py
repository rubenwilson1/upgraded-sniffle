"""Edición de programas enlatados, sin modificar la lista de emisión."""
from copy import deepcopy
from datetime import date
import os
from uuid import uuid4
from time import monotonic

from PySide6.QtCore import QFileSystemWatcher, QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from enlatados import (apply_live_order, clock_times, dated_positions, enabled, folder_audio_key, make_times,
                        next_folder_selection, programme_source, source_choices, unique_files)
from enlatados_folder_state import FolderMonitor, snapshot
from publicidad_ui import Table
from programme_exclusions import DateExclusionFields, ExclusionsDialog, describe_exclusion_dates, programme_status, weekly_slots
from promos import validity_date


def _label(form, caption, widget):
    label = QLabel(caption)
    label.setBuddy(widget)
    widget.setAccessibleName(caption.rstrip(':'))
    form.addRow(label, widget)


def _button(text, row, callback, *, name=None):
    button = QPushButton(text)
    button.setAccessibleName(name or text)
    button.clicked.connect(callback)
    if row is not None:
        row.addWidget(button)
    return button


def _actions(dialog, layout):
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText('Aceptar')
    buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)


class ProgramaEnlatadoDialog(QDialog):
    def __init__(self, parent=None, original=None, consumed=None, folder_monitor=None):
        super().__init__(parent)
        self._folder_monitor = folder_monitor or FolderMonitor()
        self.record = deepcopy(original or {'id':uuid4().hex})
        self._legacy_multi_source = len(source_choices(self.record)) > 1
        self.setWindowTitle('Editar programa enlatado' if original else 'Añadir programa enlatado')
        self.resize(710, 465)
        self._available = []
        self._working_order = self.record.get('folder_order',[])[:]
        self._unavailable_folder = False
        self._consumed = consumed or {}
        self._one_shot_edited = False
        root = QVBoxLayout(self)
        identity = QFormLayout()
        self.name = QLineEdit(self.record.get('name',''))
        _label(identity, 'Nombre del programa:', self.name)
        self.enabled_box = QCheckBox('Programa enlatado activo',self)
        self.enabled_box.setAccessibleName('Programa enlatado activo')
        self.enabled_box.setAccessibleDescription('Desmarcado: no salen pases nuevos ni pendientes. Si ya está sonando, no se corta.')
        self.enabled_box.setChecked(enabled(self.record))
        identity.addRow(self.enabled_box)
        root.addLayout(identity)
        self.tabs = QTabWidget()
        self.tabs.setAccessibleName('Apartados del programa enlatado')
        root.addWidget(self.tabs, 1)
        self._schedules()
        self._files()
        self._folders()
        self._podcasts()
        self.tabs.currentChanged.connect(self._folder_tab_changed)
        self._order_buttons()
        root.addWidget(_button('Configuración…', None, self._configuration, name='Configuración del programa enlatado'))
        _actions(self, root)

    def _page(self, title):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.tabs.addTab(page, title)
        return layout

    @staticmethod
    def _list(root, label):
        listing = QListWidget()
        listing.setAccessibleName(label)
        caption = QLabel(label, buddy=listing)
        root.addWidget(caption)
        root.addWidget(listing, 1)
        return listing

    def _schedules(self):
        layout = self._page('Horarios')
        self.schedules = self._list(layout, 'Horarios del programa')
        actions = QHBoxLayout()
        _button('Añadir horario…',actions,lambda: self._edit_schedule(False))
        _button('Añadir por fecha…',actions,lambda: self._edit_date_schedule())
        _button('Editar horario…',actions,lambda: self._edit_schedule(True))
        _button('Quitar horario',actions,lambda: self._remove(self.schedules))
        self.schedules.itemDoubleClicked.connect(lambda *_: self._edit_schedule(True))
        layout.addLayout(actions)
        for group in self.record.get('schedule_groups', []):
            self._add_schedule(group)
        for group in self.record.get('dated_schedule_groups', []):
            self._add_schedule(group)

    def _add_schedule(self, group, row=None):
        from programme_exclusions import DAYS
        if group.get('date'):
            key = 'dates' if len(group['date'])==10 else 'annual_dates'
            days = 'Fecha de emisión: ' + describe_exclusion_dates({key:[group['date']]})
        else:
            days = ', '.join(DAYS[d-1] for d in group['weekdays'])
        desc = (f"{days}. Horas: {group['hours']}. Minutos: {group['minutes']}. Segundos: {group['seconds']}.")
        item = QListWidgetItem(desc)
        item.setData(Qt.UserRole, group)
        if row is None:
            self.schedules.addItem(item)
        else:
            self.schedules.takeItem(row)
            self.schedules.insertItem(row,item)
        self.schedules.setCurrentItem(item)

    def _edit_schedule(self, edit):
        item = self.schedules.currentItem()
        if edit and item is None:
            return
        seed = item.data(Qt.UserRole) if edit else {}
        if seed.get('date'):
            return self._edit_date_schedule(item)
        def parse(values):
            days = [d-1 for d in values['weekdays']]
            return dict(values, times=make_times(days, values['hours'],values['minutes'],values['seconds']))
        dialog = Table(self,'Horario del programa', (('weekdays','Días de la semana',list(range(1,8))),
            ('hours','Horas de 0 a 23, separadas por comas',''),
            ('minutes','Minutos de 0 a 59, separados por comas','0'),
            ('seconds','Segundos de 0 a 59, separados por comas','0')),seed,parse)
        week = dialog.fields['weekdays']
        bulk = QHBoxLayout()
        def mark_days(value):
            for field in week.checks:
                field.setChecked(value)
        mark = _button('Marcar todos',bulk,lambda: mark_days(True),name='Marcar todos los días de la semana')
        clear = _button('Desmarcar todos',bulk,lambda: mark_days(False),name='Desmarcar todos los días de la semana')
        dialog.layout().insertRow(0,bulk)
        dialog.setTabOrder(mark,clear)
        dialog.setTabOrder(clear,week.checks[0])
        mark.setFocus()
        if dialog.exec()==QDialog.Accepted:
            self._add_schedule(dialog.result_item,self.schedules.currentRow() if edit else None)

    def _edit_date_schedule(self,item=None):
        seed = item.data(Qt.UserRole) if item is not None else {}
        saved_date = seed.get('date','')
        try:
            day_from_config = validity_date(saved_date) if saved_date else None
        except ValueError:
            day_from_config = None
        presets = ({'dates':[saved_date]} if isinstance(day_from_config,date) else
                   {'annual_dates':[saved_date]} if day_from_config else {})
        draft = self._folder_draft()
        source = programme_source(draft)
        file_options, key = [], None
        if source == 'folder' and draft.get('folder_mode')=='ordered':
            key = 'folder_file'
            names = [name for name,_ in self._folder_monitor.visible(draft['folder'],self._working_order)]
            bound = seed.get(key) if seed.get('folder') == draft['folder'] else None
            if bound:
                current = self._folder_monitor.resolve(draft['folder'],bound)
                if current:
                    seed = dict(seed,folder_file=current)
                elif bound not in names:
                    names.append(bound)  # Existing binding: do not silently choose a different episode.
            file_options = [(name if name in self._available else f'{name} (asignado; ausente)',name) for name in names]
        elif source == 'files' and len(draft['files'])>1:
            key = 'fixed_file'
            file_options = [(path,path) for path in draft['files']]
        clock_fields = [('hours','Horas de 0 a 23, separadas por comas',''),
                        ('minutes','Minutos de 0 a 59, separados por comas','0'),
                        ('seconds','Segundos de 0 a 59, separados por comas','0')]
        if key is not None:
            clock_fields.append((key,'Archivo de este pase por fecha',tuple([('Seleccionar archivo…',''),*file_options])))
        def parse(values):
            _, date_values = day_fields.value()
            rule_day = date_values[0]
            clock = set(clock_times(values['hours'],values['minutes'],values['seconds']))
            if key is not None and not values.get(key):
                raise ValueError('Selecciona el archivo de esta fecha. Si la lista está vacía, configura primero la fuente.')
            other = [self.schedules.item(i).data(Qt.UserRole) for i in range(self.schedules.count())
                     if self.schedules.item(i) is not item and self.schedules.item(i).data(Qt.UserRole).get('date')]
            if any(row['date']==rule_day and clock.intersection(times)
                   for _,times,row in dated_positions({'dated_schedule_groups':other})):
                raise ValueError('Ya hay un pase a esa hora en esta misma fecha.')
            result = dict(values,date=rule_day)
            if key == 'folder_file':
                result['folder'] = draft['folder']
            return result
        dialog = Table(self,'Editar pase por fecha' if item is not None else 'Añadir pase por fecha',clock_fields,seed,parse)
        buttons = dialog.findChild(QDialogButtonBox)
        buttons.button(QDialogButtonBox.Ok).setText('Aceptar')
        buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
        date_group = QWidget(dialog)
        group_form = QFormLayout(date_group)
        day_fields = DateExclusionFields(date_group,group_form,presets,context='emisión')
        dialog.layout().insertRow(0,date_group)
        note = QLabel('Es un día de emisión, no una caducidad. Con año es un pase puntual; sin año se repite cada año. Si coincide con un horario semanal, solo se emite este pase.',dialog)
        note.setWordWrap(True)
        dialog.layout().insertRow(dialog.layout().rowCount()-1,note)
        sequence = [*day_fields.fields,*dialog.fields.values()]
        for first,second in zip(sequence,sequence[1:]):
            dialog.setTabOrder(first,second)
        day_fields.day.setFocus()
        if dialog.exec()==QDialog.Accepted:
            self._add_schedule(dialog.result_item,self.schedules.row(item) if item is not None else None)

    def _files(self):
        layout = self._page('Archivos')
        self.files = self._list(layout,'Archivos del programa')
        self.files.addItems(self.record.get('files',[]))
        controls = QHBoxLayout()
        _button('Añadir archivos…',controls,self._add_files)
        _button('Quitar archivo',controls,lambda: self._remove(self.files))
        layout.addLayout(controls)

    def _add_files(self):
        paths,_ = QFileDialog.getOpenFileNames(self,'Elegir archivos del programa', '',
            'Audio (*.mp3 *.wav *.ogg *.flac *.aac *.m4a *.wma *.opus *.alac *.aiff *.aif);;Todos los archivos (*)')
        known = {self.files.item(i).text() for i in range(self.files.count())}
        for path in paths:
            if path not in known:
                self.files.addItem(path)
                known.add(path)

    def _folders(self):
        layout = self._page('Carpetas')
        self._folder_tab = self.tabs.count() - 1
        form = QFormLayout()
        self.folder = QLineEdit(self.record.get('folder',''))
        self.folder.setReadOnly(True)
        _label(form,'Carpeta del programa:',self.folder)
        controls = QHBoxLayout()
        _button('Examinar carpeta…',controls,self._choose_folder)
        detach = _button('Quitar carpeta',controls,self._clear_folder, name='Quitar carpeta del programa sin borrar sus archivos')
        detach.setEnabled(bool(self.folder.text()))
        self.folder.textChanged.connect(lambda text: detach.setEnabled(bool(text)))
        _button('Actualizar archivos ahora',controls,self._refresh_inventory,
                name='Actualizar archivos ahora, la carpeta también se revisa automáticamente')
        form.addRow(controls)
        self.order = QComboBox()
        self.order.addItem('Aleatorio','random')
        self.order.addItem('En orden','ordered')
        self.order.setCurrentIndex(1 if self.record.get('folder_mode')=='ordered' else 0)
        _label(form,'Cómo elegir los archivos de la carpeta:',self.order)
        layout.addLayout(form)
        self.folder_list = self._list(layout,'Orden de los archivos de la carpeta')
        self.folder_status = QLabel()
        self.folder_status.setWordWrap(True)
        layout.addWidget(self.folder_status)
        note = QLabel('Cada pase reproduce un archivo. Si se sustituye con el mismo nombre, conserva su puesto. Si el archivo sigue ausente al estabilizarse la carpeta, avanza el siguiente. La lista incluye los archivos de las subcarpetas.')
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QHBoxLayout()
        self.move_up = _button('Subir',buttons,lambda: self._move(-1),name='Subir archivo en orden de emisión')
        self.move_down = _button('Bajar',buttons,lambda: self._move(1),name='Bajar archivo en orden de emisión')
        self.pick_next = _button('Usar en el próximo pase',buttons,self._pick_next)
        self.clear_next = _button('Quitar elección para el próximo pase',buttons,self._clear_next)
        self.next_status = QLabel(self)
        self.next_status.setWordWrap(True)
        layout.addWidget(self.next_status)
        layout.addLayout(buttons)
        self.folder_list.currentRowChanged.connect(self._order_buttons)
        self.order.currentIndexChanged.connect(self._order_buttons)
        self._folder_watcher = QFileSystemWatcher(self)
        self._folder_fallback = QTimer(self)
        self._folder_fallback.setInterval(7000)
        self._folder_fallback.timeout.connect(self._refresh_inventory)
        self._folder_debounce = QTimer(self)
        self._folder_debounce.setSingleShot(True)
        self._folder_debounce.setInterval(250)
        self._folder_debounce.timeout.connect(self._refresh_inventory)
        self._folder_watcher.directoryChanged.connect(lambda _: self._folder_debounce.start())
        self._refresh_inventory()

    def showEvent(self,event):
        super().showEvent(event)
        self._folder_tab_changed()

    def hideEvent(self,event):
        self._folder_fallback.stop()
        self._folder_debounce.stop()
        self._sync_folder_watch(())
        super().hideEvent(event)

    def _folder_tab_changed(self,*_):
        if self.isVisible() and self.tabs.currentIndex()==self._folder_tab:
            self._refresh_inventory()
            self._folder_fallback.start()
        else:
            self._folder_fallback.stop()
            self._folder_debounce.stop()
            self._sync_folder_watch(())
        self._order_buttons()

    def _sync_folder_watch(self,paths):
        paths = set(paths)
        old = set(self._folder_watcher.directories())
        if old-paths:
            self._folder_watcher.removePaths(sorted(old-paths))
        if paths-old:
            self._folder_watcher.addPaths(sorted(paths-old))

    def _set_folder(self,path):
        self._working_order = []
        self.record.pop('next_folder_file',None)
        self.folder.setText(path)
        self._refresh_inventory()

    def _choose_folder(self):
        selected = QFileDialog.getExistingDirectory(self,'Elegir carpeta del programa',self.folder.text())
        if selected and selected!=self.folder.text():
            self._set_folder(selected)

    def _clear_folder(self):
        self._set_folder('')

    def _refresh_inventory(self):
        folder = self.folder.text()
        watch = set() if self.isVisible() and self.tabs.currentIndex()==self._folder_tab else None
        stamp = monotonic()
        try:
            entries = snapshot(folder,watch=watch) if folder else {}
            self._available = sorted((entry[0] for entry in entries.values()),key=str.casefold)
            self._unavailable_folder = False
        except OSError:
            entries = None
            self._available = []
            self._unavailable_folder = True
        if watch is not None:
            self._sync_folder_watch(watch)
        self._folder_monitor.observe(folder,entries,stamp)
        visible = self._folder_monitor.visible(folder,self._working_order)
        previous = self.folder_list.currentRow()
        item = self.folder_list.currentItem()
        selected = folder_audio_key(item.data(Qt.UserRole)) if item is not None else None
        state_name = {'new':' (nuevo)', 'ordered':''}
        current = [(self.folder_list.item(i).data(Qt.UserRole),self.folder_list.item(i).text())
                   for i in range(self.folder_list.count())]
        names = [(name,name + state_name[state]) for name,state in visible]
        if names != current:
            # Keep row objects for unchanged filenames, especially the row
            # under the keyboard when a sync adds a file at the end.
            for i,(name,caption) in enumerate(names):
                old = self.folder_list.item(i)
                if old is None or folder_audio_key(old.data(Qt.UserRole))!=folder_audio_key(name):
                    found = next((j for j in range(i+1,self.folder_list.count())
                                  if folder_audio_key(self.folder_list.item(j).data(Qt.UserRole))==folder_audio_key(name)),None)
                    old = self.folder_list.takeItem(found) if found is not None else QListWidgetItem(caption)
                    old.setData(Qt.UserRole,name)
                    self.folder_list.insertItem(i,old)
                if old.data(Qt.UserRole)!=name:
                    old.setData(Qt.UserRole,name)
                if old.text()!=caption:
                    old.setText(caption)
            while self.folder_list.count() > len(names):
                self.folder_list.takeItem(self.folder_list.count()-1)
            if names:
                kept = next((i for i,(name,_) in enumerate(names) if folder_audio_key(name)==selected),None)
                self.folder_list.setCurrentRow(kept if kept is not None else min(max(0,previous),len(names)-1))
        if not names:
            self.folder_list.setCurrentRow(-1)
        text = ('Carpeta sin conexión. No se cambia la programación. Se volverá a intentar.' if self._unavailable_folder else
                f'{len(self._available)} archivos en la carpeta. La lista se actualiza sola. Los archivos nuevos se muestran al final.')
        if text != self.folder_status.text():
            self.folder_status.setText(text)
        self._order_buttons()

    def _order_buttons(self,*_):
        ordered = self.order.currentData()=='ordered'
        selected = self.folder_list.currentRow()
        self.move_up.setEnabled(ordered and selected>0)
        self.move_down.setEnabled(ordered and 0<=selected<self.folder_list.count()-1)
        draft = self._folder_draft() if hasattr(self,'podcast') else dict(self.record,folder=self.folder.text(),folder_mode=self.order.currentData())
        consumed = self._consumed.get(self.record.get('id'))
        pending = next_folder_selection(draft, consumed)
        selected_name = self.folder_list.item(selected).data(Qt.UserRole) if selected >= 0 else None
        self.pick_next.setEnabled(ordered and programme_source(draft)=='folder' and selected_name in self._available)
        self.clear_next.setEnabled(pending is not None)
        copy = 'Próximo pase: ' + pending['file'] + '. Solo una vez, sin cambiar el orden.' if pending else 'Próximo pase: según el orden de la lista.'
        self.next_status.setText(copy)
        self.pick_next.setAccessibleDescription(copy + ' Se aplica al guardar la configuración general. No corta lo que suena.')

    def _folder_draft(self):
        return dict(self.record,folder=self.folder.text(),folder_mode=self.order.currentData(),
                    files=[self.files.item(i).text() for i in range(self.files.count())],podcast=self.podcast.text().strip())

    def _pick_next(self):
        current = self.folder_list.currentItem()
        if current is None or not self.pick_next.isEnabled():
            return
        self.record['next_folder_file'] = dict(folder=self.folder.text(),file=current.data(Qt.UserRole),token=uuid4().hex)
        self._one_shot_edited = True
        self._order_buttons()

    def _clear_next(self):
        self.record.pop('next_folder_file',None)
        self._one_shot_edited = True
        self._order_buttons()

    def _move(self, direction):
        start = self.folder_list.currentRow()
        finish = start+direction
        if self.order.currentData()=='ordered' and 0<=start<self.folder_list.count() and 0<=finish<self.folder_list.count():
            item = self.folder_list.takeItem(start)
            self.folder_list.insertItem(finish,item)
            self.folder_list.setCurrentItem(item)
            effective = self._folder_monitor.ordered(self.folder.text(),self._working_order)
            self._working_order = apply_live_order(effective,[self.folder_list.item(i).data(Qt.UserRole) for i in range(self.folder_list.count())])
            self.folder_list.setFocus(Qt.OtherFocusReason)

    def _podcasts(self):
        layout = self._page('Podcasts')
        form = QFormLayout()
        self.podcast = QLineEdit(self.record.get('podcast',''))
        _label(form,'Dirección RSS del podcast:',self.podcast)
        label = 'Descargar el episodio en vez de escucharlo en streaming'
        self.podcast_download = QCheckBox(label,self)
        self.podcast_download.setAccessibleName(label)
        self.podcast_download.setChecked(self.record.get('podcast_download') is True)
        form.addRow(self.podcast_download)
        note = QLabel('Al marcarlo, el programa prepara la descarga antes del pase. Desmarcado, reproduce el RSS en streaming.',self)
        note.setWordWrap(True)
        form.addRow(note)
        layout.addLayout(form)
        layout.addStretch(1)

    def _configuration(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Configuración del programa enlatado')
        root = QVBoxLayout(dialog)
        form = QFormLayout()
        source = None
        draft_sources = source_choices(self._folder_draft())
        if self._legacy_multi_source and len(draft_sources) > 1:
            source = QComboBox()
            for key, label in (('files','Archivos'), ('folder','Carpeta'), ('podcasts','Podcast')):
                if key in draft_sources:
                    source.addItem(label,key)
            source.setCurrentIndex(source.findData(self.record.get('source')))
            _label(form,'Fuente activa (configuración anterior con varias fuentes):',source)
        timing = QComboBox()
        timing.addItem('Inmediato',True)
        timing.addItem('En espera',False)
        timing.setCurrentIndex(0 if self.record.get('immediate') else 1)
        wait = QSpinBox()
        wait.setRange(0,60)
        wait.setValue(int(self.record.get('wait_minutes',0)))
        wait.setEnabled(not timing.currentData())
        timing.currentIndexChanged.connect(lambda *_: wait.setEnabled(not timing.currentData()))
        _label(form,'Entrada del programa:',timing)
        _label(form,'Espera máxima en minutos:',wait)
        root.addLayout(form)
        note = QLabel('En espera, sale después del informativo pendiente. Cero deja la espera sin límite.')
        note.setWordWrap(True)
        root.addWidget(note)
        _actions(dialog,root)
        if dialog.exec()==QDialog.Accepted:
            if source is not None and source.currentIndex() >= 0:
                self.record['source'] = source.currentData()
            self.record.update(immediate=bool(timing.currentData()),wait_minutes=wait.value())
            self._order_buttons()

    @staticmethod
    def _remove(listing):
        if listing.currentRow()>=0:
            listing.takeItem(listing.currentRow())

    def accept(self):
        if not self.name.text().strip():
            QMessageBox.warning(self,self.windowTitle(),'Escribe un nombre para este programa.')
            self.name.setFocus()
            return
        schedule_rows = [self.schedules.item(i).data(Qt.UserRole) for i in range(self.schedules.count())]
        edited = dict(self.record, name=self.name.text().strip(),
            schedule_groups=[row for row in schedule_rows if not row.get('date')],
            files=[self.files.item(i).text() for i in range(self.files.count())], folder=self.folder.text(),
            folder_mode=self.order.currentData(), folder_order=([self._folder_monitor.resolve(self.folder.text(),name) or name
                for name in self._working_order] or [self.folder_list.item(i).data(Qt.UserRole)
                for i in range(self.folder_list.count())]), podcast=self.podcast.text().strip())
        dated = []
        for row in schedule_rows:
            if not row.get('date'):
                continue
            if row.get('folder') == edited['folder'] and row.get('folder_file'):
                current = self._folder_monitor.resolve(edited['folder'],row['folder_file'])
                if current:
                    row = dict(row,folder_file=current)
            dated.append(row)
        if dated:
            edited['dated_schedule_groups'] = dated
        else:
            edited.pop('dated_schedule_groups',None)
        if self.enabled_box.isChecked():
            edited.pop('enabled',None)
        else:
            edited['enabled'] = False
        if self._one_shot_edited and self._working_order and self._working_order == self.record.get('folder_order'):
            edited['folder_order'] = self._working_order[:]
        selection = next_folder_selection(edited,self._consumed.get(edited['id']))
        if selection is None:
            edited.pop('next_folder_file',None)
        elif resolved := self._folder_monitor.resolve(edited['folder'],selection['file']):
            edited['next_folder_file'] = dict(edited['next_folder_file'],file=resolved)
        if self.podcast_download.isChecked():
            edited['podcast_download'] = True
        else:
            edited.pop('podcast_download',None)
        sources = source_choices(edited)
        if len(sources)>1:
            if not self._legacy_multi_source:
                QMessageBox.warning(self,self.windowTitle(),'Usa una sola fuente por programa: Archivos, Carpeta o Podcast. Quita la que no corresponda antes de guardar.')
                return
            if programme_source(edited) is None:
                QMessageBox.warning(self,self.windowTitle(),'Este programa anterior tiene varias fuentes. Deja solo una o elige cuál se emite en Configuración. Broadcaster no elegirá otra por su cuenta.')
                return
        elif edited.get('source') and edited['source'] not in sources:
            edited.pop('source',None)
        self.result_record = edited
        super().accept()


class ProgramasEnlatadosPanel(QWidget):
    def __init__(self,parent=None,config=None,consumed=None,folder_monitor=None):
        super().__init__(parent)
        self._folder_monitor = folder_monitor or FolderMonitor()
        config = config or {}
        self._consumed = consumed or (lambda: {})
        self.programmes = deepcopy(config.get('programmes', []))
        self.exclusions = deepcopy(config.get('exclusions', {}))
        self.setAccessibleName('Gestor de programas enlatados')
        layout = QVBoxLayout(self)
        metadata_note=QLabel('Al empezar cada pase, el nombre del programa se envía a las salidas con metadatos habilitados.',self)
        metadata_note.setWordWrap(True)
        layout.addWidget(metadata_note)
        self.listing = ProgramaEnlatadoDialog._list(layout,'Programas enlatados configurados')
        actions = QHBoxLayout()
        _button('Añadir programa…',actions,lambda: self._edit(False))
        _button('Editar programa…',actions,lambda: self._edit(True))
        _button('Quitar programa',actions,self._remove)
        self.listing.itemDoubleClicked.connect(lambda *_: self._edit(True))
        layout.addLayout(actions)
        layout.addWidget(_button('Gestionar exclusiones…',None,self._edit_exclusions,
            name='Gestionar exclusiones de programas enlatados'))
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self._refresh()

    def value(self):
        return deepcopy(dict(programmes=self.programmes,exclusions=self.exclusions))

    def _schedule_rows(self):
        return [row for programme in self.programmes if enabled(programme) for group in programme.get('schedule_groups',[])
                for row in group.get('times',[])]

    def _refresh(self, row=0):
        self.listing.clear()
        for programme in self.programmes:
            state = 'Activo' if enabled(programme) else 'Desactivado'
            self.listing.addItem(f"{programme['name']}. {state}")
        if self.listing.count():
            self.listing.setCurrentRow(min(max(0,row),self.listing.count()-1))
        self.status.setText(programme_status(self.exclusions,weekly_slots(self._schedule_rows())))
        self.status.setVisible(bool(self.status.text()))

    def _edit(self, edit):
        row = self.listing.currentRow()
        if edit and row < 0:
            return
        dlg = ProgramaEnlatadoDialog(self,self.programmes[row] if edit else None,self._consumed(),self._folder_monitor)
        if dlg.exec()==QDialog.Accepted:
            item = dlg.result_record
            if edit:
                self.programmes[row]=item
            else:
                row=len(self.programmes)
                self.programmes.append(item)
            self._refresh(row)

    def _remove(self):
        row = self.listing.currentRow()
        if row>=0 and QMessageBox.question(self,'Programas enlatados',
                '¿Quitar este programa y todos sus horarios? No se borrará ningún archivo.')==QMessageBox.Yes:
            self.programmes.pop(row)
            self._refresh(row)

    def _edit_exclusions(self):
        dlg = ExclusionsDialog(self,'Programas enlatados',self.exclusions,
            recurring=weekly_slots(self._schedule_rows()))
        if dlg.exec()==QDialog.Accepted:
            self.exclusions=dlg.result_config
            self._refresh(self.listing.currentRow())
