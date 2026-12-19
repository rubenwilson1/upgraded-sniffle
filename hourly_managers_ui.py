"""Managers for existing clock settings, laid out like Publicidad."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox,QDialog,QFormLayout,QHBoxLayout,QLabel,
    QListWidget,QPushButton,QTabWidget,QVBoxLayout,QWidget)
from publicidad_ui import Table


class HourlyManager(QWidget):
    def __init__(self,parent,title,enable,checked,description):
        super().__init__(parent)
        self.root=QVBoxLayout(self)
        self.enabled_box=QCheckBox(enable,self)
        self.enabled_box.setAccessibleName(enable)
        self.enabled_box.setChecked(checked)
        self.root.addWidget(self.enabled_box)
        note=QLabel(description,self)
        note.setWordWrap(True)
        self.root.addWidget(note)
        self.status=QLabel(self)
        self.status.setWordWrap(True)
        self.root.addWidget(self.status)
        self.tabs=QTabWidget(self)
        self.tabs.setAccessibleName('Apartados de '+title)
        self.root.addWidget(self.tabs,1)

    def add_form(self,title):
        page=QWidget(self.tabs)
        form=QFormLayout(page)
        self.tabs.addTab(page,title)
        return form

    def add_list(self,title,label):
        page=QWidget(self.tabs)
        layout=QVBoxLayout(page)
        listing=QListWidget(page)
        listing.setAccessibleName(label)
        layout.addWidget(listing)
        self.tabs.addTab(page,title)
        return listing,layout

    def set_exclusions(self,label,callback,rules):
        def update_status():
            count=sum(bool(rule.get('enabled')) for rule in rules if isinstance(rule,dict))
            self.status.setText(f'Exclusiones activas: {count}.')
        def edit():
            callback()
            update_status()
        button=QPushButton(label,self)
        button.setAccessibleName(label)
        button.clicked.connect(edit)
        self.root.addWidget(button)
        update_status()
        return button

    def add_minute_editor(self,get_minutes,update_minutes,edit_many):
        listing,layout=self.add_list('Horarios','Minutos de las locuciones automáticas')
        row=QHBoxLayout()
        layout.addLayout(row)
        buttons={}
        def refresh(select=None):
            if select is None and listing.currentItem() is not None:
                select=listing.currentItem().data(Qt.UserRole)
            listing.clear()
            for minute in sorted(set(get_minutes())):
                listing.addItem(f'Cada hora, en el minuto {minute:02d}')
                index=listing.count()-1
                listing.item(index).setData(Qt.UserRole,minute)
                if minute==select:
                    listing.setCurrentRow(index)
            if listing.count() and listing.currentRow()<0:
                listing.setCurrentRow(0)
            availability()
        def availability(*_):
            buttons['add'].setEnabled(listing.count()<60)
            for key in ('edit','remove'):
                buttons[key].setEnabled(listing.currentItem() is not None)
        def change(action):
            selected=listing.currentItem()
            minute=None if selected is None else selected.data(Qt.UserRole)
            old=set(get_minutes())
            if action=='remove':
                if minute is None:
                    return
                update_minutes(sorted(old-{minute}))
                refresh()
                return
            start=minute if action=='edit' else next((n for n in range(60) if n not in old),0)
            if start is None:
                return
            def parse(values):
                value=values['minute']
                if value in old and not (action=='edit' and value==minute):
                    raise ValueError('Este minuto ya está configurado')
                return value
            dialog=Table(self,'Editar minuto' if action=='edit' else 'Añadir minuto',
                         (('minute','Minuto de cada hora (0 a 59)',0),),{'minute':start},parse)
            if dialog.exec()==QDialog.Accepted:
                if action=='edit':
                    old.discard(minute)
                old.add(dialog.result_item)
                update_minutes(sorted(old))
                refresh(dialog.result_item)
        for key,title in (('add','Añadir'),('edit','Editar'),('remove','Quitar')):
            button=QPushButton(title,self)
            button.setAccessibleName(f'{title}: minutos de locuciones automáticas')
            button.clicked.connect(lambda checked=False,key=key:change(key))
            row.addWidget(button)
            buttons[key]=button
        bulk=QPushButton('Configurar varios minutos…',self)
        bulk.setAccessibleName('Configurar varios minutos de locuciones automáticas')
        def many():
            edit_many()
            refresh()
        bulk.clicked.connect(many)
        row.addWidget(bulk)
        listing.itemActivated.connect(lambda _:change('edit'))
        listing.currentRowChanged.connect(availability)
        refresh()
        return listing

    def add_tock_schedule(self,half,hour):
        listing,layout=self.add_list('Horarios','Pases actuales de tocks horarios')
        note=QLabel('Los tocks están ligados al reloj. Los cambios de fecha y las excepciones se gestionan en Exclusiones.',self)
        note.setWordWrap(True)
        layout.addWidget(note)
        def refresh(*_):
            active=self.enabled_box.isChecked()
            # The Configuration save path already enables both when neither
            # timing is set and the manager is switched on.
            use_defaults=active and not (half or hour)
            listing.clear()
            for text,scheduled in (('Tocks de media hora, empiezan a las :29:55',half),('Tocks de la hora en punto, empiezan a las :59:55',hour)):
                listing.addItem(text+(' (activo)' if active and (scheduled or use_defaults) else ' (desactivado)'))
            listing.setCurrentRow(0)
        self.enabled_box.toggled.connect(refresh)
        refresh()
        return listing
