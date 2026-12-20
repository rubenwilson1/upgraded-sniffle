"""User-selected programme music level for an overlay; no effect is applied here."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider

from overlay_programme import SETTING, normalize

LABEL='Nivel del programa durante las señales superpuestas'
HELP='Afecta a la música, la retransmisión y el receptor remoto que esté en emisión. 100 % mantiene el nivel. No cambia los pitidos, la preescucha ni el modo normal.'


def add_overlay_music_level(form,value):
    control=QSlider(Qt.Orientation.Horizontal)
    control.setRange(0,100);control.setSingleStep(1);control.setPageStep(10)
    control.setValue(normalize(value))
    control.setAccessibleName(LABEL)
    control.setAccessibleDescription(HELP)
    label=QLabel('&'+LABEL+':');label.setBuddy(control)
    amount=QLabel()
    amount.setMinimumWidth(amount.fontMetrics().horizontalAdvance('100 %')+3)
    amount.setText(f'{control.value()} %')
    control.valueChanged.connect(lambda level:amount.setText(f'{level} %'))
    layout=QHBoxLayout();layout.addWidget(control,1);layout.addWidget(amount)
    form.addRow(label,layout)
    note=QLabel(HELP);note.setWordWrap(True);form.addRow(note)
    return control
