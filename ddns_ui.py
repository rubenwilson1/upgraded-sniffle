"""DDNS settings widgets. Editing never contacts a provider."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPushButton, QVBoxLayout, QWidget)

from ddns_plan import DYNDNS_ENDPOINTS
from ddns_profile import make_provider

PROVIDERS = {'noip': 'No-IP', 'dyndns': 'DynDNS', 'ovh': 'OVHcloud DynHost',
             'cpanel_url': 'cPanel (URL de actualización)', 'custom_url': 'URL HTTPS personalizada'}


class ProviderDialog(QDialog):
    def __init__(self, parent, old=None):
        super().__init__(parent)
        self._old = old or {}
        self.provider = None
        self.setWindowTitle('Proveedor de DNS dinámico')
        outer = QVBoxLayout(self)
        self.form = form = QFormLayout()
        outer.addLayout(form)
        self.name = QLineEdit(self._old.get('name', ''))
        self.kind = QComboBox()
        for key, label in PROVIDERS.items():
            self.kind.addItem(label, key)
        self.kind.setCurrentIndex(max(0, self.kind.findData(self._old.get('kind'))))
        self.host = QLineEdit(self._old.get('host', ''))
        self.user = QLineEdit(self._old.get('username', ''))
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.minutes = QLineEdit(str(self._old.get('minutes', 5)))
        self.enabled = QCheckBox('Activar la comprobación automática al guardar')
        self.enabled.setChecked(self._old.get('enabled', False) is True)
        for text, field in (('&Nombre', self.name), ('&Proveedor', self.kind),
            ('&Host DNS', self.host), ('&Usuario', self.user), ('&Credencial', self.secret),
            ('&Intervalo en minutos', self.minutes)):
            field.setAccessibleName(text.replace('&', ''))
            form.addRow(text, field)
        form.addRow(self.enabled)
        self.tip = QLabel()
        self.tip.setWordWrap(True)
        outer.addWidget(self.tip)
        self.kind.currentIndexChanged.connect(self._describe)
        self._describe()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Aceptar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def _describe(self):
        kind = self.kind.currentData()
        basic = kind in DYNDNS_ENDPOINTS
        self.form.setRowVisible(self.host, basic)
        self.form.setRowVisible(self.user, basic)
        label = 'Contraseña o clave DDNS' if basic else 'URL privada de actualización HTTPS'
        self.form.labelForField(self.secret).setText(label)
        self.secret.setAccessibleName(label)
        help_text = ('Introduce la URL generada en DNS dinámico de cPanel.' if kind == 'cpanel_url' else
                     'Puedes usar {ip} para insertar la IPv4 pública en la URL.' if kind == 'custom_url' else '')
        if kind == self._old.get('kind') and self._old.get('secret_dpapi'):
            help_text += ' Déjalo en blanco para mantener la credencial guardada.'
        self.secret.setAccessibleDescription(help_text.strip())
        self.tip.setText(help_text.strip() or 'La credencial se guarda con la protección de Windows.')

    def accept(self):
        try:
            self.provider = make_provider(dict(name=self.name.text(), kind=self.kind.currentData(),
                host=self.host.text(), username=self.user.text(), secret=self.secret.text(),
                minutes=self.minutes.text(), enabled=self.enabled.isChecked()), self._old)
        except ValueError as error:
            QMessageBox.warning(self, 'DNS dinámico', str(error))
            return
        self.secret.clear()
        super().accept()


class DdnsPage(QWidget):
    def __init__(self, rows, statuses, parent=None):
        super().__init__(parent)
        self.providers = [dict(x) for x in rows if isinstance(x, dict) and x.get('kind') in PROVIDERS] if isinstance(rows, list) else []
        self.statuses = statuses
        layout = QVBoxLayout(self)
        text = QLabel('Comprueba la IPv4 pública mediante ipify. Broadcaster contacta al proveedor al activar la configuración y cuando detecta un cambio de IP. Los cambios se aplican al guardar las opciones.')
        text.setWordWrap(True)
        layout.addWidget(text)
        self.list = QListWidget()
        self.list.setAccessibleName('Proveedores de DNS dinámico')
        layout.addWidget(self.list)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        def button(text, callback):
            widget = QPushButton(text)
            widget.clicked.connect(callback)
            actions.addWidget(widget)
            return widget
        button('&Añadir', lambda: self._edit(-1))
        self.edit = button('&Editar', lambda: self._edit(self.list.currentRow()) if self.list.currentRow() >= 0 else None)
        self.remove = button('E&liminar', self._remove)
        self.list.currentRowChanged.connect(self._select)
        self.list.itemActivated.connect(lambda _: self._edit(self.list.currentRow()))
        self._refresh(0)
        timer = QTimer(self)
        timer.timeout.connect(self._update_statuses)
        timer.start(2000)

    def _select(self, index):
        self.edit.setEnabled(index >= 0)
        self.remove.setEnabled(index >= 0)

    def _row_text(self, row, states):
        active = row.get('enabled') is True
        state = states.get(row.get('id'), 'Pendiente de comprobación') if active else 'Desactivado'
        return f"{row.get('name', '')}. {PROVIDERS[row['kind']]}. Cada {row.get('minutes', '')} min. {state}."

    def _update_statuses(self):
        if not self.isVisible():
            return
        states = self.statuses()
        for i, row in enumerate(self.providers):
            item = self.list.item(i)
            text = self._row_text(row, states)
            if item is not None and item.text() != text:
                item.setText(text)

    def _refresh(self, index):
        self.list.clear()
        states = self.statuses()
        for row in self.providers:
            self.list.addItem(self._row_text(row, states))
        self.list.setCurrentRow(min(index, self.list.count() - 1))
        self._select(self.list.currentRow())

    def _edit(self, index):
        dialog = ProviderDialog(self, self.providers[index] if index >= 0 else None)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if index < 0:
            index = len(self.providers)
            self.providers.append(dialog.provider)
        else:
            self.providers[index] = dialog.provider
        self._refresh(index)
        self.list.setFocus()

    def _remove(self):
        index = self.list.currentRow()
        if index < 0 or QMessageBox.question(self, 'DNS dinámico', '¿Quitar este proveedor de Broadcaster? No se borrará el registro DNS.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.providers.pop(index)
        self._refresh(index)
        self.list.setFocus()
