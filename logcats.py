"""Categorías del registro (error.log): el usuario elige qué se anota. Los errores siempre se anotan."""
import logging

CATEGORIES = (
    ("audio", "Audio y motor"),
    ("eventos", "Eventos y planificador"),
    ("encoders", "Encoders y emisión"),
    ("remoto", "Remoto"),
    ("vst", "Plugins VST"),
    ("reproductores", "Reproductores y listas"),
)
_PREFIXES = (
    ("native_scheduler", "eventos"),
    ("native_encoder", "encoders"), ("stream_", "encoders"),
    ("native_remote", "remoto"), ("remote_", "remoto"),
    ("native_vst", "vst"), ("vst_", "vst"),
    ("native_", "audio"), ("audio_", "audio"), ("bus_", "audio"), ("delay", "audio"), ("rever", "audio"),
    ("player", "reproductores"),
)
_KEYWORDS = (
    ("evento", "eventos"), ("planific", "eventos"),
    ("encoder", "encoders"), ("emisi", "encoders"),
    ("remot", "remoto"),
    ("vst", "vst"),
    ("nativ", "audio"), ("motor", "audio"), ("bus", "audio"), ("mezcl", "audio"), ("audio", "audio"),
)

ENABLED = {key: True for key, _label in CATEGORIES}


def set_enabled(values):
    """Actualiza las categorías desde un diccionario guardado; lo que falta queda activado."""
    values = values if isinstance(values, dict) else {}
    for key, _label in CATEGORIES:
        ENABLED[key] = bool(values.get(key, True))


def classify(name, message):
    name = str(name or "").lower()
    for prefix, key in _PREFIXES:
        if name.startswith(prefix):
            return key
    text = str(message or "").lower()
    for word, key in _KEYWORDS:
        if word in text:
            return key
    return "reproductores"


class CategoryFilter(logging.Filter):
    def filter(self, record):
        if record.levelno >= logging.ERROR:
            return True
        try:
            return ENABLED.get(classify(record.name, record.getMessage()), True)
        except Exception:
            return True
