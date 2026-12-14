"""Exclusiones por día de semana o fecha de emisión, sin borrar programación."""
from datetime import date
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QLabel, QLineEdit,
                               QMessageBox, QVBoxLayout)

DAYS = ('Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo')


def parse_dates(text):
    values = [part.strip() for part in text.replace(';', ',').split(',') if part.strip()]
    if any(date.fromisoformat(value).isoformat() != value for value in values):
        raise ValueError('Formato de fecha incorrecto')
    return sorted(set(values))


def excluded(when, config):
    return when.weekday() in config.get('days', ()) or when.date().isoformat() in config.get('dates', ())


class ExclusionsDialog(QDialog):
    def __init__(self, parent, feature, config):
        super().__init__(parent)
        self.setWindowTitle('Exclusiones de ' + feature)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Marca los días en los que no debe salir. Las fechas concretas también se omiten.', self))
        self.days=[]
        for index, name in enumerate(DAYS):
            tick=QCheckBox(name,self)
            tick.setAccessibleName('Excluir ' + name.lower())
            tick.setChecked(index in config.get('days',()))
            layout.addWidget(tick)
            self.days.append(tick)
        label=QLabel('Fechas concretas excluidas (AAAA-MM-DD, separadas por comas)', self)
        self.dates=QLineEdit(', '.join(config.get('dates', ())), self)
        self.dates.setAccessibleName(label.text())
        label.setBuddy(self.dates)
        layout.addWidget(label)
        layout.addWidget(self.dates)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.button(QDialogButtonBox.Ok).setText('Aceptar')
        buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _validate(self):
        try:
            dates=parse_dates(self.dates.text())
        except ValueError:
            QMessageBox.warning(self, self.windowTitle(), 'Escribe fechas válidas como AAAA-MM-DD, separadas por comas.')
            return
        self.result_config = {'days':[d for d,w in enumerate(self.days) if w.isChecked()], 'dates':dates}
        self.accept()
