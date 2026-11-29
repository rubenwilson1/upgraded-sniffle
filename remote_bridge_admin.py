"""Accessible administration panel for the Windows bridge service."""
import json
import hashlib
import ssl
import os
from pathlib import Path
import win32service
import win32serviceutil
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QApplication, QDialog, QVBoxLayout, QFormLayout,
    QLineEdit, QPushButton, QMessageBox, QPlainTextEdit)

ROOT = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "ServiciosRadioBridge"
SERVICE = "ServiciosRadioBridge"

class BridgeAdmin(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Servicios Radio Bridge - Administración")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.fields = {}
        for label in ("Estado del servicio", "Puerto", "Token de acceso", "Huella SHA-256"):
            field = QLineEdit()
            field.setReadOnly(True)
            field.setAccessibleName(label)
            if label == "Token de acceso":
                field.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow(label, field)
            self.fields[label] = field
            if label in ("Token de acceso", "Huella SHA-256"):
                button = QPushButton("Copiar " + label.lower())
                button.clicked.connect(lambda checked=False, f=field: QApplication.clipboard().setText(f.text()))
                form.addRow("", button)
        for label, callback in (("Iniciar servicio", lambda: self.control("start")),
                                ("Detener servicio", lambda: self.control("stop")),
                                ("Reiniciar servicio", lambda: self.control("restart")),
                                ("Actualizar datos", self.refresh),
                                ("Consultar registro", self.show_log),
                                ("Cerrar", self.accept)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            layout.addWidget(button)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_status)
        self.timer.start(2000)
        self.refresh()

    def refresh_status(self):
        try:
            state = win32serviceutil.QueryServiceStatus(SERVICE)[1]
            value = {win32service.SERVICE_RUNNING: "En ejecución",
                     win32service.SERVICE_STOPPED: "Detenido",
                     win32service.SERVICE_START_PENDING: "Iniciando",
                     win32service.SERVICE_STOP_PENDING: "Deteniendo"}.get(state, str(state))
        except Exception as exc:
            value = f"No disponible: {exc}"
        field = self.fields["Estado del servicio"]
        if field.text() != value:
            field.setText(value)

    def refresh(self):
        self.refresh_status()
        try:
            config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
            self.fields["Puerto"].setText(str(config.get("port", 8766)))
            self.fields["Token de acceso"].setText((ROOT / "remote-token.txt").read_text(encoding="ascii").strip())
            cert = (ROOT / "remote-cert.pem").read_text(encoding="ascii")
            self.fields["Huella SHA-256"].setText(hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert)).hexdigest())
        except Exception as exc:
            QMessageBox.warning(self, "Configuración", str(exc))

    def control(self, action):
        try:
            if action == "start":
                win32serviceutil.StartService(SERVICE)
            elif action == "stop":
                win32serviceutil.StopService(SERVICE)
            else:
                win32serviceutil.RestartService(SERVICE, waitSeconds=15)
        except Exception as exc:
            QMessageBox.warning(self, "Servicio", str(exc))
        self.refresh_status()

    def show_log(self):
        try:
            with (ROOT / "error.log").open("rb") as stream:
                stream.seek(max(0, stream.seek(0, 2) - 262144))
                content = stream.read().decode("utf-8", errors="replace")
        except Exception as exc:
            QMessageBox.warning(self, "Registro", str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Registro del servidor puente")
        layout = QVBoxLayout(dialog)
        field = QPlainTextEdit(content)
        field.setAccessibleName("Registro del servidor puente")
        field.setReadOnly(True)
        layout.addWidget(field)
        close = QPushButton("Cerrar")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

if __name__ == "__main__":
    import sys
    app = QApplication(sys.argv)
    window = BridgeAdmin()
    window.show()
    sys.exit(app.exec())
