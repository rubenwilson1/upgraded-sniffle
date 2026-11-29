"""Accessible configuration for the ten remote reception slots."""
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QComboBox,
    QLineEdit, QDoubleSpinBox, QCheckBox, QDialogButtonBox, QLabel, QWidget)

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
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.mode = QComboBox()
        for label, value in (("Automática", "automatic"), ("Directa", "direct"), ("Puente", "bridge")):
            self.mode.addItem(label, value)
        self.volume = QDoubleSpinBox()
        self.volume.setRange(0, 100)
        self.volume.setSuffix(" %")
        for label, widget in (("Nombre", self.name), ("Dirección del servidor", self.address),
                              ("Token de acceso", self.token), ("Huella SHA-256 del servidor", self.fingerprint), ("Modo de conexión", self.mode), ("Volumen", self.volume)):
            widget.setAccessibleName(label)
            form.addRow(label, widget)
        layout.addWidget(QLabel("Destinos de audio"))
        self.checks = {}
        for key, label in destinations:
            check = QCheckBox(label)
            check.setAccessibleName(label)
            layout.addWidget(check)
            self.checks[key] = check
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Guardar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.slot.currentIndexChanged.connect(self.change_slot)
        self.load_slot()

    def save_slot(self):
        self.drafts["receivers"][self.index] = {
            "name": self.name.text().strip() or f"Recepción remota {self.index+1}",
            "address": self.address.text().strip(),
            "token": self.token.text(),
            "fingerprint": self.fingerprint.text().strip(),
            "mode": self.mode.currentData(),
            "volume": self.volume.value()/100,
            "destinations": [key for key, check in self.checks.items() if check.isChecked()]
        }

    def load_slot(self):
        data = self.drafts["receivers"][self.index]
        self.name.setText(data["name"])
        self.address.setText(data["address"])
        self.token.setText(data.get("token", ""))
        self.fingerprint.setText(data.get("fingerprint", ""))
        self.mode.setCurrentIndex(max(0, self.mode.findData(data["mode"])))
        self.volume.setValue(data["volume"]*100)
        for key, check in self.checks.items():
            check.setChecked(key in data["destinations"])

    def change_slot(self, index):
        self.save_slot()
        self.index = index
        self.load_slot()

    def accept(self):
        self.save_slot()
        super().accept()
