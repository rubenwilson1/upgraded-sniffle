"""Safety padding for silence trimming. Existing profiles keep 30 ms."""

DEFAULT_MARGIN_MS = 30
MAX_MARGIN_MS = 200


def silence_margin_ms(settings):
    try:
        raw = settings.get('silence_margin_ms', DEFAULT_MARGIN_MS)
        value = int(raw) if not isinstance(raw, bool) else DEFAULT_MARGIN_MS
    except (TypeError, ValueError, OverflowError):
        value = DEFAULT_MARGIN_MS
    return min(MAX_MARGIN_MS, max(0, value))


def silence_margin_frames(sample_rate, milliseconds):
    return int(sample_rate * (milliseconds / 1000.0))


def add_silence_margin_control(form, fields, settings):
    from PySide6.QtWidgets import QSpinBox

    label = 'Margen de silencio al principio y al final'
    spin = QSpinBox()
    spin.setRange(0, MAX_MARGIN_MS)
    spin.setSuffix(' ms')
    spin.setValue(silence_margin_ms(settings))
    spin.setAccessibleName(label + ', en milisegundos')
    spin.setAccessibleDescription('Menos margen recorta más. Sube el margen si se corta un inicio o final suave. Solo se aplica cuando se omiten silencios.')
    fields['silence_margin_ms'] = spin
    form.addRow(label + ':', spin)
    return spin


def silence_threshold_for(rule, default):
    import math
    raw = (rule or {}).get('silence_db')
    try:
        personal = float(raw) if not isinstance(raw, bool) else math.nan
    except (TypeError, ValueError, OverflowError):
        personal = math.nan
    return max(-80.0, min(-20.0, personal)) if math.isfinite(personal) else default


def add_folder_silence_threshold(form, rule, default, exclude):
    from PySide6.QtWidgets import QCheckBox, QSpinBox
    inherit = QCheckBox('Usar el umbral general de silencio')
    inherit.setChecked(silence_threshold_for(rule, None) is None)
    spin = QSpinBox()
    spin.setRange(-80, -20)
    spin.setValue(int(silence_threshold_for(rule, default)))
    spin.setSuffix(' dBFS')
    spin.setAccessibleName('Umbral de silencio para esta carpeta, en dBFS')
    def refresh():
        inherit.setEnabled(not exclude.isChecked())
        spin.setEnabled(not exclude.isChecked() and not inherit.isChecked())
    inherit.toggled.connect(refresh)
    exclude.toggled.connect(refresh)
    form.addRow(inherit)
    form.addRow('Umbral de silencio para esta carpeta:', spin)
    refresh()
    return inherit, spin
