"""Independent outgoing fade for scheduled audio events."""
import math

DEFAULT_EDITOR_SECONDS = 0.12
MAX_HANDOFF_SECONDS = 30.0


def saved_handoff_seconds(value):
    """None inherits the existing effective outgoing fade; zero is explicit."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    return round(max(0.0, min(MAX_HANDOFF_SECONDS, float(value))), 2)


def add_handoff_settings(form, value):
    from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QLabel

    selected = saved_handoff_seconds(value)
    inherit = QCheckBox('Usar el fundido de salida de la música')
    inherit.setAccessibleDescription('Desmarca para ajustar por separado la salida de música al entrar un evento programado.')
    inherit.setChecked(selected is None)
    form.addRow(inherit)
    duration = QDoubleSpinBox()
    duration.setRange(0, MAX_HANDOFF_SECONDS)
    duration.setDecimals(2)
    duration.setSingleStep(.01)
    duration.setValue(DEFAULT_EDITOR_SECONDS if selected is None else selected)
    duration.setAccessibleName('Fundido de salida de la música al entrar un evento programado, en segundos')
    duration.setAccessibleDescription('Cero desactiva este fundido. Los eventos en espera conservan su orden y su momento de entrada.')
    duration.setEnabled(not inherit.isChecked())
    inherit.toggled.connect(duration.setDisabled)
    form.addRow('Fundido al entrar un evento programado (segundos):', duration)
    note = QLabel('En una entrada musical inmediata, el archivo y la música se oyen juntos durante el fundido si el audio está listo. '
                  'Cero evita el cruce. No cambia el fundido entre canciones ni el del propio archivo del evento.')
    note.setWordWrap(True)
    form.addRow(note)
    return inherit, duration
