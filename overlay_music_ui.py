"""User-selected programme music level for an overlay; no effect is applied here."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider

SETTING='overlay_music_percent'
LABEL='Nivel de música y retransmisión durante las señales superpuestas'
HELP='100 % mantiene el nivel de la música y la retransmisión; 0 % las silencia durante la señal. No cambia el volumen de los pitidos ni el modo normal.'


def normalize(value):
    return value if type(value) is int and 0<=value<=100 else 100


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
