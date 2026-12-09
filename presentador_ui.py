"""Diálogos del Presentador automático (PySide6). La lógica vive en presentador.py."""
import copy

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

import presentador

DAY_NAMES = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")


def _folder_row(parent, form, label, accessible, value):
    row = QWidget(parent)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    edit = QLineEdit(value, row)
    edit.setAccessibleName(accessible)
    button = QPushButton("Buscar carpeta...", row)
    button.setAccessibleName("Buscar carpeta: " + accessible)

    def browse():
        folder = QFileDialog.getExistingDirectory(parent, accessible, edit.text())
        if folder:
            edit.setText(folder)
    button.clicked.connect(browse)
    layout.addWidget(edit)
    layout.addWidget(button)
    form.addRow(label, row)
    return edit


def _level_slider(parent, form, accessible, value):
    slider = QSlider(Qt.Horizontal, parent)
    slider.setRange(0, 100)
    slider.setValue(int(value))
    slider.setAccessibleName(accessible + ", porcentaje")
    slider.setPageStep(10)
    form.addRow(accessible + ":", slider)
    return slider



def set_check_states(listing, states):
    """Casillas nativas en la lista: el lector anuncia marcado o no marcado y
    Espacio alterna. Las señales quedan bloqueadas mientras se rellena."""
    listing.blockSignals(True)
    try:
        for i, state in enumerate(states):
            item = listing.item(i)
            if item is not None:
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if state else Qt.Unchecked)
    finally:
        listing.blockSignals(False)


class MarkableList(QListWidget):
    """Lista de selección múltiple: Espacio marca o desmarca, Suprimir elimina lo marcado."""
    delete_pressed = Signal()

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() == Qt.Key_Delete and not event.modifiers():
            event.accept()
            return True
        return super().event(event)

    def add_marked_item(self, text):
        item = QListWidgetItem(text)
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Unchecked)
        self.addItem(item)
        return item

    def rows_to_act_on(self):
        rows = [i for i in range(self.count()) if self.item(i).checkState() == Qt.Checked]
        if not rows:
            rows = sorted({self.row(item) for item in self.selectedItems()})
        if not rows and self.currentRow() >= 0:
            rows = [self.currentRow()]
        return rows

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Delete and not event.modifiers():
            self.delete_pressed.emit()
            event.accept()
            return
        if event.key() == Qt.Key_Space and not event.modifiers():
            item = self.currentItem()
            if item is not None:
                item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)
            event.accept()
            return
        super().keyPressEvent(event)


class _ScheduleDialog(QDialog):
    def __init__(self, parent, item):
        super().__init__(parent)
        self.setWindowTitle("Franja horaria del locutor")
        form = QFormLayout(self)
        self.days = []
        for label, state in (("Marcar todos los días", True), ("Desmarcar todos los días", False)):
            button = QPushButton(label, self)
            button.clicked.connect(lambda checked=False, v=state: [b.setChecked(v) for b in self.days])
            form.addRow(button)
        for i, name in enumerate(DAY_NAMES):
            box = QCheckBox(name, self)
            box.setChecked(i in item.get("days", []))
            form.addRow(box)
            self.days.append(box)
        self.start = QLineEdit(item.get("start", ""), self)
        self.start.setAccessibleName("Hora de inicio, formato horas dos puntos minutos. Puede escribir varias separadas por coma, por ejemplo 08:00,14:00; todas tendrán la misma duración que la primera")
        self.end = QLineEdit(item.get("end", ""), self)
        self.end.setAccessibleName("Hora de fin, formato horas dos puntos minutos")
        form.addRow("Inicio (HH:MM):", self.start)
        form.addRow("Fin (HH:MM):", self.end)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Horizontal, self)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _accept(self):
        if not any(b.isChecked() for b in self.days):
            QMessageBox.warning(self, "Franja horaria", "Marca al menos un día.")
            return
        if self._starts() is None or presentador.parse_hhmm(self.end.text()) is None:
            QMessageBox.warning(self, "Franja horaria", "Escribe las horas como HH:MM, por ejemplo 08:30. En el inicio puedes escribir varias separadas por coma, por ejemplo 08:00,14:00.")
            return
        if self._starts()[0] == presentador.parse_hhmm(self.end.text()):
            QMessageBox.warning(self, "Franja horaria", "El inicio y el fin no pueden ser iguales.")
            return
        self.accept()

    def _starts(self):
        values = []
        for part in self.start.text().replace(";", ",").split(","):
            if not part.strip():
                continue  # coma al final o doble
            v = presentador.parse_hhmm(part)
            if v is None:
                return None
            if v not in values:
                values.append(v)
        return values or None

    def values(self):
        """Una franja por cada inicio; todas con la duración de la primera."""
        starts = self._starts()
        e = presentador.parse_hhmm(self.end.text())
        duration = (e - starts[0]) % 1440
        days = [i for i, b in enumerate(self.days) if b.isChecked()]
        out = []
        for s in starts:
            end = (s + duration) % 1440
            out.append({"days": list(days), "start": f"{s // 60:02d}:{s % 60:02d}", "end": f"{end // 60:02d}:{end % 60:02d}"})
        return out

    def value(self):
        return self.values()[0]


def schedule_label(item):
    days = item.get("days", [])
    if len(days) == 7:
        text = "todos los días"
    else:
        text = ", ".join(DAY_NAMES[d] for d in days)
    return f"{text}, de {item['start']} a {item['end']}"


class ScheduleManagerWidget(QWidget):
    """Gestor de franjas horarias (días y horas) con lista marcable: Espacio
    marca, Suprimir elimina las marcadas. Lo usan los AutoIntros."""

    def __init__(self, parent, schedules, accessible="Franjas horarias"):
        super().__init__(parent)
        self.schedules = [dict(i) for i in schedules]
        layout = QVBoxLayout(self)
        self.schedule_list = MarkableList(self)
        self.schedule_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.schedule_list.delete_pressed.connect(self._del)
        self.schedule_list.setAccessibleName(accessible)
        layout.addWidget(self.schedule_list)
        row = QHBoxLayout()
        for text, slot, name in (("Añadir franja...", self._add, "Añadir franja horaria"),
                                 ("Editar...", self._edit, "Editar franja horaria"),
                                 ("Eliminar", self._del, "Eliminar franja horaria")):
            b = QPushButton(text, self)
            b.setAccessibleName(name)
            b.clicked.connect(slot)
            row.addWidget(b)
        layout.addLayout(row)
        self._refresh()

    def value(self):
        return [dict(i) for i in self.schedules]

    def _refresh(self):
        row = self.schedule_list.currentRow()
        self.schedule_list.clear()
        for item in self.schedules:
            self.schedule_list.add_marked_item(schedule_label(item))
        if self.schedules:
            self.schedule_list.setCurrentRow(max(0, min(row, len(self.schedules) - 1)))

    def _add(self):
        dlg = _ScheduleDialog(self, {"days": [0, 1, 2, 3, 4]})
        if dlg.exec() == QDialog.Accepted:
            for item in dlg.values():
                if item not in self.schedules:
                    self.schedules.append(item)
            self._refresh()

    def _edit(self):
        row = self.schedule_list.currentRow()
        if 0 <= row < len(self.schedules):
            dlg = _ScheduleDialog(self, self.schedules[row])
            if dlg.exec() == QDialog.Accepted:
                self.schedules[row] = dlg.value()
                self._refresh()

    def _del(self):
        rows = sorted(self.schedule_list.rows_to_act_on(), reverse=True)
        for row in rows:
            if 0 <= row < len(self.schedules):
                self.schedules.pop(row)
        if rows:
            self._refresh()


def slot_label(item):
    folders = item.get("folders", [])
    n = len(folders)
    return f"{schedule_label(item)}: {n} carpeta{'s' if n != 1 else ''}"


class _FolderSlotDialog(QDialog):
    """Una franja con sus carpetas: días, inicio (admite varias horas por
    coma, como las franjas del locutor), fin y la lista de carpetas."""

    def __init__(self, parent, item):
        super().__init__(parent)
        self.setWindowTitle("Franja horaria con carpetas")
        self.folders = list(item.get("folders", []))
        form = QFormLayout(self)
        self.days = []
        for label, state in (("Marcar todos los días", True), ("Desmarcar todos los días", False)):
            button = QPushButton(label, self)
            button.clicked.connect(lambda checked=False, v=state: [b.setChecked(v) for b in self.days])
            form.addRow(button)
        for i, name in enumerate(DAY_NAMES):
            box = QCheckBox(name, self)
            box.setChecked(i in item.get("days", []))
            form.addRow(box)
            self.days.append(box)
        self.start = QLineEdit(item.get("start", ""), self)
        self.start.setAccessibleName("Hora de inicio, formato horas dos puntos minutos. Puede escribir varias separadas por coma, por ejemplo 06:00,12:00; todas tendrán la misma duración y las mismas carpetas")
        self.end = QLineEdit(item.get("end", ""), self)
        self.end.setAccessibleName("Hora de fin, formato horas dos puntos minutos")
        form.addRow("Inicio (HH:MM):", self.start)
        form.addRow("Fin (HH:MM):", self.end)
        self.folder_list = MarkableList(self)
        self.folder_list.setAccessibleName("Carpetas de la franja")
        self.folder_list.delete_pressed.connect(self._del_folder)
        form.addRow(self.folder_list)
        row = QHBoxLayout()
        add = QPushButton("Añadir carpeta...", self)
        add.setAccessibleName("Añadir carpeta a la franja")
        add.clicked.connect(self._add_folder)
        delete = QPushButton("Eliminar carpeta", self)
        delete.setAccessibleName("Eliminar las carpetas marcadas")
        delete.clicked.connect(self._del_folder)
        row.addWidget(add)
        row.addWidget(delete)
        form.addRow(row)
        self._refresh_folders()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Horizontal, self)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _refresh_folders(self):
        self.folder_list.clear()
        for folder in self.folders:
            self.folder_list.add_marked_item(folder)
        if self.folders:
            self.folder_list.setCurrentRow(0)

    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Carpeta de la franja", self.folders[-1] if self.folders else "")
        if folder and folder not in self.folders:
            self.folders.append(folder)
            self._refresh_folders()

    def _del_folder(self):
        rows = sorted(self.folder_list.rows_to_act_on(), reverse=True)
        for row in rows:
            if 0 <= row < len(self.folders):
                self.folders.pop(row)
        if rows:
            self._refresh_folders()

    def _starts(self):
        values = []
        for part in self.start.text().replace(";", ",").split(","):
            if not part.strip():
                continue
            v = presentador.parse_hhmm(part)
            if v is None:
                return None
            if v not in values:
                values.append(v)
        return values or None

    def _accept(self):
        if not any(b.isChecked() for b in self.days):
            QMessageBox.warning(self, "Franja horaria", "Marca al menos un día.")
            return
        if self._starts() is None or presentador.parse_hhmm(self.end.text()) is None:
            QMessageBox.warning(self, "Franja horaria", "Escribe las horas como HH:MM, por ejemplo 08:30. En el inicio puedes escribir varias separadas por coma, por ejemplo 06:00,12:00.")
            return
        if self._starts()[0] == presentador.parse_hhmm(self.end.text()):
            QMessageBox.warning(self, "Franja horaria", "El inicio y el fin no pueden ser iguales.")
            return
        if not self.folders:
            QMessageBox.warning(self, "Franja horaria", "Añade al menos una carpeta.")
            return
        self.accept()

    def values(self):
        """Una franja por cada inicio; todas con la duración de la primera y
        las mismas carpetas."""
        starts = self._starts()
        e = presentador.parse_hhmm(self.end.text())
        duration = (e - starts[0]) % 1440
        days = [i for i, b in enumerate(self.days) if b.isChecked()]
        out = []
        for s in starts:
            end = (s + duration) % 1440
            out.append({"days": list(days), "start": f"{s // 60:02d}:{s % 60:02d}",
                        "end": f"{end // 60:02d}:{end % 60:02d}", "folders": list(self.folders)})
        return out

    def value(self):
        return self.values()[0]


class FolderSlotsDialog(QDialog):
    """Gestor de franjas con carpetas de un apartado de mensajes: lista
    marcable (Espacio marca, Suprimir elimina) y botones de teclado."""

    def __init__(self, parent, slots, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 360)
        self.slots = presentador.normalize_slots(slots)
        layout = QVBoxLayout(self)
        note = QLabel("Cuando el locutor actúa se usa la primera franja activa a esa hora y se elige un audio de sus carpetas. Si la franja no tiene audio, suena la carpeta principal del apartado.", self)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.slot_list = MarkableList(self)
        self.slot_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.slot_list.delete_pressed.connect(self._del)
        self.slot_list.setAccessibleName("Franjas horarias con carpetas")
        layout.addWidget(self.slot_list)
        row = QHBoxLayout()
        for text, slot, name in (("Añadir franja...", self._add, "Añadir franja horaria con carpetas"),
                                 ("Editar...", self._edit, "Editar franja horaria con carpetas"),
                                 ("Eliminar", self._del, "Eliminar franja horaria con carpetas")):
            b = QPushButton(text, self)
            b.setAccessibleName(name)
            b.clicked.connect(slot)
            row.addWidget(b)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Horizontal, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh()

    def value(self):
        return [dict(i, folders=list(i.get("folders", []))) for i in self.slots]

    def _refresh(self):
        row = self.slot_list.currentRow()
        self.slot_list.clear()
        for item in self.slots:
            self.slot_list.add_marked_item(slot_label(item))
        if self.slots:
            self.slot_list.setCurrentRow(max(0, min(row, len(self.slots) - 1)))

    def _add(self):
        dlg = _FolderSlotDialog(self, {"days": [0, 1, 2, 3, 4, 5, 6], "start": "06:00", "end": "12:00", "folders": []})
        if dlg.exec() == QDialog.Accepted:
            for item in dlg.values():
                if item not in self.slots:
                    self.slots.append(item)
            self._refresh()

    def _edit(self):
        row = self.slot_list.currentRow()
        if 0 <= row < len(self.slots):
            dlg = _FolderSlotDialog(self, self.slots[row])
            if dlg.exec() == QDialog.Accepted:
                self.slots[row] = dlg.value()
                self._refresh()

    def _del(self):
        rows = sorted(self.slot_list.rows_to_act_on(), reverse=True)
        for row in rows:
            if 0 <= row < len(self.slots):
                self.slots.pop(row)
        if rows:
            self._refresh()


class _FolderListPage(QWidget):
    """Una pestaña con una lista marcable de carpetas y sus botones."""

    def __init__(self, parent, title, folders):
        super().__init__(parent)
        self.folders = list(folders)
        self._title = title
        layout = QVBoxLayout(self)
        self.folder_list = MarkableList(self)
        self.folder_list.setAccessibleName(title)
        self.folder_list.delete_pressed.connect(self._del)
        layout.addWidget(self.folder_list)
        row = QHBoxLayout()
        add = QPushButton("Añadir carpeta...", self)
        add.setAccessibleName("Añadir carpeta: " + title)
        add.clicked.connect(self._add)
        delete = QPushButton("Eliminar carpeta", self)
        delete.setAccessibleName("Eliminar las carpetas marcadas: " + title)
        delete.clicked.connect(self._del)
        row.addWidget(add)
        row.addWidget(delete)
        layout.addLayout(row)
        self._refresh()

    def _refresh(self):
        self.folder_list.clear()
        for folder in self.folders:
            self.folder_list.add_marked_item(folder)
        if self.folders:
            self.folder_list.setCurrentRow(0)

    def _add(self):
        folder = QFileDialog.getExistingDirectory(self, self._title, self.folders[-1] if self.folders else "")
        if folder and folder not in self.folders:
            self.folders.append(folder)
            self._refresh()

    def _del(self):
        rows = sorted(self.folder_list.rows_to_act_on(), reverse=True)
        for row in rows:
            if 0 <= row < len(self.folders):
                self.folders.pop(row)
        if rows:
            self._refresh()


class _SlotProfileDialog(QDialog):
    """Perfil enlazado a una franja del locutor: para cada apartado de
    mensajes puede tener sus propias carpetas (tienen prioridad sobre las
    franjas del apartado), y carpetas de música para que ese tramo suene con
    otra música. Vacío = se usa lo de siempre."""

    SECTION_TITLES = (("interactive", "Mensajes interactivos"), ("shift_intro", "Intro de turno"),
                      ("pause_call", "Ida a pausa"), ("pause_return", "Vuelta de pausa"),
                      ("farewell", "Despedida"))

    def __init__(self, parent, item):
        super().__init__(parent)
        self.setWindowTitle("Perfil de la franja " + schedule_label(item))
        self.resize(560, 420)
        profile = presentador.normalize_slot_profile(item.get("profile"))
        layout = QVBoxLayout(self)
        note = QLabel("Lo que dejes vacío funciona como hasta ahora. Las carpetas de un apartado tienen prioridad sobre sus franjas propias; si tampoco tienen audio, suena la carpeta principal. Si la franja tiene carpetas de música, la Lista Principal cambia a esa música al empezar el siguiente tema.", self)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.tabs = QTabWidget(self)
        self.tabs.setAccessibleName("Apartados del perfil de la franja")
        layout.addWidget(self.tabs)
        self._pages = {}
        for kind, title in self.SECTION_TITLES:
            folders = (profile["sections"].get(kind) or {}).get("folders", [])
            page = _FolderListPage(self.tabs, "Carpetas de " + title.lower() + " de esta franja", folders)
            self.tabs.addTab(page, title)
            self._pages[kind] = page
        music_page = QWidget(self.tabs)
        music_layout = QVBoxLayout(music_page)
        self._music = _FolderListPage(music_page, "Carpetas de música de esta franja", profile["music_folders"])
        music_layout.addWidget(self._music)
        self._shuffle = QCheckBox("Reproducir la música de la franja al azar", music_page)
        self._shuffle.setChecked(profile["music_shuffle"])
        music_layout.addWidget(self._shuffle)
        self.tabs.addTab(music_page, "Música")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Horizontal, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def value(self):
        sections = {}
        for kind, title in self.SECTION_TITLES:
            folders = list(self._pages[kind].folders)
            if folders:
                sections[kind] = {"folders": folders}
        return {"sections": sections, "music_folders": list(self._music.folders),
                "music_shuffle": self._shuffle.isChecked()}


class PresenterRuleDialog(QDialog):
    def __init__(self, parent, rule):
        super().__init__(parent)
        self.setWindowTitle("Configurar locutor")
        self.resize(560, 520)
        self.rule = presentador.normalize_rule(copy.deepcopy(rule))
        layout = QVBoxLayout(self)
        top = QFormLayout()
        self.name = QLineEdit(self.rule["name"], self)
        self.name.setAccessibleName("Nombre del locutor")
        top.addRow("Nombre del locutor:", self.name)
        self.enabled = QCheckBox("Locutor activo", self)
        self.enabled.setChecked(self.rule["enabled"])
        top.addRow(self.enabled)
        layout.addLayout(top)
        self.tabs = QTabWidget(self)
        self.tabs.setAccessibleName("Apartados del locutor")
        layout.addWidget(self.tabs)
        self._build_songs()
        self._build_schedules()
        self._build_interactive()
        self._build_shift_intro()
        self._build_pause_call()
        self._build_pause_return()
        self._build_farewell()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Horizontal, self)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _page(self, title):
        page = QWidget()
        form = QFormLayout(page)
        self.tabs.addTab(page, title)
        return page, form

    def _edit_slots(self, attr, title):
        dlg = FolderSlotsDialog(self, getattr(self, attr), "Carpetas por franja horaria: " + title)
        if dlg.exec() == QDialog.Accepted:
            setattr(self, attr, dlg.value())

    def _slots_button(self, page, form, attr, title):
        b = QPushButton("Carpetas por franja horaria...", page)
        b.setAccessibleName("Gestionar carpetas por franja horaria de " + title)
        b.clicked.connect(lambda checked=False, a=attr, t=title: self._edit_slots(a, t))
        form.addRow(b)

    def _build_songs(self):
        page, form = self._page("Presentación de canciones")
        s = self.rule["songs"]
        self.songs_folder = _folder_row(page, form, "Carpeta de locuciones del locutor:", "Carpeta de locuciones del locutor", s["folder"])
        self.songs_own = _folder_row(page, form, "Carpeta de música:", "Carpeta de música", s["own_folder"])
        self.songs_level = _level_slider(page, form, "Nivel de la música mientras habla el locutor", s["level"])
        self.songs_down = QSpinBox(page)
        self.songs_down.setRange(0, 10000)
        self.songs_down.setSuffix(" ms")
        self.songs_down.setValue(int(s.get("down_ms", 1000)))
        self.songs_down.setAccessibleName("Duración de la bajada de la música al empezar la locución, en milisegundos")
        form.addRow("Duración de la bajada de la música:", self.songs_down)
        self.songs_up = QSpinBox(page)
        self.songs_up.setRange(0, 10000)
        self.songs_up.setSuffix(" ms")
        self.songs_up.setValue(int(s.get("up_ms", 2000)))
        self.songs_up.setAccessibleName("Duración de la subida de la música al terminar la locución, en milisegundos")
        form.addRow("Duración de la subida de la música:", self.songs_up)
        self.songs_every = QSpinBox(page)
        self.songs_every.setRange(1, 100)
        self.songs_every.setValue(int(s.get("every", 1)))
        self.songs_every.setAccessibleName("Cada cuántas canciones presenta el locutor. 1 es todas, 2 una de cada dos")
        form.addRow("Cada cuántas canciones presenta (1 = todas):", self.songs_every)
        self.songs_exclude = QCheckBox("No actuar cuando suena un evento con música, aunque coincida el nombre", page)
        self.songs_exclude.setChecked(bool(s["exclude_music_events"]))
        form.addRow(self.songs_exclude)
        note = QLabel("La locución debe llamarse igual que la canción. Si falta, suena la canción sola.", page)
        note.setWordWrap(True)
        form.addRow(note)

    def _build_schedules(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.tabs.addTab(page, "Horarios")
        self.schedules = [dict(i) for i in self.rule["schedules"]]
        self.schedule_list = MarkableList(page)
        self.schedule_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.schedule_list.delete_pressed.connect(self._del_schedule)
        self.schedule_list.setAccessibleName("Franjas horarias del locutor")
        layout.addWidget(self.schedule_list)
        row = QHBoxLayout()
        for text, slot, name in (("Añadir franja...", self._add_schedule, "Añadir franja horaria"),
                                 ("Editar...", self._edit_schedule, "Editar franja horaria"),
                                 ("Perfil de la franja...", self._profile_schedule, "Editar el perfil de la franja seleccionada: carpetas de mensajes y música propias"),
                                 ("Eliminar", self._del_schedule, "Eliminar franja horaria")):
            b = QPushButton(text, page)
            b.setAccessibleName(name)
            b.clicked.connect(slot)
            row.addWidget(b)
        layout.addLayout(row)
        self._refresh_schedules()

    def _refresh_schedules(self):
        row = self.schedule_list.currentRow()
        self.schedule_list.clear()
        for item in self.schedules:
            self.schedule_list.add_marked_item(schedule_label(item))
        if self.schedules:
            self.schedule_list.setCurrentRow(max(0, min(row, len(self.schedules) - 1)))

    def _add_schedule(self):
        dlg = _ScheduleDialog(self, {"days": [0, 1, 2, 3, 4]})
        if dlg.exec() == QDialog.Accepted:
            for item in dlg.values():
                if item not in self.schedules:
                    self.schedules.append(item)
            self._refresh_schedules()

    def _edit_schedule(self):
        row = self.schedule_list.currentRow()
        if 0 <= row < len(self.schedules):
            dlg = _ScheduleDialog(self, self.schedules[row])
            if dlg.exec() == QDialog.Accepted:
                self.schedules[row] = dlg.value()
                self._refresh_schedules()

    def _profile_schedule(self):
        row = self.schedule_list.currentRow()
        if 0 <= row < len(self.schedules):
            dlg = _SlotProfileDialog(self, self.schedules[row])
            if dlg.exec() == QDialog.Accepted:
                self.schedules[row]["profile"] = dlg.value()
                self._refresh_schedules()

    def _del_schedule(self):
        rows = sorted(self.schedule_list.rows_to_act_on(), reverse=True)
        if rows:
            for row in rows:
                if 0 <= row < len(self.schedules):
                    self.schedules.pop(row)
            self._refresh_schedules()

    def _build_interactive(self):
        page, form = self._page("Mensajes interactivos")
        s = self.rule["interactive"]
        self.int_folder = _folder_row(page, form, "Carpeta de mensajes del locutor:", "Carpeta de mensajes interactivos", s["folder"])
        self.int_back = _folder_row(page, form, "Carpeta de fondos musicales:", "Carpeta de fondos musicales de los mensajes", s["backgrounds"])
        self.int_every = QSpinBox(page)
        self.int_every.setRange(1, 100)
        self.int_every.setValue(int(s["every"]))
        self.int_every.setAccessibleName("Cada cuántas canciones suena un mensaje")
        form.addRow("Cada cuántas canciones:", self.int_every)
        self.int_random = QCheckBox("Elegir el mensaje al azar", page)
        self.int_random.setChecked(bool(s["random"]))
        form.addRow(self.int_random)
        self.int_level = _level_slider(page, form, "Nivel de la música durante el mensaje", s["level"])
        self.int_slots = presentador.normalize_slots(s.get("slots", []))
        self._slots_button(page, form, "int_slots", "los mensajes interactivos")

    def _build_shift_intro(self):
        page, form = self._page("Intro de turno")
        s = self.rule["shift_intro"]
        self.shift_folder = _folder_row(page, form, "Carpeta de saludos:", "Carpeta de saludos de intro de turno", s["folder"])
        self.shift_back = _folder_row(page, form, "Carpeta de fondos musicales:", "Carpeta de fondos musicales de la intro de turno", s["backgrounds"])
        self.shift_random = QCheckBox("Elegir el fondo al azar", page)
        self.shift_random.setChecked(bool(s["random"]))
        form.addRow(self.shift_random)
        self.shift_level = _level_slider(page, form, "Nivel de la música durante la intro de turno", s["level"])
        self.shift_slots = presentador.normalize_slots(s.get("slots", []))
        self._slots_button(page, form, "shift_slots", "la intro de turno")

    def _build_pause_call(self):
        page, form = self._page("Vamos a la pausa comercial")
        s = self.rule["pause_call"]
        self.pause_minute = QSpinBox(page)
        self.pause_minute.setRange(0, 59)
        self.pause_minute.setValue(int(s["minute"]))
        self.pause_minute.setAccessibleName("Minuto de la pausa publicitaria. El aviso suena dos minutos antes")
        form.addRow("Minuto de la pausa (el aviso suena 2 minutos antes):", self.pause_minute)
        self.pause_folder = _folder_row(page, form, "Carpeta de avisos:", "Carpeta de avisos de pausa comercial", s["folder"])
        self.pause_back = _folder_row(page, form, "Carpeta de fondos musicales:", "Carpeta de fondos musicales del aviso de pausa", s["backgrounds"])
        self.pause_level = _level_slider(page, form, "Nivel de la música durante el aviso de pausa", s["level"])
        self.pause_slots = presentador.normalize_slots(s.get("slots", []))
        self._slots_button(page, form, "pause_slots", "los avisos de ida a pausa")

    def _build_pause_return(self):
        page, form = self._page("Vuelta de la pausa")
        s = self.rule["pause_return"]
        self.ret_folder = _folder_row(page, form, "Carpeta de mensajes de vuelta:", "Carpeta de mensajes de vuelta de la pausa", s["folder"])
        self.ret_back = _folder_row(page, form, "Carpeta de fondos musicales:", "Carpeta de fondos musicales de la vuelta de la pausa", s["backgrounds"])
        self.ret_level = _level_slider(page, form, "Nivel de la música durante la vuelta de la pausa", s["level"])
        self.ret_slots = presentador.normalize_slots(s.get("slots", []))
        self._slots_button(page, form, "ret_slots", "los mensajes de vuelta de la pausa")
        note = QLabel("Suena al inicio de cada media hora (:00 y :30) dentro del horario, salvo si es inicio de turno.", page)
        note.setWordWrap(True)
        form.addRow(note)

    def _build_farewell(self):
        page, form = self._page("Despedida")
        s = self.rule["farewell"]
        self.bye_folder = _folder_row(page, form, "Carpeta de despedidas:", "Carpeta de despedidas", s["folder"])
        self.bye_back = _folder_row(page, form, "Carpeta de fondos musicales:", "Carpeta de fondos musicales de la despedida", s["backgrounds"])
        self.bye_level = _level_slider(page, form, "Nivel de la música durante la despedida", s["level"])
        self.bye_slots = presentador.normalize_slots(s.get("slots", []))
        self._slots_button(page, form, "bye_slots", "las despedidas")
        note = QLabel("Suena en la última pausa antes de desactivar al locutor.", page)
        note.setWordWrap(True)
        form.addRow(note)

    def _accept(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "Locutor", "Escribe un nombre identificativo para el locutor.")
            return
        self.accept()

    def value(self):
        r = copy.deepcopy(self.rule)
        r["name"] = self.name.text().strip()
        r["enabled"] = self.enabled.isChecked()
        r["schedules"] = copy.deepcopy(self.schedules)
        r["songs"] = {"folder": self.songs_folder.text().strip(), "own_folder": self.songs_own.text().strip(),
                      "level": self.songs_level.value(), "exclude_music_events": self.songs_exclude.isChecked(),
                      "every": self.songs_every.value(),
                      "down_ms": self.songs_down.value(), "up_ms": self.songs_up.value()}
        r["interactive"] = {"folder": self.int_folder.text().strip(), "backgrounds": self.int_back.text().strip(),
                            "every": self.int_every.value(), "random": self.int_random.isChecked(),
                            "level": self.int_level.value(), "slots": list(self.int_slots)}
        r["shift_intro"] = {"folder": self.shift_folder.text().strip(), "backgrounds": self.shift_back.text().strip(),
                            "random": self.shift_random.isChecked(), "level": self.shift_level.value(),
                            "slots": list(self.shift_slots)}
        r["pause_call"] = {"minute": self.pause_minute.value(), "folder": self.pause_folder.text().strip(),
                           "backgrounds": self.pause_back.text().strip(), "level": self.pause_level.value(),
                           "slots": list(self.pause_slots)}
        r["pause_return"] = {"folder": self.ret_folder.text().strip(), "backgrounds": self.ret_back.text().strip(),
                             "level": self.ret_level.value(), "slots": list(self.ret_slots)}
        r["farewell"] = {"folder": self.bye_folder.text().strip(), "backgrounds": self.bye_back.text().strip(),
                         "level": self.bye_level.value(), "slots": list(self.bye_slots)}
        return r


class PresenterManagerPanel(QWidget):
    """Gestor de locutores. Espacio activa o desactiva el seleccionado. Sirve
    como pestaña de la Configuración y dentro del diálogo del menú."""

    def __init__(self, parent, rules, on_change, speak=None, on_close=None):
        super().__init__(parent)
        self.rules = rules
        self.on_change = on_change
        self.speak = speak or (lambda text: None)
        layout = QVBoxLayout(self)
        self.listing = QListWidget(self)
        self.listing.setAccessibleName("Locutores")
        self.listing.setAccessibleDescription("Pulsa espacio para activar o desactivar el locutor seleccionado")
        self.listing.installEventFilter(self)
        self.listing.itemChanged.connect(self._item_changed)
        layout.addWidget(self.listing)
        row = QHBoxLayout()
        for text, slot, name in (("Añadir locutor...", self._add, "Añadir locutor"),
                                 ("Editar...", self._edit, "Editar locutor"),
                                 ("Eliminar", self._delete, "Eliminar locutor"),
                                 *((("Cerrar", on_close, "Cerrar"),) if on_close else ())):
            b = QPushButton(text, self)
            b.setAccessibleName(name)
            b.clicked.connect(slot)
            row.addWidget(b)
        layout.addLayout(row)
        self._refresh()

    def eventFilter(self, obj, event):
        if obj is self.listing and event.type() == event.Type.KeyPress and event.key() == Qt.Key_Space:
            self._toggle()
            return True
        return super().eventFilter(obj, event)

    def _label(self, rule):
        return ("[ACTIVO] " if rule.get("enabled", True) else "[DESACTIVADO] ") + rule["name"]

    def _refresh(self):
        row = self.listing.currentRow()
        self.listing.clear()
        for rule in self.rules:
            self.listing.addItem(self._label(rule))
        set_check_states(self.listing, [r.get("enabled", True) for r in self.rules])
        if self.rules:
            self.listing.setCurrentRow(max(0, min(row, len(self.rules) - 1)))

    def _item_changed(self, item):
        """Clic en la casilla con el ratón: lleva el estado real al de la casilla."""
        row = self.listing.row(item)
        data = self.rules
        if 0 <= row < len(data) and (item.checkState() == Qt.Checked) != bool(data[row].get("enabled", True)):
            self.listing.setCurrentRow(row)
            self._toggle()

    def _toggle(self):
        row = self.listing.currentRow()
        if 0 <= row < len(self.rules):
            rule = self.rules[row]
            rule["enabled"] = not rule.get("enabled", True)
            self.on_change()
            self._refresh()
            self.speak(f"{rule['name']} " + ("activado" if rule["enabled"] else "desactivado"))

    def _add(self):
        dlg = PresenterRuleDialog(self, presentador.new_rule())
        if dlg.exec() == QDialog.Accepted:
            self.rules.append(dlg.value())
            self.on_change()
            self._refresh()
            self.listing.setCurrentRow(len(self.rules) - 1)

    def _edit(self):
        row = self.listing.currentRow()
        if 0 <= row < len(self.rules):
            dlg = PresenterRuleDialog(self, self.rules[row])
            if dlg.exec() == QDialog.Accepted:
                self.rules[row] = dlg.value()
                self.on_change()
                self._refresh()

    def _delete(self):
        row = self.listing.currentRow()
        if 0 <= row < len(self.rules):
            name = self.rules[row]["name"]
            if QMessageBox.question(self, "Eliminar locutor", f"¿Eliminar a {name}?",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                self.rules.pop(row)
                self.on_change()
                self._refresh()


class PresenterManagerDialog(QDialog):
    """Mismo gestor en una ventana propia (menú Herramientas)."""

    def __init__(self, parent, rules, on_change, speak=None):
        super().__init__(parent)
        self.setWindowTitle("Presentador automático")
        self.resize(520, 380)
        layout = QVBoxLayout(self)
        layout.addWidget(PresenterManagerPanel(self, rules, on_change, speak, on_close=self.accept))


class _AutoPisadorDialog(QDialog):
    def __init__(self, parent, item):
        super().__init__(parent)
        self.setWindowTitle("Pisador automático")
        self.resize(520, 520)
        self.item = presentador.normalize_auto_pisador(item)
        i = self.item
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.name = QLineEdit(i["name"], self)
        self.name.setAccessibleName("Nombre del perfil de pisadores")
        form.addRow("Nombre:", self.name)
        self.enabled = QCheckBox("Perfil activo", self)
        self.enabled.setChecked(i["enabled"])
        form.addRow(self.enabled)
        self.folder = _folder_row(self, form, "Carpeta de pisadores:", "Carpeta de pisadores", i["folder"])
        self.every = QSpinBox(self)
        self.every.setRange(1, 240)
        self.every.setValue(i["every_minutes"])
        self.every.setAccessibleName("Cada cuántos minutos suena un pisador")
        form.addRow("Cada cuántos minutos suena uno:", self.every)
        self.random = QCheckBox("Elegir el pisador al azar (si no, en orden)", self)
        self.random.setChecked(i["random"])
        form.addRow(self.random)
        self.volume = _level_slider(self, form, "Volumen del pisador", i["volume"])
        self.music = _level_slider(self, form, "Nivel de la música mientras suena el pisador", i["music"])
        note = QLabel("Suena sobre la música cuando hay algo sonando en el aire. Sin ninguna franja horaria, el perfil no actúa nunca.", self)
        note.setWordWrap(True)
        form.addRow(note)
        self.schedules = ScheduleManagerWidget(self, i["schedules"], "Franjas horarias del perfil de pisadores")
        layout.addWidget(self.schedules)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Horizontal, self)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _accept(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "Pisador automático", "Escribe un nombre para el perfil.")
            return
        self.accept()

    def value(self):
        return {"name": self.name.text().strip(), "enabled": self.enabled.isChecked(),
                "folder": self.folder.text().strip(), "schedules": self.schedules.value(),
                "every_minutes": self.every.value(), "random": self.random.isChecked(),
                "volume": self.volume.value(), "music": self.music.value()}


class AutoPisadoresPanel(QWidget):
    """Gestor de pisadores automáticos. Espacio activa o desactiva el perfil."""

    def __init__(self, parent, profiles, on_change, speak=None):
        super().__init__(parent)
        self.profiles = profiles
        self.on_change = on_change
        self.speak = speak or (lambda text: None)
        layout = QVBoxLayout(self)
        self.listing = QListWidget(self)
        self.listing.setAccessibleName("Perfiles de pisadores automáticos")
        self.listing.setAccessibleDescription("Pulsa espacio para activar o desactivar el perfil seleccionado")
        self.listing.installEventFilter(self)
        self.listing.itemChanged.connect(self._item_changed)
        layout.addWidget(self.listing)
        row = QHBoxLayout()
        for text, slot, name in (("Añadir perfil...", self._add, "Añadir perfil de pisadores"),
                                 ("Editar...", self._edit, "Editar perfil de pisadores"),
                                 ("Eliminar", self._delete, "Eliminar perfil de pisadores")):
            b = QPushButton(text, self)
            b.setAccessibleName(name)
            b.clicked.connect(slot)
            row.addWidget(b)
        layout.addLayout(row)
        self._refresh()

    def eventFilter(self, obj, event):
        if obj is self.listing and event.type() == event.Type.KeyPress and event.key() == Qt.Key_Space:
            self._toggle()
            return True
        return super().eventFilter(obj, event)

    def _label(self, item):
        return ("[ACTIVO] " if item.get("enabled", True) else "[DESACTIVADO] ") + item["name"] + \
               f" - cada {item['every_minutes']} min" + ("" if item["schedules"] else " - sin franjas, no actúa")

    def _refresh(self):
        row = self.listing.currentRow()
        self.listing.clear()
        for item in self.profiles:
            self.listing.addItem(self._label(item))
        set_check_states(self.listing, [p.get("enabled", True) for p in self.profiles])
        if self.profiles:
            self.listing.setCurrentRow(max(0, min(row, len(self.profiles) - 1)))

    def _item_changed(self, item):
        """Clic en la casilla con el ratón: lleva el estado real al de la casilla."""
        row = self.listing.row(item)
        data = self.profiles
        if 0 <= row < len(data) and (item.checkState() == Qt.Checked) != bool(data[row].get("enabled", True)):
            self.listing.setCurrentRow(row)
            self._toggle()

    def _toggle(self):
        row = self.listing.currentRow()
        if 0 <= row < len(self.profiles):
            item = self.profiles[row]
            item["enabled"] = not item.get("enabled", True)
            self.on_change()
            self._refresh()
            self.speak(f"{item['name']} " + ("activado" if item["enabled"] else "desactivado"))

    def _add(self):
        dlg = _AutoPisadorDialog(self, presentador.normalize_auto_pisador({}))
        if dlg.exec() == QDialog.Accepted:
            self.profiles.append(presentador.normalize_auto_pisador(dlg.value()))
            self.on_change()
            self._refresh()
            self.listing.setCurrentRow(len(self.profiles) - 1)

    def _edit(self):
        row = self.listing.currentRow()
        if 0 <= row < len(self.profiles):
            dlg = _AutoPisadorDialog(self, self.profiles[row])
            if dlg.exec() == QDialog.Accepted:
                self.profiles[row] = presentador.normalize_auto_pisador(dlg.value())
                self.on_change()
                self._refresh()

    def _delete(self):
        row = self.listing.currentRow()
        if 0 <= row < len(self.profiles):
            name = self.profiles[row]["name"]
            if QMessageBox.question(self, "Eliminar perfil", f"¿Eliminar {name}?",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                self.profiles.pop(row)
                self.on_change()
                self._refresh()
