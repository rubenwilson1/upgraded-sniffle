"""Accessible configuration for the ten remote reception slots."""
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QComboBox,
    QLineEdit, QDoubleSpinBox, QCheckBox, QDialogButtonBox, QLabel, QWidget)

from remote_pcm import PCM_FORMATS, MP3_FORMATS, remote_format_label

class RemoteEventSilenceFields:
    """A detector override saved with the Planificador event, never the receiver."""
    def __init__(self, form, event):
        from remote_audio import remote_event_silence
        self.mode = QComboBox()
        self.mode.setAccessibleName("Detector de silencio del receptor")
        for label, name in (("Usar ajuste del receptor", "inherit"),
                            ("Activar en este evento", "on"),
                            ("Desactivar en este evento", "off")):
            self.mode.addItem(label, name)
        self.mode.setCurrentIndex(max(0, self.mode.findData(event.get("remote_silence_mode", "inherit"))))
        form.addRow("Detector de silencio del receptor:", self.mode)
        _, db, seconds = remote_event_silence(event) or (False, -55.0, 2.0)
        self.db = QDoubleSpinBox()
        self.db.setRange(-90, -10)
        self.db.setDecimals(1)
        self.db.setSuffix(" dBFS")
        self.db.setValue(db)
        self.db.setAccessibleName("Umbral de silencio del evento")
        form.addRow("Umbral de silencio:", self.db)
        self.seconds = QDoubleSpinBox()
        self.seconds.setRange(0.1, 60.0)
        self.seconds.setDecimals(1)
        self.seconds.setSingleStep(0.1)
        self.seconds.setSuffix(" segundos")
        self.seconds.setValue(seconds)
        self.seconds.setAccessibleName("Duración del silencio del evento")
        form.addRow("Duración del silencio:", self.seconds)
        self.form = form
        self.mode.currentIndexChanged.connect(self._refresh)
        self._refresh()

    def _refresh(self):
        active = self.mode.currentData() == "on"
        self.db.setEnabled(active)
        self.seconds.setEnabled(active)

    def set_visible(self, visible):
        for field in (self.mode, self.db, self.seconds):
            self.form.setRowVisible(field, visible)

    def values(self):
        data = {"remote_silence_mode": self.mode.currentData()}
        if self.mode.currentData() != "inherit":
            data.update(remote_silence_db=self.db.value(), remote_silence_seconds=self.seconds.value())
        return data


class RemoteReceptionDialog(QDialog):
    def __init__(self, router, destinations, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Recepciones de audio remoto")
        self.router = router
        self.index = 0
        self.drafts = router.export_config()
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.slot = QComboBox()
        self.slot.setAccessibleName("Recepción remota")
        for i, receiver in enumerate(router.receivers):
            self.slot.addItem(f"{i+1}. {receiver.name}")
        form.addRow("Recepción", self.slot)
        self.name = QLineEdit()
        self.address = QLineEdit()
        self.fingerprint = QLineEdit()
        self.username = QLineEdit()
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.mode = QComboBox()
        for label, value in (("Automática", "automatic"), ("Directa", "direct"), ("Puente", "bridge")):
            self.mode.addItem(label, value)
        self.bitrate = QComboBox()
        self.bitrate.setAccessibleName("Formato de audio solicitado")
        for code in MP3_FORMATS:
            self.bitrate.addItem(remote_format_label(code), code)
        self.bitrate.currentIndexChanged.connect(self.update_format_warning)
        self.format_warning = QLabel()
        self.format_warning.setWordWrap(True)
        self.bridge_fields = {}
        self.form = form
        self.volume = QDoubleSpinBox()
        self.volume.setRange(0, 100)
        self.volume.setSuffix(" %")
        for label, widget in (("Nombre", self.name), ("Modo de conexión", self.mode), ("Dirección del servidor", self.address),
                              ("Usuario", self.username), ("Contraseña", self.token), ("Formato de audio solicitado", self.bitrate), ("Volumen", self.volume)):
            widget.setAccessibleName(label)
            form.addRow(label, widget)
            if widget is self.bitrate:
                form.addRow(self.format_warning)
        for key, label in (("bridge_host", "IP o nombre DNS del puente"),
                           ("bridge_port", "Puerto del puente"),
                           ("bridge_username", "Usuario del puente"),
                           ("bridge_password", "Contraseña del puente"),
                           ("bridge_room", "Identificador de conexión")):
            field = QLineEdit()
            field.setAccessibleName(label)
            if key == "bridge_password":
                field.setEchoMode(QLineEdit.EchoMode.Password)
            self.bridge_fields[key] = field
            form.addRow(label, field)
        self.silence_enabled = QCheckBox("Activar detector de silencio")
        self.silence_enabled.setAccessibleName("Activar detector de silencio")
        form.addRow(self.silence_enabled)
        self.silence_db = QDoubleSpinBox()
        self.silence_db.setRange(-90, -10)
        self.silence_db.setSuffix(" dBFS")
        self.silence_db.setAccessibleName("Umbral de silencio")
        form.addRow("Umbral de silencio", self.silence_db)
        self.silence_seconds = QDoubleSpinBox()
        self.silence_seconds.setRange(0.1, 60)
        self.silence_seconds.setSingleStep(0.1)
        self.silence_seconds.setSuffix(" segundos")
        self.silence_seconds.setAccessibleName("Duración del silencio")
        form.addRow("Duración del silencio", self.silence_seconds)
        self.silence_enabled.toggled.connect(self.silence_db.setEnabled)
        self.silence_enabled.toggled.connect(self.silence_seconds.setEnabled)
        self.fade_fields = {}
        for key, label in (("fade_in", "Fundido de entrada"), ("fade_out", "Fundido de salida")):
            field = QDoubleSpinBox()
            field.setRange(0, 30)
            field.setSingleStep(0.1)
            field.setSuffix(" segundos")
            field.setAccessibleName(label)
            form.addRow(label, field)
            self.fade_fields[key] = field
        self.mode.currentIndexChanged.connect(self.update_mode)
        self.checks = {}
        layout.addWidget(QLabel("Salidas de monitorización independiente"))
        self.monitor_checks = {}
        for key, label in destinations:
            if key in ("principal", "master2", "monitor", "monitor2") or key.startswith("encoder:"):
                check = QCheckBox(label)
                check.setAccessibleName("Monitorización por " + label)
                layout.addWidget(check)
                self.monitor_checks[key] = check
        if "recording" not in self.monitor_checks:
            check = QCheckBox("Grabación")
            check.setAccessibleName("Monitorización por Grabación")
            layout.addWidget(check)
            self.monitor_checks["recording"] = check
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Guardar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.slot.currentIndexChanged.connect(self.change_slot)
        self.load_slot()

    def update_mode(self, *args):
        mode = self.mode.currentData()
        self.form.setRowVisible(self.address, mode != "bridge")
        for field in self.bridge_fields.values():
            self.form.setRowVisible(field, mode != "direct")

    def update_format_warning(self, *args):
        data = self.drafts["receivers"][self.index]
        if self.bitrate.currentIndex() >= 0:
            message = ""
        elif data.get("bitrate") in PCM_FORMATS:
            message = "Esta recepción estaba configurada en PCM. Selecciona un formato MP3 para conectarla."
        else:
            message = "Selecciona un formato MP3 para conectarla."
        self.format_warning.setText(message)
        self.format_warning.setVisible(bool(message))
        self.bitrate.setAccessibleDescription(message)

    def save_slot(self):
        previous = self.drafts["receivers"][self.index]
        self.drafts["receivers"][self.index] = {
            **self.drafts["receivers"][self.index],
            **{key: field.text() if key == "bridge_password" else field.text().strip() for key, field in self.bridge_fields.items()},
            "name": self.name.text().strip() or f"Recepción remota {self.index+1}",
            "address": self.address.text().strip(),
            "token": self.token.text(),
            "username": self.username.text().strip(),
            "fingerprint": self.fingerprint.text().strip(),
            "mode": self.mode.currentData(),
            "bitrate": (self.bitrate.currentData() if self.bitrate.currentIndex() >= 0
                        else previous.get("bitrate", 128000)),
            "monitor_destinations": [key for key, check in self.monitor_checks.items() if check.isChecked()],
            **{key: field.value() for key, field in self.fade_fields.items()},
            "volume": self.volume.value()/100,
            "silence_enabled": self.silence_enabled.isChecked(),
            "silence_db": self.silence_db.value(),
            "silence_seconds": self.silence_seconds.value(),
            "destinations": [key for key, check in self.checks.items() if check.isChecked()] if self.checks else self.drafts["receivers"][self.index].get("destinations", [])
        }

        current = self.drafts["receivers"][self.index]
        if any(str(previous.get(k, "")) != str(current.get(k, "")) for k in ("bridge_host", "bridge_port")):
            current["bridge_fingerprint"] = ""
        if any(str(previous.get(k, "")) != str(current.get(k, "")) for k in ("address", "bridge_host", "bridge_port", "bridge_room", "mode")):
            current["fingerprint"] = ""

    def load_slot(self):
        data = self.drafts["receivers"][self.index]
        for key, field in self.bridge_fields.items():
            field.setText(data.get(key, "8766" if key == "bridge_port" else ""))
        self.name.setText(data["name"])
        self.address.setText(data["address"])
        self.username.setText(data.get("username", ""))
        self.token.setText(data.get("token", "") if data.get("username") else "")
        self.fingerprint.setText(data.get("fingerprint", ""))
        self.fingerprint.hide()
        self.mode.setCurrentIndex(max(0, self.mode.findData(data["mode"])))
        # PCM y Opus quedan guardados para volver a una versión anterior.
        self.bitrate.setCurrentIndex(self.bitrate.findData(data.get("bitrate", 128000)))
        self.update_format_warning()
        for key, check in self.monitor_checks.items():
            check.setChecked(key in data.get("monitor_destinations", []))
        self.update_mode()
        self.volume.setValue(data["volume"]*100)
        for key, field in self.fade_fields.items():
            field.setValue(data.get(key, 0))
        self.silence_enabled.setChecked(data.get("silence_enabled", False))
        self.silence_db.setValue(data.get("silence_db", -55))
        self.silence_seconds.setValue(data.get("silence_seconds", 2))
        self.silence_db.setEnabled(self.silence_enabled.isChecked())
        self.silence_seconds.setEnabled(self.silence_enabled.isChecked())
        for key, check in self.checks.items():
            check.setChecked(key in data["destinations"])

    def change_slot(self, index):
        self.save_slot()
        self.index = index
        self.load_slot()

    def accept(self):
        self.save_slot()
        super().accept()
