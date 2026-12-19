"""Isolated operator preview. This window cannot write settings or start playout."""
from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QListWidget, QPushButton, QHBoxLayout, QVBoxLayout

from publicidad_positions import compare_preview


class PositionsLab(QDialog):
    def __init__(self, layout, when, **sources):
        super().__init__()
        self.layout_data = deepcopy(layout)
        self.when, self.sources = when, sources
        self.setWindowTitle('Ensayo de posiciones de Publicidad')
        self.resize(650,420)
        layout_ui = QVBoxLayout(self)
        heading = QLabel('Orden del bloque · vista de ensayo')
        heading.setStyleSheet('font-size: 18px; font-weight: 600; padding-bottom: 4px;')
        layout_ui.addWidget(heading)
        intro = QLabel(f'Pase de prueba: {when:%d/%m/%Y %H:%M}. No modifica el bloque guardado ni emite audio.')
        intro.setWordWrap(True)
        layout_ui.addWidget(intro)
        self.entries = QListWidget(self)
        self.entries.setAccessibleName('Posiciones del bloque de Publicidad')
        self.entries.setAccessibleDescription('Cada fila indica posición, tipo y si sale en el pase de prueba.')
        layout_ui.addWidget(self.entries,1)
        buttons = QHBoxLayout()
        self.up = QPushButton('&Subir posición')
        self.down = QPushButton('&Bajar posición')
        close = QPushButton('&Cerrar ensayo')
        for button in (self.up,self.down,close):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        layout_ui.addLayout(buttons)
        self.status = QLabel()
        layout_ui.addWidget(self.status)
        self.up.clicked.connect(lambda:self.move(-1))
        self.down.clicked.connect(lambda:self.move(1))
        close.clicked.connect(self.reject)
        self.entries.currentRowChanged.connect(self._enable_moves)
        self.update_rows(0)
        self.entries.setFocus()

    def _enable_moves(self, index):
        first = len(self.layout_data['head'])
        last = first + len(self.layout_data['body_steps']) - 1
        self.up.setEnabled(first < index <= last)
        self.down.setEnabled(first <= index < last)

    def update_rows(self, index):
        missing = len(self.layout_data['unassigned'])
        close = self.layout_data['close_at']
        self.status.setText(f'Cierre: {close or "al terminar el bloque"}. '
                            + (f'{missing} elementos antiguos sin posición: requieren revisión.' if missing else 'Sin anclajes antiguos pendientes.'))
        self.entries.clear()
        for row in compare_preview(self.layout_data,self.when,**self.sources):
            name = row['name'] or row['kind']
            explanation = ' · No sale en este pase' if not row['eligible'] else ''
            section = f" · {row['section']}" if row['section']!='Bloque' else ''
            self.entries.addItem(f"{row['position']}. {row['kind'].capitalize()}: {name}{section}{explanation}")
            self.entries.item(self.entries.count()-1).setData(Qt.ItemDataRole.UserRole,row['eligible'])
        self.entries.setCurrentRow(index)

    def move(self, direction):
        current=self.entries.currentRow()
        index=current-len(self.layout_data['head'])
        body=self.layout_data['body_steps']
        if 0 <= index < len(body) and 0 <= index+direction < len(body):
            body.insert(index+direction,body.pop(index))
            self.update_rows(current+direction)
            self.entries.setFocus()
