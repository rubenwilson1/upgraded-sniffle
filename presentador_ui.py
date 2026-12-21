"""Diálogos del Presentador automático (PySide6). La lógica vive en presentador.py."""
import copy

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

import presentador
from programme_exclusions import ExclusionsDialog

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


class _FolderListPage(QWidget):
    """Una pestaña con una lista marcable de carpetas y sus botones."""

    def __init__(self, parent, title, folders):
        super().__init__(parent)
        self.folders = list(folders)
        self._title = title
        layout = QVBoxLayout(self)
        self.folder_list = MarkableList(self)
        self.folder_list.setAccessibleName(title)
        self.folder_list.setAccessibleDescription("Flechas para recorrer. Espacio para marcar. Suprimir quita las rutas seleccionadas de esta lista, no los archivos.")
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
    """Todo el contenido del turno, o el contenido habitual del locutor."""

    SECTION_TITLES = (("songs", "Presentación de canciones"), ("interactive", "Mensajes interactivos"),
                      ("shift_intro", "Intro de turno"), ("pause_call", "Ida a pausa"),
                      ("pause_return", "Vuelta de pausa"), ("farewell", "Despedida"))

    def __init__(self, parent, rule, item):
        super().__init__(parent)
        self.setWindowTitle("Contenido de la franja: " + schedule_label(item))
        self.resize(975, 575)
        profile = presentador.normalize_slot_profile(item.get("profile"))
        layout = QVBoxLayout(self)
        note = QLabel("El Presentador no cambia la Lista Principal. Elige un apartado; marca Sin fondo para que suene solo la voz.", self)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.tabs = QTabWidget(self)
        self.tabs.setAccessibleName("Apartados del contenido de la franja")
        layout.addWidget(self.tabs)
        self._pages, self._fallback, self._controls = {}, {}, {}
        self._compat_legacy = profile.get("compat_legacy", False)
        self._legacy_music = {key: profile[key] for key in ("music_folders", "music_shuffle")}
        # La segunda biblioteca queda en el perfil para regresar a una versión
        # anterior, pero no se expone ni se usa para presentar canciones.
        self._unused_song_folders = profile["sections"].get("songs", {}).get("folders")
        self._unused_song_fallback = profile.get("compat_fallback", {}).get("songs", {}).get("folders")
        for kind, title in self.SECTION_TITLES:
            content = profile["sections"].get(kind, {})
            page = QWidget(self.tabs)
            rows = QVBoxLayout(page)
            settings = presentador.effective_section(rule, kind, item)
            opts = QFormLayout()
            controls = {}
            labels = {"every": "Cada cuántas canciones" if kind == "interactive" else "Cada cuántas canciones presenta",
                      "level": "Nivel de la música mientras habla el locutor",
                      "down_ms": "Duración de la bajada de la música", "up_ms": "Duración de la subida de la música",
                      "random": "Elegir al azar", "exclude_music_events": "No actuar durante los bloques de publicidad"}
            for field, bounds in presentador.SLOT_CONTROLS[kind].items():
                label = labels[field]
                if bounds is bool:
                    control = QCheckBox(label, page)
                    control.setAccessibleName(label)
                    control.setChecked(settings[field])
                    opts.addRow(control)
                elif field == "level":
                    control = _level_slider(page, opts, label, settings[field])
                else:
                    control = QSpinBox(page)
                    control.setRange(*bounds)
                    if field.endswith("_ms"):
                        control.setSuffix(" ms")
                        label += ", en milisegundos"
                    control.setAccessibleName(label)
                    control.setValue(settings[field])
                    opts.addRow(label + ":", control)
                controls[field] = control
            self._controls[kind] = controls
            if kind == "pause_call":
                self.pause_source = QComboBox(page)
                self.pause_source.setAccessibleName("Cuándo habla el Presentador antes y después de la pausa")
                self.pause_source.addItem("Por horario", "clock")
                self.pause_source.addItem("Por bloque de Publicidad", "advertising")
                self.pause_source.setCurrentIndex(1 if presentador.pause_uses_advertising({"profile": profile}) else 0)
                self.pause_source.setAccessibleDescription(
                    "Por bloque de Publicidad: avisa antes solo si cabe sin retrasar el bloque. "
                    "La vuelta espera al cierre y a los informativos pendientes.")
                opts.addRow("Aviso y vuelta de la pausa:", self.pause_source)
                minutes = presentador.pause_call_schedule(rule, {"profile": profile})
                self._legacy_pause_minute = profile.get("pause_call_minute", rule["pause_call"]["minute"])
                self._unchanged_pause_minutes = [minute for minute, _ in minutes]
                self.pause_call_minutes = QLineEdit(", ".join(str(minute) for minute, _ in minutes), page)
                self.pause_call_minutes.setAccessibleName("Minutos de las pausas publicitarias, separados por comas")
                self.pause_call_minutes.setAccessibleDescription(
                    "De 0 a 59, por ejemplo: 25, 55. Cada aviso está previsto dos minutos antes. "
                    "Estos minutos son independientes del Planificador y sus exclusiones. "
                    "En error.log, busca Presentador para ver cuándo debía sonar y qué pasó.")
                opts.addRow("Minutos de las pausas publicitarias:", self.pause_call_minutes)
                pause_help = QLabel(page)
                pause_help.setWordWrap(True)
                opts.addRow(pause_help)

                def update_pause_source(*_):
                    clock = self.pause_source.currentData() == "clock"
                    self.pause_call_minutes.setEnabled(clock)
                    pause_help.setText("Escribe minutos de 0 a 59 separados por comas. Por ejemplo: 25, 55."
                        if clock else "Se conservan los minutos para el modo Por horario. Este modo sigue al gestor Publicidad.")

                self.pause_source.currentIndexChanged.connect(update_pause_source)
                update_pause_source()
            rows.addLayout(opts)
            purpose = (("own_folders", "Locuciones para las canciones"), ("backgrounds", "Fondos musicales")) if kind == "songs" else (("folders", "Locuciones"), ("backgrounds", "Fondos musicales"))
            fields = {}
            for field, label in purpose:
                label_widget = QLabel(label, page)
                rows.addWidget(label_widget)
                selector = _FolderListPage(page, f"{label} de {title}", content.get(field, []))
                label_widget.setBuddy(selector.folder_list)
                rows.addWidget(selector)
                fields[field] = selector
            check = QCheckBox("Sin fondo", page)
            check.setAccessibleName("Sin fondo para " + title)
            check.setAccessibleDescription("Si se marca, no se usa ni se hereda un fondo. Se conservan las carpetas elegidas.")
            check.setChecked(content.get("no_background", False))
            check.toggled.connect(fields["backgrounds"].setDisabled)
            fields["backgrounds"].setDisabled(check.isChecked())
            fields["no_background"] = check
            rows.addWidget(check)
            self.tabs.addTab(page, title)
            self._pages[kind] = fields
        for kind, title in self.SECTION_TITLES:
            fallback = {field: value for field, value in profile.get("compat_fallback", {}).get(kind, {}).items()
                        if not (kind == "songs" and field == "folders")}
            if not fallback:
                continue
            page = QWidget(self.tabs)
            rows = QVBoxLayout(page)
            note = QLabel("Carpetas conservadas de la configuración anterior para esta franja. "
                          "Se mantiene su prioridad anterior.", page)
            note.setWordWrap(True)
            rows.addWidget(note)
            fields = {}
            for field, label in (("own_folders", "Locuciones propias"), ("folders", "Locuciones"),
                                 ("backgrounds", "Fondos musicales")):
                if field in fallback:
                    label = label + " de respaldo"
                    selector = _FolderListPage(page, f"{label} de {title}", fallback[field])
                    caption = QLabel(label, page)
                    caption.setBuddy(selector.folder_list)
                    rows.addWidget(caption)
                    rows.addWidget(selector)
                    fields[field] = selector
            if fallback.get("no_background"):
                check = QCheckBox("Sin fondo en el respaldo", page)
                check.setAccessibleName("Sin fondo en el respaldo de " + title)
                check.setChecked(True)
                if "backgrounds" in fields:
                    check.toggled.connect(fields["backgrounds"].setDisabled)
                    fields["backgrounds"].setDisabled(True)
                rows.addWidget(check)
                fields["no_background"] = check
            self._fallback[kind] = fields
            self.tabs.addTab(page, "Respaldo: " + title)
        music_page = QWidget(self.tabs)
        music_layout = QVBoxLayout(music_page)
        music_hint = QLabel("El Presentador comprueba la canción que eligió la lista. Estas carpetas nunca añaden ni cambian pistas.", music_page)
        music_hint.setWordWrap(True)
        music_layout.addWidget(music_hint)
        self._reference_music = _FolderListPage(music_page, "Carpetas de referencia musical de la franja", self._legacy_music["music_folders"])
        music_layout.addWidget(self._reference_music)
        self.tabs.addTab(music_page, "Música de referencia")
        legacy = [(title, override) for kind, title in self.SECTION_TITLES
                  for override in presentador.legacy_slots_for(rule, kind, item)]
        if legacy:
            page = QWidget(self.tabs)
            rows = QVBoxLayout(page)
            help_text = QLabel("Estos horarios anteriores siguen funcionando. Se muestran aquí para revisarlos sin cambiar su horario ni sus carpetas.", page)
            help_text.setWordWrap(True)
            rows.addWidget(help_text)
            self.legacy_list = QListWidget(page)
            self.legacy_list.setAccessibleName("Horarios anteriores conservados, solo lectura")
            for title, override in legacy:
                for folder in override.get("folders", []) or ["Sin carpetas"]:
                    self.legacy_list.addItem(f"{title}, {schedule_label(override)}: {folder}")
            rows.addWidget(self.legacy_list)
            self.tabs.addTab(page, "Horarios anteriores")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Horizontal, self)
        buttons.button(QDialogButtonBox.Ok).setText("Aceptar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.tabs.tabBar().setAccessibleName("Pestañas de contenido")
        self.tabs.tabBar().setFocus(Qt.OtherFocusReason)

    def _pause_minutes_value(self):
        try:
            return presentador.parse_pause_call_minutes(self.pause_call_minutes.text())
        except ValueError:
            if self.pause_source.currentData() == "advertising":
                return self._unchanged_pause_minutes
            raise

    def accept(self):
        try:
            self._pause_minutes_value()
        except ValueError as error:
            self.tabs.setCurrentIndex(3)
            QMessageBox.warning(self, "Minutos de la pausa publicitaria", str(error))
            self.pause_call_minutes.setFocus()
            self.pause_call_minutes.selectAll()
            return
        super().accept()

    def value(self):
        minutes = self._pause_minutes_value()
        legacy_minute = self._legacy_pause_minute if self._legacy_pause_minute in minutes else minutes[0]
        sections = {}
        for kind, fields in self._pages.items():
            values = {f: (w.isChecked() if f == "no_background" else list(w.folders)) for f, w in fields.items()}
            if any(values.values()):
                sections[kind] = values
        if self._unused_song_folders:
            sections.setdefault("songs", {})["folders"] = self._unused_song_folders
        fallback = {kind: {field: (w.isChecked() if field == "no_background" else list(w.folders))
                           for field, w in fields.items()} for kind, fields in self._fallback.items()}
        if self._unused_song_fallback:
            fallback.setdefault("songs", {})["folders"] = self._unused_song_fallback
        return presentador.normalize_slot_profile({"sections": sections, "compat_fallback": fallback,
            **self._legacy_music, "music_folders": list(self._reference_music.folders),
            "compat_legacy": self._compat_legacy, "pause_call_minute": legacy_minute, "pause_call_minutes": minutes,
            "pause_source": self.pause_source.currentData(),
            "controls": {kind: {field: w.isChecked() if isinstance(w, QCheckBox) else w.value()
                                for field, w in controls.items()} for kind, controls in self._controls.items()}})


class PresenterRuleDialog(QDialog):
    def __init__(self, parent, rule):
        super().__init__(parent)
        self.setWindowTitle("Configurar locutor")
        self.resize(700, 505)
        self.rule = presentador.migrate_content_per_shift(rule)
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
        self._build_schedules()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Horizontal, self)
        buttons.button(QDialogButtonBox.Ok).setText("Aceptar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _build_schedules(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.tabs.addTab(page, "Horarios")
        self.schedule_page = page
        self.schedules = [dict(i) for i in self.rule["schedules"]]
        self.schedule_list = MarkableList(page)
        self.schedule_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.schedule_list.delete_pressed.connect(self._del_schedule)
        self.schedule_list.setAccessibleName("Franjas horarias del locutor")
        layout.addWidget(self.schedule_list)
        row = QHBoxLayout()
        for text, slot, name in (("Añadir franja...", self._add_schedule, "Añadir franja horaria"),
                                 ("Editar...", self._edit_schedule, "Editar franja horaria"),
                                 ("Contenido de la franja...", self._profile_schedule, "Editar contenido de la franja seleccionada: locuciones, fondos y música de referencia"),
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
                self.schedules[row].update(dlg.value())
                self._refresh_schedules()

    def _profile_schedule(self):
        row = self.schedule_list.currentRow()
        if 0 <= row < len(self.schedules):
            dlg = _SlotProfileDialog(self, self.rule, self.schedules[row])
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
        return r


class PresenterExclusionsDialog(ExclusionsDialog):
    """Two independent programme exclusions, saved with the existing date rules."""

    def __init__(self, parent, dates, media):
        super().__init__(parent, "Presentador automático", dates, legacy_consumer=False)
        self.media = {}
        for idx, (kind, label) in enumerate(presentador.MEDIA_EXCLUSIONS):
            check = QCheckBox(label, self)
            check.setAccessibleName(label)
            check.setChecked(media[kind])
            self.layout().insertWidget(idx, check)
            self.media[kind] = check
        self.setTabOrder(self.media['Indicativo'], self.media['Promo'])
        self.setTabOrder(self.media['Promo'], self.items)
        self.media['Indicativo'].setFocus()
        self.resize(650, 440)

    def media_value(self):
        return {kind: box.isChecked() for kind, box in self.media.items()}


class PresenterManagerPanel(QWidget):
    """Gestor de locutores. Espacio activa o desactiva el seleccionado. Sirve
    como pestaña de la Configuración y dentro del diálogo del menú."""

    def __init__(self, parent, rules, on_change, speak=None, on_close=None, *, on_exclusions=None):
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
        if on_exclusions is not None:
            exclusions = QPushButton("Gestionar exclusiones del Presentador",self)
            exclusions.clicked.connect(lambda: on_exclusions(self))
            layout.addWidget(exclusions)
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

    def __init__(self, parent, rules, on_change, speak=None, *, on_exclusions=None):
        super().__init__(parent)
        self.setWindowTitle("Presentador automático")
        self.resize(520, 380)
        layout = QVBoxLayout(self)
        layout.addWidget(PresenterManagerPanel(self, rules, on_change, speak, on_close=self.accept, on_exclusions=on_exclusions))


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
