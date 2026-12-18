"""Editor accesible de fundidos de podcast por URL de feed."""
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton, QVBoxLayout)

from podcast_fades import feed_key


class FeedFadeRuleDialog(QDialog):
    def __init__(self, parent, old, defaults, other_urls):
        super().__init__(parent)
        self.setWindowTitle('Fundido personalizado del feed RSS')
        self.other_urls = other_urls
        form = QFormLayout(self)
        self.name = QLineEdit(old.get('name', ''), self)
        self.name.setAccessibleName('Nombre del fundido')
        form.addRow('Nombre', self.name)
        self.url = QLineEdit(old.get('url', ''), self)
        self.url.setAccessibleName('URL del feed RSS')
        form.addRow('URL del feed RSS', self.url)
        self.enabled = QCheckBox('Activar los fundidos de esta regla', self)
        self.enabled.setChecked(old.get('enabled', True))
        form.addRow(self.enabled)
        self.fields = {}
        for key, label in (('in','Fundido de entrada (segundos)'), ('out','Fundido de salida (segundos)')):
            field = QDoubleSpinBox(self)
            field.setRange(0, 30)
            field.setDecimals(2)
            field.setValue(old.get(key, defaults.get(key, 0)))
            field.setAccessibleName(label)
            self.fields[key] = field
            form.addRow(label, field)
        self.curve = QComboBox(self)
        self.curve.setAccessibleName('Curva del fundido del feed')
        for label, key in (('Lineal','linear'), ('Potencia constante','power'), ('Logarítmica','log'), ('Curva S','smooth'), ('Caída rápida','fast')):
            self.curve.addItem(label, key)
        self.curve.setCurrentIndex(max(0, self.curve.findData(old.get('curve', defaults.get('curve','linear')))))
        form.addRow('Curva', self.curve)
        note = QLabel('Pega la URL del feed tal como aparece en el evento, no la del episodio. Sin una regla se aplican los fundidos globales. Un episodio en directo puede necesitar leer unos segundos por adelantado para fundir justo al terminar.', self)
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.resize(570, self.sizeHint().height())

    def _validate(self):
        name, url = self.name.text().strip(), self.url.text().strip()
        key = feed_key(url)
        if not name or key is None:
            QMessageBox.warning(self, self.windowTitle(), 'Escribe un nombre y la URL HTTP o HTTPS del feed RSS.')
            return
        if key in self.other_urls:
            QMessageBox.warning(self, self.windowTitle(), 'Este feed ya tiene una regla.')
            return
        self.rule = dict(name=name, url=url, enabled=self.enabled.isChecked(), curve=self.curve.currentData(),
                         **{k: f.value() for k, f in self.fields.items()})
        self.accept()


class FeedFadesDialog(QDialog):
    def __init__(self, parent, rules, defaults):
        super().__init__(parent)
        self.setWindowTitle('Fundidos personalizados por URL del feed RSS')
        self.rules = [dict(rule) for rule in rules]
        self.defaults = defaults
        layout = QVBoxLayout(self)
        note = QLabel('Estos fundidos se aplican al feed indicado, tanto con descarga como en streaming. Los demás podcasts usan el fundido global.', self)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.items = QListWidget(self)
        self.items.setAccessibleName('Fundidos personalizados de feeds RSS')
        layout.addWidget(self.items)
        self.items.itemDoubleClicked.connect(lambda *_: self._edit(self.items.currentRow()) if self.items.currentRow() >= 0 else None)
        row = QHBoxLayout()
        for text, fn in (('Añadir feed…', lambda: self._edit(-1)),
                         ('Editar feed…', lambda: self._edit(self.items.currentRow()) if self.items.currentRow() >= 0 else None),
                         ('Quitar feed', self._remove)):
            button = QPushButton(text, self)
            button.clicked.connect(fn)
            row.addWidget(button)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(620, 360)
        self.refresh()

    def refresh(self):
        self.items.clear()
        for rule in self.rules:
            self.items.addItem(rule['name'] + (' (sin fundido)' if not rule.get('enabled', True) else ''))

    def _edit(self, index):
        dialog = FeedFadeRuleDialog(self, self.rules[index] if index >= 0 else {}, self.defaults,
                                    {feed_key(row['url']) for i,row in enumerate(self.rules) if i != index})
        if dialog.exec() == QDialog.Accepted:
            if index < 0:
                self.rules.append(dialog.rule)
            else:
                self.rules[index] = dialog.rule
            self.refresh()

    def _remove(self):
        index = self.items.currentRow()
        if index >= 0 and QMessageBox.question(self, self.windowTitle(), '¿Quitar solo esta regla y volver al fundido global para el feed?',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.rules.pop(index)
            self.refresh()
