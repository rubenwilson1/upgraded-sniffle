import ctypes
import copy
import math
import sys
import struct
import os
import json
import time
_STARTUP_T0 = time.perf_counter()
import queue
import datetime
import threading
import traceback
import wave
import uuid
import xml.etree.ElementTree as ET
import urllib.parse
import random
import urllib.request
import urllib.error
import webbrowser
import hashlib
import tempfile
import subprocess
import shutil
import zipfile
from collections import deque
from audio_buffer import (AudioChunkBuffer, drain_frames, LOCAL_PLAYBACK_BUFFER_OPTIONS_MS,
                          LOCAL_PLAYBACK_BUFFER_PRESETS, LOCAL_PLAYBACK_BUFFER_BY_PROFILE,
                          load_local_playback_buffer_ms)

import numpy as np
try:
    from native_bus import NativeBus
except Exception:
    NativeBus = None
try:
    from native_remote import NativeRemoteMix
except Exception:
    NativeRemoteMix = None
try:
    from native_engine import NativeEngine
except Exception:
    NativeEngine = None
try:
    from native_cycle import NativeCycleDriver, KIND_MASTER, KIND_RECORD, KIND_ENCODER, KIND_PHYSICAL
except Exception:
    NativeCycleDriver = None
import native_fx
import native_scheduler
from scheduler_handoff import add_handoff_settings, saved_handoff_seconds
import native_clock
from hide_shortcut import request_show_existing, show_server_name, windows_alt_f4
import native_json
import presentador
import informativo
from programme_exclusions import (DateExclusionFields, ExclusionsDialog, describe_exclusion_dates,
                                  excluded, programme_status, weekly_slots)
import podcast_fades
from timelist import parse_two_digit_list, cartesian_pairs
from playlist_export import FILTER as PLAYLIST_EXPORT_FILTER, resolve_destination as export_destination, write_playlist as write_playlist_export
from monitor_effects import MONITORS, EFFECT_RETURN_PREFIX, routes_for_output, needs_effect_return, effect_return_id, input_mode_flags
try:
    import native_audio_io as _native_audio_io
except Exception:
    _native_audio_io = None
from native_mixer import mix_add as native_mix_add, resample_stereo as native_resample_stereo, NativeAudioQueue, NativeCaptureQueue, NativePlaybackQueue, transition_envelope, duck_envelope, voice_rms, clip_audio, modulated_delay, gain_clip_inplace, scale_audio, duck_ramp, virtual_tone, one_pole_lowpass, modulated_delay_ring, input_stereo_gain, stereo_to_mono_into, loudest_channel, NativePipe, TonePowerBank, tone_prepare, tone_energy, local_dtmf_key, local_dtmf_step, DTMFRuleMatcher, remote_fade, pcm16le, generate_dtmf_native, ToneSampleBuffer, scale_envelope, programme_gain, programme_routes, mix_programme, remote_jitter_plan, duck_control, scheduled_dtmf_pcm, NativeBusQueue, BroadcastClock
from remote_audio import (RemoteAudioRouter, REMOTE_BUFFER_DEFAULT_MS, normalize_remote_buffer_ms,
                          effective_remote_silence)
from ddns_service import DdnsService
from autointro_duck import AutoIntroDuck, autointro_music_level
from audio_diagnostics import AudioDiagnostics, native_drain
from update_cleanup import UPDATE_PREFIX, cleanup_download, windows_update_script
from ddns_ui import DdnsPage
from remote_pcm import wire_bitrate
from remote_controller import RemoteAudioController
from remote_dialog import RemoteReceptionDialog, RemoteEventSilenceFields
import sounddevice as sd

def _shared_audio_settings(device, kind):
    import sys
    if sys.platform != "win32":
        return None
    info = sd.query_devices(device, kind)
    host = sd.query_hostapis(info["hostapi"])["name"]
    return sd.WasapiSettings(exclusive=False, auto_convert=True) if "WASAPI" in host.upper() else None


def seek_step_from(settings):
    """Salto de Ctrl+AvPág / Ctrl+RePág en segundos (1 a 30, por defecto 5)."""
    try:
        return max(1, min(30, int(settings.get("seek_seconds", 5))))
    except (TypeError, ValueError):
        return 5


_REMOTE_RECEPTION_ACTIONS = ("Activar recepción remota", "Desactivar recepción remota",
                             "Activar todas las recepciones remotas", "Desactivar todas las recepciones remotas")

class _BufferedToneInput:
    """Keep tone processing outside PortAudio's Windows capture callback."""

    def __init__(self, stream, capture, callback):
        self._stream = stream
        self._capture = capture
        self._callback = callback
        self._stopping = threading.Event()
        self._worker = threading.Thread(target=self._consume, daemon=True, name="ToneInput")

    def start(self):
        self._stream.start()
        self._worker.start()

    def _consume(self):
        try:
            while not self._stopping.is_set():
                self._capture.wait()
                while not self._stopping.is_set() and self._capture:
                    block = self._capture.popleft()
                    self._callback(block, len(block), None, None)
        except Exception:
            logging.getLogger(__name__).exception("Error procesando audio del detector de tonos")

    def close(self):
        self._stopping.set()
        self._capture.interrupt()
        try:
            self._stream.close()
        finally:
            if self._worker.is_alive():
                self._worker.join()


def _native_queue_stream(kind, queue, options):
    """Stream PortAudio con el callback en C++ (audio_io.cpp) sobre una cola
    nativa: ningún bloque de audio pasa por Python. Devuelve None si el motor
    nativo o el dispositivo no lo admiten; el llamador cae a sounddevice."""
    if _native_audio_io is None or not _native_audio_io.HAS_NATIVE:
        return None
    try:
        if not _native_audio_io.load():
            return None
        nio = _native_audio_io
        device = options.get("device")
        latency = options.get("latency", "low")
        if not isinstance(latency, (int, float)):
            latency = None
        common = dict(
            samplerate=float(options["samplerate"]),
            blocksize=int(options.get("blocksize") or 0),
            queue=queue,
        )
        if kind == "input":
            if device is None or int(device) < 0:
                device = int(sd.default.device[0])
            if latency is None:
                latency = float(sd.query_devices(device, "input")["default_low_input_latency"])
            return nio.NativeCallbackStream(
                input_device=int(device), channels_in=int(options["channels"]),
                latency=max(0.005, float(latency)),
                callback_kind=nio.CB_CAPTURE_QUEUE, **common)
        if device is None or int(device) < 0:
            device = int(sd.default.device[1])
        if latency is None:
            latency = float(sd.query_devices(device, "output")["default_low_output_latency"])
        if kind == "monitor":
            if getattr(queue, "channels", None) != 2 or int(options["channels"]) not in (1, 2):
                return None
            cb_kind = nio.CB_MONITOR_STEREO if int(options["channels"]) == 2 else nio.CB_MONITOR_MONO
        else:
            cb_kind = nio.CB_PLAYBACK_QUEUE
        return nio.NativeCallbackStream(
            output_device=int(device), channels_out=int(options["channels"]),
            latency=max(0.005, float(latency)), callback_kind=cb_kind, **common)
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Stream PortAudio nativo no disponible (%s); se usa el camino sounddevice", exc)
        return None


def _open_tone_input(callback, **options):
    if sys.platform == "win32" and os.environ.get("SRB_NATIVE_CAPTURE_QUEUE", "1") == "1":
        try:
            capture = NativeCaptureQueue(options["channels"])
        except (RuntimeError, AttributeError, MemoryError):
            capture = None
        if capture is not None:
            stream = _native_queue_stream("input", capture, options)
            if stream is None:
                stream = capture.open_portaudio_stream(sd, **options)
            else:
                capture.native_stream = True
            if stream is not None:
                return _BufferedToneInput(stream, capture, callback)
    return sd.InputStream(callback=callback, **options)

try:
    from scipy.signal import lfilter as _scipy_lfilter
    HAS_SCIPY = True
except ImportError:
    _scipy_lfilter = None
    HAS_SCIPY = False

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QGroupBox, QPushButton, QMenu, QDialog,
    QFormLayout, QComboBox, QSlider, QCheckBox, QDialogButtonBox, QScrollArea,
    QListWidget, QListWidgetItem, QLineEdit, QSpinBox, QTabWidget, QFileDialog,
    QDoubleSpinBox, QMessageBox, QDateEdit, QTimeEdit, QGridLayout, QPlainTextEdit, QTextEdit, QStyle, QInputDialog,
)
from PySide6.QtCore import QTimer, Qt, QDate, QTime, QObject, Signal, QEvent, QRect, QSize
from PySide6.QtGui import QAction, QKeySequence, QShortcut, QFont, QPainter, QTextCursor, QAccessible, QAccessibleEvent
from PySide6.QtWidgets import QStyleOptionButton, QProgressBar, QSystemTrayIcon

class EventClipboardVisualButtons(QWidget):
    """Mouse-only painted controls; keyboard commands remain separate QShortcuts."""
    actions = (("Copiar eventos", "copy"), ("Cortar eventos", "cut"), ("Pegar eventos", "paste"))

    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self.callback = callback
        self.pressed = -1
        self.setFocusPolicy(Qt.NoFocus)
        self.setMinimumSize(self.sizeHint())

    def sizeHint(self):
        fm = self.fontMetrics()
        return QSize(sum(fm.horizontalAdvance(label) + 30 for label, _ in self.actions) + 12, max(28, fm.height() + 14))

    def button_rect(self, index):
        width = (self.width() - 12) // 3
        return QRect(index * (width + 6), 0, width, self.height())

    def hit(self, pos):
        return next((i for i in range(3) if self.button_rect(i).contains(pos)), -1)

    def paintEvent(self, event):
        painter = QPainter(self)
        for i, (label, _) in enumerate(self.actions):
            option = QStyleOptionButton()
            option.initFrom(self)
            option.rect = self.button_rect(i)
            option.text = label
            if i == self.pressed:
                option.state |= QStyle.State_Sunken
            else:
                option.state |= QStyle.State_Raised
            self.style().drawControl(QStyle.CE_PushButton, option, painter, self)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pressed = self.hit(event.position().toPoint())
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            index = self.hit(event.position().toPoint())
            pressed = self.pressed
            self.pressed = -1
            self.update()
            if index >= 0 and index == pressed:
                self.callback(self.actions[index][1])


class RemoteMonitorVisualBar(EventClipboardVisualButtons):
    """Painted mouse controls, without individual accessible button objects."""
    actions = tuple((f"R{i+1}", i) for i in range(10))

    def __init__(self, callback, parent=None):
        self.active = set()
        super().__init__(callback, parent)

    def sizeHint(self):
        return QSize(440, max(28, self.fontMetrics().height() + 14))

    def button_rect(self, index):
        left = index * self.width() // 10
        right = (index + 1) * self.width() // 10
        return QRect(left, 0, max(0, right-left-3), self.height())

    def hit(self, pos):
        return next((i for i in range(10) if self.button_rect(i).contains(pos)), -1)

    def set_active(self, slots):
        active = set(slots)
        if active != self.active:
            self.active = active
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        for i, (label, _) in enumerate(self.actions):
            option = QStyleOptionButton()
            option.initFrom(self)
            option.rect = self.button_rect(i)
            option.text = label
            option.state |= QStyle.State_Sunken if i == self.pressed else QStyle.State_Raised
            if i in self.active:
                option.state |= QStyle.State_On
            self.style().drawControl(QStyle.CE_PushButton, option, painter, self)
            if i in self.active:
                painter.fillRect(option.rect.adjusted(4, 3, -4, -option.rect.height()+6), Qt.GlobalColor.darkGreen)


class DigitsField(QLineEdit):
    """Campo de escritura para horas, minutos, segundos y duraciones: exactamente 2 dígitos, sin flechas.
    Imita lo básico de QSpinBox (value, setValue, setRange, setMaximum, setMinimum, valueChanged)."""
    valueChanged = Signal(int)

    def __init__(self, minimum=0, maximum=99, name="", parent=None):
        super().__init__(parent)
        self._min, self._max = int(minimum), min(99, int(maximum))
        self.setMaxLength(2)
        self.setAccessibleName(f"{name}, 2 dígitos, de {self._min:02d} a {self._max:02d}" if name else "")
        self._label = name
        self.textChanged.connect(lambda _text: self.valueChanged.emit(self.value()))

    def setRange(self, minimum, maximum):
        self._min, self._max = int(minimum), min(99, int(maximum))

    def setMaximum(self, maximum):
        self._max = min(99, int(maximum))

    def setMinimum(self, minimum):
        self._min = int(minimum)

    def setSuffix(self, _suffix):
        pass

    def setSpecialValueText(self, _text):
        pass

    def setValue(self, value):
        self.setText(f"{int(value):02d}")

    def value(self):
        text = self.text().strip()
        return int(text) if text.isdigit() else 0

    def is_valid(self):
        text = self.text().strip()
        return len(text) == 2 and text.isdigit() and self._min <= int(text) <= self._max

    def error_text(self):
        return f"Escriba {self._label or 'el valor'} con 2 dígitos, de {self._min:02d} a {self._max:02d}."


def first_invalid_digits(fields):
    """Primer DigitsField inválido de la lista, o None."""
    return next((f for f in fields if not f.is_valid()), None)


def _compose_preview(factories):
    # Per-playback stages, optionally gated on each block by the master switch.
    stages = tuple((item, None) if callable(item) else item for item in factories)

    def make(rate):
        class _PreviewChain:
            def __init__(self):
                self.processors = [None] * len(stages)

            def process(self, block):
                for i, (factory, enabled) in enumerate(stages):
                    if enabled is not None and not enabled():
                        continue
                    if self.processors[i] is None:
                        self.processors[i] = factory(rate)
                    block = self.processors[i].process(block)
                return block

            def close(self):
                for processor in self.processors:
                    close = getattr(processor, "close", None)
                    if close is not None:
                        close()
                self.processors[:] = [None] * len(stages)

        return _PreviewChain()

    return make


def _procesor_aplica(vst_marcado, procesor_marcado):
    """Exclusividad por salida (Rubén, 15 dic 2026): una salida usa el VST o
    Servicios de Radio Procesor, nunca los dos a la vez. Si un perfil editado a
    mano trae las dos marcadas, manda el VST, que ya existía."""
    return bool(procesor_marcado) and not bool(vst_marcado)


class PhysicalOutputMuteKeys(QObject):
    """Window-local only; do not consume capital M in text controls."""
    def eventFilter(self, obj, event):
        if event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        target = {
            (Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier): ("monitor", "Monitor 1 general"),
            (Qt.Key.Key_M, Qt.KeyboardModifier.ShiftModifier): ("monitor2", "Monitor 2"),
            (Qt.Key.Key_U, Qt.KeyboardModifier.ControlModifier): ("principal", "Master 1"),
            (Qt.Key.Key_U, Qt.KeyboardModifier.NoModifier): (None, None),
            (Qt.Key.Key_U, Qt.KeyboardModifier.ShiftModifier): ("master2", "Master 2"),
        }.get((event.key(), event.modifiers()))
        window = self.parent()
        if (target is None or QApplication.activeWindow() is not window
                or QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None
                or window._is_typing_in_input()):
            return False
        event.accept()
        if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
            name, label = target
            if name is None:
                window._menu_add_audio_url()
                return True
            muted = window.audio_engine.master_bus.toggle_temporary_output_mute(name)
            state = "silenciado" if muted else "activado"
            accessibility.speak_player(f"{label} {state}", interrupt=True)
        return True


class AccessibleForms(QObject):
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and isinstance(obj, (QDialog, QMainWindow)):
            if not obj.property("srbAccessibleFormsPrepared"):
                self.label_forms(obj)
                if isinstance(obj, QDialog) and not isinstance(obj, AudioSettingsDialog):
                    self.order_dialog(obj)
                obj.setProperty("srbAccessibleFormsPrepared", True)
        if isinstance(obj, QCheckBox) and event.type() in (QEvent.Type.Show, QEvent.Type.FocusIn):
            self.connect_checkbox(obj)
        if isinstance(obj, QComboBox) and event.type() == QEvent.Type.FocusIn:
            self.connect_combo(obj)
            self.announce_combo(obj, obj.currentIndex())
        return False

    def connect_checkbox(self, checkbox):
        if checkbox.property("srbAccessibleCheckbox"):
            return
        checkbox.setProperty("srbAccessibleCheckbox", True)
        def changed(*args):
            if not checkbox.isVisible() or not checkbox.hasFocus():
                return
            state = checkbox.checkState()
            status = "marcada" if state == Qt.CheckState.Checked else "parcialmente marcada" if state == Qt.CheckState.PartiallyChecked else "desmarcada"
            name = checkbox.accessibleName() or checkbox.text().replace("&", "") or "Casilla de verificación"
            accessibility.speak_player(f"{name}, {status}", interrupt=True)
        checkbox.stateChanged.connect(changed)

    def announce_combo(self, combo, index):
        if index < 0 or index >= combo.count():
            return
        text = combo.itemText(index)
        if text:
            combo.setProperty("srbLastSpokenIndex", index)
            accessibility.speak_player(text, interrupt=True)

    def connect_combo(self, combo):
        if combo.property("srbAccessibleCombo"):
            return
        combo.setProperty("srbAccessibleCombo", True)
        def changed(index):
            if combo.hasFocus() and not combo.view().isVisible():
                self.announce_combo(combo, index)
        def highlighted(index):
            if combo.view().isVisible() and index != combo.property("srbLastSpokenIndex"):
                self.announce_combo(combo, index)
        combo.currentIndexChanged.connect(changed)
        combo.highlighted.connect(highlighted)
        combo.view().setAccessibleName((combo.accessibleName() or "Opciones") + ", lista de opciones")

    def order_dialog(self, root):
        # Mantener el orden visual de los layouts, sin incluir elementos decorativos.
        controls = []
        def walk(layout):
            if layout is None:
                return
            for i in range(layout.count()):
                item = layout.itemAt(i)
                widget = item.widget()
                if widget is None:
                    walk(item.layout())
                    continue
                if isinstance(widget, QTabWidget):
                    controls.append(widget.tabBar())
                    for index in range(widget.count()):
                        walk(widget.widget(index).layout())
                elif isinstance(widget, QScrollArea):
                    if widget.widget():
                        walk(widget.widget().layout())
                elif isinstance(widget, QDialogButtonBox):
                    controls.extend(widget.buttons())
                elif isinstance(widget, (QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QTimeEdit,QSlider,QCheckBox,QPushButton,QListWidget,QTextEdit,QPlainTextEdit)):
                    if widget.focusPolicy() != Qt.NoFocus:
                        controls.append(widget)
                elif widget.layout():
                    walk(widget.layout())
        walk(root.layout())
        unique = []
        seen = set()
        for control in controls:
            if id(control) not in seen:
                seen.add(id(control))
                unique.append(control)
        for first, second in zip(unique, unique[1:]):
            QWidget.setTabOrder(first, second)

    def label_forms(self, root):
        types = (QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QSlider, QTimeEdit, QTextEdit, QPlainTextEdit, QListWidget)
        def fields(item):
            if item is None:
                return []
            w = item.widget()
            if isinstance(w, types):
                return [w]
            layout = item.layout() or (w.layout() if w else None)
            return [f for i in range(layout.count()) for f in fields(layout.itemAt(i))] if layout else []
        for form in root.findChildren(QFormLayout):
            for row in range(form.rowCount()):
                label = form.itemAt(row, QFormLayout.LabelRole)
                if not label or not isinstance(label.widget(), QLabel):
                    continue
                text = label.widget().text().replace("&", "").rstrip(":")
                controls = fields(form.itemAt(row, QFormLayout.FieldRole))
                for index, control in enumerate(controls):
                    group = control.parentWidget()
                    while group and not isinstance(group, QGroupBox):
                        group = group.parentWidget()
                    name = (group.title() + ", " if group else "") + text
                    if not control.accessibleName():
                        control.setAccessibleName(name + (f", campo {index+1}" if len(controls)>1 else ""))
                if controls:
                    label.widget().setBuddy(controls[0])
        for group in root.findChildren(QGroupBox):
            if group.title() and not group.accessibleName():
                group.setAccessibleName(group.title().replace("&", ""))
        for tabs in root.findChildren(QTabWidget):
            if not tabs.tabBar().accessibleName():
                tabs.tabBar().setAccessibleName("Pestañas de configuración")
        for combo in root.findChildren(QComboBox):
            self.connect_combo(combo)
        for control in root.findChildren(QCheckBox):
            self.connect_checkbox(control)
            if not control.accessibleName():
                control.setAccessibleName(control.text().replace("&", ""))
        for control in root.findChildren(QPushButton):
            if not control.accessibleName() and control.text():
                control.setAccessibleName(control.text().replace("&", ""))
        for control in root.findChildren(QLineEdit):
            if not control.accessibleName() and control.placeholderText():
                control.setAccessibleName(control.placeholderText())

# Módulos desacoplados
# Resolver el perfil antes de importar módulos con configuración persistente.
import re
from PySide6.QtCore import QLockFile, QMimeData, QUrl
_INSTALL_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
PROFILES_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "ServiciosRadioBroadcaster", "perfiles")
PROFILE_NAME = None
os.environ.pop("SRB_PROFILE_DIR", None)
if sys.platform == "darwin":
    PROFILES_ROOT = os.path.join(os.path.expanduser("~/Library/Application Support"), "ServiciosRadioBroadcaster", "perfiles")
    mac_data = os.path.dirname(PROFILES_ROOT)
    os.makedirs(mac_data, exist_ok=True)
    os.environ["SRB_PROFILE_DIR"] = mac_data
if sys.platform == "win32" and getattr(sys, "frozen", False) and "--profile" not in sys.argv:
    persistent = os.path.join(os.path.dirname(PROFILES_ROOT), "principal")
    os.makedirs(persistent, exist_ok=True)
    # Copy existing data once, never overwrite a newer persistent configuration.
    for name in ("radio_config.json", "remote_users.json", "remote_identity", "pisadores.json", "server_config.json"):
        source, dest = os.path.join(_INSTALL_DIR, name), os.path.join(persistent, name)
        if os.path.exists(source) and not os.path.exists(dest):
            if os.path.isdir(source):
                shutil.copytree(source, dest)
            else:
                shutil.copy2(source, dest)
    os.environ["SRB_MAIN_DATA_DIR"] = persistent
if "--profile" in sys.argv:
    pos = sys.argv.index("--profile")
    PROFILE_NAME = sys.argv[pos + 1]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,47}", PROFILE_NAME) or PROFILE_NAME.rstrip() != PROFILE_NAME or PROFILE_NAME.upper().split(".")[0] in {"CON","PRN","AUX","NUL", *("COM"+str(n) for n in range(1,10)), *("LPT"+str(n) for n in range(1,10))}:
        raise ValueError("Nombre de perfil inválido")
    del sys.argv[pos:pos+2]
    profile_dir = os.path.join(PROFILES_ROOT, PROFILE_NAME)
    os.makedirs(profile_dir, exist_ok=True)
    os.environ["SRB_PROFILE_DIR"] = profile_dir

_backup_data = os.environ.get("SRB_PROFILE_DIR") or os.environ.get("SRB_MAIN_DATA_DIR") or _INSTALL_DIR
_backup_encoder_dir = os.environ.get("SRB_PROFILE_DIR") or os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "ServiciosRadioBroadcaster", "encoders")
_backup_paths = {name: os.path.join(_backup_data, name) for name in ("radio_config.json", "pisadores.json", "server_config.json")}
_backup_required = set(_backup_paths) | {"encoders_config.json"}
for name in ("remote_users.json", "remote_identity/remote-cert.pem", "remote_identity/remote-key.pem", "remote_identity/remote-token.txt"):
    _backup_paths[name] = os.path.join(_backup_data, name)
_backup_paths["encoders_config.json"] = os.path.join(_backup_encoder_dir, "encoders_config.json")
_restore_pending = os.path.join(_backup_encoder_dir, "restore_pending.zip")

def _read_backup(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or not _backup_required.issubset(names) or not set(names).issubset(_backup_paths):
            raise ValueError("Copia de seguridad incompatible.")
        result = {}
        for name in names:
            if archive.getinfo(name).file_size > 64 * 1024 * 1024:
                raise ValueError("Archivo demasiado grande.")
            raw = archive.read(name)
            if name.endswith(".json") and not isinstance(native_json.loads(raw), list if name == "encoders_config.json" else dict):
                raise ValueError("Formato inválido: " + name)
            result[name] = raw
        return result

def _apply_pending_backup():
    if not os.path.isfile(_restore_pending):
        return
    data = _read_backup(_restore_pending)
    for name, raw in data.items():
        dest = _backup_paths[name]
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.isfile(dest):
            shutil.copy2(dest, dest + ".prerestore.bak")
        with open(dest + ".restore.tmp", "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(dest + ".restore.tmp", dest)
    os.remove(_restore_pending)

_apply_pending_backup()

from vst_chain import VSTChain
from accessibility_manager import accessibility
from stream_manager import PersistentURLStreamManager
from dtmf_detector import DTMFDetector
from mf_detector import MFDetector, generate_mf, LowMFSequenceDetector, parse_low_mf
from stream_encoder import encoder_manager, Encoder, EncoderEditDialog, ENCODERS_JSON_PATH
from server import integrated_server, IntegratedServerDialog
from local_recorder import LocalRecorder
from gate import NoiseGateEffect, MicGateConfigDialog
from delay import StereoDelayEffect, MicDelayConfigDialog
from rever import StereoReverbEffect, MicReverbConfigDialog
from player import (
    virtual_spec, VirtualAudio,
    RANDOM_PREFIX,
    resample_stereo,
    ensure_stereo_float32,
    is_random_track_entry,
    format_track_display,
    store_remote_credentials,
    format_duration,
    get_audio_duration_seconds,
    preload_audio_file,
    _enter_audio_mmcss,
    pick_random_audio_from_folder,
    DeckSignalBridge,
    AudioPlayerDeck,
    DeckListWidget,
    register_stream_duration,
)


# -------------------------------------------------------------
# 1. RUTAS BASE (COMPATIBLE CON SCRIPT Y .EXE DE PYINSTALLER)
# -------------------------------------------------------------
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()

# Asegurar que carpeta del ejecutable y _MEIPASS estén en PATH para encontrar ffmpeg.exe
_path_parts = [BASE_DIR]
if getattr(sys, "_MEIPASS", None):
    _path_parts.insert(0, sys._MEIPASS)
os.environ["PATH"] = os.pathsep.join(_path_parts) + os.pathsep + os.environ.get("PATH", "")

DATA_DIR = os.environ.get("SRB_PROFILE_DIR") or os.environ.get("SRB_MAIN_DATA_DIR") or BASE_DIR
CONFIG_JSON_PATH = os.path.join(DATA_DIR, "radio_config.json")
from ui_language import LANGUAGE_KEY, add_language_selector, load_profile as load_ui_language, normalize as normalize_ui_language, tr as ui_text
load_ui_language(CONFIG_JSON_PATH)
ERROR_LOG_PATH = os.path.join(DATA_DIR, "error_inicio.txt")
VALID_AUDIO_EXTENSIONS = {".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a", ".wma", ".opus", ".alac", ".aiff", ".aif", ".rot"}


# -------------------------------------------------------------
# 2. CAPTURA GLOBAL DE ERRORES CON DIÁLOGO NATIVO
# -------------------------------------------------------------
# Persistent diagnostic log, independent of the installation directory.
import logging
from logging.handlers import RotatingFileHandler
_log_root = (os.path.join(os.path.expanduser("~"), "Library", "Logs") if sys.platform == "darwin"
             else os.environ.get("LOCALAPPDATA", os.path.expanduser("~")))
_log_dir = os.path.join(_log_root, "ServiciosRadioBroadcaster")
try:
    os.makedirs(_log_dir, exist_ok=True)
    _log_handler = RotatingFileHandler(os.path.join(_log_dir, "error.log"), maxBytes=5*1024*1024, backupCount=3, encoding="utf-8")
    _log_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    import logcats
    _log_handler.addFilter(logcats.CategoryFilter())
    logging.getLogger().addHandler(_log_handler)
    logging.getLogger().setLevel(logging.WARNING)
except OSError:
    pass

LEGACY_INSERT_ACTIONS = ("Insertar pista aleatoria", "Insertar rotación (.rot)")


def event_start_marks(name, log):
    """Marcas de tiempo del arranque de un evento: pedido, archivo abierto y primer audio."""
    t0 = [time.monotonic()]

    def _mark(label):
        def mark():
            if label == "called":
                t0[0] = time.monotonic()
            log.warning("evento %s: %s +%d ms", name, {"called": "reproducción pedida", "opened": "archivo abierto", "started": "primer audio sonando"}[label],
                        round((time.monotonic() - t0[0]) * 1000))
        return mark
    return {k: _mark(k) for k in ("called", "opened", "started")}


def without_fade_out(params):
    """(fade_in, fade_out, overlap) con el fundido de salida a 0."""
    fade_in, _fade_out, overlap = params
    return (fade_in, 0.0, overlap)


def fade_envelope_shape(remaining, curve):
    """Ganancia 0..1 de un fundido cuando queda la fracción `remaining` (1 =
    volumen pleno), igual que player_fade_inplace del motor: lineal, power
    (seno), log, fast (cuadrática) o smooth."""
    e = min(1.0, max(0.0, float(remaining)))
    if curve == "power":
        return math.sin(e * (math.pi / 2))
    if curve == "log":
        return math.log10(1 + 9 * e)
    if curve == "fast":
        return e * e
    if curve == "smooth":
        return e * e * (3 - 2 * e)
    return e


def _parse_feed_duration(text):
    """itunes:duration de un RSS: 'HH:MM:SS', 'MM:SS' o segundos en texto."""
    if not text:
        return None
    text = text.strip()
    try:
        if ":" not in text:
            value = float(text)
        else:
            parts = [float(p) for p in text.split(":")]
            if len(parts) == 3:
                value = parts[0] * 3600 + parts[1] * 60 + parts[2]
            elif len(parts) == 2:
                value = parts[0] * 60 + parts[1]
            else:
                return None
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _mp3_bitrate_kbps(h):
    if len(h) < 4:
        return None
    ver = (h[1] >> 3) & 3    # 3=MPEG1, 2=MPEG2, 0=MPEG2.5
    layer = (h[1] >> 1) & 3  # 1=Layer III
    idx = (h[2] >> 4) & 0xF
    if layer != 1 or ver == 1 or idx in (0, 15):
        return None
    table = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320) if ver == 3 \
        else (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)
    return table[idx - 1]


def _probe_remote_mp3_duration(url):
    """Estima la duración de un mp3 remoto leyendo solo la cabecera (64 KB):
    tamaño total (Content-Range o Content-Length) y bitrate de la trama MPEG."""
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Servicios Radio Broadcaster", "Range": "bytes=0-65535"})
        with urllib.request.urlopen(request, timeout=30) as response:
            head = response.read(65536)
            total = 0
            content_range = response.headers.get("Content-Range", "")
            if "/" in content_range:
                try:
                    total = int(content_range.rsplit("/", 1)[1])
                except ValueError:
                    total = 0
            if not total:
                try:
                    total = int(response.headers.get("Content-Length", "0"))
                except ValueError:
                    total = 0
        if not total or not head:
            return None
        pos = 0
        if head.startswith(b"ID3") and len(head) > 10:
            size = 0
            for b in head[6:10]:
                size = (size << 7) | (b & 0x7F)
            pos = 10 + size
        end = min(len(head), pos + 8192)
        while pos + 4 <= end:
            if head[pos] == 0xFF and head[pos + 1] & 0xE0 == 0xE0:
                bitrate = _mp3_bitrate_kbps(head[pos:pos + 4])
                return (total * 8 / (bitrate * 1000)) if bitrate else None
            pos += 1
        return None
    except Exception:
        return None


def _supports_event_m3u_principal(action, path, kind):
    path = path.strip()
    if len(path) >= 2 and path[0] == path[-1] and path[0] in "\"'":
        path = path[1:-1].strip()
    return (action == "Reproducir Archivo de Audio..." and
            kind != "Superpuesto" and path.lower().endswith(".m3u"))


def _event_m3u_waits_for_end(ev):
    return (ev.get("m3u_principal") is True and not ev.get("immediate") and
            _supports_event_m3u_principal(ev.get("action"), ev.get("param", ""), ev.get("kind")))


def _bind_event_m3u_principal(form, action, path, kind, checked):
    option = QCheckBox("Cargar la lista M3U en el reproductor Principal")
    option.setAccessibleDescription(
        "Al arrancar el evento, sustituye la lista Principal. Sin marcar, el evento deja esa lista como está.")
    option.setChecked(checked is True)
    form.addRow(option)

    def refresh(*_):
        form.setRowVisible(option, _supports_event_m3u_principal(
            action.currentText(), path.text(), kind.currentText()))

    action.currentTextChanged.connect(refresh)
    path.textChanged.connect(refresh)
    kind.currentTextChanged.connect(refresh)
    refresh()
    return option


def play_instead_of_insert(ev):
    """Los eventos no tocan la lista Principal: las acciones antiguas de insertar pista suenan por
    la via de eventos, como "Reproducir Archivo". Carpeta (aleatoria) o .rot (con su modo
    aleatorio y posicion) los resuelve el mismo camino que ya usa "Reproducir Archivo".
    Devuelve una copia; el evento guardado no se modifica."""
    if isinstance(ev, dict) and ev.get("action") in LEGACY_INSERT_ACTIONS:
        return dict(ev, action="Reproducir Archivo de Audio...", _legacy_action=ev.get("action"))
    return ev


def _thread_error(args):
    logging.getLogger("threads").error("Excepción en hilo %s: %s", args.thread.name if args.thread else "?", args.exc_type.__name__)
    threading.__excepthook__(args)

threading.excepthook = _thread_error

def _global_exception_handler(exctype, value, tb):
    logging.getLogger("main").error("Excepción no controlada: %s; %s", exctype.__name__, "".join(traceback.format_tb(tb)))
    error_text = "".join(traceback.format_exception(exctype, value, tb))
    print(f"\n[ERROR GRAVE]:\n{error_text}")
    try:
        with open(ERROR_LOG_PATH, "w", encoding="utf-8") as f:
            f.write(error_text)
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0,
                f"Error inesperado en Radio Broadcaster:\n\n{value}\n\nRevisa error_inicio.txt",
                "Error en Radio Broadcaster",
                0x10
            )
    except Exception:
        pass
    sys.__excepthook__(exctype, value, tb)


sys.excepthook = _global_exception_handler


# -------------------------------------------------------------
# 3. CONFIGURACIÓN DE DISPOSITIVOS DE AUDIO
# -------------------------------------------------------------
def _selectable_audio_devices(devices=None):
    devices = list(sd.query_devices()) if devices is None else devices
    if sys.platform != "win32":
        return list(enumerate(devices))
    apis = sd.query_hostapis()
    return [(i, dev) for i, dev in enumerate(devices)
            if "wasapi" in apis[dev["hostapi"]]["name"].lower()]


# Entradas físicas: cantidad de micrófonos y de líneas (mismas opciones para cada una). Atajos: micrófonos 1-4 = Ctrl+Mayús+1-4, líneas 1-4 = Ctrl+Mayús+5-8.
INPUT_COUNT = 4
_INPUT_SHORTCUTS = {("mic", 1): "Ctrl+Shift+1", ("mic", 2): "Ctrl+Shift+2", ("mic", 3): "Ctrl+Shift+3", ("mic", 4): "Ctrl+Shift+4",
                    ("line", 1): "Ctrl+Shift+5", ("line", 2): "Ctrl+Shift+6", ("line", 3): "Ctrl+Shift+7", ("line", 4): "Ctrl+Shift+8"}


def input_shortcut(kind, number):
    """Atajo de teclado de un micrófono o línea."""
    return _INPUT_SHORTCUTS[(kind, number)]


# Ranuras del detector de tonos de eventos: 0-9 receptores remotos, 10-12 líneas 1-3, 13 URL, 14 línea 4.
def line_tone_slot(number):
    return 10 + number - 1 if 1 <= number <= 3 else 14 if number == 4 else -1


def line_for_tone_slot(slot):
    return slot - 9 if 10 <= slot <= 12 else 4 if slot == 14 else 0


class AudioDevicesConfig:
    def __init__(self):
        self.principal_device_id = -1
        self.monitor_device_id = -1
        self.master2_device_id = -2
        self.monitor2_device_id = -2
        self.preview_device_id = -2
        self.preview_enabled = False
        for name in ('principal', 'monitor', 'master2', 'monitor2'):
            setattr(self, name + '_enabled', False)
        self.output_routes = {name: {f'{kind}_{i}': True for kind in ('mic', 'line') for i in range(1, INPUT_COUNT + 1)} for name in ('principal', 'master2', 'monitor', 'monitor2')}
        self.monitor_effect_only = {name: {} for name in MONITORS}
        self.output_processed = {name: True for name in self.output_routes}
        self.output_volumes = {name: 100 for name in (*self.output_routes, "preview")}
        self.mute_on_mic = {"principal": False, "master2": False}
        self.output_effects = {name: {"delay": True, "reverb": True, "vst": False, "procesor": False, "agc": False} for name in self.output_routes}


        self.principal_volume = 100
        self.sintonias_volume = 100
        self.auxiliar_volume = 100
        self.emision_use_dsp = False

        self.ducking_active = True
        self.audio_buffer_ms = 100
        self.performance_profile = 'balanced'
        self.audio_mmcss_enabled = True
        self.ducking_attenuation_pct = 30
        self.ducking_manual_down_ms = 80
        self.ducking_manual_up_ms = 150
        self.ducking_voice_enabled = False
        self.ducking_voice_sources = []
        self.ducking_voice_threshold_db = -35
        self.ducking_voice_pct = 30
        self.ducking_voice_down_ms = 100
        self.ducking_voice_up_ms = 500
        self.ducking_voice_hold_ms = 350
        self.ducking_presenter_down_ms = 1000
        self.ducking_presenter_up_ms = 2000

        for i in range(1, INPUT_COUNT + 1):
            setattr(self, f"mic{i}_active", False)
            setattr(self, f"mic{i}_device_id", -1)
            setattr(self, f"mic{i}_volume", 100)
            setattr(self, f"mic{i}_use_dsp", True)
            setattr(self, f"mic{i}_send_encoder", True)
            setattr(self, f"mic{i}_preamp_db", 0)

            setattr(self, f"line{i}_active", False)
            setattr(self, f"line{i}_device_id", -1)
            setattr(self, f"line{i}_volume", 100)
            setattr(self, f"line{i}_use_dsp", True)
            setattr(self, f"line{i}_send_encoder", True)
            setattr(self, f"line{i}_preamp_db", 0)

    def output_device(self, name):
        return getattr(self, name + '_device_id') if getattr(self, name + '_enabled', False) else -2

    def get_output_devices(self):
        devs = [(-1, "Predeterminado del sistema")]
        try:
            for idx, dev in _selectable_audio_devices():
                if dev['max_output_channels'] > 0:
                    devs.append((idx, f"{idx}: {dev['name']}"))
        except Exception:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            pass
        return devs

    def get_input_devices(self):
        devs = [(-1, "Predeterminado del sistema")]
        try:
            for idx, dev in _selectable_audio_devices():
                if dev['max_input_channels'] > 0:
                    devs.append((idx, f"{idx}: {dev['name']}"))
        except Exception:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            pass
        return devs


audio_config = AudioDevicesConfig()


# -------------------------------------------------------------
# 4. MOTOR DSP DE AUDIO OPTIMIZADO (CANAL Y MASTER)
# -------------------------------------------------------------
def _fast_one_pole_lowpass(data: np.ndarray, alpha: float, state: np.ndarray):
    """Filtro paso bajo IIR de 1er orden vectorizado (C vía scipy o sub-bloques float64 en numpy)."""
    n_samples, n_channels = data.shape
    if n_samples == 0:
        return data.copy(), state

    if state is None or state.shape != (n_channels,):
        state = np.zeros((n_channels,), dtype=np.float64)
    else:
        state = np.asarray(state, dtype=np.float64)

    alpha = float(np.clip(alpha, 0.0, 1.0))
    if alpha >= 0.9999:
        return data.copy(), data[-1].astype(np.float64)
    if alpha <= 0.0:
        return np.broadcast_to(state.astype(np.float32), (n_samples, n_channels)).copy(), state

    native = one_pole_lowpass(data, alpha, state)
    if native is not None:
        return native

    beta = 1.0 - alpha

    if HAS_SCIPY:
        b = np.array([alpha], dtype=np.float64)
        a = np.array([1.0, -beta], dtype=np.float64)
        zi = (beta * state)[np.newaxis, :]
        out_64, _ = _scipy_lfilter(b, a, data.astype(np.float64), axis=0, zi=zi)
        return out_64.astype(np.float32), out_64[-1].copy()

    out = np.empty_like(data, dtype=np.float32)
    # Bound inverse powers to avoid overflow in the vectorized recurrence.
    sub_size = min(64, max(1, int(300.0 / -np.log(beta))))
    y_prev = state.copy()
    powers = beta ** np.arange(sub_size, dtype=np.float64)[:, np.newaxis]

    for start in range(0, n_samples, sub_size):
        end = min(start + sub_size, n_samples)
        m = end - start
        w = powers[:m]
        x_sub = data[start:end].astype(np.float64)
        z = (alpha * x_sub) / w
        y_sub = np.cumsum(z, axis=0) * w + (beta * w) * y_prev
        out[start:end] = y_sub.astype(np.float32)
        y_prev = y_sub[-1]

    return out, y_prev


class StereoChorusEffect:
    def __init__(self, sample_rate=44100):
        self.sample_rate = sample_rate
        self.enabled = False
        self.rate = 0.8
        self.depth = 3.0
        self.delay = 15.0
        self.mix = 30.0
        self.width = 100.0
        self._phase = 0.0
        self._history = None
        self._joined = None
        self._cursor = 0

    def process(self, audio):
        if not self.enabled or not len(audio):
            return audio
        data = ensure_stereo_float32(audio)
        sr = max(1, int(self.sample_rate))
        size = int(sr * 0.065) + 4
        if self._history is None or len(self._history) != size:
            self._history = np.zeros((size, 2), dtype=np.float32)
            self._cursor = 0
        n = len(data)
        native_ring = modulated_delay_ring(data, self._history, self._cursor, sr, self._phase, self.rate, self.depth, self.delay, self.width, self.mix / 100.0)
        if native_ring is not None:
            out, self._cursor = native_ring
            self._phase = (self._phase + n * 2 * np.pi * self.rate / sr) % (2 * np.pi)
            return out
        if self._cursor:
            self._history[:] = np.roll(self._history, -self._cursor, axis=0)
            self._cursor = 0
        if self._joined is None or self._joined.shape != (size+n, 2):
            self._joined = np.empty((size+n, 2), dtype=np.float32)
        joined = self._joined
        joined[:size] = self._history
        joined[size:] = data
        native = modulated_delay(joined, size, sr, self._phase, self.rate, self.depth, self.delay, self.width, self.mix / 100.0)
        if native is not None:
            self._phase = (self._phase + n * 2 * np.pi * self.rate / sr) % (2 * np.pi)
            self._history[:] = joined[-size:]
            return native
        phase = self._phase + np.arange(n) * (2 * np.pi * self.rate / sr)
        positions = size + np.arange(n)
        wet = np.empty_like(data)
        for channel in range(2):
            mod = np.sin(phase + channel * np.pi * self.width / 100.0)
            delay = np.clip((self.delay + self.depth * mod) * sr / 1000, 1, size-2)
            read = positions - delay
            low = np.floor(read).astype(np.int64)
            frac = read - low
            wet[:, channel] = joined[low, channel] * (1-frac) + joined[low+1, channel] * frac
        self._phase = (self._phase + n * 2 * np.pi * self.rate / sr) % (2 * np.pi)
        self._history[:] = joined[-size:]
        mix = self.mix / 100.0
        return np.ascontiguousarray(data * (1-mix) + wet * mix, dtype=np.float32)


class StereoFlangerEffect:
    def __init__(self, sample_rate=44100):
        self.sample_rate = sample_rate
        self.enabled = False
        self.rate = 0.3
        self.depth = 2.0
        self.delay = 3.0
        self.mix = 35.0
        self.width = 100.0
        self._phase = 0.0
        self._history = None
        self._joined = None
        self._cursor = 0

    def process(self, audio):
        if not self.enabled or not len(audio):
            return audio
        data = ensure_stereo_float32(audio)
        sr = max(1, int(self.sample_rate))
        size = int(sr * 0.025) + 4
        if self._history is None or len(self._history) != size:
            self._history = np.zeros((size, 2), dtype=np.float32)
            self._cursor = 0
        n = len(data)
        native_ring = modulated_delay_ring(data, self._history, self._cursor, sr, self._phase, self.rate, self.depth, self.delay, self.width, self.mix / 100.0)
        if native_ring is not None:
            out, self._cursor = native_ring
            self._phase = (self._phase + n * 2 * np.pi * self.rate / sr) % (2 * np.pi)
            return out
        if self._cursor:
            self._history[:] = np.roll(self._history, -self._cursor, axis=0)
            self._cursor = 0
        if self._joined is None or self._joined.shape != (size+n, 2):
            self._joined = np.empty((size+n, 2), dtype=np.float32)
        joined = self._joined
        joined[:size] = self._history
        joined[size:] = data
        native = modulated_delay(joined, size, sr, self._phase, self.rate, self.depth, self.delay, self.width, self.mix / 100.0)
        if native is not None:
            self._phase = (self._phase + n * 2 * np.pi * self.rate / sr) % (2 * np.pi)
            self._history[:] = joined[-size:]
            return native
        phase = self._phase + np.arange(n) * (2 * np.pi * self.rate / sr)
        positions = size + np.arange(n)
        wet = np.empty_like(data)
        for channel in range(2):
            mod = np.sin(phase + channel * np.pi * self.width / 100.0)
            delay = np.clip((self.delay + self.depth * mod) * sr / 1000, 1, size-2)
            read = positions - delay
            low = np.floor(read).astype(np.int64)
            frac = read - low
            wet[:, channel] = joined[low, channel] * (1-frac) + joined[low+1, channel] * frac
        self._phase = (self._phase + n * 2 * np.pi * self.rate / sr) % (2 * np.pi)
        self._history[:] = joined[-size:]
        mix = self.mix / 100.0
        return np.ascontiguousarray(data * (1-mix) + wet * mix, dtype=np.float32)


class ChannelDSPProcessor:
    def __init__(self, sample_rate=44100):
        self.sample_rate = int(sample_rate)
        self.enabled = True
        self.noise_gate = NoiseGateEffect(self.sample_rate)
        self.stereo_delay = StereoDelayEffect(self.sample_rate)
        self.stereo_reverb = StereoReverbEffect(self.sample_rate)
        self.stereo_chorus = StereoChorusEffect(self.sample_rate)
        self.stereo_flanger = StereoFlangerEffect(self.sample_rate)

    @property
    def gate_enabled(self):
        return self.noise_gate.enabled

    @gate_enabled.setter
    def gate_enabled(self, value: bool):
        self.noise_gate.enabled = bool(value)

    @property
    def gate_threshold_db(self):
        return self.noise_gate.threshold_db

    @gate_threshold_db.setter
    def gate_threshold_db(self, value: float):
        self.noise_gate.threshold_db = float(value)

    @property
    def attack_ms(self):
        return self.noise_gate.attack_ms

    @attack_ms.setter
    def attack_ms(self, value: float):
        self.noise_gate.attack_ms = float(value)

    @property
    def release_ms(self):
        return self.noise_gate.release_ms

    @release_ms.setter
    def release_ms(self, value: float):
        self.noise_gate.release_ms = float(value)

    def process(self, audio_data):
        if not self.enabled or audio_data is None or len(audio_data) == 0:
            return audio_data

        data = ensure_stereo_float32(audio_data)

        if getattr(self.noise_gate, 'enabled', False):
            self.noise_gate.sample_rate = self.sample_rate
            data = self.noise_gate.process(data)

        self.stereo_chorus.sample_rate = self.sample_rate
        data = self.stereo_chorus.process(data)
        self.stereo_flanger.sample_rate = self.sample_rate
        data = self.stereo_flanger.process(data)

        if getattr(self.stereo_delay, 'enabled', False):
            self.stereo_delay.sample_rate = self.sample_rate
            data = self.stereo_delay.process(data)

        if getattr(self.stereo_reverb, 'enabled', False):
            data = self.stereo_reverb.process(data)

        return np.ascontiguousarray(data, dtype=np.float32)


class ChannelEffectsBank:
    def __init__(self, sample_rate=44100):
        self.enabled = False
        self.mic_processors = {i: ChannelDSPProcessor(sample_rate) for i in range(1, INPUT_COUNT + 1)}
        self.line_processors = {i: ChannelDSPProcessor(sample_rate) for i in range(1, INPUT_COUNT + 1)}


# -------------------------------------------------------------
# 5. GENERADOR DTMF
# -------------------------------------------------------------
class DTMFGenerator:
    def __init__(self, sample_rate=44100):
        self.sample_rate = sample_rate
        self.row_frequencies = [697, 770, 852, 941]
        self.col_frequencies = [1209, 1336, 1477, 1633]
        self.key_mapping = {
            '1': (0, 0), '2': (0, 1), '3': (0, 2), 'A': (0, 3),
            '4': (1, 0), '5': (1, 1), '6': (1, 2), 'B': (1, 3),
            '7': (2, 0), '8': (2, 1), '9': (2, 2), 'C': (2, 3),
            '*': (3, 0), '0': (3, 1), '#': (3, 2), 'D': (3, 3)
        }

    def generate_tone(self, key: str, duration_sec: float = 0.25) -> np.ndarray:
        key = str(key).upper()
        if key not in self.key_mapping:
            return np.zeros(int(self.sample_rate * duration_sec), dtype=np.float32)

        row_idx, col_idx = self.key_mapping[key]
        f_row = self.row_frequencies[row_idx]
        f_col = self.col_frequencies[col_idx]

        native = generate_dtmf_native(int(self.sample_rate * duration_sec), duration_sec, f_row, f_col, int(.01 * self.sample_rate))
        if native is not None:
            return native
        t = np.linspace(0, duration_sec, int(self.sample_rate * duration_sec), endpoint=False)
        tone = 0.5 * np.sin(2 * np.pi * f_row * t) + 0.5 * np.sin(2 * np.pi * f_col * t)

        envelope = np.ones_like(tone)
        fade_len = int(0.01 * self.sample_rate)
        if len(envelope) > 2 * fade_len:
            envelope[:fade_len] = np.linspace(0, 1, fade_len)
            envelope[-fade_len:] = np.linspace(1, 0, fade_len)

        return (tone * envelope).astype(np.float32)

    def sequence_pcm(self, sequence):
        frequencies = [(self.row_frequencies[row], self.col_frequencies[col])
                       for row, col in (self.key_mapping[key] for key in sequence)]
        native = scheduled_dtmf_pcm(frequencies, self.sample_rate)
        if native is not None:
            return native
        pause = np.zeros(int(self.sample_rate * .1), dtype=np.float32)
        parts = []
        for key in sequence:
            if parts:
                parts.append(pause)
            parts.append(self.generate_tone(key))
        samples = np.concatenate(parts)
        encoded = pcm16le(samples)
        return encoded if encoded is not None else (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()

    def play_tone(self, key: str, device_id: int = -1, duration_sec: float = 0.25, master_bus=None):
        def _run():
            stream = None
            try:
                audio = self.generate_tone(key, duration_sec)
                stereo = input_stereo_gain(audio, 1.0)
                if stereo is None:
                    stereo = np.column_stack((audio, audio)).astype(np.float32)
                if master_bus is not None:
                    master_bus.submit_audio("dtmf", stereo, self.sample_rate)
                if device_id == -2:
                    return
                target_dev = device_id if (device_id is not None and device_id >= 0) else None

                try:
                    out_info = sd.query_devices(target_dev, 'output')
                    ch_out = min(2, max(1, int(out_info.get('max_output_channels', 2))))
                except Exception:
                    logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                    ch_out = 2

                out_data = audio[:, np.newaxis] if ch_out == 1 else stereo
                stream = sd.OutputStream(
                    samplerate=self.sample_rate,
                    device=target_dev,
                    extra_settings=_shared_audio_settings(target_dev, 'output'),
                    channels=ch_out,
                    dtype='float32',
                )
                stream.start()
                stream.write(np.ascontiguousarray(out_data, dtype=np.float32))
            except Exception as e:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                print(f"Error reproduciendo tono DTMF {key}: {e}")
            finally:
                if stream is not None:
                    try:
                        stream.stop()
                        stream.close()
                    except Exception:
                        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                        pass
        threading.Thread(target=_run, daemon=True).start()


class DTMFGeneratorDialog(QDialog):
    MF = {"1": (700,900), "2": (700,1100), "3": (900,1100), "4": (700,1300), "5": (900,1300), "6": (1100,1300), "7": (700,1500), "8": (900,1500), "9": (1100,1500), "0": (1300,1500), "K": (1100,1700), "S": (1500,1700)}
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Generador de tonos DTMF y MF")
        self.dtmf = DTMFGenerator()
        self.stop_tones = threading.Event()
        self.worker = None
        self.settings = parent.audio_engine.tone_generator_settings
        layout = QFormLayout(self)
        self.kind = QComboBox()
        self.kind.addItems(["DTMF", "MF"])
        self.kind.setCurrentText(self.settings.get("kind", "DTMF"))
        layout.addRow("Sistema de tonos:", self.kind)
        self.sequence = QLineEdit(self.settings.get("dtmf", ""))
        self.mf_sequence = QLineEdit(self.settings.get("mf", ""))
        for label, field in (("Secuencia DTMF (0-9, A-D, * y #)", self.sequence), ("Secuencia MF en Hz (separar con punto y coma)", self.mf_sequence)):
            field.setMaxLength(128)
            field.setAccessibleName(label)
            layout.addRow(label, field)

        for attr, label, low, high, default in (("duration", "Duración de tono (ms)", 20, 5000, 250), ("pause", "Pausa entre tonos (ms)", 0, 5000, 100), ("volume", "Volumen (%)", 0, 100, 100)):
            field = QSpinBox()
            field.setRange(low, high)
            field.setValue(self.settings.get(attr, default))
            field.setAccessibleName(label)
            setattr(self, attr, field)
            layout.addRow(label, field)
        for attr, label, default in (("mf_duration", "Duración MF (segundos)", 3.0), ("mf_pause", "Pausa MF (segundos)", 1.0)):
            field = QDoubleSpinBox()
            field.setDecimals(2)
            field.setRange(2.0 if attr == "mf_duration" else 0.0, 60.0)
            field.setValue(self.settings.get(attr, default))
            field.setAccessibleName(label)
            setattr(self, attr, field)
            layout.addRow(label, field)
        self.kind.currentTextChanged.connect(self._select_kind)
        self._select_kind(self.kind.currentText())
        self.device = QComboBox()
        self.device.addItem("Dispositivo de preescucha configurado", -2)
        for i, dev in _selectable_audio_devices():
            if dev["max_output_channels"] > 0:
                self.device.addItem(dev["name"], i)
        self.device.setCurrentIndex(max(0, self.device.findData(self.settings.get("device", -2))))
        layout.addRow("Dispositivo de salida:", self.device)
        self.zero_fade = QCheckBox("Excluir fundidos (fundido 0)")
        self.zero_fade.setChecked(self.settings.get("zero_fade", True))
        layout.addRow(self.zero_fade)
        for label, callback in (("Generar tonos", self._preview), ("Detener tonos", self._stop), ("Insertar en el reproductor activo", self._insert), ("Guardar configuración", self._save), ("Cerrar", self.reject)):
            button = QPushButton(label)
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            layout.addRow(button)
        self.finished.connect(lambda _: self._stop())

    def _select_kind(self, kind):
        self.sequence.setEnabled(kind == "DTMF")
        self.mf_sequence.setEnabled(kind == "MF")
        self.duration.setEnabled(kind == "DTMF")
        self.pause.setEnabled(kind == "DTMF")
        self.mf_duration.setEnabled(kind == "MF")
        self.mf_pause.setEnabled(kind == "MF")

    def _save(self):
        self.settings.update(mf_duration=self.mf_duration.value(), mf_pause=self.mf_pause.value(), kind=self.kind.currentText(), dtmf=self.sequence.text(), mf=self.mf_sequence.text(), duration=self.duration.value(), pause=self.pause.value(), volume=self.volume.value(), device=self.device.currentData(), zero_fade=self.zero_fade.isChecked())
        ConfigManager.save(self.parent().audio_engine, playlist_items=self.parent()._get_playlist_items())
        accessibility.speak_player("Configuración de tonos guardada", interrupt=True)

    def _audio(self):
        mf = self.kind.currentText() == "MF"
        sequence = (self.mf_sequence if mf else self.sequence).text().strip().upper()
        if mf:
            try:
                frequencies = [float(v.strip().replace(",", ".")) for v in sequence.split(";")]
                if not frequencies or len(frequencies)>16 or any(not 5 <= f <= 100 for f in frequencies):
                    raise ValueError()
            except ValueError:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                QMessageBox.warning(self, "MF", "Introduzca frecuencias de 5 a 100 Hz separadas por punto y coma.")
                return None, None
            sr = self.dtmf.sample_rate
            tone_frames = int(sr*self.mf_duration.value())
            pause_frames = int(sr*self.mf_pause.value())
            ramp = 0 if self.zero_fade.isChecked() else min(tone_frames//2, int(sr*.01))
            native = virtual_tone(0, len(frequencies)*tone_frames+(len(frequencies)-1)*pause_frames,
                                  tone_frames, pause_frames, [(f,) for f in frequencies],
                                  sr, self.volume.value(), max(0, ramp-1))
            if native is not None and (ramp == 0 or ramp > 1):
                return sequence, native[:,0].copy()
            t = np.arange(int(sr*self.mf_duration.value()))/sr
            parts = []
            for f in frequencies:
                if parts:
                    parts.append(np.zeros(int(sr*self.mf_pause.value()), dtype=np.float32))
                tone = np.sin(2*np.pi*f*t).astype(np.float32)
                if not self.zero_fade.isChecked():
                    n = min(len(tone)//2, int(sr*.01))
                    tone[:n] *= np.linspace(0,1,n)
                    tone[-n:] *= np.linspace(1,0,n)
                parts.append(tone)
            return sequence, np.concatenate(parts)*(self.volume.value()/100)
        mapping = self.dtmf.key_mapping
        if not sequence or any(key not in mapping for key in sequence):
            QMessageBox.warning(self, "Secuencia inválida", "Escriba una secuencia válida para el sistema seleccionado.")
            return None, None
        sr = self.dtmf.sample_rate
        tone_frames = int(sr * self.duration.value() / 1000)
        pause_frames = int(sr * self.pause.value() / 1000)
        frequencies = [(self.dtmf.row_frequencies[mapping[k][0]],
                        self.dtmf.col_frequencies[mapping[k][1]]) for k in sequence]
        ramp = 0 if self.zero_fade.isChecked() else min(tone_frames//2, int(sr*.01))
        native = virtual_tone(0, len(sequence)*tone_frames+(len(sequence)-1)*pause_frames,
                              tone_frames, pause_frames, frequencies, sr,
                              self.volume.value(), max(0, ramp-1))
        if native is not None and (ramp == 0 or ramp > 1):
            return sequence, native[:,0].copy()
        t = np.arange(int(sr * self.duration.value() / 1000)) / sr
        silence = np.zeros(int(sr * self.pause.value() / 1000), dtype=np.float32)
        parts = []
        for key in sequence:
            if parts:
                parts.append(silence)
            if mf:
                f1, f2 = mapping[key]
            else:
                row, col = mapping[key]
                f1, f2 = self.dtmf.row_frequencies[row], self.dtmf.col_frequencies[col]
            tone = (0.5 * np.sin(2 * np.pi * f1 * t) + 0.5 * np.sin(2 * np.pi * f2 * t)).astype(np.float32)
            if not self.zero_fade.isChecked():
                n = min(len(tone)//2, int(sr * .01))
                if n:
                    tone[:n] *= np.linspace(0, 1, n)
                    tone[-n:] *= np.linspace(1, 0, n)
            parts.append(tone)
        return sequence, np.concatenate(parts) * (self.volume.value() / 100)

    def _stop(self):
        self.stop_tones.set()

    def _preview(self):
        if self.worker and self.worker.is_alive():
            return
        sequence, audio = self._audio()
        if audio is None:
            return
        device = self.device.currentData()
        if device == -2:
            device = audio_config.preview_device_id if audio_config.preview_enabled else -2
        if device < 0:
            QMessageBox.warning(self, "Tonos", "Seleccione un dispositivo de salida.")
            return
        self.stop_tones.clear()
        def play():
            try:
                with sd.OutputStream(device=device, samplerate=self.dtmf.sample_rate, channels=1, dtype="float32", extra_settings=_shared_audio_settings(device, "output")) as stream:
                    for offset in range(0, len(audio), 1024):
                        if self.stop_tones.is_set():
                            break
                        stream.write(audio[offset:offset+1024, np.newaxis])
            except Exception as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                print(f"Error de tonos: {exc}")
        self.worker = threading.Thread(target=play, daemon=True)
        self.worker.start()

    def _insert(self):
        try:
            mf = self.kind.currentText() == "MF"
            spec = {"kind": self.kind.currentText(),
                    "sequence": (self.mf_sequence if mf else self.sequence).text().strip().upper(),
                    "duration": self.mf_duration.value() if mf else self.duration.value()/1000,
                    "pause": self.mf_pause.value() if mf else self.pause.value()/1000,
                    "volume": self.volume.value(), "zero": self.zero_fade.isChecked()}
            entry = self.parent()._restore_m3u_tone(spec)
            self.parent()._insert_generated_track(entry, self.target_playlist)
            self._save()
            self.accept()
        except Exception as exc:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            QMessageBox.warning(self, "Error al insertar", str(exc))


def rotation_tracks_from_entries(entries, clean=lambda e: e):
    """Pistas de audio para un .rot. Una carpeta aleatoria ([ALEATORIA]carpeta) o una carpeta
    se guarda como línea de carpeta (se resuelve a un audio al reproducir). Devuelve (pistas, entradas_no_validas)."""
    tracks, invalid = [], []
    for entry in entries:
        p = clean(entry)
        folder = None
        if p.startswith(RANDOM_PREFIX):
            folder = p[len(RANDOM_PREFIX):].split("?", 1)[0].strip()
        elif p.lower().startswith("file://"):
            from urllib.parse import urlsplit, unquote
            url = urlsplit(p)
            p = unquote(url.path)
            if url.netloc and url.netloc.lower() != "localhost":
                p = "//" + url.netloc + p
            elif os.name == "nt" and len(p) > 2 and p[0] == "/" and p[2] == ":":
                p = p[1:]
        if folder is None and os.path.isdir(p):
            folder = p
        if folder is not None:
            # Se guarda la carpeta tal cual; la rotación elige un audio de ella al reproducir.
            if os.path.isdir(folder):
                tracks.append(os.path.abspath(folder))
            else:
                invalid.append(entry)
        elif os.path.isfile(p) and os.path.splitext(p)[1].lower() in VALID_AUDIO_EXTENSIONS - {".rot"}:
            tracks.append(os.path.abspath(p))
        else:
            invalid.append(entry)
    return tracks, invalid


# -------------------------------------------------------------
# 6. GESTOR DE ROTACIONES (.rot)
# -------------------------------------------------------------
class RotFileManager:
    """Posicion real de cada .rot: 1 en adelante, por archivo, guardada entre reinicios."""

    def __init__(self, positions_path=None):
        self.rot_indices = {}
        self.positions_path = positions_path
        self.suspend_persist = False
        self._loaded = False

    @staticmethod
    def _key(rot_path):
        return os.path.normcase(os.path.abspath(rot_path))

    def _path(self):
        return self.positions_path or os.path.join(DATA_DIR, "rot_positions.json")

    def _load(self):
        if self._loaded:
            return
        self._loaded = True
        try:
            with open(self._path(), encoding="utf-8") as f:
                data = json.load(f)
            for key, value in data.items():
                if isinstance(value, int) and value >= 0 and key not in self.rot_indices:
                    self.rot_indices[key] = value
        except (OSError, ValueError, AttributeError):
            pass

    def _persist(self):
        if self.suspend_persist:
            return
        try:
            data = {k: v for k, v in self.rot_indices.items() if isinstance(k, str)}
            tmp = self._path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
            os.replace(tmp, self._path())
        except OSError:
            logging.getLogger(__name__).error("Error interno: no se pudo guardar rot_positions.json", exc_info=True)

    @staticmethod
    def _lines(rot_path):
        with open(rot_path, "r", encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]

    def get_position(self, rot_path: str) -> int:
        """Posicion real (1 en adelante) de la proxima pista que sonara."""
        self._load()
        try:
            count = len(self._lines(rot_path))
        except (OSError, UnicodeError):
            count = 0
        idx = self.rot_indices.get(self._key(rot_path), 0)
        if count and idx >= count:
            idx = 0
        return idx + 1

    def set_position(self, rot_path: str, position: int):
        self._load()
        self.rot_indices[self._key(rot_path)] = max(1, int(position)) - 1
        self._persist()

    def reset(self, rot_path: str):
        self._load()
        self.rot_indices.pop(self._key(rot_path), None)
        self._persist()

    def get_next_track_from_rot(self, rot_path: str, position=0, random_order=False):
        # "position" se conserva por compatibilidad con eventos antiguos y se ignora:
        # la posicion real es la del archivo.
        if not os.path.exists(rot_path):
            return None
        try:
            self._load()
            lines = self._lines(rot_path)
            if not lines:
                return None
            key = self._key(rot_path)
            if random_order:
                idx = random.randrange(len(lines))
            else:
                idx = self.rot_indices.get(key, 0)
                if idx >= len(lines):
                    idx = 0
                self.rot_indices[key] = (idx + 1) % len(lines)
                self._persist()
            track_path = lines[idx]
            if not os.path.isabs(track_path):
                candidate = os.path.join(os.path.dirname(rot_path), track_path)
                if os.path.exists(candidate):
                    track_path = candidate
            return track_path
        except Exception as e:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            print(f"Error leyendo archivo .rot {rot_path}: {e}")
            return None


# -------------------------------------------------------------
# 7. BUS MEZCLADOR MAESTRO (GRABACIÓN + STREAMING SIN COLISIONES)
# -------------------------------------------------------------
class BroadcastMasterBus:
    @staticmethod
    def _toks_fade_gain(deadline, now, duration=5.0):
        if not deadline or duration <= 0:
            return 1.0
        return max(0.0, min(1.0, (deadline - now) / duration))

    def __init__(self, recorder, sample_rate=44100, block_size=1024):
        self.recorder = recorder
        self.sample_rate = sample_rate
        self.block_size = block_size
        self._lock = threading.Lock()
        self._sources = {}
        self._reserved_local_decks = set()
        self.remote_audio = RemoteAudioRouter()
        self.remote_send_queue = NativeBusQueue.open(block_size, 8) or queue.Queue(maxsize=8)
        self._remote_primed = set()
        self._remote_last_sample = {}
        self.remote_monitor_slots = set()
        self.pisador_source = None
        self.pisador_gain = 1.0
        self.pisador_duck = 1.0
        self.autointro_duck = AutoIntroDuck()
        # (bajada, subida) en ms de la locución actual; None = valores generales
        # de Ducking (Presentador).
        self.pisador_ramp_ms = (None, None)
        self.toks_fade_deadline = 0.0
        self.toks_fade_duration = 5.0
        self.toks_intro_source = None
        self.toks_music_sources = frozenset()
        self._dry = {}
        self._variants = {key: {} for key in ("none", "delay", "reverb")}
        self._outputs = {}
        self._temporary_output_mutes = dict.fromkeys(("principal", "master2", "monitor", "monitor2"), False)
        self._temporary_output_lock = threading.Lock()
        self._output_retry = {}
        self._output_stats = {
            name: {'underflow': 0, 'overflow': 0, 'driver': 0, 'queue_drops': 0}
            for name in audio_config.output_routes
        }
        self._audio_diagnostics = deque(maxlen=128)
        self.audio_diag = AudioDiagnostics(_log_dir)
        self._output_buffer_settings = {}
        self.vst_chain = VSTChain()
        self.vst_recording = VSTChain()
        self.vst_remote_server = VSTChain()
        self.remote_server_use_vst = False
        self.remote_server_use_procesor = False
        self.remote_server_use_agc = False
        self._procesor_engines = {}
        self._procesor_lock = threading.RLock()
        self._procesor_live_settings = None
        self._output_effect_hooks = {}
        self._agc_live_settings = None
        self._procesor_hook_cache = {}
        self._agc_engines = {}
        self._processor_master_override = None
        self._processor_master_cache = {"mtime": None, "value": True, "check_after": 0.0}
        self.vst_encoders = {}
        self.vst_outputs = {name: VSTChain() for name in audio_config.output_routes}
        self.vst_enabled = False
        self._stop_event = threading.Event()
        self._mix_clock = None
        self._physical_queues = {
            name: NativeBusQueue.open(block_size, 3) or queue.Queue(maxsize=3)
            for name in audio_config.output_routes
        }
        self._physical_queue_drops = {name: 0 for name in self._physical_queues}
        self._nbus = NativeBus.open(block_size, sample_rate, tuple(audio_config.output_routes)) if NativeBus is not None else None
        self._nremote = NativeRemoteMix.open(block_size, sample_rate) if NativeRemoteMix is not None else None
        self._nengine = NativeEngine.open(block_size, sample_rate) if NativeEngine is not None else None
        # Motor de ciclo C++ siempre activo (Ruben, 5 dic 2026). Sin interruptores:
        # si la biblioteca no carga, el aviso fuerte del arranque lo anuncia.
        self._ndriver = (NativeCycleDriver.open(block_size, sample_rate)
                         if NativeCycleDriver is not None else None)
        self._ndriver_sig = None
        self._ndriver_refs = {}        # (sid, capa) o ("rx", i) -> cola acoplada viva
        self._ndriver_graveyard = []   # colas desacopladas que el driver aun podria leer
        self._ndriver_out_attached = set()  # salidas que el driver alimenta solo
        self._ndriver_drain_queues = {}   # nombre de destino -> NativeBusQueue
        self._ndriver_drain_threads = {}  # nombre de destino -> hilo de drenaje
        self._ndriver_drain_encoders = {} # nombre de destino -> codificador
        self._npump = True    # bomba nativa siempre activa; el respaldo de emergencia es _npump_broken
        self._ndevice = True  # E/S nativa siempre activa
        self._output_pipes = {}       # nombre de salida -> NativePipe (None si fallo al crearlo)
        self._npump_broken = False    # un fallo de la bomba la apaga para la sesion
        self._native_missing = self._ndriver is None  # motor C++ no disponible: avisar fuerte al arrancar
        self._npumped_driver = None   # driver sobre el que corre la bomba
        self._npump_silence = {}      # ultimo estado de silencio por receptor (avisos)
        if self._ndriver is not None:
            logging.getLogger(__name__).info("Motor de ciclo C++ activo (experimental)")
        if self._nbus is not None:
            logging.getLogger(__name__).info("Bus de programa nativo (C++) activo")
        self._physical_threads = [threading.Thread(target=self._physical_output_loop, args=(name,), daemon=True) for name in self._physical_queues]
        for worker in self._physical_threads:
            worker.start()
        self._thread = threading.Thread(target=self._mix_loop, daemon=True)
        self._thread.start()

    def submit_audio(self, source_id, audio_chunk, source_sr=44100, dry=None, variants=None):
        if audio_chunk is None or not len(audio_chunk):
            return
        def convert(x):
            x = ensure_stereo_float32(x)
            if not len(x) or source_sr == self.sample_rate or source_sr <= 0 or self.sample_rate <= 0:
                return x
            return resample_stereo(x, source_sr, self.sample_rate)
        converted = {}
        def convert_once(value):
            key = id(value)
            if key not in converted:
                converted[key] = convert(value)
            return converted[key]
        wet = convert_once(audio_chunk)
        remote = source_id.startswith('remote:')
        entries = [(self._sources, wet)]
        if not remote:
            flat = convert_once(dry) if dry is not None else wet
            entries.append((self._dry, flat))
        if variants is not None:
            entries.extend((self._variants[key], convert_once(value)) for key, value in variants.items())
        nbus = getattr(self, "_nbus", None)
        if nbus is not None and not remote:
            try:
                nbus.submit("wet", source_id, wet)
                nbus.submit("dry", source_id, flat)
                for key, value in (variants or {}).items():
                    nbus.submit(key, source_id, convert_once(value))
            except Exception:
                logging.getLogger(__name__).exception("Bus nativo: error al recibir audio; vuelvo a Python")
                self._nbus = None
        with self._lock:
            reserved = getattr(self, '_reserved_local_decks', None)
            if reserved is not None:
                reserved.discard(source_id)
            for store, chunk in entries:
                buf = store.get(source_id)
                if buf is None:
                    if (os.environ.get('SRB_NATIVE_QUEUE', '1') if remote else os.environ.get('SRB_NATIVE_LOCAL_QUEUE', '1')) == '1':
                        try:
                            buf = NativeAudioQueue()
                        except (RuntimeError, AttributeError, MemoryError):
                            buf = AudioChunkBuffer()
                    else:
                        buf = AudioChunkBuffer()
                    store[source_id] = buf
                buf.append(chunk)
                limit = self.sample_rate // 2
                if remote:
                    try:
                        buffer_ms = int(getattr(self, "remote_audio").receivers[int(str(source_id).split(":", 1)[1]) - 1].buffer_ms)
                    except (IndexError, ValueError, AttributeError, TypeError):
                        buffer_ms = None
                    if buffer_ms is not None:
                        limit = max(limit + self.sample_rate // 10,
                                    self.sample_rate * normalize_remote_buffer_ms(buffer_ms) // 1000 + self.sample_rate * 35 // 100)
                    else:
                        limit += self.sample_rate // 10
                if remote and buf.frames > limit:
                    logging.getLogger(__name__).warning('Desbordamiento de buffer remoto %s', source_id)
                    self._remote_primed.discard(source_id)
                    self._remote_last_sample.pop(source_id, None)
                if isinstance(buf, NativeAudioQueue):
                    buf.trim(limit)
                else:
                    while buf.frames > limit and len(buf) > 1:
                        buf.popleft()

    def submit_remote_audio(self, index, audio_chunk, source_sr=48000, detect=True):
        if not 0 <= index < 10:
            raise IndexError("Recepción remota fuera de rango")
        if self.remote_audio.receivers[index].enabled:
            detector = getattr(self, "remote_tone_callbacks", {}).get(index)
            if detect and detector is not None:
                try:
                    detector(audio_chunk, source_sr)
                except Exception:
                    logging.getLogger(__name__).exception("Error en detector remoto")
            self.submit_audio(f"remote:{index+1}", audio_chunk, source_sr)

    def set_remote_receiver(self, index, enabled):
        self.remote_audio.set_receiver_enabled(index, enabled)
        if not enabled:
            self.clear_source(f"remote:{index+1}")

    def reserve_local_source(self, source_id):
        """Attach a silent, empty deck route before a music handoff.

        Discovering the second source at its first PCM restarts the native
        pump for that block. Reserve the queue early without inserting audio.
        """
        with self._lock:
            fresh = all(store.get(source_id) is None or store[source_id].frames == 0
                        for store in (self._sources, self._dry))
            for store in (self._sources, self._dry):
                if source_id in store:
                    continue
                try:
                    store[source_id] = NativeAudioQueue() if os.environ.get('SRB_NATIVE_LOCAL_QUEUE', '1')=='1' else AudioChunkBuffer()
                except (RuntimeError, AttributeError, MemoryError):
                    store[source_id] = AudioChunkBuffer()
            if fresh:
                self._reserved_local_decks.add(source_id)

    def arm_local_ingress(self, outgoing, incoming, offset_seconds):
        """Align the new source to an exact sample of the next outgoing block."""
        if getattr(self, '_ndriver', None) is None:
            return False
        with self._lock:
            pairs = [(store.get(outgoing), store.get(incoming)) for store in (self._sources,self._dry)]
            if any(not isinstance(q,NativeAudioQueue) for pair in pairs for q in pair):
                return False
            if any(entrant.frames for _,entrant in pairs):
                return False
            cursors = [reference.write_cursor() for reference,_ in pairs]
            if any(cursor is None for cursor in cursors):
                return False
            offset = round(offset_seconds * self.sample_rate)
            budget = max(0,offset) + self.sample_rate // 2
            return all(entrant.gate_after(reference,max(0,cursor+offset),budget)
                       for (reference,entrant),cursor in zip(pairs,cursors))

    def reset_timed_deck_source(self, source_id):
        with self._lock:
            if source_id in getattr(self,'_reserved_local_decks',()):
                return  # A newly reserved route has never contained playable PCM.
        self.clear_source(source_id)

    def source_buffer_frames(self, source_id):
        with self._lock:
            buf = self._sources.get(source_id)
            return buf.frames if buf is not None else 0

    def clear_source(self, source_id):
        if getattr(self, "_nbus", None) is not None:
            self._nbus.clear_source(source_id)
        with self._lock:
            reserved = getattr(self, '_reserved_local_decks', None)
            if reserved is not None:
                reserved.discard(source_id)
            self._remote_primed.discard(source_id)
            self._remote_last_sample.pop(source_id, None)
            for store in (self._sources, self._dry):
                queue = store.pop(source_id, None)
                if source_id.startswith(EFFECT_RETURN_PREFIX) and isinstance(queue, NativeAudioQueue):
                    # The running driver can still hold this queue after it leaves the store.
                    while len(queue):
                        queue.drop()
            for store in self._variants.values():
                store.pop(source_id, None)

    def _pop_remote_frames(self, sid, buf):
        available = buf.frames if isinstance(buf, (AudioChunkBuffer, NativeAudioQueue)) else sum(len(chunk) for chunk in buf)
        # Objetivo de arranque de la recepción remota compartida (100 ms por perfil).
        try:
            buffer_ms = int(getattr(self, "remote_audio").receivers[int(str(sid).split(":", 1)[1]) - 1].buffer_ms)
        except (IndexError, ValueError, AttributeError, TypeError):
            buffer_ms = None
        target = (self.sample_rate * normalize_remote_buffer_ms(buffer_ms) // 1000 if buffer_ms is not None
                  else self.block_size * 4 + self.sample_rate * 150 // 1000)
        status, count = remote_jitter_plan(available, target, self.block_size, sid in self._remote_primed)
        if status == 0:
            return None
        if status < 0:
            self._remote_primed.discard(sid)
            last = self._remote_last_sample.pop(sid, None)
            logging.getLogger(__name__).warning("Buffer remoto insuficiente %s: %s muestras", sid, available)
            diag = getattr(self, "audio_diag", None)
            if diag is not None:
                diag.add("receive_buffer_empty", sid, available, count)
            if last is None:
                return None
            out = np.zeros((self.block_size, 2), dtype=np.float32)
            n = min(self.block_size, max(1, self.sample_rate // 200))
            remote_fade(out, n, last)
            return out
        self._remote_primed.add(sid)
        if isinstance(buf, NativeAudioQueue):
            # Only reuse scratch storage when resampling creates an independent output.
            raw = buf.read_reusable(count) if count != self.block_size else buf.read(count)
        else:
            raw = np.empty((count, 2), dtype=np.float32)
            pos = 0
            while pos < count:
                head = buf[0]
                n = min(len(head), count - pos)
                raw[pos:pos+n] = head[:n]
                pos += n
                if n == len(head):
                    buf.popleft()
                else:
                    buf[0] = head[n:]
        if count != self.block_size:
            out = native_resample_stereo(raw, self.block_size)
            if out is None:
                positions = np.linspace(0, count - 1, self.block_size)
                out = np.column_stack([np.interp(positions, np.arange(count), raw[:, ch]) for ch in range(2)]).astype(np.float32)
        else:
            out = raw
        if sid not in self._remote_last_sample:
            n = min(len(out), max(1, self.sample_rate // 200))
            remote_fade(out, n)
        last = self._remote_last_sample.get(sid)
        if last is None:
            self._remote_last_sample[sid] = out[-1].copy()
        else:
            last[:] = out[-1]
        return out

    def _pop_frames(self, buf):
        if isinstance(buf, NativeAudioQueue):
            return buf.read(self.block_size)
        if buf and len(buf[0]) == self.block_size:
            return buf.popleft()
        out = np.zeros((self.block_size, 2), dtype=np.float32)
        pos = 0
        while buf and pos < len(out):
            head = buf[0]
            n = min(len(head), len(out) - pos)
            out[pos:pos+n] = head[:n]
            pos += n
            if n == len(head):
                buf.popleft()
            else:
                buf[0] = head[n:]
        return out

    def _queue_physical_output(self, name, mix):
        q = self._physical_queues[name]
        push_latest = getattr(q, "push_latest", None)
        if push_latest is not None:
            if push_latest(mix):
                self._physical_queue_drops[name] = self._physical_queue_drops.get(name, 0) + 1
                self._output_stats[name]['queue_drops'] += 1
            return
        try:
            q.put_nowait(mix)
        except queue.Full:
            # Prefer the newest programme block so a slow device does not
            # accumulate stale audio and increase its latency indefinitely.
            try:
                q.get_nowait()
                self._physical_queue_drops[name] = self._physical_queue_drops.get(name, 0) + 1
                self._output_stats.setdefault(name, {'underflow': 0, 'overflow': 0, 'driver': 0, 'queue_drops': 0})['queue_drops'] += 1
            except queue.Empty:
                pass
            try:
                q.put_nowait(mix)
            except queue.Full:
                self._physical_queue_drops[name] = self._physical_queue_drops.get(name, 0) + 1
                self._output_stats.setdefault(name, {'underflow': 0, 'overflow': 0, 'driver': 0, 'queue_drops': 0})['queue_drops'] += 1

    def _physical_output_loop(self, name):
        q = self._physical_queues[name]
        try:
            while not self._stop_event.is_set():
                if self._output_pipes.get(name):
                    # El hilo C++ reenvia los bloques de la cola de bus a la
                    # de reproduccion; aqui solo vigilamos la reconfiguracion.
                    try:
                        self._output(name, None)
                    except Exception:
                        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                    time.sleep(0.1)
                    continue
                try:
                    mix = q.get(timeout=0.1)
                except queue.Empty:
                    continue
                try:
                    self._output(name, mix)
                except Exception as exc:
                    logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                    print(f"Salida física {name}: {exc}")
        finally:
            pipe = self._output_pipes.pop(name, None)
            if pipe:
                try:
                    pipe.close()
                except Exception:
                    pass
            existing = self._outputs.pop(name, None)
            if existing:
                try:
                    existing[1].close()
                    if isinstance(existing[2], NativePlaybackQueue):
                        existing[2].update_stats(self._output_stats[name])
                except Exception:
                    logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                    pass

    def effective_remote_monitor_slots(self):
        # Solo el monitoreo manual (Shift+1..0). Los eventos del planificador
        # no monitorizan los receptores que lanzan (pedido de Ruben, dic 2026).
        return set(self.remote_monitor_slots)

    def _remote_monitor_uses_output(self, name):
        try:
            receivers = self.remote_audio.receivers
            for index in tuple(self.effective_remote_monitor_slots()):
                receiver = receivers[index]
                if receiver.enabled and name in receiver.monitor_destinations:
                    return True
        except Exception:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
        return False

    def _procesor_store(self):
        return os.path.join(DATA_DIR, "procesor-preescucha.json")

    def _processor_ceiling_store(self):
        return os.path.join(DATA_DIR, "procesor-techo.json")

    def _procesor_live_snapshot(self):
        return self._procesor_live_settings

    def _procesor_engine(self, key):
        # Only the processing path may change a native instance. It holds the
        # lock through lookup, reconfiguration, processing and replacement.
        from pathlib import Path
        from processor_preview import read_output_settings
        from processor_preview_engine import BlockProcessor
        import native_mixer
        now = time.monotonic()
        entry = self._procesor_engines.get(key)
        live = self._procesor_live_snapshot()
        if entry is not None and entry["rate"] == self.sample_rate:
            if live is not None:
                if entry["live"] is not live:
                    entry["engine"].update_settings(live)
                    entry["live"] = live
                return entry["engine"]
            if now < entry["check_after"]:
                return entry["engine"]
        if live is None:
            paths = (Path(self._procesor_store()), Path(self._processor_ceiling_store()))
            def mtime(path):
                try:
                    return path.stat().st_mtime_ns
                except FileNotFoundError:
                    return None
            versions = tuple(map(mtime, paths))
            if entry is not None and entry["rate"] == self.sample_rate and entry["mtime"] == versions:
                entry["check_after"] = now + 1.0
                return entry["engine"]
            settings = read_output_settings(*paths)
        else:
            versions, settings = None, live
        lib = native_mixer._lib
        if getattr(lib, "srb_mb_create", None) is None:
            raise RuntimeError("La biblioteca nativa no incluye Servicios de Radio Procesor")
        engine = BlockProcessor(lib, self.sample_rate, settings)
        if entry is not None:
            entry["engine"].close()
        self._procesor_engines[key] = {"engine": engine, "live": live, "mtime": versions,
                                       "rate": self.sample_rate, "check_after": now + 1.0}
        return engine

    def _procesor_apply(self, key, block):
        try:
            with self._procesor_lock:
                if not self._processor_master_enabled():
                    return block
                return np.ascontiguousarray(self._procesor_engine(key).process(block), dtype=np.float32)
        except Exception:
            logging.getLogger(__name__).exception("Servicios de Radio Procesor: salida sin procesar")
            return block

    def _procesor_hook(self, key):
        fn = self._procesor_hook_cache.get(key)
        if fn is None:
            def fn(block, key=key):
                return self._procesor_apply(key, block)
            self._procesor_hook_cache[key] = fn
        return fn

    def _processor_master_store(self):
        return os.path.join(DATA_DIR, "procesor-activo.json")

    def _processor_master_enabled(self):
        if self._processor_master_override is not None:
            return self._processor_master_override
        now = time.monotonic()
        cache = self._processor_master_cache
        if now < cache["check_after"]:
            return cache["value"]
        try:
            mtime = os.path.getmtime(self._processor_master_store())
        except OSError:
            mtime = None
        if mtime != cache["mtime"]:
            value = True
            if mtime is not None:
                try:
                    with open(self._processor_master_store(), encoding="utf-8") as handle:
                        value = bool(json.load(handle).get("enabled", True))
                except (OSError, ValueError):
                    value = True
            cache["mtime"] = mtime
            cache["value"] = value
        cache["check_after"] = now + 1.0
        return cache["value"]

    def _processor_set_master(self, enabled):
        enabled = bool(enabled)
        self._processor_master_override = enabled
        try:
            with open(self._processor_master_store(), "w", encoding="utf-8") as handle:
                json.dump({"enabled": enabled}, handle)
        except OSError:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)

    def _procesor_live_update(self, settings):
        # Publish a new snapshot from the UI; do not touch a DSP instance here.
        self._procesor_live_settings = dict(settings, bands=tuple(settings["bands"]))

    def _physical_effect_hook(self, name, vst_hook, procesor_on, agc_on):
        return self._destination_effect_hook("output:" + name, vst_hook, procesor_on, agc_on, clip_vst=True)

    def _destination_effect_hook(self, key, vst_hook, procesor_on, agc_on, *, clip_vst=False):
        if not agc_on:
            return self._procesor_hook(key) if procesor_on else vst_hook
        # Cache one chain per output, so an unchanged route does not re-open the
        # native cycle (its remote jitter buffers and fades must stay intact).
        config = (vst_hook, bool(procesor_on), bool(clip_vst))
        cached = self._output_effect_hooks.get(key)
        if cached is None or cached[0] != config:
            def process(block):
                if vst_hook is not None:
                    block = vst_hook(block)
                    if clip_vst:
                        block = clip_audio(block)
                block = self._agc_apply(key, block)
                return self._procesor_apply(key, block) if procesor_on else block
            cached = (config, process)
            self._output_effect_hooks[key] = cached
        return cached[1]

    def _agc_store(self):
        return os.path.join(DATA_DIR, "agc.json")

    def _agc_engine(self, key):
        from agc import AgcProcessor, read_agc_settings
        now = time.monotonic()
        live = self._agc_live_settings
        entry = self._agc_engines.get(key)
        if entry is not None and entry["rate"] == self.sample_rate:
            if live is not None:
                if entry["live"] is not live:
                    entry["engine"].update_settings(live)
                    entry["live"] = live
                return entry["engine"] if live["enabled"] else None
            if now < entry["check_after"]:
                return entry["engine"] if entry["enabled"] else None
        settings = live if live is not None else read_agc_settings(self._agc_store())
        if entry is None or entry["rate"] != self.sample_rate:
            engine = AgcProcessor(self.sample_rate, settings)
        else:
            engine = entry["engine"]
            engine.update_settings(settings)
        self._agc_engines[key] = {"engine": engine, "enabled": settings["enabled"], "live": live,
                                  "rate": self.sample_rate, "check_after": now + 1.0}
        return engine if settings["enabled"] else None

    def _agc_apply(self, key, block):
        try:
            engine = self._agc_engine(key)
            if engine is None:
                return block
            return np.ascontiguousarray(engine.process(block), dtype=np.float32)
        except Exception:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            return block

    def _agc_live_update(self, settings):
        from agc import AGC_START, read_agc_settings
        try:
            current = self._agc_live_settings or read_agc_settings(self._agc_store())
        except (OSError, ValueError):
            current = AGC_START
        self._agc_live_settings = dict(current, **settings)

    def _agc_save(self, settings):
        from agc import AGC_LEGACY_FIELDS, AGC_START, LEGACY_TARGET_MAX, read_agc_settings, response_path
        from PySide6.QtCore import QIODevice, QSaveFile
        store = self._agc_store()
        try:
            current = read_agc_settings(store)
        except (OSError, ValueError):
            current = AGC_START
        updated = dict(current, **settings)
        def save_at(path, data):
            payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            stream = QSaveFile(str(path))
            return (stream.open(QIODevice.OpenModeFlag.WriteOnly)
                    and stream.write(payload) == len(payload) and stream.commit())
        legacy = {key: updated[key] for key in sorted(AGC_LEGACY_FIELDS)}
        legacy['target_db'] = min(legacy['target_db'], LEGACY_TARGET_MAX)
        if not save_at(store, legacy):
            return False
        if {'target_db', 'response_seconds'} & settings.keys():
            options = {'response_seconds': updated['response_seconds']}
            if updated['target_db'] > LEGACY_TARGET_MAX:
                options['target_db'] = updated['target_db']
            if not save_at(response_path(store), options):
                return False
        self._agc_live_update(settings)
        return True

    def toggle_temporary_output_mute(self, name):
        with self._temporary_output_lock:
            muted = not self._temporary_output_mutes[name]
            self._temporary_output_mutes[name] = muted
            output = self._outputs.get(name)
            if name != "monitor" and output and isinstance(output[2], NativePlaybackQueue):
                output[2].set_muted(muted)
            return muted

    def _physical_programme_gain(self, name):
        # Ctrl+M gates the Monitor 1 programme mix, before adding the receiver's
        # independent monitor return. The other shortcuts retain their own gates.
        if name == "monitor" and getattr(self, "_temporary_output_mutes", {}).get(name, False):
            return 0.0
        return audio_config.output_volumes[name] / 100.0

    def _finish_physical_mix(self, name, output, remote_monitor, mic_muted):
        gain_clip_inplace(output, 0.0 if mic_muted else self._physical_programme_gain(name))
        # The receiver has its own volume. Only the existing microphone mute
        # closes that separate path; the general Monitor 1 mute does not.
        if remote_monitor is not None and not mic_muted:
            if not native_mix_add(output, remote_monitor, 1.0):
                output += remote_monitor

    def _output(self, name, mix):
        device = audio_config.output_device(name)
        if device == -2 and name in audio_config.output_routes and (mix is not None or self._remote_monitor_uses_output(name)):
            # Una salida desactivada en general sigue abierta mientras un monitor remoto la usa:
            # con la cola nativa el bucle llama con mix=None y antes la cerraba cada 0,1 s.
            device = getattr(audio_config, name + '_device_id', -2)
        existing = self._outputs.get(name)
        buffer_ms = audio_config.audio_buffer_ms
        if existing and (existing[0] != device or device == -2 or self._output_buffer_settings.get(name) != buffer_ms):
            pipe = self._output_pipes.pop(name, None)
            if pipe:
                try:
                    pipe.close()  # antes de soltar la cola de reproduccion
                except Exception:
                    pass
            try:
                existing[1].close()
                if isinstance(existing[2], NativePlaybackQueue):
                    existing[2].update_stats(self._output_stats[name])
            except Exception:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                pass
            self._outputs.pop(name, None)
            existing = None
        if device == -2:
            return
        if existing is None:
            if time.monotonic() < self._output_retry.get((name, device), 0):
                return
            reserve_ms = max(25, buffer_ms)
            reserve_blocks = max(2, int(np.ceil(reserve_ms * self.sample_rate / (1000 * self.block_size))))
            capacity = reserve_blocks * 2 + 4
            try:
                q = NativePlaybackQueue(capacity)
                if name in ("principal", "master2", "monitor2"):
                    q.set_muted(getattr(self, "_temporary_output_mutes", {}).get(name, False))
            except (RuntimeError, MemoryError, AttributeError):
                q = queue.Queue(maxsize=capacity)
            stats = self._output_stats.setdefault(
                name, {'underflow': 0, 'overflow': 0, 'driver': 0, 'queue_drops': 0}
            )
            self._output_buffer_settings[name] = buffer_ms
            for _ in range(reserve_blocks):
                q.put_nowait(np.zeros((self.block_size, 2), dtype=np.float32))
            pending = np.empty((0, 2), dtype=np.float32)
            pending_pos = 0
            diag = getattr(self, "audio_diag", None)
            def callback(outdata, frames, time_info, status):
                nonlocal pending, pending_pos
                if status.output_underflow:
                    stats['driver'] += 1
                    if diag is not None:
                        diag.add('playback_driver_underflow', name, 0, frames)
                pos = 0
                while pos < frames:
                    if pending_pos >= len(pending):
                        try:
                            pending = q.get_nowait()
                            pending_pos = 0
                        except queue.Empty:
                            stats['underflow'] += 1
                            if diag is not None:
                                diag.add('playback_queue_empty', name, pos, frames)
                            outdata[pos:].fill(0)
                            break
                    n = min(frames-pos, len(pending)-pending_pos)
                    outdata[pos:pos+n] = pending[pending_pos:pending_pos+n]
                    pending_pos += n
                    pos += n
                if name != "monitor" and getattr(self, "_temporary_output_mutes", {}).get(name, False):
                    outdata.fill(0)
            def native_callback(outdata, frames, time_info, status):
                if status.output_underflow:
                    stats['driver'] += 1
                    if diag is not None:
                        diag.add('playback_driver_underflow', name, 0, frames)
                q.render(outdata)

            stream = None
            try:
                selected = None if device < 0 else device
                info = sd.query_devices(selected, "output")
                host = sd.query_hostapis(info["hostapi"])["name"]
                extra = sd.WasapiSettings(exclusive=False, auto_convert=True) if sys.platform == "win32" and "WASAPI" in host.upper() else None
                options = dict(
                    device=selected, samplerate=self.sample_rate, channels=2, dtype="float32",
                    blocksize=0 if extra is not None else self.block_size, extra_settings=extra,
                    latency=max(0.02, float(info["default_low_output_latency"])) if extra is not None else "low",
                )
                native_queue = isinstance(q, NativePlaybackQueue)
                if native_queue and sys.platform == "win32":
                    stream = _native_queue_stream("output", q, options)
                    if stream is None:
                        stream = q.open_portaudio_stream(sd, **options)
                if stream is None:
                    stream = sd.OutputStream(callback=native_callback if native_queue else callback, **options)
                stream.start()
                existing = (device, stream, q)
                if native_queue and name in ("principal", "master2", "monitor2") and hasattr(self, "_temporary_output_lock"):
                    with self._temporary_output_lock:
                        self._outputs[name] = existing
                        q.set_muted(self._temporary_output_mutes[name])
                else:
                    self._outputs[name] = existing
            except Exception as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                        pass
                self._output_retry[(name, device)] = time.monotonic() + 5
                print(f"Salida {name}: {exc}")
                return
        if isinstance(existing[2], NativePlaybackQueue):
            existing[2].update_stats(self._output_stats[name])
            diag = getattr(self, 'audio_diag', None)
            if diag is not None and time.monotonic() >= getattr(existing[2], 'diag_after', 0):
                playback = existing[2]
                playback.diag_after = time.monotonic() + .2
                events, lost = native_drain(playback.lib, 'srb_portaudio_output_take_diag', playback.handle)
                for event in events:
                    diag.add('playback_queue_empty' if event.kind == 1 else 'playback_driver_underflow',
                             name, event.first, event.second, epoch_us=event.epoch_us)
                if lost:
                    diag.add('diagnostic_records_dropped', name, lost)
        if mix is not None:
            try:
                existing[2].put_nowait(mix)
            except queue.Full:
                self._output_stats[name]['overflow'] += 1
        pipe = self._output_pipes.get(name)
        if pipe:
            self._output_stats[name]['overflow'] += pipe.take_overflow()
        elif (self._ndevice and name not in self._output_pipes
                and isinstance(self._physical_queues.get(name), NativeBusQueue)
                and isinstance(existing[2], NativePlaybackQueue)):
            # El bloque actual ya se empujo arriba: el pipe solo toma los
            # siguientes, asi se conserva el orden.
            try:
                self._output_pipes[name] = NativePipe(self._physical_queues[name], existing[2])
            except Exception:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                self._output_pipes[name] = None  # seguir con el bucle Python

    @staticmethod
    def _duck_ramp(current, target, down_ms, up_ms, frames, rate, floor=0.0):
        return duck_ramp(current, target, down_ms, up_ms, frames, rate, floor)

    def _pisador_ramp_step(self, target, now=None):
        """Rampa lineal del pad del pisador hacia el objetivo, en el tiempo y
        configurable (Ducking: Presentador, bajada/subida). Si el objetivo
        cambia a mitad de rampa, la nueva empieza desde el valor actual."""
        now = time.monotonic() if now is None else now
        if target != getattr(self, "_pisador_ramp_target", None):
            self._pisador_ramp_target = target
            self._pisador_ramp_from = self.pisador_duck
            self._pisador_ramp_start = now
        custom = getattr(self, "pisador_ramp_ms", (None, None))
        down_ms = custom[0] if custom and custom[0] is not None else audio_config.ducking_presenter_down_ms
        up_ms = custom[1] if custom and custom[1] is not None else audio_config.ducking_presenter_up_ms
        ramp_ms = down_ms if target < self._pisador_ramp_from else up_ms
        if ramp_ms <= 0:
            self.pisador_duck = target
        else:
            t = (now - self._pisador_ramp_start) * 1000.0 / ramp_ms
            self.pisador_duck = target if t >= 1.0 else self._pisador_ramp_from + (target - self._pisador_ramp_from) * t
        return self.pisador_duck

    def _programme_voice_pad(self):
        duck = getattr(self, "autointro_duck", None)
        return min(self.pisador_duck, duck.gain) if duck is not None else self.pisador_duck

    def _ducking_envelope(self, dry):
        cfg = audio_config
        now = time.monotonic()
        voice = False
        if cfg.ducking_voice_enabled:
            threshold = 10.0 ** (cfg.ducking_voice_threshold_db / 20.0)
            for sid in cfg.ducking_voice_sources:
                kind, index = sid.split("_")
                block = dry.get(sid)
                if block is not None and getattr(cfg, f"{kind}{index}_active", False):
                    # RMS of the dry input, before effects; never gate the input.
                    if voice_rms(block) >= threshold:
                        voice = True
                        break
        native = duck_control(
            self.block_size, self.sample_rate,
            (getattr(self, "manual_duck_gain", 1.0), getattr(self, "auto_duck_gain", 1.0),
             getattr(self, "_duck_voice_until", 0.0)),
            now, cfg.ducking_voice_enabled, voice, cfg.ducking_voice_hold_ms,
            cfg.ducking_attenuation_pct / 100.0, getattr(self, "manual_ducking", False),
            (cfg.ducking_manual_down_ms, cfg.ducking_manual_up_ms),
            cfg.ducking_voice_pct / 100.0, (cfg.ducking_voice_down_ms, cfg.ducking_voice_up_ms),
        )
        if native is not None:
            gain, self.manual_duck_gain, self.auto_duck_gain, self._duck_voice_until = native
            return gain
        if cfg.ducking_voice_enabled:
            if voice:
                self._duck_voice_until = now + cfg.ducking_voice_hold_ms / 1000.0
        else:
            self._duck_voice_until = 0.0
        auto_active = cfg.ducking_voice_enabled and (voice or now < getattr(self, "_duck_voice_until", 0.0))
        manual_target = cfg.ducking_attenuation_pct / 100.0 if getattr(self, "manual_ducking", False) else 1.0
        auto_target = cfg.ducking_voice_pct / 100.0 if auto_active else 1.0
        manual_start, self.manual_duck_gain = self._duck_ramp(getattr(self, "manual_duck_gain", 1.0), manual_target, cfg.ducking_manual_down_ms, cfg.ducking_manual_up_ms, self.block_size, self.sample_rate, cfg.ducking_attenuation_pct / 100.0)
        auto_start, self.auto_duck_gain = self._duck_ramp(getattr(self, "auto_duck_gain", 1.0), auto_target, cfg.ducking_voice_down_ms, cfg.ducking_voice_up_ms, self.block_size, self.sample_rate, cfg.ducking_voice_pct / 100.0)
        if manual_start == self.manual_duck_gain and auto_start == self.auto_duck_gain:
            return min(self.manual_duck_gain, self.auto_duck_gain)
        native = duck_envelope(self.block_size, manual_start, self.manual_duck_gain, auto_start, self.auto_duck_gain)
        if native is not None:
            return native
        return np.minimum(np.linspace(manual_start, self.manual_duck_gain, self.block_size, dtype=np.float32), np.linspace(auto_start, self.auto_duck_gain, self.block_size, dtype=np.float32))[:, None]

    def _native_cycle_setup(self):
        """(Re)construye el motor de ciclo si cambio la configuracion de destinos.
        Devuelve (encoder_routes, encoders_conectados). Reconstruir reinicia el
        jitter y los fundidos remotos del driver: solo pasa al cambiar la config."""
        drv = self._ndriver
        procesor_aplica = _procesor_aplica if "_procesor_aplica" in globals() else (
            # Las pruebas ejecutan este método aislado del módulo: regla local idéntica.
            lambda vst_marcado, procesor_marcado: bool(procesor_marcado) and not bool(vst_marcado))
        physical_gain = getattr(self, "_physical_programme_gain", None) or (
            lambda n: audio_config.output_volumes[n] / 100.0)
        encoder_routes = {f'{kind}_{i}': getattr(audio_config, f'{kind}{i}_send_encoder', True)
                          for kind in ('mic', 'line') for i in range(1, INPUT_COUNT + 1)}
        encoders = [enc for enc in encoder_manager.encoders if enc.is_connected]
        master_hook = self.vst_chain.process if self.vst_enabled else None
        rec_vst = bool(getattr(self.recorder, "processed", True) and getattr(self.recorder, "use_vst", False))
        rec_procesor = procesor_aplica(rec_vst, getattr(self.recorder, "use_procesor", False))
        rec_processed = bool(getattr(self.recorder, "processed", True) or rec_procesor)
        record_hook = (self.vst_recording.process
                       if (self.recorder and rec_vst
                           and self.vst_enabled and self.vst_recording.has_active()) else None)
        if getattr(self.recorder, "use_agc", False):
            record_hook = self._destination_effect_hook("recording", record_hook, rec_procesor, True)
        elif rec_procesor:
            record_hook = self._procesor_hook("recording")
        want_dry = any(not (enc.processed or getattr(enc, "procesor", False)) for enc in encoders)
        sig = [("enc_routes", tuple(sorted(encoder_routes.items()))),
               ("hooks", master_hook, record_hook), ("dry", want_dry), ("rec_processed", rec_processed)]
        enc_conf = []
        for enc in encoders:
            vst_on = enc.processed and self.vst_enabled and not getattr(enc, "procesor", False)
            chain = self.vst_encoders.get(enc.id) if vst_on else None
            hook = chain.process if chain is not None else (
                self.vst_chain.process if vst_on else None)
            mode = 0 if chain is not None else 1
            procesor_on = procesor_aplica(enc.processed, getattr(enc, "procesor", False))
            agc_on = getattr(enc, "agc", False)
            name = f"encoder:{enc.id}"
            post_hook = None
            if mode == 1 and (agc_on or procesor_on):
                # Keep the existing master VST on the local base only. The
                # destination's AGC/Procesor needs the automatic remote too.
                post_hook = self._destination_effect_hook(name, None, procesor_on, agc_on)
            elif agc_on or procesor_on:
                hook = self._destination_effect_hook(name, hook, procesor_on, agc_on, clip_vst=chain is not None)
            enc_conf.append((name, enc.processed or procesor_on, mode, hook, post_hook))
            sig.append(("enc", enc.id, enc.processed, procesor_on, mode, hook, post_hook))
        out_conf = []
        for name in audio_config.output_routes:
            device = audio_config.output_device(name)
            effects = audio_config.output_effects[name]
            processed = audio_config.output_processed[name]
            key = ("both" if effects["delay"] and effects["reverb"] else "delay" if effects["delay"]
                   else "reverb" if effects["reverb"] else "none")
            vmode = 1 if not processed else (0 if key == "both" else {"delay": 2, "reverb": 3, "none": 4}[key])
            hook = (self.vst_outputs[name].process
                    if (self.vst_enabled and effects.get("vst", False) and device != -2) else None)
            if device != -2:
                proc = procesor_aplica(effects.get("vst", False), effects.get("procesor", False))
                if effects.get("agc", False):
                    hook = self._physical_effect_hook(name, hook, proc, True)
                elif proc:
                    hook = self._procesor_hook("output:" + name)
            routes = routes_for_output(audio_config, name)
            out_conf.append((name, physical_gain(name),
                             audio_config.mute_on_mic.get(name, False),
                             name.startswith("monitor"), vmode, device == -2, routes, hook))
            # Volumen (out_conf[-1][1]) y silenciar-con-micro (out_conf[-1][2])
            # NO entran en la firma: se aplican en caliente con set_dest_level;
            # reconstruir el driver por un cambio de volumen cortaba el audio.
            sig.append(("out", name, out_conf[-1][3],
                        vmode, device == -2, tuple(sorted(routes.items())), hook))
        sig = tuple(sig)
        if sig == self._ndriver_sig:
            for name, volume, mute, *_rest in out_conf:
                self._ndriver.set_dest_level(name, volume, mute)
            return encoder_routes, encoders
        fresh = NativeCycleDriver.open(self.block_size, self.sample_rate)
        if fresh is None:
            raise RuntimeError("no se pudo abrir el motor de ciclo C++")
        fresh.add_dest("master", KIND_MASTER, routes=encoder_routes)
        if master_hook is not None:
            fresh.set_hook("master", master_hook)
        if want_dry:
            fresh.add_dest("dry_mix", KIND_MASTER, variant=1, routes=encoder_routes)
        fresh.add_dest("recording", KIND_RECORD, variant=0 if rec_processed else 1)
        if record_hook is not None:
            fresh.set_hook("recording", record_hook)
        for name, processed, mode, hook, post_hook in enc_conf:
            fresh.add_dest(name, KIND_ENCODER, variant=0 if processed else 1,
                           routes=encoder_routes, encoder_mode=mode)
            if hook is not None:
                fresh.set_hook(name, hook)
            if post_hook is not None:
                fresh.set_encoder_post_hook(name, post_hook)
        for name, volume, mute, preview, vmode, minus2, routes, hook in out_conf:
            fresh.add_dest(name, KIND_PHYSICAL, volume=volume, mute_on_mic=mute,
                           preview=preview, variant=vmode, minus2=minus2, routes=routes)
            if hook is not None:
                fresh.set_hook(name, hook)
        old = self._ndriver
        if old is not None:
            # Las colas pertenecen a Python. La bomba puede estar leyéndolas
            # mientras close espera a su hilo. No soltar sus últimas referencias
            # (incluidas las retiradas de los mapas al parar un deck) antes.
            old.close()
            if getattr(self, "_npumped_driver", None) is old:
                self._npumped_driver = None
        self._ndriver, self._ndriver_sig = fresh, sig
        self._ndriver_refs = {}
        self._ndriver_graveyard = []
        self._ndriver_out_attached = set()
        # Salidas fisicas con cola nativa: el driver las alimenta el mismo.
        for name in audio_config.output_routes:
            q = self._physical_queues.get(name)
            if name in fresh._dests and q is not None and getattr(q, "handle", None) is not None:
                try:
                    fresh.attach_output(name, q)
                    self._ndriver_out_attached.add(name)
                except (TypeError, ValueError):
                    pass
        # Grabacion y codificadores con cola nativa: el driver los alimenta y
        # un hilo de drenaje escribe/envia fuera del hilo de mezcla.
        drain_targets = {}
        if self.recorder is not None:
            drain_targets["recording"] = None
        for enc in encoders:
            drain_targets[f"encoder:{enc.id}"] = enc
        for name, enc in drain_targets.items():
            if name not in fresh._dests:
                continue
            q = self._ndriver_drain_queues.get(name)
            if q is None:
                q = NativeBusQueue.open(self.block_size, 8)
                if q is None:
                    continue  # sin cola nativa: el hilo de mezcla alimenta como antes
                self._ndriver_drain_queues[name] = q
            if enc is None:
                target, args = self._recording_drain_loop, (q,)
            else:
                self._ndriver_drain_encoders[name] = enc
                target, args = self._encoder_drain_loop, (q, name)
            worker = self._ndriver_drain_threads.get(name)
            if worker is None or not worker.is_alive():
                worker = threading.Thread(target=target, args=args, daemon=True)
                self._ndriver_drain_threads[name] = worker
                worker.start()
            try:
                fresh.attach_output(name, q)
                self._ndriver_out_attached.add(name)
            except (TypeError, ValueError):
                pass
        # La mezcla del servidor, directa a la cola de envio (modo bomba).
        if self._npump and isinstance(self.remote_send_queue, NativeBusQueue):
            try:
                fresh.attach_server(self.remote_send_queue)
            except (TypeError, ValueError, AttributeError):
                pass
        if hasattr(fresh, "duck_set_state"):
            # Con bomba, el duck vive en la epoca del reloj de la bomba: no
            # sembrar la retencion de voz (vendria de otra epoca).
            fresh.duck_set_state(getattr(self, "manual_duck_gain", 1.0),
                                 getattr(self, "auto_duck_gain", 1.0),
                                 0.0 if self._npump else getattr(self, "_duck_voice_until", 0.0))
        logging.getLogger(__name__).info("Motor de ciclo C++: configuracion aplicada")
        return encoder_routes, encoders

    def _recording_drain_loop(self, q):
        """Hilo de drenaje de la grabacion: escribe los bloques que el driver
        empuja a la cola, fuera del hilo de mezcla."""
        while not self._stop_event.is_set():
            try:
                block = q.get(timeout=0.1)
            except queue.Empty:
                continue
            rec = self.recorder
            if rec is None:
                continue
            try:
                rec.write_audio(block)
            except Exception:
                logging.getLogger(__name__).exception("Drenaje de grabación: error")

    def _encoder_drain_loop(self, q, name):
        """Hilo de drenaje de un codificador: envia los bloques que el driver
        empuja a su cola, fuera del hilo de mezcla."""
        while not self._stop_event.is_set():
            try:
                block = q.get(timeout=0.1)
            except queue.Empty:
                continue
            enc = self._ndriver_drain_encoders.get(name)
            if enc is None:
                continue
            try:
                enc.send_audio(block)
            except Exception:
                logging.getLogger(__name__).exception("Drenaje de codificador: error")

    def _native_duck_config(self):
        """Manda la config del duck al driver (H11d): el C++ calcula la envolvente
        con los bloques dry de este ciclo, como _ducking_envelope pero sin Python.
        Marca las fuentes de voz con su bandera activa."""
        cfg = audio_config
        drv = self._ndriver
        drv.duck_config(bool(cfg.ducking_voice_enabled),
                        float(10.0 ** (cfg.ducking_voice_threshold_db / 20.0)),
                        float(cfg.ducking_voice_hold_ms),
                        cfg.ducking_attenuation_pct / 100.0,
                        bool(getattr(self, "manual_ducking", False)),
                        (float(cfg.ducking_manual_down_ms), float(cfg.ducking_manual_up_ms)),
                        cfg.ducking_voice_pct / 100.0,
                        (float(cfg.ducking_voice_down_ms), float(cfg.ducking_voice_up_ms)),
                        time.monotonic())
        for sid in cfg.ducking_voice_sources:
            try:
                kind, index = sid.split("_")
            except ValueError:
                continue
            drv.duck_voice(sid, bool(getattr(cfg, f"{kind}{index}_active", False)))

    def _native_pump_off(self):
        """Para la bomba (cambio de condiciones o fallo) y deja el camino directo."""
        drv = self._npumped_driver
        self._npumped_driver = None
        if drv is not None:
            if getattr(drv, "_server_hook_on", False):
                try:
                    drv.set_server_hook(None)
                except Exception:
                    pass
                drv._server_hook_on = False
                drv._server_hook_fn = None
            try:
                drv.pump_stop()
            except Exception:
                pass
        self._duck_voice_until = 0.0  # la epoca de la bomba no sirve fuera
        self._npump_silence = {}

    def _vst_server_chain(self, block):
        """Cadena VST del envío al servidor como gancho del motor nativo (bomba)."""
        return clip_audio(self.vst_remote_server.process(block))

    def _server_send_effect_hook(self):
        vst_on = (getattr(self, "remote_server_use_vst", False) and self.vst_enabled
                  and self.vst_remote_server.has_active())
        return self._destination_effect_hook(
            "server", self._vst_server_chain if vst_on else None,
            getattr(self, "remote_server_use_procesor", False),
            getattr(self, "remote_server_use_agc", False))

    def _process_server_send(self, block):
        effect = self._server_send_effect_hook()
        return effect(block) if effect is not None else block

    def _native_pump_sync(self, wet, dry, variants, remote_raw, duck_sources,
                          toks_gain, previous_gain):
        """Modo bomba (H12): el driver corre solo con su reloj; Python solo
        sincroniza config, alimenta los buffers de reserva y mantiene avisos."""
        self._native_cycle_setup()
        drv = self._ndriver
        # VST del envío al servidor: con la bomba en marcha lo aplica el propio
        # motor C++ como gancho; sin VST activo se retira para no pagar el salto
        # a Python por bloque. Si un gancho falló en caliente, fuera de la bomba.
        server_chain = self._server_send_effect_hook()
        if server_chain != getattr(drv, "_server_hook_fn", None):
            drv.set_server_hook(server_chain)
            drv._server_hook_fn = server_chain
            drv._server_hook_on = server_chain is not None
        if drv._hook_failed:
            raise RuntimeError("un gancho VST falló durante la bomba nativa")
        self._native_cycle_feed(drv, wet, dry, variants, remote_raw, duck_sources)
        self._native_duck_config()
        event_deck = getattr(self, "scheduled_event_deck", None)
        event_active = bool(event_deck and event_deck[0].is_playing
                            and event_deck[0]._play_token == event_deck[1])
        event_source = event_deck[0].source_id if event_active else None
        tok_excl = getattr(self, "hourly_tok_exclusive", None)
        tok_excl_active = bool(tok_excl and tok_excl[0].is_playing
                               and tok_excl[0]._play_token == tok_excl[1])
        mic_open_now = any(getattr(audio_config, f"mic{i}_active", False)
                           for i in range(1, INPUT_COUNT + 1))
        automatic = {name for name in audio_config.output_routes
                     if audio_config.output_device(name) != -2}
        automatic.update(f"encoder:{enc.id}" for enc in encoder_manager.encoders if enc.is_connected)
        if self.recorder and self.recorder.is_recording:
            automatic.add("recording")
        automatic = [n for n in automatic if n in drv._dests]
        transitions = getattr(self, "remote_event_envelopes", {})
        drv.set_params(tok_active=tok_excl_active, event_active=event_active,
                       event_source=event_source, mic_open=mic_open_now,
                       pisador_duck=self._programme_voice_pad(), previous_gain=previous_gain,
                       toks_gain=toks_gain, auto_mask=drv.mask_of(automatic),
                       transitions={**transitions, "now": time.monotonic()},
                       slot_order=tuple(self.effective_remote_monitor_slots()))
        if toks_gain < 0.999:
            if not getattr(self, "_toks_gain_sent_log", False):
                self._toks_gain_sent_log = True
                logging.getLogger("programme").warning("Toks diag: ganancia de fundido %.3f enviada al motor C++", toks_gain)
        elif getattr(self, "_toks_gain_sent_log", False):
            self._toks_gain_sent_log = False
        # Diagnóstico del pisador: confirma en el log que el duck calculado
        # llega al motor C++ (una línea por bajada, no una por ciclo).
        if self.pisador_duck < 0.999:
            if not getattr(self, "_pisador_duck_sent", False):
                self._pisador_duck_sent = True
                logging.getLogger("programme").warning("Pisador: duck al %d%% enviado al motor C++ por la bomba", round(self.pisador_duck * 100))
        elif getattr(self, "_pisador_duck_sent", False):
            self._pisador_duck_sent = False
        if drv is not self._npumped_driver:
            drv.pump_stop()  # por si acaso quedo algo
            if not drv.pump_start():
                raise RuntimeError("no se pudo arrancar la bomba nativa")
            self._npumped_driver = drv
            logging.getLogger("programme").warning("Bomba nativa C++: en marcha")
        elif not drv.pump_running():
            raise RuntimeError("la bomba nativa se detuvo")
        # Sincroniza la rampa del duck por si toca el camino directo o Python.
        try:
            self.manual_duck_gain, self.auto_duck_gain, _ = drv.duck_state()
            self._duck_voice_until = 0.0  # la epoca de la bomba no sirve fuera
        except Exception:
            pass
        # Descartes de las salidas acopladas y avisos de silencio, como en modo directo.
        for name in self._ndriver_out_attached:
            try:
                drops = drv.output_drops(name)
            except Exception:
                drops = 0
            if drops:
                self._physical_queue_drops[name] = self._physical_queue_drops.get(name, 0) + drops
                if name in self._output_stats:
                    self._output_stats[name]['queue_drops'] += drops
        callback = getattr(self, "remote_silence_callback", None)
        if callback is not None:
            for i in range(10):
                rcv = self.remote_audio.receivers[i]
                settings = effective_remote_silence(rcv)
                if not rcv.enabled or not settings[0]:
                    self._npump_silence.pop(i, None)
                    continue
                silent = drv.receiver_state(i)[1]
                previous = self._npump_silence.get(i)
                self._npump_silence[i] = (settings, silent)
                if previous is not None and previous[0] == settings and silent != previous[1]:
                    callback(i, "silencio detectado" if silent else "sonido recuperado")

    def _native_cycle_feed(self, drv, wet, dry, variants, remote_raw, duck_sources):
        """Alimentacion compartida del driver (modo directo y bomba): censo y
        altas de fuentes, banderas, acoples de colas, envios de reserva y
        configuracion por cambio de receptores y servidor."""
        # Las fuentes con cola acoplada no salen en wet/dry/variants (se leen solas):
        # el censo sale de los almacenes, no de los bloques extraidos.
        source_ids = {sid for sid in self._sources if not sid.startswith("remote:")}
        source_ids.update(sid for sid in self._dry if not sid.startswith("remote:"))
        for store in self._variants.values():
            source_ids.update(store)
        source_ids.update(wet)
        source_ids.update(dry)
        for store in variants.values():
            source_ids.update(store)
        # Nueva fuente puede realojar el vector que está leyendo la bomba.
        # Pausarla solo si hay altas; _native_pump_sync la arranca este ciclo.
        if (self._npumped_driver is drv and any(sid not in drv._sources for sid in source_ids)):
            drv.pump_stop()
            self._npumped_driver = None
        for sid in source_ids:
            drv.add_source(sid, NativeEngine._flags(sid, duck_sources, self.toks_music_sources,
                                                    self.toks_intro_source))
        for sid in drv.source_ids():
            drv.set_source_flags(sid, NativeEngine._flags(sid, duck_sources, self.toks_music_sources,
                                                          self.toks_intro_source))
        refs = self._ndriver_refs
        for store, layer in ((self._sources, 0), (self._dry, 1),
                             (self._variants["delay"], 2), (self._variants["reverb"], 3),
                             (self._variants["none"], 4)):
            for sid, buf in store.items():
                if sid.startswith("remote:"):
                    continue
                if isinstance(buf, NativeAudioQueue) and sid in drv._sources:
                    key = (sid, layer)
                    if refs.get(key) is not buf:
                        prev = refs.get(key)
                        if prev is not None:
                            self._ndriver_graveyard.append(prev)
                        try:
                            drv.attach_queue(sid, buf, layer)
                            refs[key] = buf
                        except (TypeError, ValueError):
                            refs.pop(key, None)
        for sid, buf in self._sources.items():
            if not sid.startswith("remote:"):
                continue
            if isinstance(buf, NativeAudioQueue):
                i = int(sid.split(":")[1]) - 1
                key = ("rx", i)
                if refs.get(key) is not buf:
                    prev = refs.get(key)
                    if prev is not None:
                        self._ndriver_graveyard.append(prev)
                    try:
                        drv.attach_receiver(i, buf)
                        refs[key] = buf
                    except (TypeError, ValueError):
                        refs.pop(key, None)
        for sid, block in wet.items():
            drv.submit(sid, block, 0)
        for sid, block in dry.items():
            drv.submit(sid, block, 1)
        for key, layer in (("delay", 2), ("reverb", 3), ("none", 4)):
            for sid, block in variants.get(key, {}).items():
                if not sid.startswith("remote:"):
                    drv.submit(sid, block, layer)
        for sid, data in remote_raw.items():
            drv.receiver_receive(int(sid.split(":")[1]) - 1, data)
        for i in range(10):
            rcv = self.remote_audio.receivers[i]
            drv.receiver_config(i, rcv, [d for d in rcv.monitor_destinations if d in drv._dests])
            drv.receiver_stopping(i, i in getattr(self, "remote_fading_out", set()))
        drv.server_config(self.remote_audio.server_enabled,
                          [k for k in self.remote_audio.send_sources if not k.startswith(("remote:", EFFECT_RETURN_PREFIX))],
                          [int(k.split(":")[1]) - 1 for k in self.remote_audio.send_sources
                           if k.startswith("remote:")])

    def _native_cycle_step(self, wet, dry, variants, remote_raw, duck_gain, duck_sources,
                           toks_gain, previous_gain):
        """Un ciclo entero en el motor C++: devuelve los bloques por destino."""
        encoder_routes, encoders = self._native_cycle_setup()
        drv = self._ndriver  # setup puede reconstruirlo; nunca usar la referencia anterior
        self._native_cycle_feed(drv, wet, dry, variants, remote_raw, duck_sources)
        # Los estados previos solo hacen falta si hay avisos de silencio activos.
        silence_callback = getattr(self, "remote_silence_callback", None)
        silence_before = ({i: drv.receiver_state(i)[1] for i in range(10)}
                          if silence_callback is not None else {})
        event_deck = getattr(self, "scheduled_event_deck", None)
        event_active = bool(event_deck and event_deck[0].is_playing
                            and event_deck[0]._play_token == event_deck[1])
        event_source = event_deck[0].source_id if event_active else None
        tok_excl = getattr(self, "hourly_tok_exclusive", None)
        tok_excl_active = bool(tok_excl and tok_excl[0].is_playing
                               and tok_excl[0]._play_token == tok_excl[1])
        mic_open_now = any(getattr(audio_config, f"mic{i}_active", False)
                           for i in range(1, INPUT_COUNT + 1))
        automatic = {name for name in audio_config.output_routes
                     if audio_config.output_device(name) != -2}
        automatic.update(f"encoder:{enc.id}" for enc in encoders)
        if self.recorder and self.recorder.is_recording:
            automatic.add("recording")
        automatic = [n for n in automatic if n in drv._dests]
        transitions = getattr(self, "remote_event_envelopes", {})
        out = drv.run(tok_active=tok_excl_active, event_active=event_active,
                      event_source=event_source, mic_open=mic_open_now,
                      pisador_duck=self._programme_voice_pad(), previous_gain=previous_gain,
                      toks_gain=toks_gain, duck_gain=duck_gain,
                      auto_mask=drv.mask_of(automatic),
                      transitions={**transitions, "now": time.monotonic()},
                      slot_order=tuple(self.effective_remote_monitor_slots()))
        # La rampa del duck vive en el driver: se sincroniza por si toca el camino Python.
        try:
            self.manual_duck_gain, self.auto_duck_gain, self._duck_voice_until = drv.duck_state()
        except Exception:
            pass
        # Descartes de las salidas acopladas (cola llena): mismas estadisticas.
        for name in self._ndriver_out_attached:
            try:
                drops = drv.output_drops(name)
            except Exception:
                drops = 0
            if drops:
                self._physical_queue_drops[name] = self._physical_queue_drops.get(name, 0) + drops
                if name in self._output_stats:
                    self._output_stats[name]['queue_drops'] += drops
        # Avisos de silencio para accesibilidad, como el bucle Python.
        if silence_callback is not None:
            for i in range(10):
                rcv = self.remote_audio.receivers[i]
                if not rcv.enabled or not effective_remote_silence(rcv)[0]:
                    continue
                silent = drv.receiver_state(i)[1]
                if silent != silence_before[i]:
                    silence_callback(i, "silencio detectado" if silent else "sonido recuperado")
        # Envio al servidor: el VST del envio va despues, como en el bucle.
        if self.remote_audio.server_enabled:
            send = out.pop("server", None)
            if send is None:
                send = np.zeros((self.block_size, 2), dtype=np.float32)
            send = self._process_server_send(send)
            if isinstance(self.remote_send_queue, NativeBusQueue):
                self.remote_send_queue.push_latest(send)
            else:
                try:
                    self.remote_send_queue.put_nowait(send)
                except queue.Full:
                    try:
                        self.remote_send_queue.get_nowait()
                    except queue.Empty:
                        pass
                    self.remote_send_queue.put_nowait(send)
        else:
            out.pop("server", None)
        return out

    def _mix_loop(self):
        mmcss = _enter_audio_mmcss() if audio_config.audio_mmcss_enabled else None
        try:
            self._mix_loop_impl()
            logging.getLogger("programme").info("Bucle de mezcla: terminado (parada normal)")
        except Exception:
            # Si este hilo muere, la bomba nativa sigue sacando audio pero el
            # ducking del pisador y los avisos dejan de actualizarse.
            logging.getLogger("programme").exception("Bucle de mezcla: detenido por error; el audio sigue pero sin ducking ni avisos")
        finally:
            if mmcss:
                mmcss[0].AvRevertMmThreadCharacteristics(mmcss[1])

    def _mix_loop_impl(self):
        interval = self.block_size / self.sample_rate
        clock = self._mix_clock = BroadcastClock(interval, self._stop_event)
        next_rx_diag = 0.0
        next_report = time.perf_counter() + 10
        reported = {}
        gain_scratch = np.empty((self.block_size, 2), dtype=np.float32)
        # Valores iniciales: en el primer ciclo la bomba nativa los lee antes de calcularlos
        # (UnboundLocalError en el error.log de Rubén: la bomba caia a Python y se cortaba el audio)
        toks_gain = 1.0
        previous_gain = 1.0
        event_active = False
        while not self._stop_event.is_set():
            if time.perf_counter() >= next_report:
                for name, stats in list(self._output_stats.items()):
                    snapshot = dict(stats)
                    previous = reported.get(name, {})
                    if snapshot != previous and any(snapshot.values()):
                        self._audio_diagnostics.append((name, snapshot))
                    reported[name] = snapshot
                next_report = time.perf_counter() + 10
            if time.perf_counter() >= next_rx_diag:
                drv = getattr(self, '_ndriver', None)
                if drv is not None and drv._h:
                    events, lost = native_drain(drv._l, 'srb_cyc_take_rx_diag', drv._h)
                    for event in events:
                        self.audio_diag.add('receive_buffer_empty', event.kind, event.first,
                                            event.second, epoch_us=event.epoch_us)
                    if lost:
                        self.audio_diag.add('diagnostic_records_dropped', 'remote', lost)
                next_rx_diag = time.perf_counter() + .2
            if not clock.next():
                break
            ndriver_active = getattr(self, "_ndriver", None) is not None
            with self._lock:
                remote_raw = {}
                if ndriver_active:
                    # Las colas nativas acopladas se leen solas dentro del driver;
                    # aqui solo se extraen las de reserva (AudioChunkBuffer).
                    wet = {sid: self._pop_frames(buf) for sid, buf in self._sources.items()
                           if buf and not sid.startswith('remote:') and not isinstance(buf, NativeAudioQueue)}
                    for sid, buf in self._sources.items():
                        if sid.startswith('remote:') and buf and not isinstance(buf, NativeAudioQueue):
                            data = drain_frames(buf)
                            if data is not None and len(data):
                                remote_raw[sid] = data
                else:
                    wet = {sid: self._pop_frames(buf) for sid, buf in self._sources.items() if buf and not sid.startswith('remote:')}
                    for sid, buf in self._sources.items():
                        if sid.startswith('remote:'):
                            block = self._pop_remote_frames(sid, buf)
                            if block is not None:
                                wet[sid] = block
                if ndriver_active:
                    dry = {sid: self._pop_frames(buf) for sid, buf in self._dry.items()
                           if buf and not sid.startswith('remote:') and not isinstance(buf, NativeAudioQueue)}
                    variants = {key: {sid: self._pop_frames(buf) for sid, buf in store.items()
                                      if buf and not isinstance(buf, NativeAudioQueue)}
                                for key, store in self._variants.items()}
                else:
                    dry = {sid: self._pop_frames(buf) for sid, buf in self._dry.items() if buf and not sid.startswith('remote:')}
                    variants = {key: {sid: self._pop_frames(buf) for sid, buf in store.items() if buf} for key, store in self._variants.items()}
            native_blocks = {}
            # Con el motor de ciclo activo, el bus nativo por separado es trabajo doble: se salta.
            nbus = None if ndriver_active else getattr(self, "_nbus", None)
            if nbus is not None:
                try:
                    nbus.sync(audio_config, self)
                    nbus.step()
                    native_blocks = {n: nbus.pull(n) for n in audio_config.output_routes}
                except Exception:
                    logging.getLogger(__name__).exception("Bus nativo: error al mezclar; vuelvo a Python")
                    self._nbus = None
                    native_blocks = {}
            remote_outputs = {}
            monitor_remote_outputs = {}
            pump_active = (ndriver_active and self._npump and not self._npump_broken
                           and isinstance(self.remote_send_queue, NativeBusQueue))
            if not pump_active and self._npumped_driver is not None:
                self._native_pump_off()
            if ndriver_active and self._ndriver is not None and hasattr(self._ndriver, "duck_config"):
                if not pump_active:
                    self._native_duck_config()   # el duck lo calcula el C++ con los dry de este ciclo
                duck_gain = 1.0
            else:
                duck_gain = self._ducking_envelope(dry)
            duck_sources = ("deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías", "deck_3_Auxiliar", "relay")
            # Bajada de la música por el pisador: se calcula ANTES de la bomba nativa
            # (que hace continue); si no, con la bomba activa nunca se actualizaba.
            active = self.pisador_source
            target = self.pisador_gain if active and active.is_playing else 1.0
            self._pisador_ramp_step(target)
            self.autointro_duck.step(time.monotonic())
            speaking = target < 1.0
            if speaking != getattr(self, "_pisador_duck_speaking", False):
                self._pisador_duck_speaking = speaking
                logging.getLogger("programme").warning(
                    "Pisador: música %s (objetivo %d%%, aplicado %d%%, bomba=%s)",
                    "bajando" if speaking else "volviendo a su volumen",
                    round(target * 100), round(self.pisador_duck * 100), pump_active)
            # Fundido previo a los toks y transición remota previa: se calculan
            # ANTES de la bomba nativa (que hace continue); si no, con la bomba
            # activa nunca se actualizaban y los toks entraban sin fundido.
            toks_gain = self._toks_fade_gain(self.toks_fade_deadline, time.monotonic(), self.toks_fade_duration)
            prev_transition = getattr(self, "remote_previous_transition", None)
            previous_gain = self._toks_fade_gain(prev_transition[0], time.monotonic(), prev_transition[1]) if prev_transition else 1.0
            if toks_gain < 0.999:
                if not getattr(self, "_toks_fade_active_log", False):
                    self._toks_fade_active_log = True
                    logging.getLogger("programme").warning("Toks diag: fundido de música en curso (bomba=%s)", pump_active)
            elif getattr(self, "_toks_fade_active_log", False):
                self._toks_fade_active_log = False
                logging.getLogger("programme").warning("Toks diag: fundido de música inactivo")
            if pump_active:
                try:
                    self._native_pump_sync(wet, dry, variants, remote_raw,
                                           duck_sources, toks_gain, previous_gain)
                except Exception:
                    logging.getLogger(__name__).exception("Bomba nativa: error; vuelvo al modo directo")
                    self._npump_broken = True
                    self._native_pump_off()
                continue
            if not ndriver_active:
                remote_blocks = {sid: wet.pop(sid) for sid in tuple(wet) if sid.startswith("remote:")}
                for sid in tuple(dry):
                    if sid.startswith("remote:"):
                        dry.pop(sid)
                for store in variants.values():
                    for sid in tuple(store):
                        if sid.startswith("remote:"):
                            store.pop(sid)
                prefade_blocks = dict(remote_blocks)
                automatic_destinations = {name for name in audio_config.output_routes if audio_config.output_device(name) != -2}
                automatic_destinations.update(f"encoder:{enc.id}" for enc in encoder_manager.encoders)
                if self.recorder and self.recorder.is_recording:
                    automatic_destinations.add("recording")
                monitor_candidates = []
                for index in tuple(self.effective_remote_monitor_slots()):
                    receiver = self.remote_audio.receivers[index]
                    block = remote_blocks.get(f"remote:{index+1}")
                    if block is not None and receiver.enabled:
                        destinations = tuple(receiver.monitor_destinations)
                        if destinations:
                            # Shared read-only candidate; each destination accumulator owns its copy.
                            scaled = scale_audio(block, receiver.volume)
                            for destination in destinations:
                                monitor_candidates.append((index, destination, scaled))
                # Count missing PCM as silence as well as quiet received blocks.
                for index in range(10):
                    sid = f"remote:{index+1}"
                    if not self.remote_audio.receivers[index].enabled:
                        continue
                    block = remote_blocks.get(sid)
                    with self.remote_audio._lock:
                        was_silent = self.remote_audio._silent[index]
                        if block is None:
                            silent = self.remote_audio.advance_missing_audio(index, self.block_size, self.sample_rate)
                        else:
                            silent = self.remote_audio.detect_silence(index, block, self.sample_rate)
                        notify = effective_remote_silence(self.remote_audio.receivers[index])[0] and was_silent != silent
                    if block is not None:
                        stopping = index in getattr(self, "remote_fading_out", set())
                        remote_blocks[sid] = self.remote_audio.apply_fade(index, block, self.sample_rate,
                            audible=not silent and not stopping)
                    if notify:
                        callback = getattr(self, "remote_silence_callback", None)
                        if callback is not None:
                            callback(index, "silencio detectado" if silent else "sonido recuperado")
                routed_by_receiver = {}
                transition_now = time.monotonic()
                remote_toks_gain = self._toks_fade_gain(self.toks_fade_deadline, transition_now, self.toks_fade_duration)
                transitions = getattr(self, "remote_event_envelopes", {})
                event_deck = getattr(self, "scheduled_event_deck", None)
                event_active = event_deck and event_deck[0].is_playing and event_deck[0]._play_token == event_deck[1]
                native_remote = getattr(self, "_nremote", None)
                native_done = False
                if native_remote is not None:
                    try:
                        remote_outputs, monitor_remote_outputs = native_remote.route_and_monitor(
                            remote_blocks, prefade_blocks, self.remote_audio.receivers, automatic_destinations,
                            remote_toks_gain, transitions, transition_now, tuple(self.effective_remote_monitor_slots()),
                            event_active, self.sample_rate)
                        native_done = True
                    except Exception:
                        logging.getLogger(__name__).exception("Mezcla remota nativa: error; vuelvo a Python")
                        self._nremote = None
                if not native_done:
                    for sid, block in remote_blocks.items():
                        index = int(sid.split(":")[1])-1
                        routed_by_receiver[index] = self.remote_audio.route_received(index, block, automatic_destinations)
                        envelope = transitions.get(index)
                        gain = None
                        if envelope is not None and routed_by_receiver[index]:
                            start, duration, entering = envelope
                            gain = transition_envelope(self.block_size, transition_now - start, duration, self.sample_rate, entering)
                            if gain is None:
                                progress = np.clip((transition_now - start + np.arange(self.block_size) / self.sample_rate) / max(duration, 0.000001), 0.0, 1.0)
                                gain = (progress if entering else 1.0 - progress).astype(np.float32)[:, None]
                        for destination, routed in routed_by_receiver[index].items():
                            # route_received already gives each destination an owned buffer.
                            if remote_toks_gain != 1.0:
                                routed = scale_audio(routed, remote_toks_gain)
                            if gain is not None:
                                if destination in remote_outputs and native_mix_add(remote_outputs[destination], routed, gain):
                                    continue
                                routed = scale_envelope(routed, gain)
                            if destination in remote_outputs:
                                if not native_mix_add(remote_outputs[destination], routed, 1.0):
                                    remote_outputs[destination] += routed
                            else:
                                remote_outputs[destination] = routed
                    for index, destination, block in monitor_candidates:
                        # El monitor suena siempre, aunque el receptor ya
                        # suene en esa salida por su ruta normal (doble),
                        # a pedido de Ruben (dic 2026): antes se suprimia.
                        if destination in monitor_remote_outputs:
                            if not native_mix_add(monitor_remote_outputs[destination], block, 1.0):
                                monitor_remote_outputs[destination] += block
                        else:
                            monitor_remote_outputs[destination] = block.copy()
                # Monitoring is independent of programme switching.
                if self.remote_audio.server_enabled:
                    try:
                        server_sources = {}
                        scalar_duck = np.isscalar(duck_gain)
                        unity_duck = scalar_duck and duck_gain == 1.0
                        for sid, block in wet.items():
                            if sid.startswith(EFFECT_RETURN_PREFIX):
                                continue
                            # El pad del pisador tambien vale para la emision:
                            # antes solo lo llevaban las salidas y el publico
                            # oia la musica entera bajo el presentador.
                            local_programme = sid in ("deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías")
                            pad = self._programme_voice_pad() if local_programme else 1.0
                            if sid in duck_sources and not unity_duck:
                                scaled = (scale_audio(block, duck_gain)
                                          if scalar_duck else scale_envelope(block, duck_gain))
                                server_sources[sid] = scale_audio(scaled, pad) if pad != 1.0 else scaled
                            elif pad != 1.0:
                                server_sources[sid] = scale_audio(block, pad)
                            else:
                                server_sources[sid] = block
                        server_sources.update(remote_blocks)
                        send = None
                        if native_remote is not None:
                            try:
                                send = native_remote.server(server_sources, self.remote_audio)
                            except Exception:
                                logging.getLogger(__name__).exception("Mezcla de servidor nativa: error; vuelvo a Python")
                                self._nremote = None
                                send = None
                        if send is None:
                            send = self.remote_audio.mix_for_server(server_sources, self.block_size)
                        send = self._process_server_send(send)
                        if isinstance(self.remote_send_queue, NativeBusQueue):
                            self.remote_send_queue.push_latest(send)
                        else:
                            try:
                                self.remote_send_queue.put_nowait(send)
                            except queue.Full:
                                try:
                                    self.remote_send_queue.get_nowait()
                                except queue.Empty:
                                    pass
                                self.remote_send_queue.put_nowait(send)
                    except Exception:
                        logging.getLogger(__name__).exception("Error en mezcla de audio remoto")

            toks_deadline = self.toks_fade_deadline
            toks_gain = self._toks_fade_gain(toks_deadline, time.monotonic(), self.toks_fade_duration)
            previous = getattr(self, "remote_previous_transition", None)
            previous_gain = self._toks_fade_gain(previous[0], time.monotonic(), previous[1]) if previous else 1.0
            remote_program = bool(remote_outputs)
            source_gains = {}
            def mix_sources(blocks, routes=None, preview=False, destination=None):
                event_deck = getattr(self, "scheduled_event_deck", None)
                event_source = event_deck[0].source_id if event_deck and event_deck[0].is_playing and event_deck[0]._play_token == event_deck[1] else None
                remote_here = destination in remote_outputs if destination is not None else remote_program
                mix = np.zeros((self.block_size, 2), dtype=np.float32)
                tok = getattr(self, "hourly_tok_exclusive", None)
                tok_active = tok and tok[0].is_playing and tok[0]._play_token == tok[1]
                inputs = []
                for sid in programme_routes(blocks, routes, tok_active, preview, remote_here, event_source):
                    if sid not in source_gains:
                        local_programme = sid in ("deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías")
                        pad = self._programme_voice_pad() if local_programme else 1.0
                        previous_factor = previous_gain if local_programme or sid == "relay" else 1.0
                        toks_factor = toks_gain if sid in self.toks_music_sources or sid == self.toks_intro_source or sid == "relay" else 1.0
                        source_gains[sid] = programme_gain(
                            pad, duck_gain if sid in duck_sources else 1.0, previous_factor, toks_factor,
                        )
                    inputs.append((blocks[sid], source_gains[sid]))
                if mix_programme(mix, inputs):
                    return mix
                for block, gain in inputs:
                    if native_mix_add(mix, block, gain):
                        continue
                    scalar_gain = np.isscalar(gain)
                    if scalar_gain and gain == 1.0:
                        mix += block
                    elif not scalar_gain or gain != 0.0:
                        np.multiply(block, gain, out=gain_scratch)
                        mix += gain_scratch
                return mix
            encoder_routes = {f'{kind}_{i}': getattr(audio_config, f'{kind}{i}_send_encoder', True) for kind in ('mic', 'line') for i in range(1, INPUT_COUNT + 1)}
            engine_out = None
            if ndriver_active:
                try:
                    engine_out = self._native_cycle_step(wet, dry, variants, remote_raw,
                                                         duck_gain, duck_sources, toks_gain, previous_gain)
                except Exception:
                    logging.getLogger(__name__).exception("Motor de ciclo C++: error; vuelvo al bucle actual")
                    self._ndriver = None
                    engine_out = None
            neng = getattr(self, "_nengine", None)
            if neng is not None and engine_out is None:
                try:
                    event_source = event_deck[0].source_id if event_active else None
                    tok_excl = getattr(self, "hourly_tok_exclusive", None)
                    tok_excl_active = tok_excl and tok_excl[0].is_playing and tok_excl[0]._play_token == tok_excl[1]
                    engine_enc, encoder_post_hooks = [], {}
                    for enc in encoder_manager.encoders:
                        if not enc.is_connected:
                            continue
                        proc = _procesor_aplica(enc.processed, getattr(enc, "procesor", False))
                        chain = self.vst_encoders.get(enc.id) if enc.processed and self.vst_enabled else None
                        vst = chain.process if chain is not None else (self.vst_chain.process if enc.processed and self.vst_enabled else None)
                        name = f"encoder:{enc.id}"
                        agc_on = getattr(enc, "agc", False)
                        if chain is None:
                            hook = vst
                            if agc_on or proc:
                                encoder_post_hooks[name] = self._destination_effect_hook(name, None, proc, agc_on)
                        else:
                            hook = self._destination_effect_hook(name, vst, proc, agc_on, clip_vst=True)
                        engine_enc.append((name, enc.processed or proc, 0 if chain is not None else 1, hook))
                    rec_vst = bool(getattr(self.recorder, "processed", True) and getattr(self.recorder, "use_vst", False))
                    rec_proc = _procesor_aplica(rec_vst, getattr(self.recorder, "use_procesor", False))
                    rec_hook = self._destination_effect_hook(
                        "recording", self.vst_recording.process if rec_vst and self.vst_enabled and self.vst_recording.has_active() else None,
                        rec_proc, getattr(self.recorder, "use_agc", False))
                    mic_open_now = any(getattr(audio_config, f"mic{i}_active", False) for i in range(1, INPUT_COUNT + 1))
                    engine_outputs = []
                    for name in audio_config.output_routes:
                        device = audio_config.output_device(name)
                        effects = audio_config.output_effects[name]
                        processed = audio_config.output_processed[name]
                        key = "both" if effects["delay"] and effects["reverb"] else "delay" if effects["delay"] else "reverb" if effects["reverb"] else "none"
                        vmode = 1 if not processed else (0 if key == "both" else {"delay": 2, "reverb": 3, "none": 4}[key])
                        hook = self.vst_outputs[name].process if (self.vst_enabled and effects.get("vst", False) and device != -2) else None
                        if device != -2:
                            proc = _procesor_aplica(effects.get("vst", False), effects.get("procesor", False))
                            hook = self._physical_effect_hook(name, hook, proc, effects.get("agc", False))
                        engine_outputs.append((name, audio_config.output_volumes[name] / 100.0,
                                               audio_config.mute_on_mic.get(name, False),
                                               name.startswith("monitor"), vmode, device == -2,
                                               routes_for_output(audio_config, name), hook))
                    engine_out = neng.cycle(
                        wet, dry, encoder_routes,
                        duck_sources=duck_sources, toks_music_sources=self.toks_music_sources,
                        toks_intro_source=self.toks_intro_source,
                        tok_active=tok_excl_active, event_active=event_active, event_source=event_source,
                        pisador_duck=self._programme_voice_pad(), previous_gain=previous_gain, toks_gain=toks_gain,
                        duck_gain=duck_gain,
                        remote_outputs=remote_outputs, monitor_remote_outputs=monitor_remote_outputs,
                        record_active=bool(self.recorder and self.recorder.is_recording),
                        record_processed=bool(getattr(self.recorder, "processed", True) or rec_proc),
                        record_hook=rec_hook,
                        master_hook=(self.vst_chain.process if self.vst_enabled else None),
                        encoders=engine_enc, encoder_post_hooks=encoder_post_hooks,
                        outputs=engine_outputs, variants=variants, mic_open=mic_open_now)
                except Exception:
                    logging.getLogger(__name__).exception("Motor nativo: error al componer; vuelvo a Python")
                    self._nengine = None
                    engine_out = None
            if engine_out is not None:
                mix = engine_out["master"]
            else:
                mix = mix_sources(wet, encoder_routes)
                if self.vst_enabled:
                    mix = self.vst_chain.process(mix)
                mix = clip_audio(mix)
            mic_open = any(getattr(audio_config, f"mic{i}_active", False) for i in range(1, INPUT_COUNT + 1))
            for name in audio_config.output_routes:
                if engine_out is not None and name in engine_out:
                    # El motor C++ compuso la salida entera (base, remoto, monitor, VST, volumen).
                    if name not in self._ndriver_out_attached:
                        self._queue_physical_output(name, engine_out[name])
                    continue
                if audio_config.output_device(name) == -2:
                    if name in monitor_remote_outputs:
                        # El monitor remoto manda con el volumen propio del
                        # receptor; el volumen general de la salida no se aplica.
                        output = monitor_remote_outputs[name].copy()
                        self._queue_physical_output(name, output)
                        continue
                    if name in self._outputs:
                        self._queue_physical_output(name, None)
                    continue
                effects = audio_config.output_effects[name]
                key = "both" if effects["delay"] and effects["reverb"] else "delay" if effects["delay"] else "reverb" if effects["reverb"] else "none"
                blocks = (wet if key == "both" else {**wet, **variants[key]}) if audio_config.output_processed[name] else dry
                try:
                    native_out = native_blocks.get(name)
                    if (native_out is not None and name not in remote_outputs and name not in monitor_remote_outputs
                            and not (self.vst_enabled and effects.get("vst", False))
                            and not effects.get("procesor", False) and not effects.get("agc", False)
                            and not (name == "monitor" and getattr(self, "_temporary_output_mutes", {}).get(name, False))):
                        # Mezcla ya hecha por el bus C++ (volumen, silenciar con micro y recorte incluidos).
                        self._queue_physical_output(name, native_out)
                        continue
                    # Enforce input exclusions before any output processing, including DSP variants.
                    routes = routes_for_output(audio_config, name)
                    # mix_sources enforces explicit hardware input permissions.
                    output = mix_sources(blocks, routes, name.startswith("monitor"), name)
                    event_deck = getattr(self, "scheduled_event_deck", None)
                    event_active = event_deck and event_deck[0].is_playing and event_deck[0]._play_token == event_deck[1]
                    if name in remote_outputs and not event_active:
                        if not native_mix_add(output, remote_outputs[name], 1.0):
                            output += remote_outputs[name]
                    monitor_muted = mic_open and audio_config.mute_on_mic.get(name, False)
                    if self.vst_enabled and effects.get("vst", False) and audio_config.output_device(name) != -2:
                        output = clip_audio(self.vst_outputs[name].process(output))
                    if effects.get("agc", False) and audio_config.output_device(name) != -2:
                        output = self._agc_apply("output:" + name, output)
                    if _procesor_aplica(effects.get("vst", False), effects.get("procesor", False)) and audio_config.output_device(name) != -2:
                        output = self._procesor_apply("output:" + name, output)
                    self._finish_physical_mix(name, output, monitor_remote_outputs.get(name), monitor_muted)
                    self._queue_physical_output(name, output)
                except Exception as exc:
                    logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                    print(f"Error de salida {name}: {exc}")
            if self.recorder and self.recorder.is_recording:
                try:
                    if engine_out is not None:
                        if "recording" not in self._ndriver_out_attached:
                            self.recorder.write_audio(engine_out["recording"])
                        record_mix = None
                    else:
                        rec_vst = bool(getattr(self.recorder, "processed", True) and getattr(self.recorder, "use_vst", False))
                        rec_proc = _procesor_aplica(rec_vst, getattr(self.recorder, "use_procesor", False))
                        record_mix = mix_sources(wet if getattr(self.recorder, "processed", True) or rec_proc else dry, destination="recording")
                    if record_mix is not None:
                        if "recording" in remote_outputs and not event_active:
                            if not native_mix_add(record_mix, remote_outputs["recording"], 1.0):
                                record_mix += remote_outputs["recording"]
                        if "recording" in monitor_remote_outputs:
                            if not native_mix_add(record_mix, monitor_remote_outputs["recording"], 1.0):
                                record_mix += monitor_remote_outputs["recording"]
                        if getattr(self.recorder, "processed", True) and self.recorder.use_vst and self.vst_enabled and self.vst_recording.has_active():
                            record_mix = self.vst_recording.process(record_mix)
                        if getattr(self.recorder, "use_agc", False):
                            record_mix = self._agc_apply("recording", record_mix)
                        if rec_proc:
                            record_mix = self._procesor_apply("recording", record_mix)
                        self.recorder.write_audio(clip_audio(record_mix))
                except Exception as exc:
                    logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                    print(exc)
            try:
                connected = [enc for enc in encoder_manager.encoders if enc.is_connected]
                if connected:
                    dry_mix = None
                    if engine_out is not None:
                        dry_mix = engine_out.get("dry_mix")
                    elif any(not (enc.processed or getattr(enc, "procesor", False)) for enc in connected):
                        dry_mix = mix_sources(dry, encoder_routes)
                        gain_clip_inplace(dry_mix, 1.0)
                    if (self.vst_encoders or remote_outputs or monitor_remote_outputs or engine_out is not None
                            or any(getattr(enc, "agc", False) or getattr(enc, "procesor", False) for enc in connected)):
                        for enc in connected:
                            if engine_out is not None:
                                if f"encoder:{enc.id}" in self._ndriver_out_attached:
                                    continue
                                enc.send_audio(engine_out[f"encoder:{enc.id}"])
                                continue
                            base = mix_sources(wet if (enc.processed or getattr(enc, "procesor", False)) else dry, encoder_routes, destination=f"encoder:{enc.id}")
                            event_deck = getattr(self, "scheduled_event_deck", None)
                            event_active = event_deck and event_deck[0].is_playing and event_deck[0]._play_token == event_deck[1]
                            remote = None if event_active else remote_outputs.get(f"encoder:{enc.id}")
                            manual_remote = monitor_remote_outputs.get(f"encoder:{enc.id}")
                            vst_on = enc.processed and self.vst_enabled and not getattr(enc, "procesor", False)
                            chain = self.vst_encoders.get(enc.id) if vst_on else None
                            if chain is None and vst_on:
                                # Existing master VST handles only the local base.
                                base = self.vst_chain.process(base)
                            if remote is not None:
                                base = base.copy()
                                if not native_mix_add(base, remote, 1.0):
                                    base += remote
                            if chain is not None:
                                # Keep the established fallback mix for an encoder
                                # that has VST but neither destination effect.
                                if manual_remote is not None and not getattr(enc, "agc", False):
                                    base = base.copy()
                                    if not native_mix_add(base, manual_remote, 1.0):
                                        base += manual_remote
                                    manual_remote = None
                                base = clip_audio(chain.process(base))
                            if getattr(enc, "agc", False):
                                base = self._agc_apply(f"encoder:{enc.id}", base)
                            if _procesor_aplica(enc.processed, getattr(enc, "procesor", False)):
                                base = self._procesor_apply(f"encoder:{enc.id}", base)
                            # Manual monitor stays independent and out of the programme effects.
                            if manual_remote is not None:
                                base = clip_audio(base).copy()
                                if not native_mix_add(base, manual_remote, 1.0):
                                    base += manual_remote
                            enc.send_audio(clip_audio(base))
                    else:
                        encoder_manager.send_audio(mix, dry=dry_mix)
            except Exception as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                print(exc)

    def stop(self):
        self._stop_event.set()
        clock = self._mix_clock
        if clock is not None:
            clock.stop()
        for pending in (*self._physical_queues.values(), self.remote_send_queue):
            if isinstance(pending, NativeBusQueue):
                pending.close()
        self._thread.join(timeout=2)
        for worker in self._physical_threads:
            worker.join(timeout=2)
        self._native_pump_off()
        self.audio_diag.close()
        for worker in self._ndriver_drain_threads.values():
            worker.join(timeout=2)
        for pending in self._ndriver_drain_queues.values():
            if isinstance(pending, NativeBusQueue):
                pending.close()
        self.vst_chain.close()
        self.vst_recording.close()
        self.vst_remote_server.close()
        for chain in self.vst_encoders.values():
            chain.close()
        for chain in self.vst_outputs.values():
            chain.close()


# -------------------------------------------------------------
# 8. PASO DIRECTO DE HARDWARE (MIC/LÍNEA EN TIEMPO REAL)
# -------------------------------------------------------------
class RealtimeHardwarePassThrough:
    def __init__(self, name, kind="mic", index=1, engine=None):
        self.name = name
        self.kind = kind
        self.index = index
        self.engine = engine
        self.source_id = f"{kind}_{index}"
        self._agc_gain_db = 0.0
        self._agc_rms = 0.0
        self._solo_reverb = StereoReverbEffect(44100)
        self.is_active = False
        self._in_stream = None
        self._out_stream = None
        self._lock = threading.Lock()
        self._in_buf_lock = threading.Lock()
        self._buf_lock = threading.Lock()
        self._in_queue = deque(maxlen=8)
        self._out_queue = deque(maxlen=8)
        self._worker_event = threading.Event()
        self._worker_stop = threading.Event()
        self._worker_thread = None
        self.live_volume = 100.0
        self.use_dsp = False
        self.dsp_processor = None
        self._fx_chain = None
        self._monitor_returns = {}
        self._in_sr = 44100
        self._out_sr = 44100
        self.in_dev_id = -1
        self.out_dev_id = -1

    def _manual_preamp(self, raw):
        db = getattr(audio_config, f"{self.kind}{self.index}_preamp_db", 0)
        return scale_audio(raw, 10.0 ** (db / 20.0))

    def _process_worker(self):
        while not self._worker_stop.is_set():
            capture = self._in_queue
            if isinstance(capture, NativeCaptureQueue) and capture.native_stream:
                capture.wait()
            else:
                self._worker_event.wait(timeout=0.05)
                self._worker_event.clear()

            while self.is_active and not self._worker_stop.is_set():
                with self._in_buf_lock:
                    if not self._in_queue:
                        break
                    raw_block = self._in_queue.popleft()

                vol = self.live_volume / 100.0
                db = getattr(audio_config, f"{self.kind}{self.index}_preamp_db", 0)
                gain = vol * (10.0 ** (db / 20.0))
                flat = input_stereo_gain(raw_block, gain)
                if flat is None:
                    flat = ensure_stereo_float32(raw_block)
                    if gain != 1.0:
                        flat = scale_audio(flat, gain)
                dsp_active = bool(self.dsp_processor and self.use_dsp and self.dsp_processor.enabled)
                # Built-in effects return new audio or the unchanged input; keep dry audio separate from any future in-place DSP.
                audio = flat.copy() if dsp_active and any(
                    effect.enabled for effect in (self.dsp_processor.noise_gate,
                        self.dsp_processor.stereo_chorus, self.dsp_processor.stereo_flanger,
                        self.dsp_processor.stereo_delay, self.dsp_processor.stereo_reverb)) else flat

                variants = {"none": audio, "delay": audio, "reverb": audio}
                native_done = False
                if dsp_active and native_fx.HAS_NATIVE:
                    try:
                        if self._fx_chain is None:
                            self._fx_chain = native_fx.NativeChannelChain(self._in_sr)
                        self._fx_chain.set_sample_rate(self._in_sr)
                        if self._fx_chain.available and self._fx_chain.sync(self.dsp_processor):
                            native_out = self._fx_chain.process(flat)
                            if native_out is not None:
                                audio, v_none, v_delay, v_reverb = native_out
                                variants = {"none": v_none, "delay": v_delay, "reverb": v_reverb}
                                native_done = True
                    except Exception:
                        logging.getLogger(__name__).exception("Cadena de efectos nativa; usando el camino Python")
                        native_done = False
                if dsp_active and not native_done:
                    try:
                        p = self.dsp_processor
                        p.sample_rate = self._in_sr
                        p.noise_gate.sample_rate = self._in_sr
                        p.stereo_delay.sample_rate = self._in_sr
                        base = p.noise_gate.process(audio) if p.noise_gate.enabled else audio
                        p.stereo_chorus.sample_rate = self._in_sr
                        base = p.stereo_chorus.process(base)
                        p.stereo_flanger.sample_rate = self._in_sr
                        base = p.stereo_flanger.process(base)
                        delayed = p.stereo_delay.process(base) if p.stereo_delay.enabled else base
                        if p.stereo_reverb.enabled:
                            for key, value in _serialize_effect_params(p.stereo_reverb).items():
                                setattr(self._solo_reverb, key, value)
                            reverbed = self._solo_reverb.process(base)
                            audio = p.stereo_reverb.process(delayed)
                        else:
                            reverbed = base
                            audio = delayed
                        variants = {"none": base, "delay": delayed, "reverb": reverbed}
                    except Exception as exc:
                        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                        print(f"Efectos de canal: {exc}")

                if self.engine and self.engine.master_bus:
                    bus = self.engine.master_bus
                    bus.submit_audio(self.source_id, audio, self._in_sr, dry=flat, variants=variants)
                    self._submit_monitor_returns(bus, variants["none"], dsp_active)


                if self.out_dev_id != -2 and not (self.engine and self.engine.master_bus):
                    monitor_audio = resample_stereo(audio, self._in_sr, self._out_sr) if self._in_sr != self._out_sr else audio
                    with self._buf_lock:
                        self._out_queue.append(monitor_audio)

    def _submit_monitor_returns(self, bus, base, dsp_active):
        key = "delay"
        sid = effect_return_id(self.source_id, key)
        original = self.dsp_processor.stereo_delay if dsp_active else None
        try:
            if (original is None or not original.enabled
                    or not needs_effect_return(audio_config, self.source_id, key)):
                if self._monitor_returns.pop(key, None) is not None:
                    bus.clear_source(sid)
                return
            effect = self._monitor_returns.get(key)
            if effect is None or effect.sample_rate != self._in_sr:
                effect = self._monitor_returns[key] = StereoDelayEffect(self._in_sr)
                effect.enabled = True
            for param in ("delay_left_ms", "delay_right_ms", "feedback", "mix"):
                setattr(effect, param, getattr(original, param))
            bus.submit_audio(sid, effect.process(base, wet_only=True), self._in_sr)
        except Exception:
            # A monitor return must never interrupt capture for the broadcast.
            self._monitor_returns.pop(key, None)
            logging.getLogger(__name__).exception("Retorno de delay de monitor desactivado por un error")
            try:
                bus.clear_source(sid)
            except Exception:
                logging.getLogger(__name__).exception("No se pudo vaciar el retorno de monitor")

    def start(self, in_dev_id, out_dev_id, volume_pct=100, use_dsp=False, dsp_processor=None):
        self.stop()
        with self._lock:
            self.is_active = True
            self.in_dev_id = in_dev_id if in_dev_id is not None else -1
            self.out_dev_id = out_dev_id if out_dev_id is not None else -1
            self._agc_gain_db = 0.0
            self._agc_rms = 0.0
            self.live_volume = float(volume_pct)
            self.use_dsp = bool(use_dsp)
            self.dsp_processor = dsp_processor

            target_in = in_dev_id if (in_dev_id is not None and in_dev_id >= 0) else None
            target_out = out_dev_id if (out_dev_id is not None and out_dev_id >= 0) else None

            try:
                in_info = sd.query_devices(target_in, 'input')
                in_sr = int(in_info.get('default_samplerate', 44100))
                ch_in = min(2, max(1, int(in_info.get('max_input_channels', 1))))
            except Exception:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                in_sr = 44100
                ch_in = 1

            try:
                out_info = sd.query_devices(target_out, 'output')
                out_sr = int(out_info.get('default_samplerate', 44100))
                ch_out = min(2, max(1, int(out_info.get('max_output_channels', 2))))
            except Exception:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                out_sr = 44100
                ch_out = 2

            self._in_sr = in_sr
            self._out_sr = out_sr

            capture_queue, monitor_queue = deque(maxlen=8), deque(maxlen=8)
            if os.environ.get("SRB_NATIVE_CAPTURE_QUEUE", "1") == "1":
                try:
                    capture_queue = NativeCaptureQueue(ch_in, 8)
                    monitor_queue = NativeCaptureQueue(2, 8)
                except (RuntimeError, AttributeError, MemoryError):
                    capture_queue, monitor_queue = deque(maxlen=8), deque(maxlen=8)
            with self._in_buf_lock:
                self._in_queue = capture_queue
            with self._buf_lock:
                self._out_queue = monitor_queue

            self._worker_stop.clear()
            self._worker_event.clear()

            def in_callback(indata, frames, time_info, status):
                if not self.is_active:
                    return
                with self._in_buf_lock:
                    if isinstance(self._in_queue, NativeCaptureQueue):
                        try:
                            self._in_queue.append(indata)
                        except (MemoryError, ValueError):
                            # Keep the PortAudio callback alive if a native slot
                            # cannot accept an exceptional block size or layout.
                            fallback = deque(maxlen=8)
                            fallback.append(indata.copy())
                            self._in_queue = fallback
                            logging.getLogger(__name__).warning(
                                "Cola nativa de captura no pudo aceptar el bloque; se activa la cola Python para esta sesión"
                            )
                    else:
                        self._in_queue.append(indata.copy())
                self._worker_event.set()

            mono_scratch = np.empty((8192, 2), dtype=np.float32) if ch_out == 1 else None

            def out_callback(outdata, frames, time_info, status):
                nonlocal mono_scratch
                if not self.is_active:
                    outdata.fill(0)
                    return

                needed = frames
                if ch_out == 2:
                    out_buf = outdata
                else:
                    if mono_scratch is None or len(mono_scratch) < needed:
                        mono_scratch = np.empty((needed, 2), dtype=np.float32)
                    out_buf = mono_scratch[:needed]
                filled = 0
                with self._buf_lock:
                    if isinstance(self._out_queue, NativeCaptureQueue):
                        filled = self._out_queue.read_into(out_buf)
                    else:
                        while self._out_queue and filled < needed:
                            head = self._out_queue[0]
                            take = min(needed - filled, len(head))
                            out_buf[filled:filled + take] = head[:take]
                            filled += take
                            if take == len(head):
                                self._out_queue.popleft()
                            else:
                                self._out_queue[0] = head[take:]

                if filled < needed:
                    out_buf[filled:].fill(0)

                if ch_out == 1:
                    if not stereo_to_mono_into(outdata, out_buf):
                        np.add(out_buf[:, 0], out_buf[:, 1], out=outdata[:, 0])
                        outdata[:, 0] *= 0.5
                elif ch_out == 2:
                    pass  # Stereo data was written directly to the device buffer.
                else:
                    outdata.fill(0)
                    outdata[:, :2] = out_buf

            try:
                self._out_stream = None
                if out_dev_id != -2:
                    output_options = dict(
                        samplerate=out_sr, device=target_out,
                        extra_settings=_shared_audio_settings(target_out, 'output'),
                        channels=ch_out, dtype='float32', blocksize=512, latency='low',
                    )
                    if sys.platform == "win32" and isinstance(monitor_queue, NativeCaptureQueue):
                        self._out_stream = _native_queue_stream("monitor", monitor_queue, output_options)
                        if self._out_stream is None:
                            self._out_stream = monitor_queue.open_monitor_stream(sd, **output_options)
                    if self._out_stream is None:
                        self._out_stream = sd.OutputStream(callback=out_callback, **output_options)
                input_options = dict(
                    samplerate=in_sr, device=target_in,
                    extra_settings=_shared_audio_settings(target_in, 'input'),
                    channels=ch_in, dtype='float32', blocksize=512, latency='low',
                )
                self._in_stream = None
                if sys.platform == "win32" and isinstance(capture_queue, NativeCaptureQueue):
                    self._in_stream = _native_queue_stream("input", capture_queue, input_options)
                    if self._in_stream is None:
                        self._in_stream = capture_queue.open_portaudio_stream(sd, **input_options)
                    else:
                        capture_queue.native_stream = True
                if self._in_stream is None:
                    self._in_stream = sd.InputStream(callback=in_callback, **input_options)
                self._worker_thread = threading.Thread(target=self._process_worker, daemon=True)
                self._worker_thread.start()
                if self._out_stream is not None:
                    self._out_stream.start()
                self._in_stream.start()
            except Exception as e:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                print(f"Error iniciando entrada {self.name}: {e}")
                self.is_active = False
                self._worker_stop.set()
                self._worker_event.set()
                if isinstance(capture_queue, NativeCaptureQueue):
                    capture_queue.interrupt()
                self._cleanup_streams()

    def set_volume(self, vol_pct):
        self.live_volume = float(vol_pct)

    def _cleanup_streams(self):
        for s in (self._in_stream, self._out_stream):
            if s is not None:
                try:
                    s.stop()
                    s.close()
                except Exception:
                    logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                    pass
        self._in_stream = None
        self._out_stream = None

    def stop(self):
        with self._lock:
            self.is_active = False
            self._worker_stop.set()
            self._worker_event.set()
            if isinstance(self._in_queue, NativeCaptureQueue):
                self._in_queue.interrupt()
            self._cleanup_streams()
            if self._worker_thread is not None and self._worker_thread.is_alive():
                self._worker_thread.join(timeout=0.5)
            self._worker_thread = None
            if self._fx_chain is not None:
                self._fx_chain.close()
                self._fx_chain = None
            with self._in_buf_lock:
                self._in_queue.clear()
            with self._buf_lock:
                self._out_queue.clear()
            if self.engine and self.engine.master_bus:
                self.engine.master_bus.clear_source(self.source_id)
                for key in self._monitor_returns:
                    self.engine.master_bus.clear_source(effect_return_id(self.source_id, key))
            self._monitor_returns.clear()


# -------------------------------------------------------------
# 9. MOTOR CENTRAL DE AUDIO MULTI-REPRODUCTOR
# -------------------------------------------------------------
class MultiDeckAudioEngine:
    def __init__(self):
        self.rot_manager = RotFileManager()
        self.recorder = LocalRecorder()
        self.recorder.use_vst = True
        self.recorder.use_procesor = False
        self.recorder.use_agc = False
        self.recorder.processed = True
        self.dsp = ChannelEffectsBank()
        self.dtmf = DTMFGenerator()
        self.master_bus = BroadcastMasterBus(self.recorder, sample_rate=44100, block_size=1024)
        self.remote_controller = RemoteAudioController(self.master_bus)
        self.signal_bridge = DeckSignalBridge()

        self.player_principal = AudioPlayerDeck("Principal", deck_num=1, signal_bridge=self.signal_bridge)
        self.player_sintonias = AudioPlayerDeck("Sintonías", deck_num=2, signal_bridge=self.signal_bridge)
        self.player_auxiliar = AudioPlayerDeck("Auxiliar", deck_num=3, signal_bridge=self.signal_bridge)
        self.player_hora = AudioPlayerDeck("Hora", deck_num=4)
        self.player_toks = AudioPlayerDeck("Toks", deck_num=90)
        self.player_preview = AudioPlayerDeck("Preescucha", deck_num=91)
        self.toks_settings = {"half": True, "hour": True, "enabled": False, "volume": 100, "fade_stop": False, "generated": 1}

        self.mic_streams = {i: RealtimeHardwarePassThrough(f"Micrófono {i}", "mic", i, self) for i in range(1, INPUT_COUNT + 1)}
        self.line_streams = {i: RealtimeHardwarePassThrough(f"Línea de Entrada {i}", "line", i, self) for i in range(1, INPUT_COUNT + 1)}

        self.scheduler_paused = False
        self.immediate_music_handoff_seconds = None
        self.event_warning = {"enabled": False, "lead": 120, "interval": 30}
        self.ad_warnings = {"enabled": False, "count": 2, "starts": [0, 30, 15, 45], "durations": [4, 4, 4, 4], "prewarning": 60, "interval": 30}
        self.vst_settings = {"enabled": False, "plugins": [], "bridge32": True, "bridge64": True}
        self._vst_config_lock = threading.Lock()
        self.end_warning = {"enabled": False, "seconds": 15, "speech": True, "beep": False}
        self.fade_settings = {"curve": "fast", "enabled": False, "in": 2.0, "out": 3.0, "overlap": 3.0, "trim_silence": True, "silence_db": -50}
        self.folder_fades = []
        self.podcast_fades = []
        self.intro_settings = {"enabled": False, "music": "", "folder": "", "volume": 80, "chance": 100, "delay": 0.0}
        self.presenter_settings = {"rules": [], "pisadores": []}
        self.principal_decks = [self.player_principal, AudioPlayerDeck("Principal B", deck_num=5, signal_bridge=self.signal_bridge)]
        self.player_intro = AudioPlayerDeck("AutoIntro", deck_num=6, signal_bridge=self.signal_bridge)
        self.tone_detector_settings = {"enabled": False, "device": -1, "gain": 100, "threshold": -35, "duration": 80, "gap": 2000, "rules": []}
        self.tone_generator_settings = {}
        self.event_categories = []
        self.system_settings = {"start_minimized": False, "playlist_autoplay": False, "seek_seconds": 5, "autostart": False, "development_updates": False}
        self.time_fades = {"curve": "linear", "enabled": True, "in": 0.0, "out": 0.0, "overlap": 0.0}
        self.time_announcement_folder = ""
        self.time_announcement_format = 24
        self.manual_time_folder = ""
        self.automatic_time_minutes = [0]
        self.automatic_time_exclusions = []
        self.time_announcement_enabled = True
        self.scheduled_events = []
        self.informativo_events = []
        self.informativo_exclusions = {}

    def folder_rule(self, path):
        if path.startswith(RANDOM_PREFIX):
            folder_path = path[len(RANDOM_PREFIX):].split("?", 1)[0].strip()
        elif path.startswith("[ALEATORIA]"):
            folder_path = path[len("[ALEATORIA]"):].split("?", 1)[0].strip()
        else:
            folder_path = path if os.path.isdir(path) else os.path.dirname(path)
        folder = os.path.normcase(os.path.realpath(folder_path))
        matches = []
        for rule in self.folder_fades:
            root = os.path.normcase(os.path.realpath(rule["folder"]))
            try:
                if folder == root or (rule.get("recursive", True) and os.path.commonpath([folder,root]) == root):
                    matches.append((len(root),rule))
            except ValueError:
                # Unidades distintas (p. ej. pista en D: y regla en C:): no hay relacion, sin ruido en el registro.
                continue
        return max(matches,key=lambda item:item[0])[1] if matches else None

    def track_type(self, path):
        if not path:
            return "Otros contenidos"
        if is_random_track_entry(path):
            rule = self.folder_rule(path)
            return rule["type"] if rule else "Música"
        if path.startswith("["):
            return "Otros contenidos"
        if os.path.basename(os.path.dirname(path)).lower() in ("tonos_dtmf", "silencios"):
            return "Otros contenidos"
        if os.path.basename(path).startswith("SILENCIO_ZERO_"):
            return "Otros contenidos"
        if self.time_announcement_folder:
            try:
                root = os.path.normcase(os.path.abspath(self.time_announcement_folder))
                if os.path.commonpath([root,os.path.normcase(os.path.abspath(path))]) == root:
                    return "Otros contenidos"
            except ValueError:
                # Unidades distintas: la carpeta de locucion horaria no contiene la ruta.
                pass
        rule = self.folder_rule(path)
        return rule["type"] if rule else "Música"

    def fades_for(self, path):
        if path.startswith("[SRB-TONE:") and virtual_spec(path).get("zero", True):
            return {"enabled":False,"in":0,"out":0,"overlap":0}
        if path.startswith("[SILENCIO: ") or os.path.basename(path).startswith("SILENCIO_ZERO_"):
            return {"enabled":False,"in":0,"out":0,"overlap":0}
        if os.path.basename(path).startswith(("DTMF_ZERO_", "MF_ZERO_")) and os.path.basename(os.path.dirname(path)) == "tonos_dtmf":
            return {"enabled":False,"in":0,"out":0,"overlap":0}
        rule = self.folder_rule(path)
        return {**self.fade_settings, **rule} if rule is not None else dict(self.fade_settings)

    def should_trim_silence(self, path):
        """Detector de silencio único (inicio y final): opción global activa y la carpeta no lo excluye. Cualquier tipo de pista."""
        if not self.fade_settings.get("trim_silence", True):
            return False
        return not self.fades_for(path).get("exclude_silence", False)

    def podcast_fade_options(self, feed):
        fades, source = podcast_fades.effective(feed, self.podcast_fades, self.fade_settings)
        logging.getLogger('programme').info('Podcast: fundido %s', source)
        options = dict(fade_curve=fades.get('curve','linear'), fade_in=fades['in'] if fades['enabled'] else 0,
                       fade_out=fades['out'] if fades['enabled'] else 0, overlap=0, trim_silence=False,
                       stream_tail_fade=True)
        return (fades, options)

    def playback_fade_options(self, path):
        fades = self.fades_for(path)
        return dict(fade_curve=fades.get("curve", "linear"),
                    fade_in=fades["in"] if fades["enabled"] else 0,
                    fade_out=fades["out"] if fades["enabled"] else 0,
                    overlap=0,
                    trim_silence=self.should_trim_silence(path),
                    silence_db=self.fade_settings.get("silence_db", -50))

    def is_ducking_needed(self):
        return getattr(self, 'manual_ducking', False)

    def toggle_mic(self, mic_num: int):
        stream_obj = self.mic_streams[mic_num]
        if stream_obj.is_active:
            stream_obj.stop()
            setattr(audio_config, f"mic{mic_num}_active", False)
            return False
        in_dev = getattr(audio_config, f"mic{mic_num}_device_id", -1)
        out_dev = -2
        vol = getattr(audio_config, f"mic{mic_num}_volume", 100)
        use_dsp = getattr(audio_config, f"mic{mic_num}_use_dsp", True)
        dsp_proc = self.dsp.mic_processors.get(mic_num)

        stream_obj.start(in_dev, out_dev, vol, use_dsp, dsp_proc)
        is_on = stream_obj.is_active
        setattr(audio_config, f"mic{mic_num}_active", is_on)
        return is_on

    def toggle_line(self, line_num: int):
        stream_obj = self.line_streams[line_num]
        if stream_obj.is_active:
            stream_obj.stop()
            setattr(audio_config, f"line{line_num}_active", False)
            return False
        in_dev = getattr(audio_config, f"line{line_num}_device_id", -1)
        out_dev = -2
        vol = getattr(audio_config, f"line{line_num}_volume", 100)
        use_dsp = getattr(audio_config, f"line{line_num}_use_dsp", True)
        dsp_proc = self.dsp.line_processors.get(line_num)

        stream_obj.start(in_dev, out_dev, vol, use_dsp, dsp_proc)
        is_on = stream_obj.is_active
        setattr(audio_config, f"line{line_num}_active", is_on)
        return is_on

    def configure_vst(self):
        settings = dict(self.vst_settings)
        entries = [dict(p) for p in settings.get("plugins", []) if settings.get("bridge" + str(p.get("bits")), False)]
        def worker():
            with self._vst_config_lock:
                if self.master_bus._stop_event.is_set():
                    return
                for label, chain in [("Emisión", self.master_bus.vst_chain), ("Grabación", self.master_bus.vst_recording), ("Servidor remoto", self.master_bus.vst_remote_server), *self.master_bus.vst_outputs.items()]:
                    opts = settings.get("peak_options", {}).get(str(label), {})
                    chain.protect_peaks = bool(opts.get("protect", False))
                    chain.warn_peaks = bool(opts.get("warn", False))
                    chain.warning_db = float(opts.get("threshold", -1))
                    chain.input_db = float(settings.get("input_db", 0))
                    chain.output_db = float(settings.get("output_db", 0))
                    chain.failure_callback = lambda plugin, label=label: accessibility.speak_player(f"VST {label}: {plugin} ha fallado, audio sin procesar", interrupt=True)
                old_chains = self.master_bus.vst_encoders
                new_chains = {}
                errors = []
                signature = repr((entries, settings.get('input_db', 0), settings.get('output_db', 0)))
                if settings.get('enabled'):
                    for enc in list(encoder_manager.encoders):
                        if not enc.processed:
                            continue
                        chain = old_chains.get(enc.id)
                        if chain is None or getattr(chain, '_remote_signature', None) != signature:
                            chain = VSTChain()
                            chain.input_db = float(settings.get('input_db', 0))
                            chain.output_db = float(settings.get('output_db', 0))
                            errors.extend(chain.configure(entries, BASE_DIR))
                            chain._remote_signature = signature
                        new_chains[enc.id] = chain
                _eopts = settings.get("peak_options", {}).get("Encoders procesados", {})
                for chain in new_chains.values():
                    chain.protect_peaks = bool(_eopts.get("protect", False))
                    chain.warn_peaks = bool(_eopts.get("warn", False))
                    chain.warning_db = float(_eopts.get("threshold", -1))
                self.master_bus.vst_encoders = new_chains
                for key, chain in old_chains.items():
                    if new_chains.get(key) is not chain:
                        chain.close()
                def configure_changed(chain, selected_entries):
                    signature = repr(selected_entries)
                    if getattr(chain, "_plugin_config_signature", None) == signature:
                        return
                    failures = chain.configure(selected_entries, BASE_DIR)
                    errors.extend(failures)
                    if not failures:
                        chain._plugin_config_signature = signature
                configure_changed(self.master_bus.vst_chain, entries if settings.get("enabled") else [])
                configure_changed(self.master_bus.vst_recording, entries if settings.get("enabled") else [])
                configure_changed(self.master_bus.vst_remote_server, entries if settings.get("enabled") and self.system_settings.get("remote_server", {}).get("use_vst", False) else [])
                for name, chain in self.master_bus.vst_outputs.items():
                    selected = settings.get("enabled") and audio_config.output_effects[name].get("vst", False) and audio_config.output_device(name) != -2
                    configure_changed(chain, entries if selected else [])
                saved_params = settings.get("params", {})
                saved_programs = settings.get("programs", {})
                if saved_params or saved_programs:
                    programs_by_path = {path: (v.get("_selected") if isinstance(v, dict) else v) for path, v in saved_programs.items()}
                    for chain in [self.master_bus.vst_chain, self.master_bus.vst_recording, self.master_bus.vst_remote_server, *self.master_bus.vst_outputs.values(), *new_chains.values()]:
                        chain.apply_parameters(saved_params, programs_by_path)
                if self.master_bus._stop_event.is_set():
                    for chain in self.master_bus.vst_outputs.values():
                        chain.close()
                    self.master_bus.vst_chain.close()
                    self.master_bus.vst_recording.close()
                    self.master_bus.vst_remote_server.close()
                    return
                self.master_bus.vst_enabled = bool(settings.get("enabled")) and self.master_bus.vst_chain.has_active()
                for path, error in errors:
                    print(f"VST {path}: {error}")
                if settings.get("enabled"):
                    accessibility.speak_player("VST: " + ("procesamiento activo" if self.master_bus.vst_enabled else "ningún plugin activo") + (". " + "; ".join(os.path.basename(p) + ": " + e for p,e in errors) if errors else ""), interrupt=True)
        threading.Thread(target=worker, daemon=True).start()

    def stop_principal(self):
        for deck in self.principal_decks:
            deck.stop()
            self.master_bus.clear_source(deck.source_id)
        self.player_intro.stop()
        self.master_bus.clear_source(self.player_intro.source_id)

    def shutdown(self):
        self.remote_controller.close()
        self.stop_principal()
        self.player_sintonias.stop()
        self.player_auxiliar.stop()
        self.player_hora.stop()
        self.player_toks.stop()
        self.player_preview.stop()
        for m in self.mic_streams.values():
            m.stop()
        for l in self.line_streams.values():
            l.stop()
        if self.recorder.is_recording:
            try:
                self.recorder.stop_recording()
            except Exception:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                pass
        encoder_manager.stop_auto_connect()
        encoder_manager.disconnect_all()
        integrated_server.stop_all()
        self.master_bus.stop()


# -------------------------------------------------------------
# 10. PERSISTENCIA EN JSON (CARGA Y GUARDADO COMPLETO)
# -------------------------------------------------------------
def _serialize_effect_params(effect) -> dict:
    if effect is None:
        return {}
    out = {}
    for k, v in vars(effect).items():
        if k.startswith("_") or k == "sample_rate":
            continue
        if isinstance(v, (bool, int, float, str)):
            out[k] = v
    return out


def _apply_effect_params(effect, params: dict):
    if effect is None or not isinstance(params, dict):
        return
    for k, v in params.items():
        if k.startswith("_") or k == "sample_rate":
            continue
        if hasattr(effect, k) and isinstance(v, (bool, int, float, str)):
            cur = getattr(effect, k)
            if isinstance(cur, bool):
                setattr(effect, k, bool(v))
            elif isinstance(cur, int):
                setattr(effect, k, int(v))
            elif isinstance(cur, float):
                setattr(effect, k, float(v))
            elif isinstance(cur, str):
                setattr(effect, k, str(v))


def _load_system_settings(defaults, stored):
    """Keep previous startup intent; Alt+F4 ignores old tray preferences."""
    result = {**defaults, **stored}
    if 'start_minimized' not in stored and 'start_hidden' in stored:
        result['start_minimized'] = bool(stored['start_hidden'])
    for obsolete in ('hide_shortcut', 'start_hidden', 'tray', 'tray_on_close'):
        result.pop(obsolete, None)
    return result


class ConfigManager:
    @staticmethod
    def save(audio_engine: MultiDeckAudioEngine, playlist_items=None, path: str = CONFIG_JSON_PATH):
        existing_playlist = None
        if playlist_items is None and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    prev = native_json.loads(f.read())
                if isinstance(prev.get("playlist"), list):
                    existing_playlist = prev["playlist"]
            except Exception:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                pass

        data = {
            "audio": {
                "principal_device_id": audio_config.principal_device_id,
                "monitor_device_id": audio_config.monitor_device_id,
                "master2_device_id": audio_config.master2_device_id,
                "monitor2_device_id": audio_config.monitor2_device_id,
                "preview_device_id": audio_config.preview_device_id,
                "preview_enabled": audio_config.preview_enabled,
                "output_routes": audio_config.output_routes,
                "monitor_effect_only": audio_config.monitor_effect_only,
                "output_processed": audio_config.output_processed,
                "output_volumes": audio_config.output_volumes,
                "mute_on_mic": audio_config.mute_on_mic,
                "output_effects": audio_config.output_effects,
                **{name + "_enabled": getattr(audio_config, name + "_enabled") for name in ("principal", "monitor", "master2", "monitor2")},
                "principal_volume": audio_config.principal_volume,
                "sintonias_volume": audio_config.sintonias_volume,
                "auxiliar_volume": audio_config.auxiliar_volume,
                "emision_use_dsp": audio_config.emision_use_dsp,
                "ducking_active": audio_config.ducking_active,
                "audio_buffer_ms": audio_config.audio_buffer_ms,
                "local_latency_v2": True,
                "performance_profile": audio_config.performance_profile,
                "audio_mmcss_enabled": audio_config.audio_mmcss_enabled,
                "ducking_attenuation_pct": audio_config.ducking_attenuation_pct,
                "ducking_manual_down_ms": audio_config.ducking_manual_down_ms,
                "ducking_manual_up_ms": audio_config.ducking_manual_up_ms,
                "ducking_voice_enabled": audio_config.ducking_voice_enabled,
                "ducking_voice_sources": audio_config.ducking_voice_sources,
                "ducking_voice_threshold_db": audio_config.ducking_voice_threshold_db,
                "ducking_voice_pct": audio_config.ducking_voice_pct,
                "ducking_voice_down_ms": audio_config.ducking_voice_down_ms,
                "ducking_voice_up_ms": audio_config.ducking_voice_up_ms,
                "ducking_voice_hold_ms": audio_config.ducking_voice_hold_ms,
                "ducking_presenter_down_ms": audio_config.ducking_presenter_down_ms,
                "ducking_presenter_up_ms": audio_config.ducking_presenter_up_ms,
                "mics": {
                    str(i): {
                        "device_id": getattr(audio_config, f"mic{i}_device_id", -1),
                        "volume": getattr(audio_config, f"mic{i}_volume", 100),
                        "use_dsp": getattr(audio_config, f"mic{i}_use_dsp", True),
                        "send_encoder": getattr(audio_config, f"mic{i}_send_encoder", True),
                        "preamp_db": getattr(audio_config, f"mic{i}_preamp_db", 0),
                    }
                    for i in range(1, INPUT_COUNT + 1)
                },
                "lines": {
                    str(i): {
                        "device_id": getattr(audio_config, f"line{i}_device_id", -1),
                        "volume": getattr(audio_config, f"line{i}_volume", 100),
                        "use_dsp": getattr(audio_config, f"line{i}_use_dsp", True),
                        "send_encoder": getattr(audio_config, f"line{i}_send_encoder", True),
                        "preamp_db": getattr(audio_config, f"line{i}_preamp_db", 0),
                    }
                    for i in range(1, INPUT_COUNT + 1)
                },
            },
            "dsp": {
                "mic_gates": {
                    str(i): {
                        "enabled": audio_engine.dsp.mic_processors[i].noise_gate.enabled,
                        "threshold_db": audio_engine.dsp.mic_processors[i].noise_gate.threshold_db,
                        "attack_ms": audio_engine.dsp.mic_processors[i].noise_gate.attack_ms,
                        "hold_ms": audio_engine.dsp.mic_processors[i].noise_gate.hold_ms,
                        "release_ms": audio_engine.dsp.mic_processors[i].noise_gate.release_ms,
                        "reduction_db": audio_engine.dsp.mic_processors[i].noise_gate.reduction_db,
                    }
                    for i in range(1, INPUT_COUNT + 1)
                },
                "mic_delays": {
                    str(i): _serialize_effect_params(audio_engine.dsp.mic_processors[i].stereo_delay)
                    for i in range(1, INPUT_COUNT + 1)
                },
                "mic_flangers": {
                    str(i): _serialize_effect_params(audio_engine.dsp.mic_processors[i].stereo_flanger)
                    for i in range(1, INPUT_COUNT + 1)
                },
                "mic_choruses": {
                    str(i): _serialize_effect_params(audio_engine.dsp.mic_processors[i].stereo_chorus)
                    for i in range(1, INPUT_COUNT + 1)
                },
                "mic_reverbs": {
                    str(i): _serialize_effect_params(audio_engine.dsp.mic_processors[i].stereo_reverb)
                    for i in range(1, INPUT_COUNT + 1)
                },
                "line_gates": {
                    str(i): _serialize_effect_params(audio_engine.dsp.line_processors[i].noise_gate)
                    for i in range(1, INPUT_COUNT + 1)
                },
                "line_delays": {
                    str(i): _serialize_effect_params(audio_engine.dsp.line_processors[i].stereo_delay)
                    for i in range(1, INPUT_COUNT + 1)
                },
                "line_flangers": {
                    str(i): _serialize_effect_params(audio_engine.dsp.line_processors[i].stereo_flanger)
                    for i in range(1, INPUT_COUNT + 1)
                },
                "line_choruses": {
                    str(i): _serialize_effect_params(audio_engine.dsp.line_processors[i].stereo_chorus)
                    for i in range(1, INPUT_COUNT + 1)
                },
                "line_reverbs": {
                    str(i): _serialize_effect_params(audio_engine.dsp.line_processors[i].stereo_reverb)
                    for i in range(1, INPUT_COUNT + 1)
                },
            },
            "recorder": {
                "output_dir": audio_engine.recorder.output_dir,
                "format": audio_engine.recorder.format,
                "bitrate": audio_engine.recorder.bitrate,
                "use_vst": audio_engine.recorder.use_vst,
                "use_procesor": getattr(audio_engine.recorder, "use_procesor", False),
                "use_agc": getattr(audio_engine.recorder, "use_agc", False),
                "processed": getattr(audio_engine.recorder, "processed", True),
                "split_enabled": audio_engine.recorder.split_enabled,
                "split_interval_minutes": audio_engine.recorder.split_interval_minutes,
            },
            "event_warning": audio_engine.event_warning,
            "ad_warnings": audio_engine.ad_warnings,
            "vst": audio_engine.vst_settings,
            "end_warning": audio_engine.end_warning,
            "tone_detector": audio_engine.tone_detector_settings,
            "tone_generator": audio_engine.tone_generator_settings,
            "event_categories": audio_engine.event_categories,
            "system": audio_engine.system_settings,
            "remote_audio": audio_engine.master_bus.remote_audio.export_config(),
            "fades": audio_engine.fade_settings,
            "folder_fades": audio_engine.folder_fades,
            "podcast_fades": audio_engine.podcast_fades,
            "autointros": audio_engine.intro_settings,
            "presenters": audio_engine.presenter_settings,
            "time_announcement": {
                "folder": audio_engine.time_announcement_folder,
                "format": audio_engine.time_announcement_format,
                "manual_folder": audio_engine.manual_time_folder,
                "minutes": audio_engine.automatic_time_minutes,
                "exclusions": audio_engine.automatic_time_exclusions,
                "toks": audio_engine.toks_settings,
                "fades": audio_engine.time_fades,
                "enabled": audio_engine.time_announcement_enabled,
            },
            "informativo": list(audio_engine.informativo_events),
            "informativo_exclusions": audio_engine.informativo_exclusions,
            "scheduler": {
                "paused": audio_engine.scheduler_paused,
                **({"immediate_music_handoff_seconds": audio_engine.immediate_music_handoff_seconds}
                   if audio_engine.immediate_music_handoff_seconds is not None else {}),
                "events": list(audio_engine.scheduled_events),
            },
        }
        if playlist_items is not None:
            data["playlist"] = list(playlist_items)
        elif existing_playlist is not None:
            data["playlist"] = existing_playlist

        try:
            tmp_path = path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(native_json.dumps(data, indent=4))
            os.replace(tmp_path, path)
            return True
        except Exception as e:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            print(f"Error guardando configuración JSON: {e}")
            return False

    @staticmethod
    def load(audio_engine: MultiDeckAudioEngine, path: str = CONFIG_JSON_PATH):
        if not os.path.exists(path):
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = native_json.loads(f.read())
        except Exception as e:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            print(f"Error leyendo configuración JSON: {e}")
            return []

        audio = data.get("audio", {})
        audio_config.principal_device_id = audio.get("principal_device_id", -1)
        audio_config.monitor_device_id = audio.get("monitor_device_id", -1)
        audio_config.master2_device_id = audio.get("master2_device_id", -2)
        audio_config.monitor2_device_id = audio.get("monitor2_device_id", -2)
        audio_config.preview_device_id = audio.get("preview_device_id", -2)
        for name in audio_config.mute_on_mic:
            audio_config.mute_on_mic[name] = bool(audio.get("mute_on_mic", {}).get(name, False))
        for name in audio_config.output_volumes:
            audio_config.output_volumes[name] = max(0, min(100, int(audio.get("output_volumes", {}).get(name, 100))))
        audio_config.preview_enabled = bool(audio.get("preview_enabled", False))
        for name in ("principal", "monitor", "master2", "monitor2"):
            setattr(audio_config, name + "_enabled", bool(audio.get(name + "_enabled", False)))
            saved_routes = audio.get("output_routes", {}).get(name, {})
            for sid in audio_config.output_routes[name]:
                value = saved_routes.get(sid, audio_config.output_routes[name][sid])
                audio_config.output_routes[name][sid] = value.strip().lower() in ("true", "1", "yes") if isinstance(value, str) else bool(value)
            audio_config.output_processed[name] = True
            audio_config.output_effects[name].update(audio.get("output_effects", {}).get(name, {}))
        saved_effect_only = audio.get("monitor_effect_only", {})
        if not isinstance(saved_effect_only, dict):
            saved_effect_only = {}
        for name in MONITORS:
            selected = saved_effect_only.get(name, {})
            audio_config.monitor_effect_only[name] = {
                sid: True for sid in audio_config.output_routes[name]
                if isinstance(selected, dict) and input_mode_flags(selected.get(sid))}
        audio_config.principal_volume = 100
        audio_config.sintonias_volume = 100
        audio_config.auxiliar_volume = 100
        audio_config.emision_use_dsp = False
        audio_config.ducking_active = bool(audio.get("ducking_active", True))
        audio_config.performance_profile = audio.get("performance_profile", "balanced")
        if audio_config.performance_profile not in tuple(LOCAL_PLAYBACK_BUFFER_BY_PROFILE):
            audio_config.performance_profile = "balanced"
        audio_config.audio_buffer_ms = load_local_playback_buffer_ms(audio)
        audio_config.audio_mmcss_enabled = bool(audio.get("audio_mmcss_enabled", True))
        audio_config.ducking_attenuation_pct = int(audio.get("ducking_attenuation_pct", 30))
        audio_config.ducking_manual_down_ms = max(0, min(10000, int(audio.get("ducking_manual_down_ms", 80))))
        audio_config.ducking_manual_up_ms = max(0, min(10000, int(audio.get("ducking_manual_up_ms", 150))))
        audio_config.ducking_voice_enabled = bool(audio.get("ducking_voice_enabled", False))
        audio_config.ducking_voice_sources = [s for s in audio.get("ducking_voice_sources", []) if s in tuple(f"{k}_{i}" for k in ("mic", "line") for i in range(1, INPUT_COUNT + 1))]
        audio_config.ducking_voice_threshold_db = max(-80, min(0, int(audio.get("ducking_voice_threshold_db", -35))))
        audio_config.ducking_voice_pct = max(0, min(100, int(audio.get("ducking_voice_pct", 30))))
        audio_config.ducking_voice_down_ms = max(0, min(10000, int(audio.get("ducking_voice_down_ms", 100))))
        audio_config.ducking_voice_up_ms = max(0, min(10000, int(audio.get("ducking_voice_up_ms", 500))))
        audio_config.ducking_voice_hold_ms = max(0, min(10000, int(audio.get("ducking_voice_hold_ms", 350))))
        audio_config.ducking_presenter_down_ms = max(0, min(10000, int(audio.get("ducking_presenter_down_ms", 1000))))
        audio_config.ducking_presenter_up_ms = max(0, min(10000, int(audio.get("ducking_presenter_up_ms", 2000))))

        mics = audio.get("mics", {})
        for i in range(1, INPUT_COUNT + 1):
            m = mics.get(str(i), {})
            setattr(audio_config, f"mic{i}_device_id", m.get("device_id", -1))
            setattr(audio_config, f"mic{i}_volume", int(m.get("volume", 100)))
            setattr(audio_config, f"mic{i}_use_dsp", bool(m.get("use_dsp", True)))
            setattr(audio_config, f"mic{i}_send_encoder", (m.get("send_encoder", True).strip().lower() in ("true", "1", "yes") if isinstance(m.get("send_encoder", True), str) else bool(m.get("send_encoder", True))))
            setattr(audio_config, f"mic{i}_preamp_db", max(-24, min(24, int(m.get("preamp_db", 0)))))

        lines = audio.get("lines", {})
        for i in range(1, INPUT_COUNT + 1):
            ln = lines.get(str(i), {})
            setattr(audio_config, f"line{i}_device_id", ln.get("device_id", -1))
            setattr(audio_config, f"line{i}_volume", int(ln.get("volume", 100)))
            setattr(audio_config, f"line{i}_use_dsp", bool(ln.get("use_dsp", True)))
            setattr(audio_config, f"line{i}_send_encoder", (ln.get("send_encoder", True).strip().lower() in ("true", "1", "yes") if isinstance(ln.get("send_encoder", True), str) else bool(ln.get("send_encoder", True))))
            setattr(audio_config, f"line{i}_preamp_db", max(-24, min(24, int(ln.get("preamp_db", 0)))))

        dsp = data.get("dsp", {})

        mic_gates = dsp.get("mic_gates", {})
        mic_delays = dsp.get("mic_delays", {})
        mic_reverbs = dsp.get("mic_reverbs", {})
        line_gates = dsp.get("line_gates", {})
        line_delays = dsp.get("line_delays", {})
        line_reverbs = dsp.get("line_reverbs", {})

        for i in range(1, INPUT_COUNT + 1):
            g = mic_gates.get(str(i), {})
            gate = audio_engine.dsp.mic_processors[i].noise_gate
            gate.enabled = bool(g.get("enabled", gate.enabled))
            gate.threshold_db = float(g.get("threshold_db", gate.threshold_db))
            gate.attack_ms = float(g.get("attack_ms", gate.attack_ms))
            gate.hold_ms = float(g.get("hold_ms", gate.hold_ms))
            gate.release_ms = float(g.get("release_ms", gate.release_ms))
            gate.reduction_db = float(g.get("reduction_db", gate.reduction_db))

            _apply_effect_params(audio_engine.dsp.mic_processors[i].stereo_delay, mic_delays.get(str(i)))
            _apply_effect_params(audio_engine.dsp.mic_processors[i].stereo_flanger, dsp.get("mic_flangers", {}).get(str(i)))
            _apply_effect_params(audio_engine.dsp.mic_processors[i].stereo_chorus, dsp.get("mic_choruses", {}).get(str(i)))
            _apply_effect_params(audio_engine.dsp.mic_processors[i].stereo_reverb, mic_reverbs.get(str(i)))

            _apply_effect_params(audio_engine.dsp.line_processors[i].noise_gate, line_gates.get(str(i)))
            _apply_effect_params(audio_engine.dsp.line_processors[i].stereo_delay, line_delays.get(str(i)))
            _apply_effect_params(audio_engine.dsp.line_processors[i].stereo_flanger, dsp.get("line_flangers", {}).get(str(i)))
            _apply_effect_params(audio_engine.dsp.line_processors[i].stereo_chorus, dsp.get("line_choruses", {}).get(str(i)))
            _apply_effect_params(audio_engine.dsp.line_processors[i].stereo_reverb, line_reverbs.get(str(i)))

        rec = data.get("recorder", {})
        if rec.get("output_dir"):
            audio_engine.recorder.output_dir = rec["output_dir"]
        audio_engine.recorder.format = rec.get("format", audio_engine.recorder.format)
        audio_engine.recorder.bitrate = int(rec.get("bitrate", audio_engine.recorder.bitrate))
        # Modo de grabación único: conservar VST solo si estaba activo en ambos ajustes.
        audio_engine.recorder.processed = audio_engine.recorder.use_vst = bool(
            rec.get("processed", True) and rec.get("use_vst", True))
        audio_engine.recorder.use_procesor = bool(rec.get("use_procesor", False))
        audio_engine.recorder.use_agc = bool(rec.get("use_agc", False))
        audio_engine.recorder.split_enabled = bool(rec.get("split_enabled", audio_engine.recorder.split_enabled))
        audio_engine.recorder.split_interval_minutes = int(rec.get("split_interval_minutes", audio_engine.recorder.split_interval_minutes))

        audio_engine.event_warning.update(data.get("event_warning", {}))
        audio_engine.ad_warnings.update(data.get("ad_warnings", {}))
        audio_engine.vst_settings.update(data.get("vst", {}))
        audio_engine.vst_settings.update(bridge32=True, bridge64=True)
        audio_engine.end_warning.update(data.get("end_warning", {}))
        audio_engine.tone_detector_settings.update(data.get("tone_detector", {}))
        audio_engine.tone_generator_settings.update(data.get("tone_generator", {}))
        audio_engine.event_categories = sorted(set(data.get("event_categories", [])) - {"Todas las categorías", "Todos"})
        audio_engine.system_settings = _load_system_settings(audio_engine.system_settings, data.get("system", {}))
        try:
            import logcats
            logcats.set_enabled(audio_engine.system_settings.get("log_categories"))
        except Exception:
            pass
        audio_engine.master_bus.remote_audio.load_config(data.get("remote_audio", {}))
        audio_engine.fade_settings.update(data.get("fades", {}))
        audio_engine.folder_fades = data.get("folder_fades", [])
        audio_engine.podcast_fades = podcast_fades.checked_rules(data.get("podcast_fades"))
        audio_engine.intro_settings.update(data.get("autointros", {}))
        if presentador.migrate_autointro_rules(audio_engine.intro_settings):
            logging.getLogger(__name__).info("AutoIntros: perfiles antiguos migrados con franja de todos los días 00:00-23:59")
        raw_presenters = data.get("presenters", {})
        audio_engine.presenter_settings = {"rules": [presentador.normalize_rule(r) for r in (raw_presenters.get("rules", []) if isinstance(raw_presenters, dict) else []) if isinstance(r, dict)],
                                           "pisadores": [presentador.normalize_auto_pisador(r) for r in (raw_presenters.get("pisadores", []) if isinstance(raw_presenters, dict) else []) if isinstance(r, dict)]}
        raw_presenter_exclusions = raw_presenters.get("exclusions") if isinstance(raw_presenters,dict) else None
        if isinstance(raw_presenter_exclusions,dict) and raw_presenter_exclusions:
            audio_engine.presenter_settings["exclusions"] = raw_presenter_exclusions
        ta = data.get("time_announcement", {})
        audio_engine.toks_settings.update(ta.get("toks", {}))
        # Migración: antes el tono horario era un archivo de audio. Ahora es el
        # tono clásico generado. Quien no tenía archivo válido no oía toks:
        # se mantiene así (casillas desmarcadas) hasta que los active.
        _tk = audio_engine.toks_settings
        if not ta.get("toks", {}).get("generated"):
            _old = str(_tk.get("file", "") or "")
            if not (_old and os.path.isfile(_old)):
                _tk["half"] = False
                _tk["hour"] = False
        _tk["generated"] = 1
        # Casilla general: quien ya tenía tonos activos los conserva; el resto,
        # y las instalaciones nuevas, desactivados.
        if "enabled" not in ta.get("toks", {}):
            _tk["enabled"] = bool(ta.get("toks")) and bool(_tk.get("half") or _tk.get("hour"))
        else:
            _tk["enabled"] = bool(_tk.get("enabled"))
        _tk.pop("file", None)
        # Tono horario fijo (1000 Hz, pitidos de 100 ms): no se configura.
        _tk.pop("pips_freq", None)
        _tk.pop("pips_ms", None)
        audio_engine.time_fades.update(ta.get("fades", {}))
        audio_engine.time_announcement_folder = ta.get("folder", "")
        audio_engine.time_announcement_format = 12 if ta.get("format") == 12 else 24
        audio_engine.manual_time_folder = ta.get("manual_folder", audio_engine.time_announcement_folder)
        audio_engine.automatic_time_minutes = ta.get("minutes", [0])
        audio_engine.automatic_time_exclusions = ta.get("exclusions", [])
        audio_engine.time_announcement_enabled = bool(ta.get("enabled", True))

        audio_engine.informativo_events = [ev for ev in data.get("informativo", []) if isinstance(ev, dict)]
        raw_exclusions = data.get("informativo_exclusions")
        audio_engine.informativo_exclusions = raw_exclusions if isinstance(raw_exclusions, dict) else {}
        sched = data.get("scheduler", {})
        audio_engine.scheduler_paused = bool(sched.get("paused", False))
        audio_engine.immediate_music_handoff_seconds = saved_handoff_seconds(sched.get("immediate_music_handoff_seconds"))
        if isinstance(sched.get("events"), list):
            audio_engine.scheduled_events = sched["events"]

        playlist = data.get("playlist", [])
        return playlist if isinstance(playlist, list) else []


# -------------------------------------------------------------
# 11. PLANIFICADOR DE EVENTOS
# -------------------------------------------------------------
class DeleteKeyList(QListWidget):
    """Lista que avisa al pulsar Suprimir (acepta el ShortcutOverride para que el atajo global no se lo quede)."""
    delete_pressed = Signal()

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() == Qt.Key_Delete and not event.modifiers():
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Delete and not event.modifiers():
            self.delete_pressed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class MarkableList(DeleteKeyList):
    """Lista con elementos marcables con Espacio (Ctrl+A marca todos) y Suprimir."""
    def add_marked_item(self, text):
        item = QListWidgetItem(text)
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Unchecked)
        self.addItem(item)
        return item

    def rows_to_act_on(self):
        rows = [i for i in range(self.count()) if self.item(i).checkState() == Qt.Checked]
        if not rows:
            rows = sorted({self.row(item) for item in self.selectedItems()})
        if not rows and self.currentRow() >= 0:
            rows = [self.currentRow()]
        return rows

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.SelectAll):
            for i in range(self.count()):
                self.item(i).setCheckState(Qt.Checked)
            accessibility.speak_player(f"{self.count()} seleccionados", interrupt=True)
            event.accept()
            return
        if event.key() == Qt.Key_Space and not event.modifiers():
            item = self.currentItem()
            if item is not None:
                marked = item.checkState() != Qt.Checked
                item.setCheckState(Qt.Checked if marked else Qt.Unchecked)
                accessibility.speak_player(item.text() + (", seleccionado" if marked else ", deseleccionado"), interrupt=True)
            event.accept()
            return
        super().keyPressEvent(event)


class EventSelectionList(DeleteKeyList):
    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.SelectAll):
            for i in range(self.count()):
                item = self.item(i)
                item.setCheckState(Qt.Checked)
            accessibility.speak_player(f"{self.count()} eventos seleccionados", interrupt=True)
            event.accept()
            return
        if event.key() == Qt.Key_Space:
            item = self.currentItem()
            if item is not None:
                marked = item.checkState() != Qt.Checked
                item.setCheckState(Qt.Checked if marked else Qt.Unchecked)
                accessibility.speak_player(item.text() + (", seleccionado" if marked else ", deseleccionado"), interrupt=True)
            event.accept()
            return
        super().keyPressEvent(event)


class RadioScheduler(QDialog):
    def __init__(self, audio_engine: MultiDeckAudioEngine, parent=None):
        super().__init__(parent)
        self.audio_engine = audio_engine
        self.setWindowTitle("Planificador de Eventos - Servicios Radio Broadcaster")
        self.resize(620, 460)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Eventos programados:"))

        self.list_events = EventSelectionList()
        self.list_events.setSelectionMode(QListWidget.ExtendedSelection)
        self.list_events.setAccessibleName("Eventos programados")
        self._clipboard_shortcuts = []
        for key, mode in (("Ctrl+C", "copy"), ("Ctrl+X", "cut"), ("Ctrl+V", "paste")):
            shortcut = QShortcut(QKeySequence(key), self.list_events)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda m=mode: self._event_clipboard(m))
            self._clipboard_shortcuts.append(shortcut)
        self.category_filter = QComboBox()
        self.category_filter.setAccessibleName("Filtrar categoría")
        layout.addWidget(self.category_filter)
        self.category_filter.currentIndexChanged.connect(self._refresh_list)
        self._refresh_list()
        category_buttons = QHBoxLayout()
        for label, callback in (("Añadir categoría", self._add_category), ("Editar categoría", self._edit_category), ("Eliminar categoría", self._delete_category)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            category_buttons.addWidget(button)
        layout.addLayout(category_buttons)
        layout.addWidget(self.list_events)

        btn_layout = QHBoxLayout()
        self.btn_add = QPushButton("Añadir Evento...")
        self.btn_add.clicked.connect(self._add_event_dialog)

        self.btn_remove = QPushButton("Eliminar Evento Seleccionado")
        self.btn_remove.clicked.connect(self._remove_event)
        self.list_events.delete_pressed.connect(self._remove_event)

        edit = QPushButton("Editar evento")
        edit.clicked.connect(self._edit_event)
        run = QPushButton("Ejecutar evento ahora")
        run.clicked.connect(self._run_event)
        btn_layout.addWidget(self.btn_add)
        btn_layout.addWidget(edit)
        btn_layout.addWidget(run)
        btn_layout.addWidget(self.btn_remove)
        layout.addLayout(btn_layout)
        layout.addWidget(EventClipboardVisualButtons(self._event_clipboard, self))

        buttons = QDialogButtonBox(QDialogButtonBox.Close, Qt.Horizontal, self)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)

    def _event_clipboard(self, mode):
        events = self.audio_engine.scheduled_events
        if mode == "paste":
            payload = getattr(self.audio_engine, "_event_clipboard", [])
            if not payload:
                return
            # Se pega debajo del evento seleccionado (o al final si no hay ninguno).
            current = self._selected_index()
            position = current + 1 if current >= 0 else len(events)
            for event in payload:
                clone = json.loads(json.dumps(event))
                if "id" in clone:
                    clone["id"] = uuid.uuid4().hex
                events.insert(position, clone)
                position += 1
            count = len(payload)
        else:
            rows = [i for i in range(self.list_events.count()) if self.list_events.item(i).checkState() == Qt.Checked]
            if not rows:
                rows = sorted({self.list_events.row(item) for item in self.list_events.selectedItems()})
            indices = [self.visible_indices[row] for row in rows]
            if not indices and self.list_events.currentRow() >= 0:
                indices = [self.visible_indices[self.list_events.currentRow()]]
            if not indices:
                accessibility.speak_player("No hay eventos seleccionados", interrupt=True)
                return
            self.audio_engine._event_clipboard = json.loads(json.dumps([events[i] for i in indices]))
            count = len(indices)
            if mode == "cut":
                for i in sorted(indices, reverse=True):
                    events.pop(i)
        if mode != "copy":
            ConfigManager.save(self.audio_engine, playlist_items=self._get_parent_playlist())
            self._refresh_list()
        action = {"copy": "copiados", "cut": "cortados", "paste": "pegados"}[mode]
        accessibility.speak_player(f"{count} eventos {action}", interrupt=True)

    def _get_parent_playlist(self):
        p = self.parent()
        if p and hasattr(p, "_get_playlist_items"):
            return p._get_playlist_items()
        return None

    def _refresh_list(self, *args):
        selected = self.category_filter.currentText()
        categories = sorted(set(self.audio_engine.event_categories) | {ev.get("category", "General") for ev in self.audio_engine.scheduled_events})
        if categories != [self.category_filter.itemText(i) for i in range(self.category_filter.count())]:
            self.category_filter.blockSignals(True)
            try:
                self.category_filter.clear()
                self.category_filter.addItems(categories)
                self.category_filter.setCurrentIndex(max(0, self.category_filter.findText(selected)))
            finally:
                self.category_filter.blockSignals(False)
        current = self.list_events.currentItem()
        current_id = current.data(Qt.UserRole) if current else None
        marked = {self.list_events.item(i).data(Qt.UserRole) for i in range(self.list_events.count()) if self.list_events.item(i).checkState() == Qt.Checked}
        self.visible_indices = []
        entries = []
        for i, ev in enumerate(self.audio_engine.scheduled_events):
            if ev.get("category", "General") == self.category_filter.currentText():
                self.visible_indices.append(i)
                entries.append((ev.setdefault("id", uuid.uuid4().hex), ev["name"]))
        old_ids = [self.list_events.item(i).data(Qt.UserRole) for i in range(self.list_events.count())]
        if old_ids == [key for key, _ in entries]:
            for i, (_, name) in enumerate(entries):
                item = self.list_events.item(i)
                if item.text() != name:
                    item.setText(name)
            return
        self.list_events.setUpdatesEnabled(False)
        try:
            self.list_events.clear()
            for key, name in entries:
                item = QListWidgetItem(name)
                item.setData(Qt.UserRole, key)
                item.setCheckState(Qt.Checked if key in marked else Qt.Unchecked)
                self.list_events.addItem(item)
                if key == current_id:
                    self.list_events.setCurrentItem(item)
            if self.list_events.currentRow() < 0 and self.list_events.count():
                self.list_events.setCurrentRow(0)
        finally:
            self.list_events.setUpdatesEnabled(True)

    def _save_categories(self):
        ConfigManager.save(self.audio_engine, playlist_items=self._get_parent_playlist())
        self._refresh_list()

    def _add_category(self):
        name, ok = QInputDialog.getText(self, "Añadir categoría", "Nombre de categoría:")
        name = name.strip()
        if not ok or not name or name.casefold() in ("todos", "todas las categorías"):
            return
        if self.category_filter.findText(name) >= 0:
            QMessageBox.warning(self, "Categorías", "La categoría ya existe.")
            return
        self.audio_engine.event_categories.append(name)
        self._save_categories()
        self.category_filter.setCurrentText(name)

    def _edit_category(self):
        old = self.category_filter.currentText()
        if self.category_filter.currentIndex() < 0:
            QMessageBox.information(self, "Categorías", "Seleccione una categoría.")
            return
        name, ok = QInputDialog.getText(self, "Editar categoría", "Nuevo nombre:", QLineEdit.EchoMode.Normal, old)
        name = name.strip()
        if not ok or not name or name == old or name.casefold() in ("todos", "todas las categorías"):
            return
        if self.category_filter.findText(name) >= 0:
            QMessageBox.warning(self, "Categorías", "La categoría ya existe.")
            return
        self.audio_engine.event_categories = [v for v in self.audio_engine.event_categories if v != old] + [name]
        for ev in self.audio_engine.scheduled_events:
            if ev.get("category", "General") == old:
                ev["category"] = name
        self._save_categories()
        self.category_filter.setCurrentText(name)

    def _delete_category(self):
        name = self.category_filter.currentText()
        if self.category_filter.currentIndex() < 0:
            QMessageBox.information(self, "Categorías", "Seleccione una categoría.")
            return
        assigned = [ev for ev in self.audio_engine.scheduled_events if ev.get("category", "General") == name]
        if assigned:
            alternatives = [self.category_filter.itemText(i) for i in range(self.category_filter.count()) if self.category_filter.itemText(i) != name]
            if not alternatives:
                QMessageBox.warning(self, "Categorías", "Cree otra categoría antes de eliminar una categoría con eventos.")
                return
            target, ok = QInputDialog.getItem(self, "Trasladar eventos", "Categoría de destino:", alternatives, 0, False)
            if not ok:
                return
            for ev in assigned:
                ev["category"] = target
        self.audio_engine.event_categories = [v for v in self.audio_engine.event_categories if v != name]
        self._save_categories()

    def _selected_index(self):
        item = self.list_events.currentItem()
        if item is None:
            return -1
        event_id = item.data(Qt.UserRole)
        return next((i for i, ev in enumerate(self.audio_engine.scheduled_events)
                     if event_id and ev.get("id") == event_id), -1)

    def _edit_event(self):
        idx = self._selected_index()
        if idx >= 0:
            self._add_event_dialog(idx)

    def _run_event(self):
        idx = self._selected_index()
        if idx < 0:
            QMessageBox.warning(self, "Ejecutar evento", "Seleccione un evento válido.")
            return
        ev = dict(self.audio_engine.scheduled_events[idx])
        # Manual execution is independent of the automatic scheduling switch.
        ev["disabled"] = False
        ev["immediate"] = True
        ev.pop("_immediate_dispatch", None)
        ev["_manual_dispatch"] = True
        try:
            self.parent()._execute_immediate_event(ev)
        except Exception as exc:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            QMessageBox.warning(self, "Error al ejecutar evento", str(exc))
        else:
            accessibility.speak_player("Evento ejecutado", interrupt=True)

    def _add_event_dialog(self, index=None):
        if isinstance(index, bool):
            index = None
        old = self.audio_engine.scheduled_events[index] if index is not None else {}
        event_id = old.setdefault("id", uuid.uuid4().hex) if index is not None else uuid.uuid4().hex
        diag = QDialog(self)
        diag.setWindowTitle("Editar evento" if old else "Nuevo Evento Programado")
        outer = QVBoxLayout(diag)
        main_form = QFormLayout()
        outer.addLayout(main_form)
        diag.resize(460, 190)
        settings_dialog = QDialog(diag)
        settings_dialog.setWindowTitle("Configuración del evento")
        settings_dialog.resize(640, 560)
        settings_layout = QVBoxLayout(settings_dialog)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFocusPolicy(Qt.NoFocus)
        page = QWidget()
        d_layout = QFormLayout(page)
        scroll.setWidget(page)
        settings_layout.addWidget(scroll)

        selected_times = sorted(set(old.get("times", [old["time"]] if old.get("time") else [])))
        selected_times = sorted({t.toString("HH:mm:ss") for v in selected_times for t in [QTime.fromString(v, "HH:mm" if len(v) == 5 else "HH:mm:ss")] if t.isValid()})
        selected_days = list(old.get("days", range(7) if index is not None else []))
        from planner_schedule_hours import INACTIVE_DRAFT, active as hour_active, edit_hours, saved_hours
        selected_schedules = edit_hours(old,[{"time": t, "days": selected_days} for t in selected_times])
        selected_times = sorted({rule['time'] for rule in selected_schedules})
        if selected_schedules and not selected_days:
            selected_days = sorted({day for rule in selected_schedules for day in rule.get('days',())})
        selected_dates = sorted(set(old.get("emission_dates", [])))
        txt_name = QLineEdit(old.get("name", ""))
        category = QComboBox()
        category.setEditable(True)
        category.setAccessibleName("Categoría del evento")
        category.addItems(sorted(set(self.audio_engine.event_categories) | {e.get("category", "General") for e in self.audio_engine.scheduled_events}))
        category.setCurrentText(old.get("category", self.category_filter.currentText()))

        combo_action = QComboBox()
        combo_action.addItems([
            "Reproducir Archivo de Audio...",
            "Reproducir podcast (RSS)",
            "Emitir secuencia DTMF",
            "Iniciar retransmisión",
            "Activar recepción remota",
            "Desactivar recepción remota",
            "Activar y desactivar línea de entrada"
        ])

        legacy_action = old.get("action", "")
        # Acciones retiradas del catálogo (siguen ejecutándose en eventos antiguos):
        # se muestran al editar para no cambiarlas al guardar.
        if legacy_action in ("Activar todas las recepciones remotas", "Desactivar todas las recepciones remotas", "Eliminar Pista Seleccionada"):
            combo_action.addItem(legacy_action)
        combo_action.setCurrentText("Reproducir Archivo de Audio..." if legacy_action in LEGACY_INSERT_ACTIONS + ("Reproducir rotación (.rot)",) else old.get("action", combo_action.currentText()))
        txt_file = QLineEdit(old.get("param", ""))
        btn_browse = QPushButton("Examinar...")

        def _browse():
            action = combo_action.currentText()
            if action == "Insertar pista aleatoria":
                f = QFileDialog.getExistingDirectory(diag, "Carpeta musical")
            else:
                f, _ = QFileDialog.getOpenFileName(diag, "Archivo para evento", "", "Audio, rotaciones y listas (*.mp3 *.wav *.ogg *.flac *.aac *.m4a *.alac *.aiff *.aif *.wma *.opus *.rot *.m3u)")
            if f:
                txt_file.setText(f)
        btn_browse.clicked.connect(_browse)

        h_f = QHBoxLayout()
        h_f.addWidget(txt_file)
        h_f.addWidget(btn_browse)

        day_names = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
        day_button = QPushButton()
        date_button = QPushButton()
        time_button = QPushButton()
        def refresh_schedule_buttons(times=None):
            times = selected_times if times is None else times
            day_summary = "Todos los días" if len(selected_days) == 7 else (", ".join(day_names[i] for i in selected_days) or "Ninguno")
            hour_count = len({v[:2] for v in times})
            suffixes = ", ".join(sorted({v[3:] for v in times}))
            time_summary = (", ".join(times) or "Ninguna") if len(times) <= 3 else f"{hour_count} horas seleccionadas ({len(times)} horarios), minutos y segundos: {suffixes}"
            dates_summary = "; " + str(len(selected_dates)) + " fechas; las fechas sustituyen a los días" if selected_dates else ""
            day_button.setText("Seleccionar días... (" + day_summary + dates_summary + ")")
            day_button.setAccessibleName(day_button.text())
            date_button.setText("Fechas de emisión... (" + (str(len(selected_dates)) + " fechas; días de semana ignorados" if selected_dates else "Sin fechas específicas") + ")")
            active_count = sum(hour_active(rule) for rule in selected_schedules)
            inactive_count = len(selected_schedules) - active_count
            time_button.setText(f"Gestionar horarios... ({active_count} activos, {inactive_count} desactivados)" if inactive_count
                                else f"Gestionar horarios... ({active_count})")
            time_button.setAccessibleName(time_button.text())
        def edit_days():
            child = QDialog(diag)
            child.setWindowTitle("Seleccionar días de la semana")
            layout = QVBoxLayout(child)
            checks = []
            day_buttons = []
            for label, indices in (("Todos los días", range(7)), ("Desmarcar todos", ())):
                button = QPushButton(label)
                button.clicked.connect(lambda checked=False, ids=tuple(indices): [c.setChecked(i in ids) for i,c in enumerate(checks)])
                layout.addWidget(button)
            for i, name in enumerate(day_names):
                check = QCheckBox(name)
                check.setChecked(i in selected_days)
                checks.append(check)
                layout.addWidget(check)
            dates_in_days = QPushButton()
            dates_in_days.setText(date_button.text())
            dates_in_days.setAccessibleName(dates_in_days.text())
            def open_dates_from_days():
                edit_dates()
                dates_in_days.setText(date_button.text())
                dates_in_days.setAccessibleName(dates_in_days.text())
            dates_in_days.clicked.connect(open_dates_from_days)
            layout.addWidget(dates_in_days)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            def accept_days():
                if not any(c.isChecked() for c in checks) and not selected_dates:
                    QMessageBox.warning(child, "Días", "Seleccione al menos un día o añada fechas de emisión.")
                    return
                child.accept()
            buttons.accepted.connect(accept_days)
            buttons.rejected.connect(child.reject)
            layout.addWidget(buttons)
            if child.exec() == QDialog.Accepted:
                selected_days[:] = [i for i,c in enumerate(checks) if c.isChecked()]
                refresh_schedule_buttons()
        def edit_dates():
            child = QDialog(settings_dialog)
            child.setWindowTitle("Fechas de emisión")
            layout = QVBoxLayout(child)
            layout.addWidget(QLabel("Las fechas completas sustituyen a los días de la semana."))
            dates = MarkableList()
            dates.setSelectionMode(QListWidget.ExtendedSelection)
            dates.setAccessibleName("Fechas de emisión seleccionadas")
            layout.addWidget(dates)
            field = QDateEdit(QDate.currentDate())
            field.setDisplayFormat("dd/MM/yyyy")
            field.setAccessibleName("Fecha de emisión, día, mes y año")
            layout.addWidget(field)
            chosen = set(selected_dates)
            def refresh_dates():
                dates.clear()
                for value in sorted(chosen):
                    item = dates.add_marked_item(QDate.fromString(value, "yyyy-MM-dd").toString("dd/MM/yyyy"))
                    item.setData(Qt.UserRole, value)
            def change_date(edit=False):
                item = dates.currentItem()
                if edit and item is None:
                    return
                if edit:
                    chosen.discard(item.data(Qt.UserRole))
                chosen.add(field.date().toString("yyyy-MM-dd"))
                refresh_dates()
            def remove_date(*_):
                rows = dates.rows_to_act_on()
                if rows:
                    for r in rows:
                        chosen.discard(dates.item(r).data(Qt.UserRole))
                    refresh_dates()
                    accessibility.speak_player("Fecha eliminada" if len(rows) == 1 else f"{len(rows)} fechas eliminadas", interrupt=True)
            dates.delete_pressed.connect(remove_date)
            def select_date(item):
                if item:
                    field.setDate(QDate.fromString(item.data(Qt.UserRole), "yyyy-MM-dd"))
            dates.currentItemChanged.connect(lambda current, previous: select_date(current))
            for label, callback in (("Añadir fecha", lambda: change_date()), ("Guardar modificación de fecha", lambda: change_date(True)), ("Eliminar fecha", remove_date)):
                button = QPushButton(label)
                button.clicked.connect(callback)
                layout.addWidget(button)
            refresh_dates()
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.accepted.connect(child.accept)
            buttons.rejected.connect(child.reject)
            layout.addWidget(buttons)
            if child.exec() == QDialog.Accepted:
                selected_dates[:] = sorted(chosen)
                refresh_schedule_buttons()
        def position_context(rules, at, second, days, dates):
            from planner_positions import reservation_context
            others = [ev for ev in self.audio_engine.scheduled_events
                      if ev is not old and ev.get("id") != event_id]
            return reservation_context(others, [r for i, r in enumerate(rules) if i != at and hour_active(r)],
                                       second, days, dates)
        def edit_times():
            child = QDialog(settings_dialog)
            child.setWindowTitle("Gestionar horarios del evento")
            area = child.screen().availableGeometry()
            child.resize(min(680,area.width()-40),min(480,area.height()-60))
            layout = QVBoxLayout(child)
            listing = MarkableList()
            listing.setSelectionMode(QListWidget.ExtendedSelection)
            listing.setAccessibleName("Horarios del evento")
            layout.addWidget(listing)
            working = json.loads(json.dumps(selected_schedules))
            note = QLabel('Marca varias filas con Espacio. Activar o desactivar no borra el horario ni cambia su posición.',child)
            note.setWordWrap(True)
            layout.addWidget(note)
            def row_text(rule):
                slot = rule.get("planner_position")
                position_text = f" - Posición {slot}" if slot else ""
                state = 'Activo' if hour_active(rule) else 'Desactivado'
                return state + ' - ' + rule['time'] + ' - ' + ', '.join(day_names[d] for d in rule['days']) + position_text
            def refresh():
                row = listing.currentRow()
                listing.clear()
                for rule in working:
                    listing.add_marked_item(row_text(rule))
                if working:
                    listing.setCurrentRow(max(0, min(row, len(working)-1)))
            def set_hours_active(on):
                changed = []
                for row in listing.rows_to_act_on():
                    rule=working[row]
                    if hour_active(rule)==on:
                        continue
                    if on:
                        rule.pop(INACTIVE_DRAFT,None)
                    else:
                        rule[INACTIVE_DRAFT]=True
                    listing.item(row).setText(row_text(rule))
                    changed.append(rule['time'])
                if changed:
                    state = 'activado' if on else 'desactivado'
                    accessibility.speak_player(f'Horario {changed[0]} {state}' if len(changed)==1
                                               else f'{len(changed)} horarios {state}s',interrupt=True)
            def edit(index):
                old_rule = working[index] if index >= 0 else {"time": "00:00:00", "days": []}
                sub = QDialog(child)
                sub.setWindowTitle("Editar horario" if index >= 0 else "Añadir horario")
                form = QFormLayout(sub)
                hour_field = QLineEdit()
                hour_field.setAccessibleName("Hora, 2 dígitos, de 00 a 23; varias separadas por coma, por ejemplo 08,09,10")
                second_field = QLineEdit()
                second_field.setMaxLength(2)
                second_field.setAccessibleName("Segundos, 2 dígitos, de 00 a 59")
                old_h, old_m, old_s = map(int, old_rule["time"].split(":"))
                minutes_field = QLineEdit()
                minutes_field.setAccessibleName("Minutos, 2 dígitos, de 00 a 59; varios separados por coma, por ejemplo 15,45")
                if index >= 0:
                    hour_field.setText(f"{old_h:02d}")
                    second_field.setText(f"{old_s:02d}")
                    minutes_field.setText(f"{old_m:02d}")
                form.addRow("Hora (00 a 23; varias separadas por coma, ej. 08,09,10):", hour_field)
                form.addRow("Minutos (2 dígitos; varios separados por coma, ej. 15,45):", minutes_field)
                form.addRow("Segundos (00 a 59):", second_field)

                def parse_hour():
                    return parse_two_digit_list(hour_field.text(), 0, 23)

                def parse_seconds():
                    text = second_field.text().strip()
                    if len(text) != 2 or not text.isdigit() or not 0 <= int(text) <= 59:
                        return None
                    return int(text)

                def parse_minutes():
                    parts = [p.strip() for p in minutes_field.text().replace(";", ",").split(",") if p.strip()]
                    values = []
                    if not parts:
                        return None
                    for part in parts:
                        if len(part) != 2 or not part.isdigit() or not 0 <= int(part) <= 59:
                            return None
                        if int(part) not in values:
                            values.append(int(part))
                    return sorted(values)
                checks = []
                for label, indices in (("Todos los días", range(7)), ("Desmarcar todos", ())):
                    button = QPushButton(label)
                    button.clicked.connect(lambda checked=False, ids=tuple(indices): [c.setChecked(i in ids) for i,c in enumerate(checks)])
                    form.addRow(button)
                for d, name in enumerate(day_names):
                    check = QCheckBox(name)
                    check.setChecked(d in old_rule["days"])
                    form.addRow(check)
                    checks.append(check)
                position = QSpinBox()
                position.setAccessibleName("Posición en este segundo del Planificador")
                position.setRange(0, 2_147_483_647)
                position.setSpecialValueText("Automática por prioridad")
                original_position = old_rule.get("planner_position")
                if type(original_position) is int and 0 < original_position <= position.maximum():
                    position.setValue(original_position)
                position_label = QLabel("Posición en este segundo:")
                position_label.setBuddy(position)
                form.addRow(position_label, position)
                position_note = QLabel()
                position_note.setWordWrap(True)
                form.addRow(position_note)
                context = None
                chosen_position = None

                def refresh_position(*_):
                    nonlocal context
                    hours, minutes, seconds = parse_hour(), parse_minutes(), parse_seconds()
                    scope = [d for d, check in enumerate(checks) if check.isChecked()]
                    normal = enabled.isChecked() and kind.currentText() == "Normal" and not immediate.isChecked()
                    single = normal and hours is not None and len(hours) == 1 and minutes is not None and len(minutes) == 1 and seconds is not None
                    context = position_context(working, index, f"{hours[0]:02d}:{minutes[0]:02d}:{seconds:02d}", scope, selected_dates) if single else None
                    visible = context is not None
                    position.setVisible(visible)
                    position_label.setVisible(visible)
                    position_note.setVisible(normal and (visible or bool(old_rule.get("planner_position"))))
                    if visible:
                        occupied = sorted({slot for _, slot in context if slot is not None})
                        from planner_positions import first_free
                        selected = position.value()
                        actual = first_free(selected, occupied) if selected else None
                        text = f"Coinciden {len(context) + 1} eventos. "
                        if actual is not None and actual != selected:
                            text += f"La posición {selected} está ocupada. Se guardará la {actual}."
                        else:
                            text += "Cero usa la prioridad. Las demás posiciones se respetan."
                    else:
                        text = "La posición no se puede editar aquí. Use un solo horario con los mismos eventos en todos los días o fechas."
                    position_note.setText(text)
                    position.setAccessibleDescription(text)

                for field in (hour_field, minutes_field, second_field):
                    field.textChanged.connect(refresh_position)
                for check in checks:
                    check.toggled.connect(refresh_position)
                position.valueChanged.connect(refresh_position)
                refresh_position()
                buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
                def accept():
                    nonlocal chosen_position
                    if parse_hour() is None:
                        QMessageBox.warning(sub, "Hora", "Escriba la hora con 2 dígitos, de 00 a 23, o varias separadas por coma. Ejemplo: 08 o 08,09,10.")
                        hour_field.setFocus()
                        return
                    if parse_minutes() is None:
                        QMessageBox.warning(sub, "Minutos", "Escriba minutos con 2 dígitos, de 00 a 59, separados por coma. Ejemplo: 15,45.")
                        minutes_field.setFocus()
                        return
                    if parse_seconds() is None:
                        QMessageBox.warning(sub, "Segundos", "Escriba los segundos con 2 dígitos, de 00 a 59. Ejemplo: 00.")
                        second_field.setFocus()
                        return
                    if not any(c.isChecked() for c in checks) and not selected_dates:
                        QMessageBox.warning(sub, "Horarios", "Seleccione al menos un día.")
                        return
                    hours, minutes = parse_hour(), parse_minutes()
                    days = [d for d, check in enumerate(checks) if check.isChecked()]
                    same_rule = (len(hours) == len(minutes) == 1 and
                                 f"{hours[0]:02d}:{minutes[0]:02d}:{parse_seconds():02d}" == old_rule["time"] and
                                 days == old_rule["days"])
                    saved_position = old_rule.get("planner_position")
                    normal = enabled.isChecked() and kind.currentText() == "Normal" and not immediate.isChecked()
                    if same_rule and position.value() and position.value() == saved_position:
                        chosen_position = saved_position  # An unchanged edit never moves an old reservation.
                    elif context is not None and position.value():
                        from planner_positions import first_free
                        chosen_position = first_free(position.value(), (slot for _, slot in context if slot is not None))
                    elif normal and context is None and position.value():
                        QMessageBox.warning(sub, "Posición", "Quite la posición con el valor Automática antes de cambiar el alcance del horario.")
                        return
                    sub.accept()
                buttons.accepted.connect(accept)
                buttons.rejected.connect(sub.reject)
                form.addRow(buttons)
                if sub.exec() == QDialog.Accepted:
                    days_chosen = [i for i,c in enumerate(checks) if c.isChecked()]
                    new_rules = [{"time": f"{hour_value:02d}:{minute:02d}:{parse_seconds():02d}", "days": list(days_chosen)}
                                 for hour_value, minute in cartesian_pairs(parse_hour(), parse_minutes())]
                    if chosen_position is not None and len(new_rules) == 1:
                        new_rules[0]["planner_position"] = chosen_position
                    if not hour_active(old_rule):
                        for row in new_rules:
                            row[INACTIVE_DRAFT]=True
                    previous_position = old_rule.get("planner_position")
                    if index >= 0:
                        working[index:index + 1] = new_rules
                    else:
                        working.extend(new_rules)
                    working.sort(key=lambda r: r["time"])
                    refresh()
                    if len(new_rules) > 1:
                        accessibility.speak_player(f"{len(new_rules)} horarios: " + ", ".join(r["time"][:5] for r in new_rules), interrupt=True)
                    else:
                        message = "Horario editado" if index >= 0 else "Horario añadido"
                        if context is not None and chosen_position and chosen_position != previous_position:
                            message += f". Posición {chosen_position}."
                        accessibility.speak_player(message, interrupt=True)
            def remove(*_):
                rows = sorted(listing.rows_to_act_on(), reverse=True)
                if rows:
                    for r in rows:
                        working.pop(r)
                    refresh()
                    accessibility.speak_player("Horario eliminado" if len(rows) == 1 else f"{len(rows)} horarios eliminados", interrupt=True)
            listing.delete_pressed.connect(remove)
            for label, callback in (("Añadir horario", lambda: edit(-1)),
                                    ("Editar horario", lambda: edit(listing.currentRow()) if listing.currentRow() >= 0 else None),
                                    ("Activar horario", lambda: set_hours_active(True)),
                                    ("Desactivar horario", lambda: set_hours_active(False)),
                                    ("Eliminar horario", remove)):
                button = QPushButton(label)
                button.clicked.connect(callback)
                layout.addWidget(button)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.accepted.connect(child.accept)
            buttons.rejected.connect(child.reject)
            layout.addWidget(buttons)
            refresh()
            if child.exec() == QDialog.Accepted:
                selected_schedules[:] = working
                selected_times[:] = sorted({r["time"] for r in working})
                selected_days[:] = sorted({d for r in working for d in r["days"]})
            refresh_schedule_buttons()
        date_button.clicked.connect(edit_dates)
        day_button.clicked.connect(edit_days)
        time_button.clicked.connect(edit_times)
        refresh_schedule_buttons()
        enabled = QCheckBox("Activar evento")
        enabled.setChecked(not old.get("disabled", False))
        main_form.addRow("Nombre del evento:", txt_name)
        main_form.addRow(enabled)
        immediate = QCheckBox("Ejecutar evento inmediatamente")
        immediate.setChecked(old.get("immediate", False))
        d_layout.addRow(immediate)
        main_form.addRow("Categoría:", category)
        settings_button = QPushButton("Configuración del evento...")
        main_form.addRow(settings_button)
        d_layout.addRow(time_button)
        def option_screen(parent, parent_form, title):
            child = QDialog(parent)
            child.setWindowTitle(title)
            child.resize(520, 360)
            outer_layout = QVBoxLayout(child)
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFocusPolicy(Qt.NoFocus)
            body = QWidget()
            form = QFormLayout(body)
            area.setWidget(body)
            outer_layout.addWidget(area)
            done = QPushButton("Aceptar")
            done.clicked.connect(child.accept)
            outer_layout.addWidget(done)
            button = QPushButton(title + "...")
            parent_form.addRow(button)
            button.clicked.connect(child.exec)
            return child, form, button
        action_dialog, action_form, action_button = option_screen(settings_dialog, d_layout, "Acción del evento")
        kind_dialog, kind_form, kind_button = option_screen(settings_dialog, d_layout, "Tipo de evento y superposición")
        record_dialog, record_form, record_button = option_screen(settings_dialog, d_layout, "Grabación")
        block_dialog, block_form, block_button = option_screen(settings_dialog, d_layout, "Bloqueo de eventos")
        wait_dialog, wait_form, wait_button = option_screen(settings_dialog, d_layout, "Tiempo de espera")
        rot_dialog, rot_form, rot_button = option_screen(settings_dialog, d_layout, "Rotación")
        action_form.addRow("Acción a realizar:", combo_action)
        action_form.addRow("Parámetro de la acción:", h_f)
        remote_slot = QComboBox()
        remote_slot.setAccessibleName("Recepción remota")
        for i, receiver in enumerate(self.audio_engine.master_bus.remote_audio.receivers):
            remote_slot.addItem(f"{i+1}. {receiver.name}", str(i+1))
        remote_slot.setCurrentIndex(max(0, remote_slot.findData(old.get("param", ""))))
        action_form.addRow("Recepción remota:", remote_slot)
        remote_event_fades = {}
        for key, label in (("remote_fade_in", "Fundido de entrada del receptor"), ("remote_fade_out", "Fundido de salida del receptor"), ("remote_previous_fade", "Fundido del audio anterior")):
            field = QDoubleSpinBox()
            field.setRange(0.0, 60.0)
            field.setDecimals(1)
            field.setSingleStep(0.1)
            field.setValue(float(old.get(key, 0.0)))
            field.setAccessibleName(label + " en segundos")
            action_form.addRow(label + " (segundos):", field)
            remote_event_fades[key] = field
        remote_silence = RemoteEventSilenceFields(action_form, old)
        relay_dialog = QDialog(settings_dialog)
        relay_dialog.setWindowTitle("Retransmisión")
        relay_dialog.resize(620, 520)
        relay_outer = QVBoxLayout(relay_dialog)
        relay_scroll = QScrollArea()
        relay_scroll.setWidgetResizable(True)
        relay_scroll.setFocusPolicy(Qt.NoFocus)
        relay_page = QWidget()
        relay_form = QFormLayout(relay_page)
        relay_scroll.setWidget(relay_page)
        relay_outer.addWidget(relay_scroll)
        relay_button = QPushButton("Retransmisión...")
        d_layout.addRow(relay_button)
        relay_url = QLineEdit(txt_file.text())
        relay_url.setAccessibleName("URL de retransmisión")
        relay_form.addRow("URL de retransmisión:", relay_url)
        latency = QComboBox()
        for label, ms in (("Baja latencia (300 ms)", 300), ("Equilibrada (600 ms)", 600), ("Alta estabilidad (2 segundos)", 2000)):
            latency.addItem(label, ms)
        latency_index = latency.findData(old.get("relay_latency_ms", 600))
        latency.setCurrentIndex(latency_index if latency_index >= 0 else 1)
        latency.setAccessibleName("Latencia de retransmisión")
        relay_form.addRow("Latencia de retransmisión", latency)
        relay_url.textChanged.connect(lambda value: txt_file.setText(value) if combo_action.currentText() == "Iniciar retransmisión" else None)
        relay_done = QPushButton("Aceptar configuración de retransmisión")
        relay_done.clicked.connect(relay_dialog.accept)
        relay_outer.addWidget(relay_done)
        relay_button.clicked.connect(relay_dialog.exec)
        silence_dialog, silence_form, silence_button = option_screen(relay_dialog, relay_form, "Detector de silencios")
        tones_dialog, tones_form, tones_button = option_screen(settings_dialog, d_layout, "Configurar detector de tonos")
        connect_dialog, connect_form, connect_button = option_screen(tones_dialog, tones_form, "Tonos de conexión")
        disconnect_dialog, disconnect_form, disconnect_button = option_screen(tones_dialog, tones_form, "Tonos de desconexión")
        silence_enabled = QCheckBox("Activar detector de silencio en retransmisión")
        silence_enabled.setChecked(old.get("silence_enabled", False))
        silence_form.addRow(silence_enabled)
        silence_fields = {}
        for key, label, low, high, default in (("silence_threshold", "Umbral de silencio (dBFS)", -80, -10, -45), ("silence_seconds", "Tiempo de silencio (segundos)", 1, 300, 5)):
            field = QSpinBox()
            field.setRange(low, high)
            field.setValue(old.get(key, default))
            field.setAccessibleName(label)
            silence_form.addRow(label, field)
            silence_fields[key] = field
        kind = QComboBox()
        kind.addItems(["Normal", "Superpuesto"])
        kind.setCurrentText(old.get("kind", "Normal"))
        kind_form.addRow("Tipo de evento:", kind)
        priority = QComboBox()
        priority.addItems(["Baja", "Alta"])
        priority.setCurrentText("Alta" if str(old.get("priority", "Baja")).strip().lower() == "alta" else "Baja")
        priority.setAccessibleName("Prioridad del evento")
        priority_label = QLabel("Prioridad del evento (Alta antes que Baja salvo posición en el mismo segundo):")
        priority_label.setBuddy(priority)
        kind_form.addRow(priority_label, priority)
        def refresh_priority(*args):
            # Un inmediato entra al momento: la prioridad no se aplica ni se muestra.
            visible = not immediate.isChecked()
            priority_label.setVisible(visible)
            priority.setVisible(visible)
        immediate.toggled.connect(refresh_priority)
        refresh_priority()
        record_event = QCheckBox("Iniciar grabación al ejecutar el evento")
        record_event.setChecked(old.get("record_event", False))
        record_form.addRow(record_event)
        event_metadata = QCheckBox("Enviar el nombre del evento a los metadatos del encoder")
        event_metadata.setChecked(old.get("event_metadata", False))
        kind_form.addRow(event_metadata)
        overlay_volume = QSpinBox()
        overlay_volume.setRange(0, 100)
        overlay_volume.setValue(old.get("overlay_volume", 80))
        kind_form.addRow("Volumen superpuesto (%):", overlay_volume)
        block = QCheckBox("Bloquear otros eventos normales")
        block.setChecked(old.get("block", False))
        block.setAccessibleDescription("Con la duración en blanco, bloquea mientras dure el evento. Si escribe una duración, bloquea como máximo ese tiempo")
        block_form.addRow(block)
        duration = max(0, int(old.get("block_duration_seconds", int(old.get("block_minutes", 0)) * 60)))
        days_value, remainder = divmod(duration, 86400)
        hours_value, remainder = divmod(remainder, 3600)
        minutes_value, seconds_value = divmod(remainder, 60)
        block_fields = []
        for label, maximum, value in (("Días", 36500, days_value), ("Horas", 23, hours_value),
                                      ("Minutos", 59, minutes_value), ("Segundos", 59, seconds_value)):
            field = DigitsField(0, maximum, "Duración del bloqueo, " + label.lower())
            if index is not None and duration:
                field.setValue(value)
            block_form.addRow(label + ":", field)
            block_fields.append(field)
        def refresh_block_duration(*args):
            active = block.isEnabled() and block.isChecked()
            for field in block_fields:
                field.setEnabled(active)
        block.toggled.connect(refresh_block_duration)
        refresh_block_duration()
        def block_duration_seconds():
            return sum(field.value() * factor for field, factor in zip(block_fields, (86400, 3600, 60, 1)))
        wait_minutes = DigitsField(0, 60, "Tiempo máximo de espera, minutos")
        wait_seconds = DigitsField(0, 59, "Tiempo máximo de espera, segundos")
        if index is not None:
            wait_minutes.setValue(old.get("wait_minutes", 0))
            wait_seconds.setValue(old.get("wait_seconds", 0))
        def refresh_expiry(*args):
            maximum = wait_minutes.value() == 60
            wait_seconds.setEnabled(not maximum)
            if maximum and wait_seconds.value():
                wait_seconds.setValue(0)
        wait_minutes.valueChanged.connect(refresh_expiry)
        wait_seconds.valueChanged.connect(refresh_expiry)
        refresh_expiry()
        wait_form.addRow("Tiempo máximo de espera, minutos:", wait_minutes)
        wait_form.addRow("Tiempo máximo de espera, segundos:", wait_seconds)
        wait_form.addRow(QLabel("0 minutos y 0 segundos: sin límite"))
        wait_form.addRow(QLabel("Pasado el tiempo de espera el evento se descarta y no suena."))
        def refresh_kind(*args):
            overlay = kind.currentText() == "Superpuesto"
            overlay_volume.setEnabled(overlay)
            block.setEnabled(not overlay)
            refresh_block_duration()
        kind.currentTextChanged.connect(refresh_kind)
        block.toggled.connect(refresh_kind)
        refresh_kind()
        rot_position = QSpinBox()
        rot_position.setRange(1, 1000000)
        rot_position.setValue(1)
        rot_position.setAccessibleName("Posición actual de la rotación")
        rot_form.addRow("Posición actual de la rotación:", rot_position)
        rot_real = {}

        def load_rot_position(*args):
            rp = txt_file.text().strip()
            if rp.lower().endswith(".rot") and os.path.isfile(rp):
                real = self.audio_engine.rot_manager.get_position(rp)
                rot_real[rp] = real
                rot_position.setValue(real)
        load_rot_position()
        rot_mode = QComboBox()
        rot_mode.addItems(["En orden", "Aleatoria"])
        rot_mode.setCurrentText(old.get("rot_mode", "En orden"))
        rot_form.addRow("Selección de rotación:", rot_mode)
        def refresh_rot_position(*args):
            active = combo_action.currentText().startswith("Reproducir Archivo") and txt_file.text().strip().lower().endswith(".rot")
            rot_mode.setEnabled(active)
            rot_position.setEnabled(active and rot_mode.currentText() == "En orden")
        rot_mode.currentTextChanged.connect(refresh_rot_position)
        combo_action.currentTextChanged.connect(refresh_rot_position)
        txt_file.textChanged.connect(refresh_rot_position)
        txt_file.editingFinished.connect(load_rot_position)
        refresh_rot_position()
        podcast_download = QCheckBox("Descargar el episodio en vez de escucharlo en streaming")
        podcast_download.setChecked(bool(old.get("podcast_download", False)))
        rot_form.addRow(podcast_download)
        def refresh_podcast_download(*args):
            podcast_download.setEnabled(combo_action.currentText() == "Reproducir podcast (RSS)")
        combo_action.currentTextChanged.connect(refresh_podcast_download)
        refresh_podcast_download()
        dtmf_enabled = QCheckBox("Activar detector de tonos DTMF o MF de desconexión")
        dtmf_code = QLineEdit("*")
        dtmf_code.setAccessibleName("Secuencia DTMF de desconexión")
        dtmf_code.setMaxLength(16)
        connection_enabled = QCheckBox("Esperar tono de conexión")
        connection_code = QLineEdit("#")
        connection_code.setAccessibleName("Secuencia DTMF de conexión")
        connection_code.setMaxLength(16)
        connection_wait = QSpinBox()
        connection_wait.setRange(1, 1440)
        connection_wait.setValue(old.get("connection_wait", 5))
        connection_enabled.setChecked(old.get("connection_enabled", False))
        connection_code.setText(old.get("connection_code", "#"))
        dtmf_enabled.setChecked(old.get("dtmf_enabled", False))
        dtmf_code.setText(old.get("dtmf_code", "*"))
        tone_type = QComboBox()
        tone_type.addItems(["DTMF", "MF"])
        tone_type.setCurrentText(old.get("tone_type", "DTMF"))
        disconnect_form.addRow("Sistema de desconexión:", tone_type)
        connection_type = QComboBox()
        connection_type.addItems(["DTMF", "MF"])
        connection_type.setCurrentText(old.get("connection_type", old.get("tone_type", "DTMF")))
        connect_form.addRow("Sistema de conexión:", connection_type)
        detector_sources = {}
        for prefix, form, label in (("connection", connect_form, "conexión"), ("disconnect", disconnect_form, "desconexión")):
            source = QComboBox()
            source.setAccessibleName("Origen de detección de " + label)
            for title, value in (("Retransmisión URL", "url"), ("Receptor de audio remoto", "remote"), ("Línea de entrada", "line")):
                source.addItem(title, value)
            source.setCurrentIndex(max(0, source.findData(old.get(prefix + "_source", "url"))))
            number = QSpinBox()
            number.setAccessibleName("Número de receptor o línea de " + label)
            def refresh_source(*args, source=source, number=number):
                number.setRange(1, 10 if source.currentData() == "remote" else 3)
                number.setEnabled(source.currentData() != "url")
            source.currentIndexChanged.connect(refresh_source)
            refresh_source()
            number.setValue(int(old.get(prefix + "_source_number", 1)))
            form.addRow("Origen de detección:", source)
            form.addRow("Número de receptor o línea:", number)
            detector_sources[prefix] = (source, number)
        mf_fields = []
        for key, label, default in [("mf_c_hz","MF conexión frecuencia (Hz)",25),("mf_c_seconds","MF conexión duración (segundos)",2),("mf_d_hz","MF desconexión frecuencia (Hz)",50),("mf_d_seconds","MF desconexión duración (segundos)",2)]:
            spin = QDoubleSpinBox()
            spin.setDecimals(2)
            spin.setRange(2,60) if key.endswith("seconds") else spin.setRange(5,100)
            spin.setValue(old.get(key,default))
            spin.setAccessibleName(label)
            (connect_form if key.startswith("mf_c") else disconnect_form).addRow(label,spin)
            mf_fields.append((key,spin))
        connection_wait.setAccessibleName("Tiempo máximo de espera en minutos")
        connect_form.addRow(connection_enabled)
        connect_form.addRow("Secuencia de conexión:", connection_code)
        connect_form.addRow("Espera máxima en minutos:", connection_wait)
        connection_enabled.toggled.connect(lambda checked: (connection_code.setEnabled(checked), connection_wait.setEnabled(checked)))
        disconnect_form.addRow(dtmf_enabled)
        tone_action = QComboBox()
        tone_action.addItems(["Ejecutar eventos pendientes", "Reproducir publicidad", "Sin acción"])
        previous_action = old.get("tone_action")
        tone_action.setCurrentText("Reproducir publicidad" if previous_action == "Reproducir publicidad" else
                                   "Sin acción" if previous_action in ("Detener retransmisión", "Sin acción", "Activar línea de entrada", "Desactivar línea de entrada") else "Ejecutar eventos pendientes")
        tone_action.setAccessibleName("Acción al detectar tono DTMF o MF de desconexión")
        disconnect_form.addRow("Acción al detectar tono DTMF o MF de desconexión:", tone_action)
        open_line = QCheckBox("Activar línea de entrada al detectar conexión")
        close_line = QCheckBox("Desactivar línea de entrada al detectar desconexión")
        open_line.setChecked(old.get("connection_open_line", old.get("tone_action") == "Activar línea de entrada"))
        close_line.setChecked(old.get("disconnect_close_line", old.get("tone_action") == "Desactivar línea de entrada"))
        connection_line = QComboBox()
        tone_line = QComboBox()
        for number in range(1, INPUT_COUNT + 1):
            connection_line.addItem(f"Línea de entrada {number}", number)
            tone_line.addItem(f"Línea de entrada {number}", number)
        connection_line.setAccessibleName("Línea de entrada a activar")
        tone_line.setAccessibleName("Línea de entrada a desactivar")
        connection_line.setCurrentIndex(max(0, min(2, int(old.get("connection_line", old.get("tone_line", 1))) - 1)))
        tone_line.setCurrentIndex(max(0, min(2, int(old.get("tone_line", 1)) - 1)))
        connect_form.addRow(open_line)
        connect_form.addRow("Línea de entrada a activar:", connection_line)
        disconnect_form.addRow(close_line)
        disconnect_form.addRow("Línea de entrada a desactivar:", tone_line)
        disconnect_form.addRow("Secuencia DTMF:", dtmf_code)
        def refresh_action(*args):
            action = combo_action.currentText()
            relay_action = action == "Iniciar retransmisión"
            line_action = action == "Activar y desactivar línea de entrada"
            tones_action = relay_action or action == "Activar recepción remota" or line_action
            tones_button.setVisible(tones_action)
            relay_button.setVisible(relay_action)
            if relay_action:
                relay_url.setText(txt_file.text())
            txt_file.setVisible(not relay_action and not line_action)
            btn_browse.setVisible(not relay_action and not line_action)
            if line_action:
                # La línea de esta acción se activa al vencer el evento (o al
                # llegar el tono de conexión) y se desactiva con el tono de
                # desconexión: las casillas de línea no aplican.
                open_line.setChecked(True)
                close_line.setChecked(True)
                for _prefix, (source, _number) in detector_sources.items():
                    if source.currentData() == "url":
                        source.setCurrentIndex(max(0, source.findData("line")))
            mf = tone_type.currentText() == "MF"
            tone_type.setEnabled(tones_action)
            connection_type.setEnabled(tones_action)
            connection_mf = connection_type.currentText() == "MF"
            for key, spin in mf_fields:
                spin.setEnabled(tones_action and (connection_enabled.isChecked() and connection_mf if key.startswith("mf_c") else dtmf_enabled.isChecked() and mf))
            connection_enabled.setEnabled(tones_action)
            connection_code.setEnabled(tones_action and connection_enabled.isChecked() and not connection_mf)
            connection_wait.setEnabled(tones_action and connection_enabled.isChecked())
            silence_enabled.setVisible(relay_action)
            silence_enabled.setEnabled(relay_action)
            for field in silence_fields.values():
                field.setVisible(relay_action)
                label = silence_form.labelForField(field)
                if label is not None:
                    label.setVisible(relay_action)
                field.setEnabled(relay_action and silence_enabled.isChecked())
            dtmf_enabled.setEnabled(tones_action)
            tone_action.setEnabled(tones_action and dtmf_enabled.isChecked())
            open_line.setEnabled(tones_action and connection_enabled.isChecked() and not line_action)
            connection_line.setEnabled(tones_action if line_action else (open_line.isEnabled() and open_line.isChecked()))
            close_line.setEnabled(tones_action and dtmf_enabled.isChecked() and not line_action)
            tone_line.setEnabled(not line_action and close_line.isEnabled() and close_line.isChecked())
            dtmf_code.setEnabled(tones_action and dtmf_enabled.isChecked() and not mf)
            labels = {"Reproducir podcast (RSS)": "URL del feed RSS", "Emitir secuencia DTMF": "Secuencia DTMF (0-9, A-D, * y #)", "Iniciar retransmisión": "URL HTTP o HTTPS", "Insertar pista aleatoria": "Carpeta musical", "Insertar rotación (.rot)": "Archivo de rotación", "Reproducir rotación (.rot)": "Archivo de rotación"}
            browse = action.startswith("Reproducir Archivo") or action in ("Insertar pista aleatoria", "Insertar rotación (.rot)", "Reproducir rotación (.rot)")
            action_form.setRowVisible(remote_slot, action in ("Activar recepción remota", "Desactivar recepción remota"))
            remote_silence.set_visible(action in ("Activar recepción remota", "Activar todas las recepciones remotas"))
            for field in remote_event_fades.values():
                action_form.setRowVisible(field, action in ("Activar recepción remota", "Desactivar recepción remota", "Activar todas las recepciones remotas", "Desactivar todas las recepciones remotas"))
            txt_file.setEnabled(browse or action in labels)
            btn_browse.setEnabled(browse)
            txt_file.setAccessibleName(labels.get(action, "Archivo de audio"))
            txt_file.setPlaceholderText(labels.get(action, ""))
        open_line.toggled.connect(refresh_action)
        close_line.toggled.connect(refresh_action)
        tone_action.currentTextChanged.connect(refresh_action)
        tone_type.currentTextChanged.connect(refresh_action)
        connection_type.currentTextChanged.connect(refresh_action)
        connection_enabled.toggled.connect(refresh_action)
        silence_enabled.toggled.connect(refresh_action)
        dtmf_enabled.toggled.connect(refresh_action)
        m3u_principal = _bind_event_m3u_principal(
            action_form, combo_action, txt_file, kind, old.get("m3u_principal"))
        combo_action.currentTextChanged.connect(refresh_action)
        refresh_action()

        settings_done = QPushButton("Aceptar configuración")
        settings_done.clicked.connect(settings_dialog.accept)
        settings_layout.addWidget(settings_done)
        settings_button.clicked.connect(settings_dialog.exec)
        btn_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Horizontal, diag)
        def validate_event():
            wait_set = [f for f in (wait_minutes, wait_seconds) if f.text().strip()]
            bad = first_invalid_digits(wait_set)
            # Duración del bloqueo: todo en blanco = sin límite propio (dura lo
            # que dure el evento, como el antiguo "indefinido"); si se escribe
            # algo, los cuatro campos deben ser válidos.
            if bad is None and block.isChecked() and kind.currentText() == "Normal" and any(f.text().strip() for f in block_fields):
                bad = first_invalid_digits(block_fields)
            if bad is not None:
                QMessageBox.warning(diag, "Duración", bad.error_text())
                bad.setFocus()
                return
            if not txt_name.text().strip():
                QMessageBox.warning(diag, "Nombre", "Escriba un nombre para el evento.")
                txt_name.setFocus()
                return
            if not category.currentText().strip() or category.currentText().strip().casefold() in ("todos", "todas las categorías"):
                QMessageBox.warning(diag, "Categoría", "Introduzca un nombre de categoría válido.")
                category.setFocus()
                return
            action = combo_action.currentText()
            p = txt_file.text().strip()
            if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'":
                p = p[1:-1].strip()  # ruta pegada con comillas ("Copiar como ruta")
            valid = True
            reason = ""
            if action == "Emitir secuencia DTMF":
                valid = 0 < len(p) <= 128 and all(c in "0123456789ABCD*#" for c in p.upper())
                reason = "La secuencia DTMF debe tener de 1 a 128 caracteres: 0-9, A-D, * o #."
            elif action == "Reproducir podcast (RSS)":
                valid = p.lower().startswith(("http://", "https://")) and bool(urllib.parse.urlsplit(p).netloc)
                reason = "La dirección del feed debe empezar por http:// o https://."
            elif action in ("Iniciar retransmisión", "Activar recepción remota", "Activar y desactivar línea de entrada"):
                valid = action != "Iniciar retransmisión" or (p.lower().startswith(("http://", "https://")) and len(p.split("://", 1)[1]) > 0)
                if not valid:
                    reason = "La dirección de la retransmisión debe empezar por http:// o https://."
                values = [spin.value() for _,spin in mf_fields]
                tone_valid = True
                if connection_enabled.isChecked() and connection_type.currentText() == "MF":
                    tone_valid = tone_valid and 5 <= values[0] <= 100
                if dtmf_enabled.isChecked() and tone_type.currentText() == "MF":
                    tone_valid = tone_valid and 5 <= values[2] <= 100
                if connection_enabled.isChecked() and connection_type.currentText() == "DTMF":
                    code = connection_code.text().strip().upper()
                    tone_valid = tone_valid and bool(code) and all(c in "0123456789ABCD*#" for c in code)
                if dtmf_enabled.isChecked() and tone_type.currentText() == "DTMF":
                    code = dtmf_code.text().strip().upper()
                    tone_valid = tone_valid and bool(code) and all(c in "0123456789ABCD*#" for c in code)
                if valid and not tone_valid:
                    valid = False
                    reason = "Revise la configuración de tonos de conexión o desconexión: secuencia vacía o frecuencia fuera de rango."
            elif action == "Insertar pista aleatoria":
                valid = os.path.isdir(p)
                reason = "La carpeta no existe: " + p
            elif action.startswith("Reproducir Archivo"):
                remote_ok = p.lower().startswith(("http://", "https://", "ftp://", "ftps://")) and bool(urllib.parse.urlsplit(p).netloc)
                try:
                    virtual_ok = virtual_spec(p) is not None
                except (ValueError, KeyError, TypeError):
                    virtual_ok = False
                valid = os.path.isfile(p) or remote_ok or virtual_ok
                reason = "El archivo no existe: " + p
                if valid and p.lower().endswith(".rot") and os.path.isfile(p) and rot_mode.currentText() == "En orden":
                    try:
                        with open(p, encoding="utf-8") as f:
                            count = sum(1 for line in f if line.strip() and not line.strip().startswith("#"))
                        valid = rot_position.value() <= count
                        if not valid:
                            reason = f"La posición de la rotación ({rot_position.value()}) es mayor que las pistas del archivo ({count})."
                    except (OSError, UnicodeError):
                        valid = False
                        reason = "No se puede leer el archivo de rotación."
            if (not selected_days and not selected_dates) or not selected_times:
                QMessageBox.warning(diag, "Días", "Seleccione al menos un día.")
                return
            if (enabled.isChecked() and kind.currentText() == "Normal" and not immediate.isChecked()
                    and set(selected_dates) != set(old.get("emission_dates", []))):
                for i, rule in enumerate(selected_schedules):
                    slot = rule.get("planner_position")
                    if not slot or not hour_active(rule):
                        continue
                    context = position_context(selected_schedules, i, rule["time"], rule["days"], selected_dates)
                    if context is None or any(other == slot for _, other in context):
                        QMessageBox.warning(diag, "Posición y fechas", "Las fechas propuestas cambian la coincidencia de un horario con posición. Restaure las fechas anteriores o quite su posición antes de cambiar las fechas.")
                        return
            playable = action.startswith("Reproducir Archivo") or action in ("Reproducir podcast (RSS)", "Reproducir rotación (.rot)", "Insertar / Reproducir Locución Horaria", "Emitir secuencia DTMF")
            if kind.currentText() == "Superpuesto" and p.lower().endswith(".m3u"):
                QMessageBox.warning(diag, "Superpuesto", "Las listas M3U requieren un evento normal.")
                return
            if kind.currentText() == "Superpuesto" and not playable:
                QMessageBox.warning(diag, "Superpuesto", "Seleccione una acción de audio que no interrumpa Principal.")
                return
            if kind.currentText() == "Normal" and block.isChecked() and not (playable or action == "Iniciar retransmisión"):
                QMessageBox.warning(diag, "Bloqueo", "Seleccione un evento de audio o retransmisión con final detectable.")
                return
            if valid:
                diag.accept()
            else:
                QMessageBox.warning(diag, "Parámetro inválido", ("Revise el parámetro de la acción seleccionada. " + reason).strip())
        btn_box.accepted.connect(validate_event)
        btn_box.rejected.connect(diag.reject)
        outer.addWidget(btn_box)

        if diag.exec() == QDialog.Accepted:
            n = txt_name.text().strip()
            act = combo_action.currentText()
            p = txt_file.text().strip()
            if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'":
                p = p[1:-1].strip()
            if act in ("Activar recepción remota", "Desactivar recepción remota"):
                p = remote_slot.currentData()
            event = {"id": event_id, "name": n, "action": act, "param": p, **saved_hours(selected_schedules)}
            if m3u_principal.isChecked() and _supports_event_m3u_principal(act, p, kind.currentText()):
                event["m3u_principal"] = True
            if act in ("Activar recepción remota", "Desactivar recepción remota", "Activar todas las recepciones remotas", "Desactivar todas las recepciones remotas"):
                event.update({key: field.value() for key, field in remote_event_fades.items()})
            if act in ("Activar recepción remota", "Activar todas las recepciones remotas"):
                event.update(remote_silence.values())
            event["category"] = category.currentText().strip()
            if event["category"] not in self.audio_engine.event_categories:
                self.audio_engine.event_categories.append(event["category"])
            event.update(emission_dates=list(selected_dates), disabled=not enabled.isChecked(),
                         kind=kind.currentText(), priority=priority.currentText(), immediate=immediate.isChecked(), record_event=record_event.isChecked(), event_metadata=event_metadata.isChecked(), overlay_volume=overlay_volume.value(),
                         block=block.isChecked() and kind.currentText() == "Normal",
                         block_duration_seconds=block_duration_seconds(), block_minutes=(block_duration_seconds() + 59) // 60, wait_minutes=wait_minutes.value(), wait_seconds=wait_seconds.value(), expiry_action="Descartar evento", expiry_bypass_lock=False)
            if act.startswith("Reproducir Archivo") and p.lower().endswith(".rot"):
                event["rot_position"] = 0
                event["rot_mode"] = rot_mode.currentText()
                # La posicion es la real del archivo: solo cambia si Rubén cambió el número.
                if rot_mode.currentText() == "En orden" and p in rot_real and rot_position.value() != rot_real[p]:
                    self.audio_engine.rot_manager.set_position(p, rot_position.value())
            if act == "Reproducir podcast (RSS)":
                event["podcast_download"] = podcast_download.isChecked()
            if act == "Iniciar retransmisión":
                event["relay_latency_ms"] = latency.currentData()
                event["silence_enabled"] = silence_enabled.isChecked()
                event.update({key: field.value() for key, field in silence_fields.items()})
            if act in ("Iniciar retransmisión", "Activar recepción remota", "Activar y desactivar línea de entrada"):
                event["tone_action"] = tone_action.currentText()
                event["tone_line"] = tone_line.currentData()
                event["connection_open_line"] = open_line.isChecked()
                event["connection_line"] = connection_line.currentData()
                event["disconnect_close_line"] = close_line.isChecked()
                event["tone_type"] = tone_type.currentText()
                event["connection_type"] = connection_type.currentText()
                event.update({key:spin.value() for key,spin in mf_fields})
                for prefix, (source, number) in detector_sources.items():
                    event[prefix + "_source"] = source.currentData()
                    event[prefix + "_source_number"] = number.value()
                event["connection_enabled"] = connection_enabled.isChecked()
                event["connection_code"] = connection_code.text().strip().upper()
                event["connection_wait"] = connection_wait.value()
                event["dtmf_enabled"] = dtmf_enabled.isChecked()
                event["dtmf_code"] = dtmf_code.text().strip().upper()
            if index is None:
                self.audio_engine.scheduled_events.append(event)
            else:
                target = next((i for i, ev in enumerate(self.audio_engine.scheduled_events)
                               if ev.get("id") == event_id), -1)
                if target < 0:
                    QMessageBox.warning(self, "Editar evento", "El evento seleccionado ya no existe.")
                    return
                self.audio_engine.scheduled_events[target] = event
                parent = self.parent()
                for attr in ("_pending_scheduled_events", "_blocked_events", "_dtmf_events"):
                    queue = getattr(parent, attr, None)
                    if queue is not None:
                        kept = []
                        for queued in queue:
                            same = queued.get("id") == event_id or queued == old
                            if not same and not queued.get("id"):
                                same = all(queued.get(k) == old.get(k) for k in ("name", "time", "action", "category"))
                            if not same:
                                kept.append(queued)
                        queue.clear()
                        queue.extend(kept)
            self._refresh_list()
            ConfigManager.save(self.audio_engine, playlist_items=self._get_parent_playlist())
            accessibility.speak_player("Evento añadido" if index is None else "Evento editado", interrupt=True)

    def _remove_event(self, *_):
        events = self.audio_engine.scheduled_events
        ids = [self.list_events.item(i).data(Qt.UserRole) for i in range(self.list_events.count())
               if self.list_events.item(i).checkState() == Qt.Checked]
        if not ids:
            ids = [item.data(Qt.UserRole) for item in self.list_events.selectedItems()]
        if not ids and self.list_events.currentItem() is not None:
            ids = [self.list_events.currentItem().data(Qt.UserRole)]
        ids = {i for i in ids if i}
        indices = [i for i, ev in enumerate(events) if ev.get("id") in ids]
        if not indices:
            accessibility.speak_player("Selecciona un evento para eliminar", interrupt=True)
            return
        for i in sorted(indices, reverse=True):
            events.pop(i)
        self._refresh_list()
        ConfigManager.save(self.audio_engine, playlist_items=self._get_parent_playlist())
        accessibility.speak_player("Evento eliminado" if len(indices) == 1 else f"{len(indices)} eventos eliminados", interrupt=True)


# -------------------------------------------------------------
# 12. DIÁLOGO GENERAL DE CONFIGURACIÓN
# -------------------------------------------------------------
class VSTParamsDialog(QDialog):
    """Parámetros de un plugin VST: un deslizador por parámetro, con búsqueda por nombre.
    Flechas: pasos del 1%; Re Pág/Av Pág: 10%; Inicio/Fin: mínimo/máximo."""
    value_applied = Signal(int, float, str)
    params_refreshed = Signal(list)

    def __init__(self, parent, plugin_path, bridges, saved_values, params, programs=None, program_values=None):
        super().__init__(parent)
        self.setWindowTitle("Parámetros de " + os.path.basename(plugin_path))
        self.bridges = bridges
        self.saved_values = saved_values
        self.program_values = program_values
        self._pending = {}
        self._applying = False
        self._failed_notice = False
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setAccessibleName("Buscar parámetro por nombre")
        self.search.setPlaceholderText("Buscar parámetro por nombre")
        layout.addWidget(self.search)
        if programs and programs.get("count", 0) > 0:
            self.program_combo = QComboBox()
            self.program_combo.setAccessibleName("Preset del plugin")
            self.program_combo.addItems(programs["names"])
            self.program_combo.setCurrentIndex(max(0, min(programs.get("current", 0), programs["count"] - 1)))
            self.program_combo.activated.connect(self._program_changed)
            layout.addWidget(self.program_combo)
        else:
            self.program_combo = None
        area = QScrollArea()
        area.setWidgetResizable(True)
        inner = QWidget()
        self._inner_layout = QVBoxLayout(inner)
        area.setWidget(inner)
        layout.addWidget(area)
        self.rows = []
        for param in params:
            row = QWidget()
            row_layout = QVBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            text = self._display_text(param)
            label = QLabel(param["name"] or f"Parámetro {param['index']}")
            slider = QSlider(Qt.Horizontal)
            slider.setRange(0, 1000)
            slider.setSingleStep(10)
            slider.setPageStep(100)
            slider.setValue(int(round(param["value"] * 1000)))
            slider.setAccessibleName((param["name"] or f"Parámetro {param['index']}") + ": " + text)
            row_layout.addWidget(label)
            row_layout.addWidget(slider)
            self._inner_layout.addWidget(row)
            self.rows.append((param, row, slider))
            slider.valueChanged.connect(lambda v, p=param, s=slider: self._slider_changed(p, s, v))
        self.value_applied.connect(self._on_value_applied)
        self.params_refreshed.connect(self._on_params_refreshed)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._focus_first)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)
        self.setMinimumSize(520, 420)
        self.search.setFocus()

    @staticmethod
    def _display_text(param):
        text = (param.get("display") or "").strip()
        label = (param.get("label") or "").strip()
        if text:
            return text + ((" " + label) if label and label.lower() not in text.lower() else "")
        return f"{param['value'] * 100:.0f} %"

    def _slider_changed(self, param, slider, raw):
        value = raw / 1000.0
        self.saved_values[str(param["index"])] = value
        self._pending[param["index"]] = value
        if not self._applying:
            self._applying = True
            threading.Thread(target=self._apply_worker, daemon=True).start()

    def _apply_worker(self):
        while self._pending:
            index, value = next(iter(self._pending.items()))
            del self._pending[index]
            result = None
            for bridge in list(self.bridges):
                result = bridge.set_parameter(index, value) or result
            if result is not None:
                self.value_applied.emit(index, value, self._display_text(result))
            elif not self._failed_notice:
                self._failed_notice = True
                self.value_applied.emit(-1, 0.0, "")
        self._applying = False

    def _on_value_applied(self, index, value, text):
        if index == -2:
            if text:
                accessibility.speak_player("Preset: " + text, interrupt=False)
            return
        if index < 0:
            accessibility.speak_player("Sin respuesta del puente VST", interrupt=False)
            return
        for param, row, slider in self.rows:
            if param["index"] == index:
                param["value"] = value
                if text:
                    param["display"] = text
                slider.setAccessibleName((param["name"] or f"Parámetro {index}") + ": " + self._display_text(param))
                break

    def _program_changed(self, index):
        if self.program_values is not None:
            self.program_values["_selected"] = index
        def work():
            result = None
            for bridge in list(self.bridges):
                result = bridge.set_program(index) or result
            if result is None:
                self.value_applied.emit(-1, 0.0, "")
                return
            params = self.bridges[0].list_parameters()
            if params is not None:
                self.params_refreshed.emit(params)
            self.value_applied.emit(-2, float(index), result.get("name", ""))
        threading.Thread(target=work, daemon=True).start()

    def _on_params_refreshed(self, params):
        by_index = {p["index"]: p for p in params}
        self.saved_values.clear()
        for param, row, slider in self.rows:
            fresh = by_index.get(param["index"])
            if fresh is None:
                continue
            param.update(fresh)
            self.saved_values[str(param["index"])] = param["value"]
            blocked = slider.blockSignals(True)
            slider.setValue(int(round(param["value"] * 1000)))
            slider.blockSignals(blocked)
            slider.setAccessibleName((param["name"] or f"Parámetro {param['index']}") + ": " + self._display_text(param))

    def _filter(self, text):
        needle = text.strip().lower()
        for param, row, slider in self.rows:
            row.setVisible(not needle or needle in (param["name"] or "").lower())

    def _focus_first(self):
        visible = [row for param, row, slider in self.rows if row.isVisibleTo(self)]
        count = len(visible)
        accessibility.speak_player(f"{count} parámetro" + ("s" if count != 1 else ""), interrupt=True)
        for param, row, slider in self.rows:
            if row.isVisibleTo(self):
                slider.setFocus()
                break


class AudioSettingsDialog(QDialog):
    def _active_focus_controls(self):
        controls = []
        def add(widget):
            if widget.isVisible() and widget.isEnabled() and widget.focusPolicy() & Qt.TabFocus and widget not in controls:
                controls.append(widget)
        def visit(widget):
            if widget is None or not widget.isVisible() or not widget.isEnabled():
                return
            if isinstance(widget, QTabWidget):
                add(widget.tabBar())
                visit(widget.currentWidget())
            elif isinstance(widget, QScrollArea):
                visit(widget.widget())
            elif isinstance(widget, QDialogButtonBox):
                for button in widget.buttons():
                    add(button)
            elif isinstance(widget, (QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTimeEdit, QSlider, QCheckBox, QPushButton, QListWidget, QTextEdit, QPlainTextEdit)):
                add(widget)
            elif widget.layout() is not None:
                walk(widget.layout())
            else:
                add(widget)
        def walk(layout):
            for index in range(layout.count()):
                item = layout.itemAt(index)
                if item.widget() is not None:
                    visit(item.widget())
                elif item.layout() is not None:
                    walk(item.layout())
        walk(self.layout())
        return controls

    def focusNextPrevChild(self, forward):
        controls = self._active_focus_controls()
        if not controls:
            return super().focusNextPrevChild(forward)
        focused = QApplication.focusWidget()
        current = next((i for i, widget in enumerate(controls)
                        if focused is not None and (widget is focused or widget.isAncestorOf(focused))), None)
        index = (current + (1 if forward else -1)) % len(controls) if current is not None else (0 if forward else len(controls)-1)
        controls[index].setFocus(Qt.TabFocusReason if forward else Qt.BacktabFocusReason)
        return True

    def _create_data_backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "Crear copia de seguridad", "SRB-copia-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + ".zip", "Copias ZIP (*.zip)")
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            main = self.parent()
            if not ConfigManager.save(main.audio_engine, playlist_items=main._get_playlist_items()) or not encoder_manager.save():
                raise RuntimeError("No se pudo guardar la configuración actual.")
            main._save_pisadores()
            with zipfile.ZipFile(path + ".tmp", "w", zipfile.ZIP_DEFLATED) as archive:
                for name, source in _backup_paths.items():
                    if os.path.isfile(source):
                        archive.write(source, name)
                    elif name in _backup_required:
                        archive.writestr(name, "[]" if name == "encoders_config.json" else "{}")
            _read_backup(path + ".tmp")
            os.replace(path + ".tmp", path)
            QMessageBox.information(self, "Copia de seguridad", "Copia creada correctamente. Contiene contraseñas: guárdela en un lugar seguro.")
        except Exception as exc:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            QMessageBox.warning(self, "Error de copia de seguridad", str(exc))

    def _restore_data_backup(self):
        path, _ = QFileDialog.getOpenFileName(self, "Restaurar copia de seguridad", "", "Copias ZIP (*.zip)")
        if not path:
            return
        try:
            _read_backup(path)
            if QMessageBox.question(self, "Restaurar copia", "Se reemplazará la configuración actual al volver a abrir el programa. ¿Continuar?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            os.makedirs(os.path.dirname(_restore_pending), exist_ok=True)
            shutil.copy2(path, _restore_pending + ".tmp")
            os.replace(_restore_pending + ".tmp", _restore_pending)
            QMessageBox.information(self, "Restauración preparada", "Cierre completamente el programa y vuelva a abrirlo para aplicar la copia.")
            self.reject()
        except Exception as exc:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            QMessageBox.warning(self, "Error de restauración", str(exc))

    def _manage_time_exclusions(self, rules, toks=False):
        dialog = QDialog(self)
        dialog.setWindowTitle("Exclusiones de toks" if toks else "Exclusiones de locuciones automáticas")
        layout = QVBoxLayout(dialog)
        listing = MarkableList()
        listing.setAccessibleName("Reglas de exclusión")
        listing.setSelectionMode(QListWidget.ExtendedSelection)
        layout.addWidget(listing)
        working = json.loads(json.dumps(rules))
        days = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
        def refresh():
            row = listing.currentRow()
            listing.clear()
            for rule in working:
                scope = describe_exclusion_dates(rule) or ", ".join(days[d] for d in rule["days"])
                times = ", ".join(f"{h:02d}:{m:02d}" for h, m in rule.get("schedules", [(h, m) for h in rule.get("hours", []) for m in rule.get("minutes", [29, 59] if toks else range(60))]))
                if not times and (rule.get("dates") or rule.get("annual_dates")):
                    times = "Día completo"
                listing.add_marked_item(rule["name"] + (" - Activada" if rule["enabled"] else " - Desactivada") + " - " + scope + " - " + times)
            if working:
                listing.setCurrentRow(max(0, min(row, len(working)-1)))
        def edit(index):
            old = working[index] if index >= 0 else {}
            editor = QDialog(dialog)
            editor.setWindowTitle("Editar exclusión" if old else "Añadir exclusión")
            form = QFormLayout(editor)
            name = QLineEdit(old.get("name", "Nueva exclusión"))
            form.addRow("Nombre:", name)
            enabled = QCheckBox("Activar regla")
            enabled.setChecked(old.get("enabled", True))
            form.addRow(enabled)
            selected_days = set(old.get("days", []))
            scope = QComboBox(editor)
            scope.addItem("Días de la semana",False)
            scope.addItem("Una fecha",True)
            scope.setAccessibleName("Aplicar exclusión a")
            scope.setCurrentIndex(int(bool(old.get("dates") or old.get("annual_dates"))))
            form.addRow("Aplicar exclusión a",scope)
            date_fields = DateExclusionFields(editor,form,old)
            date_hint = QLabel("Deja el año vacío para repetir cada año. Sin horarios, se excluye el día completo.",editor)
            date_hint.setWordWrap(True)
            form.addRow(date_hint)
            def show_date(*_):
                date_fields.show_fields(scope.currentData())
                form.setRowVisible(date_hint,scope.currentData())
            scope.currentIndexChanged.connect(show_date)
            show_date()

            def add_day_checks(form_layout, selected):
                day_group = QGroupBox("Días de la semana")
                day_layout = QVBoxLayout(day_group)
                checks = []
                hint = QLabel("Estos días se aplican a todos los horarios de esta regla.")
                hint.setWordWrap(True)
                day_layout.addWidget(hint)
                for label, checked in (("Marcar todos los días de la semana", True),
                                       ("Desmarcar todos los días de la semana", False)):
                    button = QPushButton(label)
                    button.setAutoDefault(False)
                    button.clicked.connect(lambda _=False, value=checked: [c.setChecked(value) for c in checks])
                    day_layout.addWidget(button)
                for i, caption in enumerate(days):
                    check = QCheckBox(caption)
                    check.setAccessibleName(caption + ", día de la regla")
                    check.setChecked(i in selected)
                    day_layout.addWidget(check)
                    checks.append(check)
                form_layout.addRow(day_group)
                return checks

            available = ([29, 59] if toks else sorted(set(self.auto_minutes)))  # toks: siempre :29 y :59, no dependen de casillas ocultas
            schedules = sorted({(int(h), int(m)) for h, m in old.get("schedules", [(h, m) for h in old.get("hours", []) for m in old.get("minutes", [29, 59] if toks else range(60))])})
            original_schedules = list(schedules)
            def manage_schedules():
                dlg = QDialog(editor)
                dlg.setWindowTitle("Gestionar horarios de la regla")
                lay = QVBoxLayout(dlg)
                items = MarkableList()
                items.setAccessibleName("Horarios de la regla")
                items.setSelectionMode(QListWidget.ExtendedSelection)
                lay.addWidget(items)
                day_form = QFormLayout()
                schedule_days = add_day_checks(day_form, selected_days) if not scope.currentData() else []
                lay.addLayout(day_form)
                working_times = list(schedules)
                def refresh_times():
                    row = items.currentRow()
                    items.clear()
                    for h, m in working_times:
                        items.add_marked_item(f"{h:02d}:{m:02d}")
                    if working_times:
                        items.setCurrentRow(max(0, min(row, len(working_times)-1)))
                def edit_time(index):
                    if not available:
                        QMessageBox.warning(dlg, "Horarios", "No hay minutos habilitados en este sistema.")
                        return
                    sub = QDialog(dlg)
                    sub.setWindowTitle("Editar horario" if index >= 0 else "Añadir horario")
                    fields = QFormLayout(sub)
                    hour = QLineEdit()
                    hour.setAccessibleName("Hora, 2 dígitos, de 00 a 23; varias separadas por coma, por ejemplo 08,09,10")
                    minute = QLineEdit()
                    minute.setAccessibleName("Minuto, 2 dígitos, de 00 a 59; varios separados por coma, por ejemplo 15,45")
                    if index >= 0:
                        h, m = working_times[index]
                        hour.setText(f"{h:02d}")
                        minute.setText(f"{m:02d}")
                    fields.addRow("Hora (00 a 23; varias separadas por coma, ej. 08,09,10):", hour)
                    fields.addRow("Minuto (2 dígitos; varios separados por coma, ej. 15,45):", minute)

                    def accept_time():
                        if parse_two_digit_list(hour.text(), 0, 23) is None:
                            QMessageBox.warning(sub, "Hora", "Escriba la hora con 2 dígitos, de 00 a 23, o varias separadas por coma. Ejemplo: 08 o 08,09,10.")
                            hour.setFocus()
                            return
                        if parse_two_digit_list(minute.text(), 0, 59, set(available)) is None:
                            QMessageBox.warning(sub, "Minuto", "Escriba el minuto con 2 dígitos, o varios separados por coma, entre los habilitados: " + ", ".join(f"{a:02d}" for a in available) + ".")
                            minute.setFocus()
                            return
                        sub.accept()
                    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
                    buttons.accepted.connect(accept_time)
                    buttons.rejected.connect(sub.reject)
                    fields.addRow(buttons)
                    if sub.exec() == QDialog.Accepted:
                        pairs = cartesian_pairs(parse_two_digit_list(hour.text(), 0, 23), parse_two_digit_list(minute.text(), 0, 59, set(available)))
                        others = [t for i, t in enumerate(working_times) if i != index]
                        duplicated = [pair for pair in pairs if pair in others]
                        if duplicated and len(duplicated) == len(pairs):
                            QMessageBox.warning(dlg, "Horarios", "Este horario ya existe." if len(pairs) == 1 else "Todos estos horarios ya existen.")
                            return
                        pairs = [pair for pair in pairs if pair not in others]
                        if index >= 0:
                            working_times[index:index + 1] = pairs
                        else:
                            working_times.extend(pairs)
                        working_times.sort()
                        refresh_times()
                        if len(pairs) > 1:
                            accessibility.speak_player(f"{len(pairs)} horarios: " + ", ".join(f"{h:02d}:{m:02d}" for h, m in pairs), interrupt=True)
                        else:
                            accessibility.speak_player("Horario editado" if index >= 0 else "Horario añadido", interrupt=True)
                def remove_time(*_):
                    rows = sorted(items.rows_to_act_on(), reverse=True)
                    if rows:
                        for r in rows:
                            working_times.pop(r)
                        refresh_times()
                        accessibility.speak_player("Horario eliminado" if len(rows) == 1 else f"{len(rows)} horarios eliminados", interrupt=True)
                items.delete_pressed.connect(remove_time)
                for caption, callback in (("Añadir horario", lambda: edit_time(-1)), ("Editar horario", lambda: edit_time(items.currentRow()) if items.currentRow() >= 0 else None), ("Eliminar horario", remove_time)):
                    button = QPushButton(caption)
                    button.clicked.connect(callback)
                    lay.addWidget(button)
                buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
                buttons.accepted.connect(dlg.accept)
                buttons.rejected.connect(dlg.reject)
                lay.addWidget(buttons)
                refresh_times()
                if dlg.exec() == QDialog.Accepted:
                    schedules[:] = working_times
                    if schedule_days:
                        selected_days.clear()
                        selected_days.update(i for i, check in enumerate(schedule_days) if check.isChecked())
            schedule_button = QPushButton("Gestionar horarios")
            schedule_button.clicked.connect(manage_schedules)
            form.addRow(schedule_button)
            mode = QComboBox()
            if toks:
                mode.addItems(["Reproducir en superposición", "Desactivar toks horarios"])
                mode.setCurrentText(old.get("mode", "Desactivar toks horarios"))
                form.addRow("Acción:", mode)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            date_selection = {}
            def accept_rule():
                if scope.currentData():
                    try:
                        tag,values = date_fields.value()
                    except ValueError as exc:
                        QMessageBox.warning(editor,editor.windowTitle(),str(exc))
                        return
                    date_selection[tag] = values
                editor.accept()
            buttons.accepted.connect(accept_rule)
            buttons.rejected.connect(editor.reject)
            form.addRow(buttons)
            if editor.exec() == QDialog.Accepted:
                rule = {**old, "name": name.text().strip() or "Exclusión",
                        "enabled": enabled.isChecked(), "days": [] if date_selection else sorted(selected_days)}
                for tag in ("dates","annual_dates"):
                    rule.pop(tag,None)
                rule.update(date_selection)
                # Keep legacy hours/minutes and their original defaults unless times were actually edited.
                if not old or schedules != original_schedules:
                    rule["schedules"] = [list(pair) for pair in schedules]
                if toks:
                    rule["mode"] = mode.currentText()
                if index >= 0:
                    working[index] = rule
                else:
                    working.append(rule)
                refresh()
                accessibility.speak_player("Regla editada" if index >= 0 else "Regla añadida", interrupt=True)
        def remove(*_):
            rows = sorted(listing.rows_to_act_on(), reverse=True)
            if rows:
                for r in rows:
                    working.pop(r)
                refresh()
                accessibility.speak_player("Regla eliminada" if len(rows) == 1 else f"{len(rows)} reglas eliminadas", interrupt=True)
        listing.delete_pressed.connect(remove)
        for caption, callback in (("Añadir regla", lambda: edit(-1)), ("Editar regla", lambda: edit(listing.currentRow()) if listing.currentRow() >= 0 else None), ("Eliminar regla", remove)):
            button = QPushButton(caption)
            button.clicked.connect(callback)
            layout.addWidget(button)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        def accept_exclusions():
            def dates_only(records):
                return [row for row in records if row.get("dates") or row.get("annual_dates")]
            dated = dates_only(working)
            if dated and dated != dates_only(rules) and QMessageBox.question(dialog,dialog.windowTitle(),
                    "Las versiones anteriores a esta no aplican las exclusiones por fecha de este gestor. ¿Guardar las reglas?",
                    QMessageBox.Yes | QMessageBox.No,QMessageBox.No) != QMessageBox.Yes:
                return
            dialog.accept()
        buttons.accepted.connect(accept_exclusions)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        refresh()
        if dialog.exec() == QDialog.Accepted:
            rules[:] = working

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setUpdatesEnabled(False)
        self.setWindowTitle(ui_text('Configuración - Servicios Radio Broadcaster'))
        area = self.screen().availableGeometry()
        self.resize(min(760, area.width()-40), min(580, area.height()-80))
        self.engine = parent.audio_engine if parent else None
        dialog_layout = QVBoxLayout(self)
        self.tabs = QTabWidget()

        # Reutilizar una sola enumeración de dispositivos durante todo el diálogo.
        devices = getattr(parent, "_settings_audio_devices", None)
        if devices is None:
            try:
                devices = list(sd.query_devices())
            except Exception:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                devices = []
        selectable = getattr(parent, "_settings_selectable_devices", None)
        if selectable is None:
            selectable = _selectable_audio_devices(devices)
        out_devs = [(-1, "Predeterminado del sistema")] + [(i, f"{i}: {dev['name']}") for i, dev in selectable if dev["max_output_channels"] > 0]
        in_devs = [(-1, "Predeterminado del sistema")] + [(i, f"{i}: {dev['name']}") for i, dev in selectable if dev["max_input_channels"] > 0]

        # 1. Salidas
        tab_outputs = QWidget()
        l_out = QFormLayout(tab_outputs)

        self.combo_principal = QComboBox()
        curr_p_id = getattr(audio_config, 'principal_device_id', -1)
        for dev_id, dev_name in out_devs:
            self.combo_principal.addItem(dev_name, dev_id)
            if dev_id == curr_p_id:
                self.combo_principal.setCurrentIndex(self.combo_principal.count() - 1)

        self.combo_monitor = QComboBox()
        curr_m_id = getattr(audio_config, 'monitor_device_id', -1)
        for dev_id, dev_name in out_devs:
            self.combo_monitor.addItem(dev_name, dev_id)
            if dev_id == curr_m_id:
                self.combo_monitor.setCurrentIndex(self.combo_monitor.count() - 1)


        for attr, label in (("master2_device_id", "Master 2"), ("monitor2_device_id", "Monitor 2")):
            combo = QComboBox()
            combo.addItem("Sin dispositivo", -2)
            for dev_id, dev_name in out_devs:
                combo.addItem(dev_name, dev_id)
            combo.setCurrentIndex(max(0, combo.findData(getattr(audio_config, attr))))
            setattr(self, "combo_" + attr, combo)
        self.output_volume_sliders = {}
        self.mute_on_mic_checks = {}
        for name, label, combo in (
            ("principal", "Master 1", self.combo_principal),
            ("master2", "Master 2", self.combo_master2_device_id),
            ("monitor", "Monitor 1", self.combo_monitor),
            ("monitor2", "Monitor 2", self.combo_monitor2_device_id),
        ):
            group = QGroupBox(label)
            form = QFormLayout(group)
            chk = QCheckBox("Activar " + label)
            chk.setAccessibleName("Activar " + label)
            chk.setChecked(getattr(audio_config, name + "_enabled"))
            setattr(self, "chk_output_" + name, chk)
            combo.setAccessibleName("Dispositivo de audio de " + label)
            form.addRow(chk)
            form.addRow("Dispositivo:", combo)
            slider = QSlider(Qt.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(audio_config.output_volumes[name])
            slider.setAccessibleName("Volumen de " + label + " en porcentaje")
            self.output_volume_sliders[name] = slider
            form.addRow("Volumen (%):", slider)
            if name in audio_config.mute_on_mic:
                mute = QCheckBox("Silenciar al abrir el micrófono")
                mute.setAccessibleName(label + ": Silenciar al abrir el micrófono")
                mute.setChecked(audio_config.mute_on_mic[name])
                self.mute_on_mic_checks[name] = mute
                form.addRow(mute)
            l_out.addRow(group)
        refresh_devices = QPushButton("Actualizar dispositivos de audio")
        refresh_devices.clicked.connect(self._refresh_audio_devices)
        l_out.addRow(refresh_devices)

        output_tabs = QTabWidget()
        output_tabs.setAccessibleName("Apartados de salidas")
        output_tabs.addTab(tab_outputs, "Dispositivos")
        preview_tab = QWidget()
        preview_form = QFormLayout(preview_tab)
        self.preview_enabled = QCheckBox("Activar dispositivo de preescucha")
        self.preview_enabled.setChecked(audio_config.preview_enabled)
        self.preview_device = QComboBox()
        self.preview_device.setAccessibleName("Dispositivo independiente de preescucha")
        self.preview_device.addItem("Sin dispositivo", -2)
        for index, dev in selectable:
            if dev["max_output_channels"] > 0:
                self.preview_device.addItem(dev["name"], index)
        idx = self.preview_device.findData(audio_config.preview_device_id)
        self.preview_device.setCurrentIndex(max(0, idx))
        preview_form.addRow(self.preview_enabled)
        preview_form.addRow("Dispositivo de preescucha:", self.preview_device)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(0, 100)
        slider.setValue(audio_config.output_volumes["preview"])
        slider.setAccessibleName("Volumen de preescucha en porcentaje")
        self.output_volume_sliders["preview"] = slider
        preview_form.addRow("Volumen (%):", slider)
        routing = QWidget()
        route_layout = QVBoxLayout(routing)
        route_tabs = QTabWidget()
        route_tabs.setAccessibleName("Apartados de enrutamiento")
        route_layout.addWidget(route_tabs)
        self.route_checks = {}
        self.effect_checks = {}
        self.monitor_effect_only_checks = {}
        for name, label in (("principal", "Master 1"), ("master2", "Master 2"), ("monitor", "Monitor 1"), ("monitor2", "Monitor 2")):
            group = QGroupBox(label)
            form = QFormLayout(group)
            self.route_checks[name] = {}
            if name in MONITORS:
                self.monitor_effect_only_checks[name] = {}
            for kind, title in (("mic", "Micrófono"), ("line", "Línea de entrada")):
                for i in range(1, INPUT_COUNT + 1):
                    sid = f"{kind}_{i}"
                    check = QCheckBox(f"Incluir {title} {i} en {label}")
                    check.setChecked(audio_config.output_routes[name][sid])
                    self.route_checks[name][sid] = check
                    form.addRow(check)
                    if name in MONITORS:
                        only = QCheckBox(f"Solo delay de {title.lower()} {i} en {label}")
                        only.setAccessibleDescription("Quita la señal directa de esta entrada de este monitor. "
                                                      "Respeta la casilla Incluir Delay de este monitor.")
                        only.setChecked(audio_config.monitor_effect_only[name].get(sid, False))
                        self.monitor_effect_only_checks[name][sid] = only
                        form.addRow(only)
            self.effect_checks[name] = {}
            for effect, title in (("delay", "Delay"), ("reverb", "Reverb"), ("vst", "VST"), ("procesor", "Servicios de Radio Procesor"), ("agc", "AGC")):
                fx = QCheckBox(f"Incluir {title} en {label}")
                fx.setChecked(audio_config.output_effects[name][effect])
                self.effect_checks[name][effect] = fx
                form.addRow(fx)
            fx_vst = self.effect_checks[name]["vst"]
            fx_procesor = self.effect_checks[name]["procesor"]
            fx_vst.setAccessibleDescription("Excluyente: al marcarla se desmarca Servicios de Radio Procesor de esta salida.")
            fx_procesor.setAccessibleDescription("Excluyente: al marcarla se desmarca el VST de esta salida.")
            fx_vst.toggled.connect(lambda checked, other=fx_procesor: other.setChecked(False) if checked else None)
            fx_procesor.toggled.connect(lambda checked, other=fx_vst: other.setChecked(False) if checked else None)
            if name in MONITORS:
                scroll = QScrollArea()
                scroll.setWidgetResizable(True)
                scroll.setFocusPolicy(Qt.NoFocus)
                scroll.setWidget(group)
                route_tabs.addTab(scroll, label)
            else:
                route_tabs.addTab(group, label)
        output_tabs.addTab(routing, "Enrrutado")
        output_tabs.addTab(preview_tab, "Preescucha")

        # 3. Micrófonos
        tab_mics = QWidget()
        l_mics_main = QVBoxLayout(tab_mics)
        container_mics = QWidget()
        l_mics_form = QVBoxLayout(container_mics)
        mics_tabs = QTabWidget()
        mics_tabs.setAccessibleName("Apartados de micrófono")
        l_mics_form.addWidget(mics_tabs)

        self.mic_configs = []
        for i in range(1, INPUT_COUNT + 1):
            group_mic = QGroupBox(f"Micrófono {i}")
            g_layout = QFormLayout(group_mic)

            combo_mic_dev = QComboBox()
            curr_mic_id = getattr(audio_config, f"mic{i}_device_id", -1)
            for dev_id, dev_name in in_devs:
                combo_mic_dev.addItem(dev_name, dev_id)
                if dev_id == curr_mic_id:
                    combo_mic_dev.setCurrentIndex(combo_mic_dev.count() - 1)

            slider_mic_vol = QSlider(Qt.Horizontal)
            slider_mic_vol.setRange(0, 150)
            slider_mic_vol.setValue(getattr(audio_config, f"mic{i}_volume", 100))

            chk_mic_dsp = QCheckBox("Aplicar procesador DSP de canal (Gate, Delay, Reverb, Chorus, Flanger)")
            chk_mic_dsp.setChecked(getattr(audio_config, f"mic{i}_use_dsp", True))

            h_fx = QHBoxLayout()
            btn_gate = QPushButton(f"Ajustar Gate Mic {i}...")
            btn_delay = QPushButton(f"Ajustar Delay Mic {i}...")
            btn_reverb = QPushButton(f"Ajustar Reverb Mic {i}...")

            proc = self.engine.dsp.mic_processors.get(i) if self.engine else None
            btn_gate.clicked.connect(lambda chk=False, idx=i, p=proc: self._open_channel_gate(idx, p))
            btn_delay.clicked.connect(lambda chk=False, idx=i, p=proc: self._open_channel_delay(idx, p))
            btn_reverb.clicked.connect(lambda chk=False, idx=i, p=proc: self._open_channel_reverb(idx, p))

            h_fx.addWidget(btn_gate)
            h_fx.addWidget(btn_delay)
            h_fx.addWidget(btn_reverb)
            chorus_button = QPushButton(f"Ajustar Chorus Mic {i}...")
            chorus_button.clicked.connect(lambda checked=False, p=proc, idx=i: self._open_channel_chorus(idx, p))
            h_fx.addWidget(chorus_button)
            flanger_button = QPushButton(f"Ajustar Flanger Mic {i}...")
            flanger_button.clicked.connect(lambda checked=False, p=proc, idx=i: self._open_channel_flanger(idx, p))
            h_fx.addWidget(flanger_button)

            g_layout.addRow(QLabel("Entrada de Audio:"), combo_mic_dev)
            g_layout.addRow(QLabel("Ganancia (%):"), slider_mic_vol)
            g_layout.addRow(chk_mic_dsp)
            send_encoder = QCheckBox(f"Enviar micrófono {i} a los encoders")
            send_encoder.setChecked(getattr(audio_config, f"mic{i}_send_encoder", True))
            g_layout.addRow(send_encoder)
            preamp = QSlider(Qt.Horizontal)
            preamp.setRange(-24, 24)
            preamp.setValue(getattr(audio_config, f"mic{i}_preamp_db"))
            preamp.setAccessibleName("Preamplificación micrófono " + str(i) + " en decibelios")
            g_layout.addRow("Preamplificación (dB):", preamp)
            g_layout.addRow("Efectos dedicados:", h_fx)

            mics_tabs.addTab(group_mic, f"Micrófono {i}")
            self.mic_configs.append({"device": combo_mic_dev, "volume": slider_mic_vol, "use_dsp": chk_mic_dsp, "preamp": preamp, "send_encoder": send_encoder})

        l_mics_main.addWidget(container_mics)
        refresh_devices = QPushButton("Actualizar dispositivos de audio")
        refresh_devices.clicked.connect(self._refresh_audio_devices)
        l_mics_main.addWidget(refresh_devices)
        entradas_tabs = QTabWidget()
        entradas_tabs.setAccessibleName("Apartados de Entradas")
        entradas_tabs.addTab(tab_mics, "Micrófonos")

        # 4. Líneas de Entrada (1-3)
        tab_lines = QWidget()
        l_lines_main = QVBoxLayout(tab_lines)
        container_lines = QWidget()
        l_lines_form = QVBoxLayout(container_lines)
        lines_tabs = QTabWidget()
        lines_tabs.setAccessibleName("Apartados de línea")
        l_lines_form.addWidget(lines_tabs)

        self.line_tone_settings = json.loads(json.dumps(self.engine.tone_detector_settings.get("lines", {})))
        self.line_configs = []
        for i in range(1, INPUT_COUNT + 1):
            group_line = QGroupBox(f"Línea de Entrada {i} ({input_shortcut('line', i)})")
            g_layout = QFormLayout(group_line)

            combo_line_dev = QComboBox()
            curr_line_id = getattr(audio_config, f"line{i}_device_id", -1)
            for dev_id, dev_name in in_devs:
                combo_line_dev.addItem(dev_name, dev_id)
                if dev_id == curr_line_id:
                    combo_line_dev.setCurrentIndex(combo_line_dev.count() - 1)

            slider_line_vol = QSlider(Qt.Horizontal)
            slider_line_vol.setRange(0, 150)
            slider_line_vol.setValue(getattr(audio_config, f"line{i}_volume", 100))

            chk_line_dsp = QCheckBox("Aplicar procesador DSP de canal (Gate, Delay, Reverb, Chorus, Flanger)")
            chk_line_dsp.setChecked(getattr(audio_config, f"line{i}_use_dsp", True))

            h_line_fx = QHBoxLayout()
            btn_l_gate = QPushButton(f"Ajustar Gate Línea {i}...")
            btn_l_delay = QPushButton(f"Ajustar Delay Línea {i}...")
            btn_l_reverb = QPushButton(f"Ajustar Reverb Línea {i}...")

            line_proc = self.engine.dsp.line_processors.get(i) if self.engine else None
            btn_l_gate.clicked.connect(lambda chk=False, idx=i, p=line_proc: self._open_channel_gate(idx, p))
            btn_l_delay.clicked.connect(lambda chk=False, idx=i, p=line_proc: self._open_channel_delay(idx, p))
            btn_l_reverb.clicked.connect(lambda chk=False, idx=i, p=line_proc: self._open_channel_reverb(idx, p))

            h_line_fx.addWidget(btn_l_gate)
            h_line_fx.addWidget(btn_l_delay)
            h_line_fx.addWidget(btn_l_reverb)
            chorus_button = QPushButton(f"Ajustar Chorus Línea {i}...")
            chorus_button.clicked.connect(lambda checked=False, p=line_proc, idx=i: self._open_channel_chorus(idx, p))
            h_line_fx.addWidget(chorus_button)
            flanger_button = QPushButton(f"Ajustar Flanger Línea {i}...")
            flanger_button.clicked.connect(lambda checked=False, p=line_proc, idx=i: self._open_channel_flanger(idx, p))
            h_line_fx.addWidget(flanger_button)

            g_layout.addRow(QLabel("Entrada de Audio:"), combo_line_dev)
            g_layout.addRow(QLabel("Ganancia (%):"), slider_line_vol)
            g_layout.addRow(chk_line_dsp)
            send_encoder = QCheckBox(f"Enviar línea {i} a los encoders")
            send_encoder.setChecked(getattr(audio_config, f"line{i}_send_encoder", True))
            g_layout.addRow(send_encoder)
            preamp = QSlider(Qt.Horizontal)
            preamp.setRange(-24, 24)
            preamp.setValue(getattr(audio_config, f"line{i}_preamp_db"))
            preamp.setAccessibleName("Preamplificación línea " + str(i) + " en decibelios")
            g_layout.addRow("Preamplificación (dB):", preamp)
            g_layout.addRow("Efectos dedicados:", h_line_fx)

            tone_button = QPushButton("Configurar detector DTMF y MF")
            tone_button.clicked.connect(lambda checked=False, idx=i: self.parent()._tone_detector_dialog(idx, self))
            g_layout.addRow(tone_button)
            lines_tabs.addTab(group_line, f"Línea {i}")
            self.line_configs.append({"device": combo_line_dev, "volume": slider_line_vol, "use_dsp": chk_line_dsp, "preamp": preamp, "send_encoder": send_encoder})

        l_lines_main.addWidget(container_lines)
        refresh_devices = QPushButton("Actualizar dispositivos de audio")
        refresh_devices.clicked.connect(self._refresh_audio_devices)
        l_lines_main.addWidget(refresh_devices)
        entradas_tabs.addTab(tab_lines, "Líneas de Entrada")
        audio_tabs = QTabWidget()
        audio_tabs.setAccessibleName("Apartados de Audio")
        audio_tabs.addTab(entradas_tabs, "Entradas")
        audio_tabs.addTab(output_tabs, "Salidas")
        # Servicios de Radio Procesor como pestaña propia dentro de Audio
        # (pedido de Ruben, 16 dic 2026): misma pantalla y controles, con
        # subpestañas Ecualizador, Compresor multibanda y AGC.
        library = parent._processor_preview_library() if parent is not None else None
        if library is not None:
            from processor_preview import ProcessorDialog
            processor_dialog = ProcessorDialog(
                parent._processor_preview_store(), library, parent=self,
                preview_enabled=getattr(parent, "_processor_preview_enabled", False),
                on_preview_toggle=lambda value: setattr(parent, "_processor_preview_enabled", value),
                master_enabled=parent._processor_master_enabled(),
                on_master_toggle=parent._processor_set_master,
                on_live_change=parent._procesor_live_update,
                ceiling_store=parent._processor_ceiling_store(),
                initial_settings=parent.audio_engine.master_bus._procesor_live_snapshot(),
                sample_rate=parent.audio_engine.master_bus.sample_rate)
            equalizer_page = QWidget()
            equalizer_page.setAccessibleName("Ecualizador")
            button_box = processor_dialog.findChild(QDialogButtonBox)
            if button_box is not None and button_box.button(QDialogButtonBox.StandardButton.Close) is not None:
                button_box.button(QDialogButtonBox.StandardButton.Close).hide()  # En una pestaña no hay diálogo que cerrar.
            equalizer_page.setLayout(processor_dialog.layout())
            self._processor_dialog = processor_dialog

            from agc import (read_agc_settings, AGC_START, TARGET_MIN, TARGET_MAX, BOOST_MIN, BOOST_MAX,
                             RESPONSE_MIN, RESPONSE_MAX)
            try:
                agc_saved = parent.audio_engine.master_bus._agc_live_settings or read_agc_settings(parent._agc_store())
            except (OSError, ValueError):
                agc_saved = dict(AGC_START)
            agc_page = QWidget()
            agc_page.setAccessibleName("AGC")
            agc_form = QFormLayout(agc_page)
            agc_intro = QLabel('Nivela el volumen del programa hacia el objetivo, antes del Procesor. '
                               'Se aplica en las salidas, los encoders y la grabación donde marques su casilla. '
                               'Los cambios se oyen al momento; guarda los ajustes para conservarlos.')
            agc_intro.setWordWrap(True)
            agc_form.addRow(agc_intro)
            agc_enable = QCheckBox('&Activar AGC')
            agc_enable.setAccessibleName('Activar AGC')
            agc_enable.setAccessibleDescription('Interruptor general del AGC. Al desactivarlo, las salidas con casilla de AGC pasan el audio sin nivelar.')
            agc_enable.setChecked(agc_saved['enabled'])
            agc_enable.toggled.connect(lambda value: parent._agc_save({'enabled': bool(value)}))
            agc_form.addRow(agc_enable)
            agc_target = QDoubleSpinBox()
            agc_target.setRange(TARGET_MIN, TARGET_MAX)
            agc_target.setSingleStep(.5)
            agc_target.setDecimals(1)
            agc_target.setSuffix(' dB')
            agc_target.setValue(agc_saved['target_db'])
            agc_target.setAccessibleName('Nivel objetivo del AGC, en decibelios')
            agc_target.valueChanged.connect(lambda value: parent._agc_live_update({'target_db': float(value)}))
            agc_form.addRow('Nivel objetivo', agc_target)
            agc_boost = QDoubleSpinBox()
            agc_boost.setRange(BOOST_MIN, BOOST_MAX)
            agc_boost.setSingleStep(.5)
            agc_boost.setDecimals(1)
            agc_boost.setSuffix(' dB')
            agc_boost.setValue(agc_saved['max_boost_db'])
            agc_boost.setAccessibleName('Realce máximo del AGC, en decibelios')
            agc_boost.valueChanged.connect(lambda value: parent._agc_live_update({'max_boost_db': float(value)}))
            agc_form.addRow('Realce máximo', agc_boost)
            agc_response = QDoubleSpinBox()
            agc_response.setRange(RESPONSE_MIN, RESPONSE_MAX)
            agc_response.setSingleStep(.5)
            agc_response.setDecimals(1)
            agc_response.setSuffix(' segundos')
            agc_response.setValue(agc_saved['response_seconds'])
            agc_response.setAccessibleName('Tiempo de respuesta del AGC, en segundos')
            agc_response.setAccessibleDescription('Más segundos: nivelación más lenta. Menos segundos: reacciona antes a cambios de nivel.')
            agc_response.valueChanged.connect(lambda value: parent._agc_live_update({'response_seconds': float(value)}))
            agc_form.addRow('Tiempo de respuesta', agc_response)
            agc_preview = QCheckBox('Aplicar AGC a la &preescucha independiente')
            agc_preview.setAccessibleName('Aplicar AGC a la preescucha independiente')
            agc_preview.setChecked(getattr(parent, "_agc_preview_enabled", False))
            agc_preview.toggled.connect(lambda value: setattr(parent, "_agc_preview_enabled", value))
            agc_form.addRow(agc_preview)
            agc_status = QLabel('')
            agc_status.setAccessibleName('Estado de la configuración del AGC')
            agc_save = QPushButton('&Guardar ajustes de AGC')
            def _save_agc():
                ok = parent._agc_save({'enabled': agc_enable.isChecked(),
                                       'target_db': float(agc_target.value()),
                                       'max_boost_db': float(agc_boost.value()),
                                       'response_seconds': float(agc_response.value())})
                agc_status.setText('Ajustes de AGC guardados.' if ok else 'No se pudieron guardar los ajustes de AGC.')
            agc_save.clicked.connect(_save_agc)
            agc_form.addRow(agc_save)
            agc_form.addRow(agc_status)

            processor_tabs = QTabWidget()
            processor_tabs.setAccessibleName("Servicios de Radio Procesor")
            processor_tabs.addTab(equalizer_page, "Ecualizador")
            processor_tabs.addTab(processor_dialog.multiband, "Compresor multibanda")
            processor_tabs.addTab(agc_page, "AGC")
            audio_tabs.addTab(processor_tabs, "Servicios de Radio Procesor")
        self.tabs.addTab(audio_tabs, "Audio")

        tab_performance = QWidget()
        performance_layout = QFormLayout(tab_performance)
        self.combo_audio_buffer = QComboBox()
        self.combo_audio_buffer.setAccessibleName("Búfer de reproducción local")
        for ms in LOCAL_PLAYBACK_BUFFER_OPTIONS_MS:
            self.combo_audio_buffer.addItem(f"{ms} milisegundos", ms)
        self.combo_audio_buffer.setCurrentIndex(max(0, self.combo_audio_buffer.findData(audio_config.audio_buffer_ms)))
        self.combo_performance_profile = QComboBox()
        for label, key, _ms in LOCAL_PLAYBACK_BUFFER_PRESETS:
            self.combo_performance_profile.addItem(label, key)
        self.combo_performance_profile.setCurrentIndex(self.combo_performance_profile.findData(audio_config.performance_profile))
        self.combo_performance_profile.currentIndexChanged.connect(lambda _: self.combo_audio_buffer.setCurrentIndex(self.combo_audio_buffer.findData(LOCAL_PLAYBACK_BUFFER_BY_PROFILE[self.combo_performance_profile.currentData()])))
        performance_layout.addRow("Perfil de rendimiento:", self.combo_performance_profile)
        performance_layout.addRow("Búfer de reproducción local:", self.combo_audio_buffer)
        self.chk_audio_mmcss = QCheckBox("Activar prioridad multimedia en Windows")
        self.chk_audio_mmcss.setChecked(audio_config.audio_mmcss_enabled)
        performance_layout.addRow(self.chk_audio_mmcss)

        # 5. Ducking
        tab_att = QWidget()
        l_att = QFormLayout(tab_att)
        self.chk_ducking = QCheckBox("Atenuación manual con M")
        self.chk_ducking.setChecked(getattr(audio_config, 'ducking_active', True))
        self.spin_duck_val = QSpinBox()
        self.spin_duck_val.setRange(0, 100)
        self.spin_duck_val.setValue(getattr(audio_config, 'ducking_attenuation_pct', 30))
        self.spin_duck_val.setSuffix(" %")
        self.spin_duck_val.setAccessibleName("Nivel de música con atenuador activo")

        self.chk_ducking.hide()
        l_att.addRow(QLabel("Pulse M para activar o desactivar el atenuador."))
        l_att.addRow(QLabel("Nivel de música con atenuador activo:"), self.spin_duck_val)
        self.ducking_controls = {}
        def duck_spin(key, label, low, high, suffix):
            spin = QSpinBox()
            spin.setRange(low, high)
            spin.setSuffix(suffix)
            spin.setValue(getattr(audio_config, key))
            spin.setAccessibleName(label)
            l_att.addRow(label, spin)
            self.ducking_controls[key] = spin
        duck_spin("ducking_manual_down_ms", "Manual: tiempo de bajada", 0, 10000, " ms")
        duck_spin("ducking_manual_up_ms", "Manual: tiempo de subida", 0, 10000, " ms")
        self.duck_voice_enabled = QCheckBox("Activar atenuación automática por voz")
        self.duck_voice_enabled.setChecked(audio_config.ducking_voice_enabled)
        l_att.addRow(self.duck_voice_enabled)
        self.duck_voice_sources = {}
        for kind, label in (("mic", "Micrófono"), ("line", "Línea de entrada")):
            for i in range(1, INPUT_COUNT + 1):
                sid = f"{kind}_{i}"
                check = QCheckBox(f"Detectar voz en {label} {i}")
                check.setChecked(sid in audio_config.ducking_voice_sources)
                l_att.addRow(check)
                self.duck_voice_sources[sid] = check
        duck_spin("ducking_voice_threshold_db", "Automática: umbral de voz", -80, 0, " dBFS")
        duck_spin("ducking_voice_pct", "Automática: nivel de música", 0, 100, " %")
        duck_spin("ducking_voice_down_ms", "Automática: tiempo de bajada", 0, 10000, " ms")
        duck_spin("ducking_voice_hold_ms", "Automática: espera sin voz", 0, 10000, " ms")
        duck_spin("ducking_voice_up_ms", "Automática: tiempo de subida", 0, 10000, " ms")
        duck_spin("ducking_presenter_down_ms", "Presentador: tiempo de bajada", 0, 10000, " ms")
        duck_spin("ducking_presenter_up_ms", "Presentador: tiempo de subida", 0, 10000, " ms")
        audio_tabs.insertTab(2, tab_att, "Ducking")

        # Red: Encoders (se construye al abrir la pestaña) y DNS dinámico.
        red_tabs = QTabWidget()
        red_tabs.setAccessibleName("Apartados de Red")
        self._encoder_placeholder = QWidget()
        red_tabs.addTab(self._encoder_placeholder, "Encoders")
        self._ddns_page = DdnsPage(self.engine.system_settings.get('ddns_providers', []) if self.engine else [],
                                   parent._ddns_service.statuses if parent and hasattr(parent, '_ddns_service') else dict)
        red_tabs.addTab(self._ddns_page, "DNS dinámico")
        self._ntp_page = self._build_ntp_page()
        red_tabs.addTab(self._ntp_page, "Sincronización de hora")
        self._red_tabs = red_tabs
        self.tabs.addTab(red_tabs, "Red")

        # 7. Grabador Local
        tab_rec = QWidget()
        l_rec = QFormLayout(tab_rec)
        rec = parent.audio_engine.recorder if parent else None

        self.txt_rec_dir = QLineEdit(rec.output_dir if rec else "")
        btn_browse_rec = QPushButton("Examinar...")

        def _browse_dir():
            d = QFileDialog.getExistingDirectory(self, "Seleccionar Carpeta de Grabación")
            if d:
                self.txt_rec_dir.setText(d)
        btn_browse_rec.clicked.connect(_browse_dir)

        hb_dir = QHBoxLayout()
        hb_dir.addWidget(self.txt_rec_dir)
        hb_dir.addWidget(btn_browse_rec)

        self.combo_rec_format = QComboBox()
        self.combo_rec_format.addItems(["MP3", "WAV"])
        if rec:
            self.combo_rec_format.setCurrentText(rec.format)

        self.combo_rec_bitrate = QComboBox()
        for b in [64, 96, 128, 160, 192, 256, 320]:
            self.combo_rec_bitrate.addItem(f"{b} kbps", b)
        if rec:
            idx = self.combo_rec_bitrate.findData(rec.bitrate)
            if idx >= 0:
                self.combo_rec_bitrate.setCurrentIndex(idx)
        else:
            self.combo_rec_bitrate.setCurrentIndex(4)

        def _on_format_changed(fmt):
            self.combo_rec_bitrate.setEnabled(fmt == "MP3")
        self.combo_rec_format.currentTextChanged.connect(_on_format_changed)
        _on_format_changed(self.combo_rec_format.currentText())

        self.chk_split = QCheckBox("Dividir grabaciones en bloques de tiempo continuos")
        self.chk_split.setChecked(rec.split_enabled if rec else False)
        self.spin_split_mins = QSpinBox()
        self.spin_split_mins.setRange(1, 1440)
        self.spin_split_mins.setValue(rec.split_interval_minutes if rec else 60)
        self.spin_split_mins.setSuffix(" minutos")

        l_rec.addRow(QLabel("Carpeta de Grabación:"), hb_dir)
        l_rec.addRow("Formato de Grabación:", self.combo_rec_format)
        l_rec.addRow("Calidad / Bitrate:", self.combo_rec_bitrate)
        self.chk_rec_vst = QCheckBox("Grabar con VST")
        self.chk_rec_vst.setAccessibleDescription("Marcada: grabación procesada con VST. Desmarcada: grabación plana, sin efectos.")
        self.chk_rec_vst.setChecked(bool(getattr(rec, "processed", True) and getattr(rec, "use_vst", True)))
        l_rec.addRow(self.chk_rec_vst)
        self.chk_rec_procesor = QCheckBox("Grabar con Servicios de Radio Procesor")
        self.chk_rec_procesor.setAccessibleDescription("Marcada: grabación procesada con Servicios de Radio Procesor. Desmarcada: no se aplica el Procesor a la grabación.")
        self.chk_rec_procesor.setChecked(bool(getattr(rec, "use_procesor", False)) and not getattr(rec, "use_vst", False))
        l_rec.addRow(self.chk_rec_procesor)
        self.chk_rec_vst.setAccessibleDescription("Activa el VST para la grabación. Al marcarla se desmarca Servicios de Radio Procesor; no cambia la casilla del AGC.")
        self.chk_rec_vst.toggled.connect(lambda checked: self.chk_rec_procesor.setChecked(False) if checked else None)
        self.chk_rec_procesor.toggled.connect(lambda checked: self.chk_rec_vst.setChecked(False) if checked else None)
        self.chk_rec_agc = QCheckBox("Grabar con AGC")
        self.chk_rec_agc.setAccessibleName(self.chk_rec_agc.text())
        self.chk_rec_agc.setAccessibleDescription("Aplica el AGC a la grabación local cuando el interruptor general del AGC está activado.")
        self.chk_rec_agc.setChecked(bool(getattr(rec, "use_agc", False)))
        l_rec.addRow(self.chk_rec_agc)
        rec_note = QLabel("Para grabar sin estos efectos, deja las tres casillas desmarcadas. Para usar VST, activa el puente y configura la cadena de Grabación.")
        rec_note.setWordWrap(True)
        l_rec.addRow(rec_note)
        l_rec.addRow(self.chk_split)
        l_rec.addRow(QLabel("Intervalo de archivo:"), self.spin_split_mins)
        self.tabs.addTab(tab_rec, "Grabador Local")

        # 8. Locuciones Horarias: misma organización que Publicidad.
        from hourly_managers_ui import HourlyManager
        curr_enabled = getattr(parent.audio_engine if parent else None, 'time_announcement_enabled', True)
        tab_time_ann = self.hourly_manager = HourlyManager(self, 'Locuciones horarias',
            'Activar locuciones horarias automáticas', curr_enabled,
            'Gestiona los minutos automáticos, las carpetas de audio y sus fundidos.')
        self.chk_time_ann_enabled = tab_time_ann.enabled_box

        curr_folder = getattr(parent.audio_engine if parent else None, 'time_announcement_folder', '')
        self.txt_time_ann_dir = QLineEdit(curr_folder)

        btn_browse_time = QPushButton("Examinar...")

        def _browse_time_dir():
            d = QFileDialog.getExistingDirectory(self, "Seleccionar Carpeta de Locuciones")
            if d:
                self.txt_time_ann_dir.setText(d)
        btn_browse_time.clicked.connect(_browse_time_dir)

        hb_time_dir = QHBoxLayout()
        hb_time_dir.addWidget(self.txt_time_ann_dir)
        hb_time_dir.addWidget(btn_browse_time)

        self.txt_time_ann_dir.setAccessibleName('Carpeta de locuciones horarias automáticas')
        btn_browse_time.setAccessibleName('Examinar: carpeta de locuciones horarias automáticas')
        self.time_ann_format = QComboBox()
        self.time_ann_format.addItem("24 horas", 24)
        self.time_ann_format.addItem("12 horas", 12)
        self.time_ann_format.setAccessibleName("Formato de locución horaria")
        self.time_ann_format.setCurrentIndex(1 if getattr(parent.audio_engine if parent else None, "time_announcement_format", 24) == 12 else 0)
        self.manual_time_dir = QLineEdit(parent.audio_engine.manual_time_folder)
        self.manual_time_dir.setAccessibleName("Carpeta de locuciones manuales H")
        manual_browse = QPushButton("Examinar locuciones manuales")
        def browse_manual():
            folder = QFileDialog.getExistingDirectory(self, "Carpeta de locuciones manuales")
            if folder:
                self.manual_time_dir.setText(folder)
        manual_browse.clicked.connect(browse_manual)
        manual_row = QHBoxLayout()
        manual_row.addWidget(self.manual_time_dir)
        manual_row.addWidget(manual_browse)
        self.auto_minutes = list(parent.audio_engine.automatic_time_minutes)
        def choose_minutes():
            dialog = QDialog(self)
            dialog.setWindowTitle("Minutos de locuciones automáticas")
            layout = QVBoxLayout(dialog)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            page = QWidget()
            checks_layout = QVBoxLayout(page)
            checks = []
            for minute in range(60):
                check = QCheckBox(f"Minuto {minute:02d}")
                check.setChecked(minute in self.auto_minutes)
                checks_layout.addWidget(check)
                checks.append(check)
            scroll.setWidget(page)
            for label, state in (("Marcar todos", True), ("Desmarcar todos", False)):
                button = QPushButton(label)
                button.clicked.connect(lambda checked=False, value=state: [c.setChecked(value) for c in checks])
                layout.addWidget(button)
            layout.addWidget(scroll)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec() == QDialog.Accepted:
                self.auto_minutes = [i for i, check in enumerate(checks) if check.isChecked()]
        self.hourly_minutes = tab_time_ann.add_minute_editor(lambda: self.auto_minutes,
            lambda values: setattr(self,'auto_minutes',values), choose_minutes)
        l_time_ann = tab_time_ann.add_form('Archivos')
        l_time_ann.addRow('Carpeta de locuciones (hXXmYY.mp3):', hb_time_dir)
        l_time_ann.addRow('Formato de locución horaria:', self.time_ann_format)
        l_time_ann.addRow('Carpeta de locuciones manuales H:', manual_row)
        l_time_ann = tab_time_ann.add_form('Fundidos')
        self.auto_exclusions = json.loads(json.dumps(parent.audio_engine.automatic_time_exclusions))
        tab_time_ann.set_exclusions('Gestionar exclusiones de locuciones automáticas',
            lambda: self._manage_time_exclusions(self.auto_exclusions, False), self.auto_exclusions)
        self.time_advance = QDoubleSpinBox()
        self.time_advance.setRange(0, 30)
        self.time_advance.setDecimals(2)
        self.time_advance.setSingleStep(0.1)
        self.time_advance.setValue(parent.audio_engine.time_fades.get("overlap", 0))
        self.time_advance.setAccessibleName("Adelanto de la siguiente pista en segundos")
        l_time_ann.addRow("Adelanto de la siguiente pista (segundos)", self.time_advance)
        self.time_fade_fields = {}
        self.toks_fade_fields = {}
        for key, label in (("in", "Fundido de entrada de locuciones"), ("out", "Fundido de salida de locuciones")):
            spin = QDoubleSpinBox()
            spin.setRange(0, 30)
            spin.setDecimals(2)
            spin.setValue(parent.audio_engine.time_fades.get(key, 0))
            spin.setAccessibleName(label)
            l_time_ann.addRow(label + " (segundos)", spin)
            self.time_fade_fields[key] = spin
        toks = parent.audio_engine.toks_settings
        tab_toks = self.tocks_manager = HourlyManager(self, 'Tocks horarios', 'Activar tonos horarios',
            bool(toks.get('enabled',False)), 'Consulta los pases de media hora y en punto, sus fundidos y exclusiones.')
        self.toks_enabled = tab_toks.enabled_box
        self.tocks_schedule = tab_toks.add_tock_schedule(bool(toks.get('half',True)),bool(toks.get('hour',True)))
        l_toks = tab_toks.add_form('Fundidos')
        for key, label in (("in", "Fundido de entrada de toks"), ("out", "Fundido de salida de toks")):
            spin = QDoubleSpinBox()
            spin.setRange(0, 30)
            spin.setDecimals(2)
            spin.setValue(toks.get("fades", {}).get(key, 0))
            spin.setAccessibleName(label)
            l_toks.addRow(label + " (segundos)", spin)
            self.toks_fade_fields[key] = spin
        self.toks_volume = QSpinBox()
        self.toks_volume.setRange(0, 100)
        self.toks_volume.setValue(toks["volume"])
        self.toks_volume.setAccessibleName("Volumen de toks en porcentaje")
        self.toks_fade_stop = QCheckBox("Desvanecer y detener la reproducción antes de los toks")
        self.toks_fade_stop.setChecked(bool(toks.get("fade_stop", False)))
        l_toks.addRow(self.toks_fade_stop)
        self.toks_previous_duration = QDoubleSpinBox()
        self.toks_previous_duration.setRange(0.0, 55.0)
        self.toks_previous_duration.setDecimals(1)
        self.toks_previous_duration.setSingleStep(0.1)
        self.toks_previous_duration.setValue(float(toks.get("previous_fade_duration", 5.0)))
        self.toks_previous_duration.setAccessibleName("Duración del fundido previo a los toks en segundos")
        l_toks.addRow("Duración del fundido previo (segundos):", self.toks_previous_duration)
        # El volumen del tono horario ya no se muestra: se conserva el nivel guardado.
        self.toks_exclusions = json.loads(json.dumps(toks.get("exclusions", [])))
        toks_exclusions_button = tab_toks.set_exclusions('Gestionar exclusiones de tocks horarios',
            lambda: self._manage_time_exclusions(self.toks_exclusions, True), self.toks_exclusions)
        # Con "Activar tonos horarios" desmarcada, el resto de ajustes queda deshabilitado.
        _toks_dependents = [*self.toks_fade_fields.values(), self.toks_fade_stop, self.toks_previous_duration, toks_exclusions_button]
        def _toks_sync_enabled(on=None):
            on = self.toks_enabled.isChecked() if on is None else bool(on)
            for widget in _toks_dependents:
                widget.setEnabled(on)
        self.toks_enabled.toggled.connect(_toks_sync_enabled)
        _toks_sync_enabled()
        from presentador_ui import PresenterManagerPanel
        def _presenter_saved():
            try:
                ConfigManager.save(parent.audio_engine, playlist_items=parent._get_playlist_items())
            except Exception:
                logging.getLogger(__name__).exception("Presentador: no se pudo guardar la configuración")
                QMessageBox.warning(self, "Presentador automático", "No se pudo guardar la configuración.")
        self.presenter_panel = PresenterManagerPanel(
            self, parent.audio_engine.presenter_settings.setdefault("rules", []), _presenter_saved,
            lambda text: accessibility.speak_player(text, interrupt=True),
            on_exclusions=parent._edit_presenter_exclusions)
        locuciones_tabs = QTabWidget()
        locuciones_tabs.setAccessibleName("Subpestañas de Locuciones")
        locuciones_tabs.addTab(tab_time_ann, "Locuciones horarias")
        locuciones_tabs.addTab(tab_toks, "Tocks horarios")
        locuciones_tabs.addTab(self.presenter_panel, "Presentador automático")
        from presentador_ui import AutoPisadoresPanel
        self.auto_pisadores_panel = AutoPisadoresPanel(
            self, parent.audio_engine.presenter_settings.setdefault("pisadores", []), _presenter_saved,
            lambda text: accessibility.speak_player(text, interrupt=True))
        locuciones_tabs.addTab(self.auto_pisadores_panel, "Pisadores automáticos")
        from publicidad_ui import PublicidadPanel
        publicidad_config = parent._publicidad_config_data()
        def _publicidad_saved():
            parent._publicidad_config_saved(publicidad_config)
        self.publicidad_panel = PublicidadPanel(
            self, publicidad_config, _publicidad_saved, mode="publicidad",
            enabled=bool(parent.audio_engine.system_settings.get("publicidad_enabled", True)),
            on_enabled=parent._publicidad_set_enabled)
        self.rellenos_panel = PublicidadPanel(self, publicidad_config, _publicidad_saved, mode="rellenos")
        publicidad_tabs = QTabWidget(self)
        publicidad_tabs.setAccessibleName("Subpestañas de Publicidad")
        publicidad_tabs.addTab(self.publicidad_panel, "Bloques de publicidad")
        publicidad_tabs.addTab(self.rellenos_panel, "Rellenos")
        locuciones_tabs.addTab(publicidad_tabs, "Publicidad")
        self._informativo_original = copy.deepcopy(parent.audio_engine.informativo_events)
        self._informativo_draft = copy.deepcopy(self._informativo_original)
        self._informativo_exclusions = copy.deepcopy(parent.audio_engine.informativo_exclusions)
        bulletin_page = QWidget(locuciones_tabs)
        bulletin_layout = QVBoxLayout(bulletin_page)
        news_note = QLabel("Añade los informativos y sus pases aquí. Esperan a que termine la locución horaria y no se añaden a la lista principal. Acepta Configuración para guardar.", bulletin_page)
        news_note.setWordWrap(True)
        bulletin_layout.addWidget(news_note)
        self._informativo_list = QListWidget(bulletin_page)
        self._informativo_list.setAccessibleName("Informativos y pases configurados")
        bulletin_layout.addWidget(self._informativo_list)
        self._informativo_list.itemDoubleClicked.connect(lambda *_: self._modify_news("edit"))
        news_buttons = QHBoxLayout()
        for label, mode in (("Añadir informativo…", "add"), ("Editar…", "edit"), ("Quitar", "remove")):
            button = QPushButton(label, bulletin_page)
            button.clicked.connect(lambda checked=False, op=mode: self._modify_news(op))
            news_buttons.addWidget(button)
        bulletin_layout.addLayout(news_buttons)
        self._informativo_exclusions_status = QLabel(bulletin_page)
        self._informativo_exclusions_status.setWordWrap(True)
        bulletin_layout.addWidget(self._informativo_exclusions_status)
        self._refresh_news_list()
        exclusions = QPushButton("Gestionar exclusiones del Informativo", bulletin_page)
        exclusions.clicked.connect(self._edit_news_exclusions)
        bulletin_layout.addWidget(exclusions)
        locuciones_tabs.addTab(bulletin_page, "Informativo")
        from promos_ui import PromosPanel
        self.promos_panel = PromosPanel(self, parent.audio_engine.system_settings.get('promos'))
        locuciones_tabs.addTab(self.promos_panel, "Promos")
        from enlatados import settings as enlatados_settings
        from enlatados_ui import ProgramasEnlatadosPanel
        self.enlatados_panel = ProgramasEnlatadosPanel(self, enlatados_settings(parent.audio_engine.system_settings.get('enlatados')))
        locuciones_tabs.addTab(self.enlatados_panel, "Programas enlatados")
        self.locuciones_tabs = locuciones_tabs
        self.tabs.addTab(locuciones_tabs, "Locuciones")
        access_tab = QWidget()
        access_form = QFormLayout(access_tab)
        warning = parent.audio_engine.end_warning
        self.warning_enabled = QCheckBox("Activar aviso de fin de canción")
        self.warning_enabled.setChecked(warning["enabled"])
        self.warning_seconds = DigitsField(1, 99, "Segundos antes del fin de canción")
        self.warning_seconds.setValue(min(99, int(warning["seconds"])))
        def warning_mode(label, value):
            combo = QComboBox()
            combo.setAccessibleName(label)
            for title, key in (("Lector de pantalla", "reader"), ("Pitidos", "beep"), ("Pitidos y voz", "beep_voice"), ("Voz", "voice")):
                combo.addItem(title, key)
            combo.setCurrentIndex(max(0, combo.findData(value)))
            return combo
        legacy_mode = "beep_voice" if warning.get("speech") and warning.get("beep") else "beep" if warning.get("beep") else "reader"
        self.warning_mode = warning_mode("Modo de aviso de fin de canción", warning.get("mode", legacy_mode))
        access_form.addRow(self.warning_enabled)
        access_form.addRow("Antelación:", self.warning_seconds)
        access_form.addRow("Modo de aviso:", self.warning_mode)
        self.warning_beep_volume = QSpinBox()
        self.warning_beep_volume.setRange(0, 100)
        self.warning_beep_volume.setSuffix(" %")
        self.warning_beep_volume.setAccessibleName("Volumen de los pitidos de aviso")
        self.warning_beep_volume.setValue(int(warning.get("beep_volume", 50)))
        access_form.addRow("Volumen de pitidos:", self.warning_beep_volume)
        ev_cfg = parent.audio_engine.event_warning
        self.event_warning_enabled = QCheckBox("Activar aviso del próximo evento programado")
        self.event_warning_enabled.setChecked(ev_cfg["enabled"])
        def duration_fields(label, value, minimum, maximum):
            minutes = DigitsField(0, maximum // 60, label + ", minutos")
            seconds = DigitsField(0, 59, label + ", segundos")
            minutes.setValue(int(value) // 60)
            seconds.setValue(int(value) % 60)
            def refresh(*args):
                seconds.setMaximum(min(59, maximum - minutes.value() * 60))
                seconds.setMinimum(max(0, minimum - minutes.value() * 60))
            minutes.valueChanged.connect(refresh)
            refresh()
            access_form.addRow(label + " (minutos):", minutes)
            access_form.addRow(label + " (segundos):", seconds)
            return minutes, seconds
        access_form.addRow(self.event_warning_enabled)
        self.event_warning_mode = warning_mode("Modo de aviso del próximo evento", ev_cfg.get("mode", "reader"))
        access_form.addRow("Modo de aviso:", self.event_warning_mode)
        self.event_beep_volume = QSpinBox()
        self.event_beep_volume.setRange(0, 100)
        self.event_beep_volume.setSuffix(" %")
        self.event_beep_volume.setAccessibleName("Volumen de los pitidos de aviso")
        self.event_beep_volume.setValue(int(ev_cfg.get("beep_volume", 50)))
        access_form.addRow("Volumen de pitidos:", self.event_beep_volume)
        self.event_warning_lead = duration_fields("Antelación del próximo evento", ev_cfg["lead"], 1, 3600)
        self.event_warning_interval = duration_fields("Intervalo de avisos del próximo evento", ev_cfg["interval"], 5, 600)
        def refresh_event_warning(*args):
            for field in self.event_warning_lead + self.event_warning_interval:
                field.setEnabled(self.event_warning_enabled.isChecked())
        self.event_warning_enabled.toggled.connect(refresh_event_warning)
        refresh_event_warning()
        ads = parent.audio_engine.ad_warnings
        self.ads_enabled = QCheckBox("Activar avisos de pautas publicitarias")
        self.ads_enabled.setChecked(ads["enabled"])
        access_form.addRow(self.ads_enabled)
        self.ads_warning_mode = warning_mode("Modo de aviso de pautas", ads.get("mode", "reader"))
        access_form.addRow("Modo de aviso:", self.ads_warning_mode)
        self.ads_beep_volume = QSpinBox()
        self.ads_beep_volume.setRange(0, 100)
        self.ads_beep_volume.setSuffix(" %")
        self.ads_beep_volume.setAccessibleName("Volumen de los pitidos de aviso")
        self.ads_beep_volume.setValue(int(ads.get("beep_volume", 50)))
        access_form.addRow("Volumen de pitidos:", self.ads_beep_volume)
        self.ads_count = QSpinBox()
        self.ads_count.setRange(1, 4)
        self.ads_count.setValue(ads["count"])
        access_form.addRow("Pautas por hora:", self.ads_count)
        self.ads_rows = []
        for i in range(4):
            start = QLineEdit(f"{int(ads['starts'][i]):02d}")
            start.setMaxLength(2)
            start.setAccessibleName(f"Minuto de inicio pauta {i+1}, 2 dígitos, de 00 a 59")
            duration = DigitsField(1, 59, f"Duración pauta {i+1}, minutos")
            duration.setValue(ads["durations"][i])
            access_form.addRow(f"Minuto de inicio pauta {i+1}:", start)
            access_form.addRow(f"Duración pauta {i+1} (minutos):", duration)
            self.ads_rows.append((start, duration))
        def refresh_ads(*args):
            self.ads_count.setEnabled(self.ads_enabled.isChecked())
            for i, row in enumerate(self.ads_rows):
                for widget in row:
                    widget.setEnabled(self.ads_enabled.isChecked() and i < self.ads_count.value())
            for field in self.ads_pre + self.ads_interval:
                field.setEnabled(self.ads_enabled.isChecked())
        self.ads_pre = duration_fields("Preaviso de pauta", ads["prewarning"], 0, 600)
        self.ads_interval = duration_fields("Intervalo de avisos de pauta", ads["interval"], 5, 600)
        self.ads_count.valueChanged.connect(refresh_ads)
        self.ads_enabled.toggled.connect(refresh_ads)
        refresh_ads()
        access_sections = QTabWidget()
        access_sections.setAccessibleName("Apartados de accesibilidad")
        self._split_form(access_form, access_sections, [(0, "Fin de canción"), (4, "Próximo evento"), (11, "Pautas publicitarias")])
        self.tabs.addTab(access_sections, "Accesibilidad")
        for title, settings, specs in (("Fundidos", self.engine.fade_settings, (("in", "Fundido de entrada (segundos)", 0, 30), ("out", "Fundido de salida (segundos)", 0, 30), ("overlap", "Solapamiento (segundos)", 0, 30))), ("AutoIntros", self.engine.intro_settings, (("volume", "Volumen (%)", 0, 100), ("chance", "Probabilidad (%)", 0, 100), ("delay", "Retraso (segundos)", 0, 30)))):
            tab = QWidget()
            form = QFormLayout(tab)
            fields = {}
            enabled = QCheckBox("Activar " + title)
            enabled.setChecked(settings["enabled"])
            fields["enabled"] = enabled
            form.addRow(enabled)
            if title == "AutoIntros":
                self.intro_rules = [dict(rule) for rule in settings.get("rules", [])]
                if "rules" not in settings and settings.get("music") and settings.get("folder"):
                    self.intro_rules.append(dict(settings, name="AutoIntro existente", enabled=True, recursive=True, schedules=[dict(presentador.ALL_DAY_SCHEDULE)]))
                manage = QPushButton("Gestionar AutoIntros...")
                manage.clicked.connect(self._intro_rules_dialog)
                form.addRow(manage)
                specs = ()
            for key, label, low, high in specs:
                spin = QDoubleSpinBox() if key in ("in", "out", "overlap", "delay") else QSpinBox()
                spin.setRange(low, high)
                if key in ("in", "out", "overlap"):
                    spin.setDecimals(2)
                    spin.setSingleStep(0.1)
                spin.setValue(settings[key])
                spin.setAccessibleName(label)
                fields[key] = spin
                form.addRow(label, spin)
            if title == "Fundidos":
                curve = QComboBox()
                curve.setAccessibleName("Tipo de curva de fundido")
                for label, value in (("Lineal", "linear"), ("Potencia constante", "power"), ("Logarítmica", "log"), ("Curva S", "smooth"), ("Caída rápida", "fast")):
                    curve.addItem(label, value)
                curve.setCurrentIndex(max(0, curve.findData(settings.get("curve", "linear"))))
                fields["curve"] = curve
                form.addRow("Tipo de curva de fundido", curve)
                trim = QCheckBox("Omitir silencios al principio y al final de las pistas")
                trim.setChecked(settings.get("trim_silence", True))
                fields["trim_silence"] = trim
                form.addRow(trim)
                threshold = QSpinBox()
                threshold.setRange(-80, -20)
                threshold.setValue(int(settings.get("silence_db", -50)))
                threshold.setAccessibleName("Umbral de silencio en dBFS")
                threshold.setSuffix(" dBFS")
                fields["silence_db"] = threshold
                form.addRow("Umbral de silencio", threshold)
                self.folder_fade_rules = [dict(rule) for rule in self.engine.folder_fades]
                button = QPushButton("Fundidos personalizados por carpetas...")
                button.clicked.connect(self._folder_fades_dialog)
                form.addRow(button)
                self.podcast_fade_rules = [dict(rule) for rule in self.engine.podcast_fades]
                feed_button = QPushButton("Fundidos personalizados por URL del feed (RSS)…")
                feed_button.clicked.connect(self._podcast_fades_dialog)
                form.addRow(feed_button)
                fade_on_stop = QCheckBox("Fundido al parar la pista a mano")
                fade_on_stop.setChecked(bool(settings.get("fade_on_stop", False)))
                fade_on_stop.setAccessibleName("Fundido al parar la pista a mano: al detener la reproducción manualmente, la pista baja con el fundido de salida en vez de cortar en seco")
                fields["fade_on_stop"] = fade_on_stop
                form.addRow(fade_on_stop)
            setattr(self, "fade_fields" if title == "Fundidos" else "intro_fields", fields)
            if title == "AutoIntros":
                self.locuciones_tabs.addTab(tab, "Auto intros")
            else:
                self.tabs.addTab(tab, title)

        device_tabs = QTabWidget()
        device_tabs.setAccessibleName("Dispositivos de salida")
        self._split_form(l_out, device_tabs, [(0, "Master 1"), (1, "Master 2"), (2, "Monitor 1"), (3, "Monitor 2"), (4, "Actualizar dispositivos")])
        output_tabs.removeTab(output_tabs.indexOf(tab_outputs))
        output_tabs.insertTab(0, device_tabs, "Dispositivos")
        output_tabs.setCurrentIndex(0)
        self._section_tab(tab_rec, l_rec, [(0, "Archivo y formato"), (3, "División de archivos")])
        system_tab = QWidget()
        system_form = QFormLayout(system_tab)
        self.system_autostart = QCheckBox(ui_text('Iniciar automáticamente con Windows'))
        self.system_autostart.setChecked(self.engine.system_settings["autostart"])
        self.system_autostart.setEnabled(sys.platform == "win32")
        system_form.addRow(self.system_autostart)
        self.system_start_minimized = QCheckBox(ui_text('Iniciar el programa minimizado'))
        self.system_start_minimized.setAccessibleDescription(
            ui_text('Restaura la ventana desde la barra de tareas de Windows.'))
        self.system_start_minimized.setChecked(self.engine.system_settings.get("start_minimized", False))
        self.system_start_minimized.setEnabled(sys.platform == "win32")
        system_form.addRow(self.system_start_minimized)
        self.system_playlist_autoplay = QCheckBox(ui_text('Iniciar automáticamente la lista principal al abrir el programa'))
        self.system_playlist_autoplay.setChecked(self.engine.system_settings.get("playlist_autoplay", False))
        self.system_playlist_autoplay.setAccessibleName(ui_text('Iniciar automáticamente la lista principal al abrir el programa'))
        self.system_seek_seconds = QComboBox()
        for sec in range(1, 31):
            self.system_seek_seconds.addItem(ui_text('{number} segundo' if sec==1 else '{number} segundos',number=sec),sec)
        self.system_seek_seconds.setAccessibleName(ui_text('Salto de Control+AvPág y Control+RePág'))
        self.system_seek_seconds.setCurrentIndex(max(0, self.system_seek_seconds.findData(seek_step_from(self.engine.system_settings))))
        self.system_development = QCheckBox(ui_text('Activar canal de desarrollo (usuarios avanzados)'))
        self.system_development.setChecked(self.engine.system_settings.get("development_updates", False))
        self.system_development.setAccessibleDescription(ui_text('Recibir versiones experimentales que pueden contener errores'))
        system_form.addRow(self.system_development)
        system_form.addRow(QLabel(ui_text('Búsqueda automática de actualizaciones cada 24 horas.')))
        backup_button = QPushButton(ui_text('Crear copia de seguridad...'))
        restore_button = QPushButton(ui_text('Restaurar copia de seguridad...'))
        backup_button.clicked.connect(self._create_data_backup)
        restore_button.clicked.connect(self._restore_data_backup)
        system_form.addRow(backup_button)
        system_form.addRow(restore_button)
        players_tab = QWidget()
        players_form = QFormLayout(players_tab)
        players_form.addRow(self.system_playlist_autoplay)
        players_form.addRow(ui_text('Salto de adelantar y retroceder (Ctrl+AvPág / Ctrl+RePág):'), self.system_seek_seconds)
        scheduler_tab = QWidget()
        scheduler_form = QFormLayout(scheduler_tab)
        self.handoff_inherit, self.handoff_seconds = add_handoff_settings(
            scheduler_form, self.engine.immediate_music_handoff_seconds)
        system_tabs = QTabWidget()
        system_tabs.setAccessibleName(ui_text('Apartados de Sistema'))
        system_tabs.addTab(system_tab, ui_text('Opciones de inicio y actualización'))
        language_tab = QWidget()
        language_form = QFormLayout(language_tab)
        self.system_ui_language = add_language_selector(language_form,self.engine.system_settings.get(LANGUAGE_KEY))
        system_tabs.addTab(language_tab, ui_text('Idioma'))
        system_tabs.addTab(players_tab, ui_text('Reproductores'))
        system_tabs.addTab(scheduler_tab, "Planificador")
        system_tabs.addTab(tab_performance, "Rendimiento y estabilidad")
        self.tabs.addTab(system_tabs, ui_text('Sistema'))
        self.tabs.setAccessibleName(ui_text('Categorías de configuración'))
        self.tabs.setCurrentIndex(0)
        self._vst_placeholder = QWidget()
        system_tabs.addTab(self._vst_placeholder, "Plugins VST")
        self._system_tabs = system_tabs
        # Pestaña de registros: qué se anota en error.log (los errores siempre).
        import logcats
        tab_logs = QWidget()
        logs_layout = QFormLayout(tab_logs)
        self.log_checks = {}
        current_logs = self.engine.system_settings.get("log_categories") or {}
        log_buttons = []
        for label, state in (("Marcar todos los registros", True), ("Desmarcar todos los registros", False)):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, v=state: [c.setChecked(v) for c in self.log_checks.values()])
            logs_layout.addRow(button)
        for key, label in logcats.CATEGORIES:
            check = QCheckBox("Anotar: " + label)
            check.setChecked(bool(current_logs.get(key, True)))
            logs_layout.addRow(check)
            self.log_checks[key] = check
        logs_layout.addRow(QLabel("Los errores internos siempre se anotan, aunque desmarque todo."))
        # Registros y Accesibilidad son subpestañas de Sistema (antes de Plugins VST).
        vst_index = system_tabs.indexOf(self._vst_placeholder)
        system_tabs.insertTab(vst_index, tab_logs, "Registros")
        self.tabs.removeTab(self.tabs.indexOf(access_sections))
        system_tabs.insertTab(vst_index + 1, access_sections, "Accesibilidad")
        # Sistema primero.
        self.tabs.tabBar().moveTab(self.tabs.indexOf(system_tabs), 0)
        self.tabs.setCurrentIndex(0)
        self._live_volume_restore = []
        def bind_volume(slider, apply):
            initial = slider.value()
            self._live_volume_restore.append((apply, initial, slider))
            slider.setTracking(True)
            slider.valueChanged.connect(apply)
        for name, slider in self.output_volume_sliders.items():
            def apply_output(value, name=name):
                audio_config.output_volumes[name] = value
                if name == "preview":
                    self.engine.player_preview.volume_pct = value
            bind_volume(slider, apply_output)
        for kind, configs, streams in (("mic", self.mic_configs, self.engine.mic_streams), ("line", self.line_configs, self.engine.line_streams)):
            for idx, cfg in enumerate(configs, 1):
                def apply_input(value, kind=kind, idx=idx, streams=streams):
                    setattr(audio_config, f"{kind}{idx}_volume", value)
                    streams[idx].set_volume(value)
                bind_volume(cfg["volume"], apply_input)
        self.rejected.connect(self._restore_live_volumes)
        for tabs in [self.tabs] + self.tabs.findChildren(QTabWidget):
            tabs.setTabPosition(QTabWidget.TabPosition.North)
            tabs.setProperty("srbNestedTabNavigation", True)
            tabs.tabBar().setFocusPolicy(Qt.StrongFocus)
            tabs.tabBar().setAccessibleName(tabs.accessibleName() or "Pestañas de configuración")
            tabs.setUsesScrollButtons(False)
            tabs.tabBar().setElideMode(Qt.ElideRight)
        dialog_layout.addWidget(self.tabs)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, Qt.Horizontal, self)
        buttons.accepted.connect(self._accept_checked)
        buttons.rejected.connect(self.reject)
        dialog_layout.addWidget(buttons)
        self.tabs.currentChanged.connect(self._ensure_encoder_tab)
        system_tabs.currentChanged.connect(self._ensure_vst_tab)
        self.setUpdatesEnabled(True)

    def _refresh_audio_devices(self):
        if QMessageBox.question(self, "Actualizar dispositivos", "La consulta de dispositivos puede causar cortes de audio. Se recomienda realizarla fuera de emisión. ¿Continuar?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            devices = list(sd.query_devices())
        except Exception as exc:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            QMessageBox.warning(self, "Dispositivos de audio", str(exc))
            return
        outputs = [self.combo_principal, self.combo_monitor, self.combo_master2_device_id, self.combo_monitor2_device_id, self.preview_device]
        inputs = [cfg["device"] for cfg in self.mic_configs + self.line_configs]
        for combo in outputs + inputs:
            old_id, old_name = combo.currentData(), combo.currentText()
            special = [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count()) if isinstance(combo.itemData(i), int) and combo.itemData(i) < 0]
            channel = "max_output_channels" if combo in outputs else "max_input_channels"
            blocked = combo.blockSignals(True)
            try:
                combo.clear()
                for name, value in special:
                    combo.addItem(name, value)
                for index, dev in _selectable_audio_devices(devices):
                    if dev[channel] > 0:
                        combo.addItem(dev["name"] if combo is self.preview_device else f"{index}: {dev['name']}", index)
                selected = combo.findText(old_name)
                if selected < 0 and old_id is not None and old_id < 0:
                    selected = combo.findData(old_id)
                if selected < 0 and old_id is not None:
                    selected = combo.findData(old_id)
                combo.setCurrentIndex(max(0, selected))
            finally:
                combo.blockSignals(blocked)
        self.parent()._settings_audio_devices = devices
        self.parent()._settings_selectable_devices = _selectable_audio_devices(devices)
        QMessageBox.information(self, "Dispositivos de audio", "Lista actualizada. No se han reiniciado los flujos de audio.")

    def _restore_live_volumes(self):
        for apply, initial, slider in self._live_volume_restore:
            if slider.value() != initial:
                apply(initial)

    def _ensure_encoder_tab(self, index):
        placeholder = self._encoder_placeholder
        if placeholder is None or self.tabs.widget(index) is not self._red_tabs:
            return
        self._encoder_placeholder = None
        page = self._build_encoder_tab()
        red = self._red_tabs
        pos = red.indexOf(placeholder)
        red.insertTab(pos, page, "Encoders")
        red.removeTab(red.indexOf(placeholder))
        placeholder.deleteLater()
        red.setCurrentWidget(page)

    def _build_encoder_tab(self):
        # 6. Encoders y Servidores Integrados
        tab_encs = QWidget()
        l_encs = QVBoxLayout(tab_encs)

        self.list_encoders = QListWidget()
        self.list_encoders.setAccessibleName("Encoders")
        self.list_encoders.setAccessibleDescription("Casilla marcada: encoder en línea. Pulsa espacio para conectar o desconectar el encoder seleccionado")
        self.list_encoders.installEventFilter(self)
        self.list_encoders.itemChanged.connect(self._encoder_check_changed)
        self._refresh_encoders_list()
        l_encs.addWidget(self.list_encoders)

        hb_enc_actions = QHBoxLayout()
        btn_add_enc = QPushButton("Añadir Encoder...")
        btn_edit_enc = QPushButton("Editar...")
        btn_del_enc = QPushButton("Eliminar")
        btn_view_srv = QPushButton("Servidores / Oyentes...")

        btn_add_enc.clicked.connect(self._add_encoder)
        btn_edit_enc.clicked.connect(self._edit_encoder)
        btn_del_enc.clicked.connect(self._delete_encoder)
        btn_view_srv.clicked.connect(lambda: IntegratedServerDialog(encoder_manager, self).exec())

        hb_enc_actions.addWidget(btn_add_enc)
        hb_enc_actions.addWidget(btn_edit_enc)
        hb_enc_actions.addWidget(btn_del_enc)
        hb_enc_actions.addWidget(btn_view_srv)
        l_encs.addLayout(hb_enc_actions)

        return tab_encs


    def _ensure_vst_tab(self, index):
        container = self._system_tabs
        if self._vst_placeholder is None or container.widget(index) is not self._vst_placeholder:
            return
        placeholder = self._vst_placeholder
        self._vst_placeholder = None
        self._build_vst_tab()
        tabs = container.widget(container.count() - 1)
        container.removeTab(index)
        placeholder.deleteLater()
        for group in [tabs] + tabs.findChildren(QTabWidget):
            group.setTabPosition(QTabWidget.TabPosition.North)
            group.setProperty("srbNestedTabNavigation", True)
            group.tabBar().setFocusPolicy(Qt.StrongFocus)
            group.tabBar().setAccessibleName(group.accessibleName() or "Pestañas de configuración")
            group.setUsesScrollButtons(False)
            group.tabBar().setElideMode(Qt.ElideRight)
        container.setCurrentWidget(tabs)

    def _build_vst_tab(self):
        tabs = QTabWidget()
        tabs.setAccessibleName("Apartados de plugins VST")
        page = QWidget()
        layout = QVBoxLayout(page)
        self.vst_entries = [dict(p) for p in self.engine.vst_settings.get("plugins", [])]
        self.vst_param_values = {k: dict(v) for k, v in self.engine.vst_settings.get("params", {}).items()}
        self.vst_program_values = {k: dict(v) if isinstance(v, dict) else {"_selected": v} for k, v in self.engine.vst_settings.get("programs", {}).items()}
        self.vst_list = QListWidget()
        self.vst_list.setAccessibleName("Plugins VST registrados")
        layout.addWidget(self.vst_list)
        def refresh():
            row = self.vst_list.currentRow()
            blocked = self.vst_list.blockSignals(True)
            try:
                self.vst_list.clear()
                for p in self.vst_entries:
                    item = QListWidgetItem(f"{os.path.basename(p['path'])}, {p['bits']} bits")
                    item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                    item.setCheckState(Qt.Checked if p.get("enabled", False) else Qt.Unchecked)
                    self.vst_list.addItem(item)
                if self.vst_entries:
                    self.vst_list.setCurrentRow(max(0, min(row, len(self.vst_entries)-1)))
            finally:
                self.vst_list.blockSignals(blocked)
        def plugin_checked(item):
            i = self.vst_list.row(item)
            if 0 <= i < len(self.vst_entries):
                self.vst_entries[i]["enabled"] = item.checkState() == Qt.Checked
        self.vst_list.itemChanged.connect(plugin_checked)
        def add():
            path, _ = QFileDialog.getOpenFileName(self, "Seleccionar plugin VST", "", "Plugins (*.dll *.vst3)")
            if not path:
                return
            try:
                with open(path, "rb") as f:
                    if f.read(2) != b"MZ":
                        raise ValueError("No es un ejecutable PE de Windows")
                    f.seek(60)
                    offset = struct.unpack("<I", f.read(4))[0]
                    f.seek(offset)
                    signature = f.read(4)
                    if signature != bytes((80, 69, 0, 0)):
                        raise ValueError(f"Cabecera PE inválida: desplazamiento {offset}, firma {signature.hex()}")
                    machine = struct.unpack("<H", f.read(2))[0]
                bits = {0x14c: 32, 0x8664: 64}.get(machine)
                if bits is None:
                    raise ValueError("Arquitectura no compatible")
                if not any(os.path.normcase(p["path"]) == os.path.normcase(path) for p in self.vst_entries):
                    self.vst_entries.append({"path": path, "bits": bits, "enabled": False})
                refresh()
            except Exception as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                QMessageBox.warning(self, "Plugin VST", str(exc))
        def change(action):
            i = self.vst_list.currentRow()
            if not 0 <= i < len(self.vst_entries):
                return
            if action == "remove":
                self.vst_entries.pop(i)
            else:
                j = i + action
                if 0 <= j < len(self.vst_entries):
                    self.vst_entries[i], self.vst_entries[j] = self.vst_entries[j], self.vst_entries[i]
                    refresh()
                    self.vst_list.setCurrentRow(j)
                    return
            refresh()
        def configure_params():
            i = self.vst_list.currentRow()
            if not 0 <= i < len(self.vst_entries):
                QMessageBox.warning(self, "Parámetros VST", "Seleccione un plugin de la lista.")
                return
            entry = self.vst_entries[i]
            target = os.path.normcase(entry["path"])
            bus = self.engine.master_bus
            chains = [bus.vst_chain, bus.vst_recording, bus.vst_remote_server, *bus.vst_encoders.values(), *bus.vst_outputs.values()]
            bridges = []
            for chain in chains:
                for b in chain.active_bridges():
                    if os.path.normcase(b.plugin) == target and b not in bridges:
                        bridges.append(b)
            if not bridges:
                QMessageBox.information(self, "Parámetros VST", "El plugin no está cargado. Active el procesamiento VST y el plugin para configurar sus parámetros.")
                return
            if not bridges[0].params_supported:
                QMessageBox.information(self, "Parámetros VST", "El puente VST en uso no admite configurar parámetros. Actualice los ejecutables VSTBridge junto al programa.")
                return
            params = bridges[0].list_parameters()
            if not params:
                QMessageBox.information(self, "Parámetros VST", "El plugin no informa de parámetros.")
                return
            programs = bridges[0].list_programs()
            saved = self.vst_param_values.setdefault(entry["path"], {})
            program_values = self.vst_program_values.setdefault(entry["path"], {})
            if programs and program_values.get("_selected") is not None:
                programs["current"] = program_values["_selected"]
            VSTParamsDialog(self, entry["path"], bridges, saved, params, programs, program_values).exec()
        for title, callback in (("Añadir plugin", add), ("Eliminar plugin", lambda: change("remove")), ("Subir plugin", lambda: change(-1)), ("Bajar plugin", lambda: change(1)), ("Configurar parámetros del plugin seleccionado", configure_params)):
            button = QPushButton(title)
            button.clicked.connect(callback)
            layout.addWidget(button)
        refresh()
        tabs.addTab(page, "Plugins")
        bridge = QWidget()
        form = QFormLayout(bridge)
        self.vst_enabled = QCheckBox("Activar VST experimental en emisión y grabación")
        self.vst_enabled.setChecked(self.engine.vst_settings.get("enabled", False))
        form.addRow(self.vst_enabled)
        self.vst_input_gain = QSpinBox()
        self.vst_output_gain = QSpinBox()
        for control, key, label in [(self.vst_input_gain, "input_db", "Ganancia de entrada VST"), (self.vst_output_gain, "output_db", "Ganancia de salida VST")]:
            control.setRange(-24, 18)
            control.setSuffix(" dB")
            control.setValue(int(self.engine.vst_settings.get(key, 0)))
            control.setAccessibleName(label)
            form.addRow(label, control)
        status_button = QPushButton("Consultar estado real de VST")
        def vst_status():
            bus = self.engine.master_bus
            chains = [("Emisión", bus.vst_chain), ("Grabación", bus.vst_recording), *bus.vst_outputs.items()]
            QMessageBox.information(self, "Estado VST", "\n".join(label + ": " + ("Activo" if bus.vst_enabled and chain.has_active() and (label != "Grabación" or (self.engine.recorder.processed and self.engine.recorder.use_vst)) else "Sin procesamiento VST") for label, chain in chains))
        status_button.clicked.connect(vst_status)
        form.addRow(status_button)
        self.vst32 = QCheckBox("Solicitar compatibilidad de 32 bits")
        self.vst64 = QCheckBox("Solicitar compatibilidad de 64 bits")
        self.vst32.setChecked(self.engine.vst_settings.get("bridge32", True))
        self.vst64.setChecked(self.engine.vst_settings.get("bridge64", True))
        form.addRow(self.vst32)
        form.addRow(self.vst64)
        status = QLabel("Procesamiento experimental de emisión y grabación. Requiere los ejecutables VSTBridge junto al programa. Las salidas físicas tienen una casilla VST independiente en Salidas, Enrrutado.")
        status.setWordWrap(True)
        form.addRow(status)
        tabs.addTab(bridge, "Puente VST")
        monitor = QWidget()
        levels = QFormLayout(monitor)
        bus = self.engine.master_bus
        chains = [("Emisión", bus.vst_chain), ("Grabación", bus.vst_recording), ("Servidor remoto", bus.vst_remote_server), *bus.vst_outputs.items(), ("Encoders procesados", None)]
        def chain_of(index):
            chain = chains[index][1]
            if chain is None:  # encoders procesados: la primera cadena activa
                found = list(bus.vst_encoders.values())
                chain = next((c for c in found if c.has_active()), found[0] if found else None)
            return chain
        source = QComboBox()
        source.setAccessibleName("Cadena VST a monitorizar")
        source.addItems([str(label) for label, chain in chains])
        levels.addRow("Cadena VST", source)
        self.vst_peak_options = {str(label): dict(self.engine.vst_settings.get("peak_options", {}).get(str(label), {})) for label, chain in chains}
        warning = QCheckBox("Avisar de picos mediante NVDA")
        protection = QCheckBox("Protección automática a -1 dBFS")
        threshold = QSpinBox()
        threshold.setRange(-12, 0)
        threshold.setSuffix(" dBFS")
        threshold.setAccessibleName("Umbral de aviso")
        levels.addRow(warning)
        levels.addRow("Umbral de aviso", threshold)
        levels.addRow(protection)
        def load_peak_options():
            opts = self.vst_peak_options[str(chains[source.currentIndex()][0])]
            for widget in (warning, protection, threshold):
                widget.blockSignals(True)
            warning.setChecked(opts.get("warn", False))
            protection.setChecked(opts.get("protect", False))
            threshold.setValue(int(opts.get("threshold", -1)))
            for widget in (warning, protection, threshold):
                widget.blockSignals(False)
        def store_peak_options():
            self.vst_peak_options[str(chains[source.currentIndex()][0])] = {"warn": warning.isChecked(), "protect": protection.isChecked(), "threshold": threshold.value()}
        source.currentIndexChanged.connect(load_peak_options)
        warning.toggled.connect(store_peak_options)
        protection.toggled.connect(store_peak_options)
        threshold.valueChanged.connect(store_peak_options)
        load_peak_options()
        readings = []
        for label in ("Pico de entrada", "Pico de salida", "Pico máximo de salida", "Bloques saturados"):
            field = QLineEdit()
            field.setReadOnly(True)
            field.setAccessibleName(label)
            levels.addRow(label, field)
            readings.append(field)
        def db(value):
            return f"{20 * np.log10(value):.1f} dBFS" if value > 0 else "Silencio"
        meters = []
        for label in ("Medidor visual de entrada", "Medidor visual de salida"):
            meter = QProgressBar()
            meter.setRange(-60, 0)
            meter.setValue(-60)
            meter.setTextVisible(False)
            meter.setAccessibleName(label)
            meter.setFocusPolicy(Qt.NoFocus)
            levels.addRow(label, meter)
            meters.append(meter)
        def update_levels():
            chain = chain_of(source.currentIndex())
            a, b, maximum, clips = chain.peak_levels if chain is not None else (0.0, 0.0, 0.0, 0)
            active = chain is not None and bus.vst_enabled and chain.has_active() and time.monotonic() - chain.peak_time < 1.0
            values = [db(a), db(b), db(maximum), str(clips)] if active else ["Sin señal activa", "Sin señal activa", db(maximum), str(clips)]
            for meter, peak in zip(meters, (a, b)):
                value = max(-60, min(0, int(20 * np.log10(peak)))) if active and np.isfinite(peak) and peak > 0 else -60
                meter.setValue(value)
            for field, value in zip(readings, values):
                if field.text() != value:
                    field.setText(value)
        reset = QPushButton("Restablecer picos")
        reset.clicked.connect(lambda: [c.reset_peaks() for c in ([chain_of(source.currentIndex())] if chains[source.currentIndex()][1] is not None else list(bus.vst_encoders.values())) if c is not None])
        levels.addRow(reset)
        consult = QPushButton("Consultar niveles con NVDA")
        def speak_levels():
            update_levels()
            accessibility.speak_player(", ".join(field.accessibleName() + ": " + field.text() for field in readings), interrupt=True)
        consult.clicked.connect(speak_levels)
        levels.addRow(consult)
        timer = QTimer(monitor)
        timer.timeout.connect(update_levels)
        timer.setInterval(500)
        tabs.addTab(monitor, "Monitor de picos")
        encoder_monitor = QWidget()
        encoder_form = QFormLayout(encoder_monitor)
        encoder_source = QComboBox()
        encoder_source.setAccessibleName("Encoder a monitorizar")
        monitored_encoders = list(encoder_manager.encoders)
        encoder_source.addItems([enc.name for enc in monitored_encoders])
        encoder_form.addRow("Encoder", encoder_source)
        encoder_fields = []
        for label in ("Ruta de audio", "Pico PCM antes de codificar", "Pico del audio transmitido decodificado", "Pico máximo transmitido", "Bloques decodificados saturados"):
            field = QLineEdit()
            field.setReadOnly(True)
            field.setAccessibleName(label)
            encoder_form.addRow(label, field)
            encoder_fields.append(field)
        def selected_encoder():
            index = encoder_source.currentIndex()
            return monitored_encoders[index] if 0 <= index < len(monitored_encoders) else None
        def update_encoder_levels():
            enc = selected_encoder()
            if enc is None:
                values = ["Sin encoder", "Sin señal", "Sin señal", "Silencio", "0"]
            else:
                _, peak, maximum, clips = enc.peak_levels
                active = enc.is_connected and time.monotonic() - enc.peak_time < 1.0
                _, decoded, decoded_max, decoded_clips = enc.decoded_peak_levels
                decoded_active = enc.is_connected and time.monotonic() - enc.decoded_peak_time < 2.0
                values = ["Procesada" if enc.processed else "Sin procesar", db(peak) if active else "Sin señal activa", db(decoded) if decoded_active else "Sin medición decodificada activa", db(decoded_max), str(decoded_clips)]
            for field, value in zip(encoder_fields, values):
                if field.text() != value:
                    field.setText(value)
        encoder_reset = QPushButton("Restablecer picos del encoder")
        encoder_reset.clicked.connect(lambda: selected_encoder().reset_peaks() if selected_encoder() else None)
        encoder_form.addRow(encoder_reset)
        encoder_consult = QPushButton("Consultar niveles del encoder con NVDA")
        def speak_encoder_levels():
            update_encoder_levels()
            accessibility.speak_player(", ".join(field.accessibleName() + ": " + field.text() for field in encoder_fields), interrupt=True)
        encoder_consult.clicked.connect(speak_encoder_levels)
        encoder_form.addRow(encoder_consult)
        encoder_timer = QTimer(encoder_monitor)
        encoder_timer.timeout.connect(update_encoder_levels)
        encoder_timer.setInterval(500)
        tabs.addTab(encoder_monitor, "Picos de encoders")

        self._system_tabs.addTab(tabs, "Plugins VST")
        def sync_meter_timers(*args):
            for page, clock in ((monitor, timer), (encoder_monitor, encoder_timer)):
                if self.isVisible() and self.tabs.currentWidget() is self._system_tabs and self._system_tabs.currentWidget() is tabs and tabs.currentWidget() is page:
                    if not clock.isActive():
                        clock.start()
                else:
                    clock.stop()
        self.tabs.currentChanged.connect(sync_meter_timers)
        self._system_tabs.currentChanged.connect(sync_meter_timers)
        tabs.currentChanged.connect(sync_meter_timers)
        self.finished.connect(lambda *_: (timer.stop(), encoder_timer.stop()))

    def _intro_rules_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Gestor de AutoIntros")
        layout = QVBoxLayout(dlg)
        rules = [dict(rule) for rule in self.intro_rules]
        listing = QListWidget()
        listing.setAccessibleName("Perfiles de AutoIntros")
        layout.addWidget(listing)
        def refresh():
            listing.clear()
            for rule in rules:
                listing.addItem(rule["name"] + " - " + rule["music"] + (" - Activo" if rule.get("enabled", True) else " - Inactivo"))
        def edit(index=-1):
            old = rules[index] if index >= 0 else {}
            sub = QDialog(dlg)
            sub.setWindowTitle("Configuración de AutoIntro")
            form = QFormLayout(sub)
            fields = {}
            for key, label in (("name", "Nombre"), ("music", "Carpeta musical"), ("folder", "Carpeta de AutoIntros")):
                field = QLineEdit(old.get(key, ""))
                field.setAccessibleName(label)
                fields[key] = field
                form.addRow(label, field)
                if key != "name":
                    browse = QPushButton("Examinar " + label)
                    def choose(checked=False, target=field):
                        path = QFileDialog.getExistingDirectory(sub, "Seleccionar carpeta", target.text())
                        if path:
                            target.setText(path)
                    browse.clicked.connect(choose)
                    form.addRow(browse)
            enabled = QCheckBox("Activar perfil")
            enabled.setChecked(old.get("enabled", True))
            form.addRow(enabled)
            from presentador_ui import ScheduleManagerWidget
            form.addRow(QLabel("Horarios del perfil. Sin ninguna franja, el perfil no actúa nunca. Para todas las horas, una franja de todos los días de 00:00 a 23:59."))
            schedule_widget = ScheduleManagerWidget(sub, old.get("schedules", []), "Franjas horarias del perfil de AutoIntro")
            form.addRow(schedule_widget)
            recursive = QCheckBox("Incluir subcarpetas")
            recursive.setChecked(old.get("recursive", True))
            form.addRow(recursive)
            numbers = {}
            for key, label, default, maximum in (("volume", "Nivel de la música durante la Auto intro (%)", 80, 100), ("chance", "Probabilidad (%)", 100, 100), ("delay", "Retraso (segundos)", 0, 30)):
                spin = QDoubleSpinBox() if key == "delay" else QSpinBox()
                spin.setRange(0, maximum)
                spin.setValue(old.get(key, default))
                spin.setAccessibleName(label)
                if key == "volume":
                    spin.setSuffix(" %")
                    spin.setAccessibleDescription("100 por ciento conserva el nivel de la música. 0 silencia la música. No cambia la voz de la intro.")
                form.addRow(label, spin)
                numbers[key] = spin
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            def accept():
                if not fields["name"].text().strip() or not all(os.path.isdir(fields[k].text().strip()) for k in ("music", "folder")):
                    QMessageBox.warning(sub, "AutoIntros", "Introduzca un nombre y dos carpetas válidas.")
                    return
                sub.accept()
            buttons.accepted.connect(accept)
            buttons.rejected.connect(sub.reject)
            form.addRow(buttons)
            if sub.exec() == QDialog.Accepted:
                rule = {k: v.text().strip() for k, v in fields.items()}
                rule.update({k: v.value() for k, v in numbers.items()})
                rule.update(enabled=enabled.isChecked(), recursive=recursive.isChecked(), schedules=schedule_widget.value())
                if index < 0:
                    rules.append(rule)
                else:
                    rules[index] = rule
                refresh()
                listing.setCurrentRow(index if index >= 0 else len(rules)-1)
        def remove():
            index = listing.currentRow()
            if index >= 0 and QMessageBox.question(dlg, "Eliminar AutoIntro", "¿Eliminar este perfil?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                rules.pop(index)
                refresh()
        for label, callback in (("Añadir", lambda: edit()), ("Editar", lambda: edit(listing.currentRow()) if listing.currentRow() >= 0 else None), ("Eliminar", remove)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            layout.addWidget(button)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        refresh()
        if dlg.exec() == QDialog.Accepted:
            self.intro_rules = rules

    def _podcast_fades_dialog(self):
        from podcast_fades_ui import FeedFadesDialog
        defaults = dict(self.engine.fade_settings)
        defaults.update({key: self.fade_fields[key].value() for key in ('in', 'out')})
        defaults['curve'] = self.fade_fields['curve'].currentData()
        dialog = FeedFadesDialog(self, self.podcast_fade_rules, defaults)
        if dialog.exec() == QDialog.Accepted:
            self.podcast_fade_rules = dialog.rules
            self._refresh_news_list(self._informativo_list.currentRow())

    def _folder_fades_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Fundidos personalizados por carpetas")
        layout = QVBoxLayout(dlg)
        rules = [dict(r) for r in self.folder_fade_rules]
        listing = QListWidget()
        listing.setAccessibleName("Carpetas con configuración personalizada")
        layout.addWidget(listing)
        def refresh():
            listing.clear()
            for rule in rules:
                listing.addItem(rule["name"]+" - "+rule["folder"]+" - "+rule["type"])
        def edit(index=-1):
            old = rules[index] if index>=0 else {}
            sub = QDialog(dlg)
            sub.setWindowTitle("Configuración de carpeta")
            form = QFormLayout(sub)
            name = QLineEdit(old.get("name",""))
            folder = QLineEdit(old.get("folder",""))
            name.setAccessibleName("Nombre")
            folder.setAccessibleName("Ruta de carpeta")
            form.addRow("Nombre:",name)
            form.addRow("Ruta de carpeta:",folder)
            browse = QPushButton("Examinar carpeta")
            def choose():
                path = QFileDialog.getExistingDirectory(sub,"Seleccionar carpeta",folder.text())
                if path:
                    folder.setText(path)
            browse.clicked.connect(choose)
            form.addRow(browse)
            recursive = QCheckBox("Incluir subcarpetas")
            recursive.setChecked(old.get("recursive",True))
            form.addRow(recursive)
            enabled = QCheckBox("Activar fundidos personalizados")
            enabled.setChecked(old.get("enabled",True))
            form.addRow(enabled)
            exclude_silence = QCheckBox("Excluir detector de silencio")
            exclude_silence.setChecked(old.get("exclude_silence", False))
            form.addRow(exclude_silence)
            fields = {}
            for key,label in (("in","Fundido de entrada (segundos)"),("out","Fundido de salida (segundos)"),("overlap","Fundido cruzado (segundos)")):
                spin = QDoubleSpinBox()
                spin.setRange(0,30)
                spin.setDecimals(2)
                spin.setSingleStep(0.1)
                spin.setValue(old.get(key,self.engine.fade_settings[key]))
                spin.setAccessibleName(label)
                form.addRow(label,spin)
                fields[key]=spin
            kind = QComboBox()
            kind.addItems(["Música","Indicativo","Promo","Publicidad","Otros contenidos"])
            kind.setCurrentText(old.get("type","Música"))
            kind.setAccessibleName("Tipo de pista")
            form.addRow("Tipo de pista:",kind)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
            def accept():
                path = folder.text().strip()
                if not name.text().strip() or not os.path.isdir(path):
                    QMessageBox.warning(sub,"Carpeta","Introduzca un nombre y una carpeta válida.")
                    return
                if any(i!=index and os.path.normcase(os.path.abspath(r["folder"]))==os.path.normcase(os.path.abspath(path)) for i,r in enumerate(rules)):
                    QMessageBox.warning(sub,"Carpeta","La carpeta ya está configurada.")
                    return
                sub.accept()
            buttons.accepted.connect(accept)
            buttons.rejected.connect(sub.reject)
            form.addRow(buttons)
            if sub.exec()!=QDialog.Accepted:
                return
            rule=dict(name=name.text().strip(),folder=os.path.abspath(folder.text().strip()),recursive=recursive.isChecked(),enabled=enabled.isChecked(),type=kind.currentText(),exclude_silence=exclude_silence.isChecked(),**{k:v.value() for k,v in fields.items()})
            if index<0:
                rules.append(rule)
            else:
                rules[index]=rule
            refresh()
        def remove():
            i=listing.currentRow()
            if i>=0 and QMessageBox.question(dlg,"Eliminar carpeta","¿Eliminar únicamente esta configuración?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
                rules.pop(i)
                refresh()
        for label,cb in (("Añadir carpeta",lambda:edit()),("Editar carpeta",lambda:edit(listing.currentRow()) if listing.currentRow()>=0 else None),("Eliminar carpeta",remove)):
            button=QPushButton(label)
            button.clicked.connect(cb)
            layout.addWidget(button)
        refresh()
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        if dlg.exec()==QDialog.Accepted:
            self.folder_fade_rules=rules

    def _section_tab(self, page, form, sections):
        index = self.tabs.indexOf(page)
        title = self.tabs.tabText(index)
        tabs = QTabWidget()
        tabs.setAccessibleName("Apartados de " + title)
        self._split_form(form, tabs, sections)
        self.tabs.removeTab(index)
        self.tabs.insertTab(index, tabs, title)

    def _split_form(self, form, tabs, sections):
        current = None
        row = 0
        boundaries = dict(sections)
        while form.rowCount():
            if row in boundaries or current is None:
                page = QWidget()
                current = QFormLayout(page)
                tabs.addTab(page, boundaries.get(row, "General"))
            taken = form.takeRow(0)
            label, field = taken.labelItem, taken.fieldItem
            def item_value(item):
                return (item.widget() or item.layout()) if item else None
            a, b = item_value(label), item_value(field)
            if a is not None and b is not None:
                current.addRow(a, b)
            elif a is not None or b is not None:
                current.addRow(a if a is not None else b)
            row += 1

    def _refresh_encoders_list(self):
        entries = []
        row = self.list_encoders.currentRow()
        for enc in encoder_manager.encoders:
            status = "[EN LÍNEA]" if enc.is_connected else "[DESCONECTADO]"
            auto_txt = " [Autoconectar]" if getattr(enc, "auto_connect", False) else ""
            if enc.server_type == "Servidor Integrado":
                max_l = getattr(enc, "integrated_max_listeners", 100)
                auth_txt = "HTTP Auth: SÍ" if getattr(enc, "http_auth_enabled", False) else "Pública"
                srv_info = f"Servidor Integrado :{enc.port}{enc.mount} | Máx: {max_l} | {auth_txt}"
            elif enc.server_type == "Shoutcast v1":
                srv_info = f"Shoutcast v1 {enc.host}:{enc.port}"
            else:
                srv_info = f"{enc.server_type} {enc.host}:{enc.port}{enc.mount}"
            entries.append(f"{status}{auto_txt} {enc.name} - {enc.codec} {enc.bitrate} kbps ({srv_info})")
        if self.list_encoders.count() == len(entries):
            for i, label in enumerate(entries):
                if self.list_encoders.item(i).text() != label:
                    self.list_encoders.item(i).setText(label)
        else:
            self.list_encoders.clear()
            self.list_encoders.addItems(entries)
            if entries:
                self.list_encoders.setCurrentRow(max(0, min(row, len(entries)-1)))
        self.list_encoders.blockSignals(True)
        try:
            for i, enc in enumerate(encoder_manager.encoders):
                it = self.list_encoders.item(i)
                if it is not None:
                    it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                    it.setCheckState(Qt.Checked if enc.is_connected else Qt.Unchecked)
        finally:
            self.list_encoders.blockSignals(False)

    def _add_encoder(self):
        try:
            new_enc = Encoder()
            dlg = EncoderEditDialog(new_enc, self)
            if dlg.exec() != QDialog.Accepted:
                return
            dlg.apply_to_encoder(new_enc)
            encoder_manager.add_encoder(new_enc)
            self.engine.configure_vst()
            self._refresh_encoders_list()
            accessibility.speak_player(f"Encoder {new_enc.name} añadido", interrupt=True)
        except Exception as exc:
            logging.getLogger(__name__).exception("Error al añadir encoder: %s", exc)
            QMessageBox.warning(self, "Error al añadir encoder", str(exc))

    def _edit_encoder(self):
        row = self.list_encoders.currentRow()
        if row < 0 or row >= len(encoder_manager.encoders):
            accessibility.speak_player("Selecciona un encoder para editar", interrupt=True)
            return
        enc = encoder_manager.encoders[row]
        dlg = EncoderEditDialog(enc, self)
        if dlg.exec() == QDialog.Accepted:
            dlg.apply_to_encoder(enc)
            self.engine.configure_vst()
            self._refresh_encoders_list()
            accessibility.speak_player(f"Encoder {enc.name} modificado", interrupt=True)

    def _delete_encoder(self):
        row = self.list_encoders.currentRow()
        if row < 0 or row >= len(encoder_manager.encoders):
            accessibility.speak_player("Selecciona un encoder para eliminar", interrupt=True)
            return
        try:
            encoder_manager.remove_encoder(row)
        except Exception as exc:
            logging.getLogger(__name__).exception("Error al eliminar encoder")
            QMessageBox.warning(self, "Error al eliminar encoder", str(exc))
            self._refresh_encoders_list()
            return
        self._refresh_encoders_list()
        try:
            self.engine.configure_vst()
        except Exception as exc:
            logging.getLogger(__name__).exception("Error actualizando VST tras eliminar encoder")
            QMessageBox.warning(self, "Encoder eliminado; error de VST", str(exc))
            return
        accessibility.speak_player("Encoder eliminado", interrupt=True)

    @staticmethod
    def _toks_virtual_path(toks):
        import json as _json
        return "[SRB-PIPS:" + _json.dumps({"freq": 1000, "duration": 100, "volume": 100}, separators=(",", ":")) + "]"

    def _encoder_check_changed(self, item):
        """Clic en la casilla con el ratón: conecta o desconecta según su estado."""
        row = self.list_encoders.row(item)
        if 0 <= row < len(encoder_manager.encoders):
            if (item.checkState() == Qt.Checked) != bool(encoder_manager.encoders[row].is_connected):
                self.list_encoders.setCurrentRow(row)
                self._toggle_selected_encoder()

    def _toggle_selected_encoder(self):
        row = self.list_encoders.currentRow()
        if row < 0 or row >= len(encoder_manager.encoders):
            accessibility.speak_player("Selecciona un encoder", interrupt=True)
            return
        enc = encoder_manager.encoders[row]
        if enc.is_connected:
            enc.disconnect(manual=True)
            accessibility.speak_player(f"Encoder {enc.name} desconectado", interrupt=True)
        else:
            integrated_server.ensure_running_for_encoder(enc)
            ok, msg = enc.connect()
            if ok:
                accessibility.speak_player(msg, interrupt=True)
            else:
                accessibility.speak_player(f"Error conectando {enc.name}: {msg}", interrupt=True)
                QMessageBox.critical(self, "Error de Conexión", msg)
        self._refresh_encoders_list()

    def _open_channel_gate(self, ch_num, dsp_proc):
        if dsp_proc:
            MicGateConfigDialog(ch_num, dsp_proc, self).exec()

    def _open_channel_delay(self, ch_num, dsp_proc):
        if dsp_proc:
            MicDelayConfigDialog(ch_num, dsp_proc, self).exec()

    def _open_channel_chorus(self, ch_num, dsp_proc):
        if not dsp_proc:
            return
        effect = dsp_proc.stereo_chorus
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Chorus estéreo - Canal {ch_num}")
        form = QFormLayout(dlg)
        enabled = QCheckBox("Activar Chorus estéreo")
        enabled.setChecked(effect.enabled)
        form.addRow(enabled)
        fields = {}
        for key, label, low, high in (("rate", "Velocidad (Hz)", 0.1, 5), ("depth", "Profundidad (ms)", 0, 10), ("delay", "Retardo (ms)", 1, 40), ("mix", "Mezcla (%)", 0, 100), ("width", "Amplitud estéreo (%)", 0, 100)):
            spin = QDoubleSpinBox()
            spin.setRange(low, high)
            spin.setValue(getattr(effect, key))
            spin.setAccessibleName(label)
            form.addRow(label, spin)
            fields[key] = spin
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() == QDialog.Accepted:
            for key, field in fields.items():
                setattr(effect, key, field.value())
            effect.enabled = enabled.isChecked()

    def _open_channel_flanger(self, ch_num, dsp_proc):
        if not dsp_proc:
            return
        effect = dsp_proc.stereo_flanger
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Flanger estéreo - Canal {ch_num}")
        form = QFormLayout(dlg)
        enabled = QCheckBox("Activar Flanger estéreo")
        enabled.setChecked(effect.enabled)
        form.addRow(enabled)
        fields = {}
        for key, label, low, high in (("rate", "Velocidad (Hz)", 0.05, 5), ("depth", "Profundidad (ms)", 0, 5), ("delay", "Retardo (ms)", 0.2, 10), ("mix", "Mezcla (%)", 0, 100), ("width", "Amplitud estéreo (%)", 0, 100)):
            spin = QDoubleSpinBox()
            spin.setRange(low, high)
            spin.setValue(getattr(effect, key))
            spin.setAccessibleName(label)
            form.addRow(label, spin)
            fields[key] = spin
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() == QDialog.Accepted:
            for key, field in fields.items():
                setattr(effect, key, field.value())
            effect.enabled = enabled.isChecked()

    def _open_channel_reverb(self, ch_num, dsp_proc):
        if dsp_proc:
            MicReverbConfigDialog(ch_num, dsp_proc, self).exec()

    def _accept_checked(self):
        if self.ntp_enabled.isChecked() and native_clock.AVAILABLE and not self._ntp_fields()["servers"]:
            QMessageBox.warning(self, "Servidor NTP", "Añade al menos un servidor NTP con «Gestionar servidores».")
            self._red_tabs.setCurrentWidget(self._ntp_page)
            self.tabs.setCurrentWidget(self._red_tabs)
            self.ntp_manage.setFocus()
            return
        digit_fields = [self.warning_seconds, *self.event_warning_lead, *self.event_warning_interval, *self.ads_pre, *self.ads_interval,
                        *(row[1] for row in getattr(self, "ads_rows", []))]
        bad = first_invalid_digits(digit_fields)
        if bad is not None:
            QMessageBox.warning(self, "Valor no válido", bad.error_text())
            bad.setFocus()
            return
        for i, (start, _duration) in enumerate(getattr(self, "ads_rows", [])):
            text = start.text().strip()
            if len(text) != 2 or not text.isdigit() or int(text) > 59:
                QMessageBox.warning(self, "Pautas publicitarias", f"Escriba el minuto de inicio de la pauta {i+1} con 2 dígitos, de 00 a 59. Ejemplo: 05.")
                start.setFocus()
                return
        self.accept()

    def _build_ntp_page(self):
        page = QWidget()
        form = QFormLayout(page)
        self._ntp_saved = dict(native_clock.DEFAULTS)
        stored = self.engine.system_settings.get("ntp") if self.engine else None
        if isinstance(stored, dict):
            self._ntp_saved.update(stored)
        servers = self._ntp_saved.get("servers")
        if not isinstance(servers, list):
            servers = []
        servers = [str(host).strip() for host in servers if str(host).strip()]
        saved_server = str(self._ntp_saved.get("server") or "").strip()
        if saved_server and saved_server not in servers:
            servers.insert(0, saved_server)
        self._ntp_saved["servers"] = servers
        self._ntp_saved["server"] = saved_server or (servers[0] if servers else "")
        self.ntp_enabled = QCheckBox("Sincronizar el reloj interno con NTP")
        self.ntp_enabled.setChecked(bool(self._ntp_saved["enabled"]))
        self.ntp_enabled.setEnabled(native_clock.AVAILABLE)
        form.addRow(self.ntp_enabled)
        self.ntp_server = QComboBox()
        self.ntp_server.setAccessibleName("Servidor NTP preferido")
        self.ntp_server.addItems(self._ntp_saved["servers"])
        self.ntp_server.setCurrentText(self._ntp_saved["server"])
        server_label = QLabel("Servidor NTP:")
        server_label.setBuddy(self.ntp_server)
        self.ntp_manage = QPushButton("Gestionar servidores...")
        self.ntp_manage.setAccessibleDescription("Añade, edita o quita servidores NTP. Con «Editar seleccionado» cambias el servidor marcado y con Escape cancelas la edición. Si el preferido no responde, se prueba con el siguiente de la lista.")
        self.ntp_manage.clicked.connect(self._manage_ntp_servers)
        server_row = QWidget()
        server_layout = QHBoxLayout(server_row)
        server_layout.setContentsMargins(0, 0, 0, 0)
        server_layout.addWidget(self.ntp_server, 1)
        server_layout.addWidget(self.ntp_manage)
        form.addRow(server_label, server_row)
        self.ntp_interval = QSpinBox()
        self.ntp_interval.setRange(1, 1440)
        self.ntp_interval.setSuffix(" min")
        self.ntp_interval.setAccessibleName("Intervalo de sincronización en minutos")
        try:
            self.ntp_interval.setValue(int(self._ntp_saved["interval_minutes"]))
        except (TypeError, ValueError, OverflowError):
            self.ntp_interval.setValue(native_clock.DEFAULTS["interval_minutes"])
        form.addRow("Intervalo de sincronización:", self.ntp_interval)
        self.ntp_sync = QPushButton("Sincronizar ahora")
        self.ntp_sync.setAccessibleDescription("Consulta con los ajustes guardados. Para cambiarlos, acepta la ventana primero.")
        self.ntp_sync.clicked.connect(self._ntp_sync_now)
        form.addRow(self.ntp_sync)
        self.ntp_status = QLineEdit()
        self.ntp_status.setReadOnly(True)
        self.ntp_status.setAccessibleName("Estado y desfase de la sincronización NTP")
        form.addRow("Estado y desfase:", self.ntp_status)
        note = QLabel("Acepta para aplicar los cambios. No se modifica la hora ni la zona horaria de Windows.")
        note.setWordWrap(True)
        form.addRow(note)
        self.ntp_enabled.toggled.connect(self._update_ntp_page)
        self.ntp_server.currentTextChanged.connect(self._update_ntp_page)
        self.ntp_interval.valueChanged.connect(self._update_ntp_page)
        self._chain_saved = dict(native_clock.CHAIN_DEFAULTS)
        if self.engine:
            stored_chain = self.engine.system_settings.get("clock_chain")
            if isinstance(stored_chain, dict):
                self._chain_saved.update(stored_chain)
        self.clock_send = QCheckBox("Enviar mi hora a los equipos conectados")
        self.clock_send.setChecked(bool(self._chain_saved["send"]))
        self.clock_send.setEnabled(native_clock.CHAIN_AVAILABLE)
        form.addRow(self.clock_send)
        self.clock_follow = QCheckBox("Sincronizar con el principal (mantener la zona horaria del sistema)")
        self.clock_follow.setChecked(bool(self._chain_saved["follow"]))
        self.clock_follow.setEnabled(native_clock.CHAIN_AVAILABLE)
        form.addRow(self.clock_follow)
        self.clock_source = QComboBox()
        self.clock_source.setAccessibleName("Recepción remota que da la hora")
        self.clock_source.addItem("Elegir recepción", -1)
        candidates = self.engine.remote_controller.clock_candidates() if self.engine else {}
        for index, name in candidates.items():
            self.clock_source.addItem(f"{index + 1}. {name}", index)
        saved_source = self._chain_saved["source"]
        if type(saved_source) is int and saved_source in range(10) and saved_source not in candidates:
            self.clock_source.addItem(f"{saved_source + 1}. Recepción no disponible", saved_source)
        self.clock_source.setCurrentIndex(max(0, self.clock_source.findData(saved_source)))
        source_label = QLabel("Recepción remota que da la hora:")
        source_label.setBuddy(self.clock_source)
        form.addRow(source_label, self.clock_source)
        source_label.setVisible(len(candidates) > 1)
        self.clock_source.setVisible(len(candidates) > 1)
        self.clock_source.setEnabled(self.clock_follow.isChecked() and native_clock.CHAIN_AVAILABLE)
        self.clock_follow.toggled.connect(self.clock_source.setEnabled)
        self.clock_follow.toggled.connect(self._update_ntp_page)
        self.clock_send.toggled.connect(self._update_ntp_page)
        self.clock_source.currentIndexChanged.connect(self._update_ntp_page)
        self._chain_saved = self._chain_fields() if self._chain_saved["source"] == -1 and self._chain_saved["follow"] else self._chain_saved
        self._ntp_status_timer = QTimer(page)
        self._ntp_status_timer.timeout.connect(self._update_ntp_page)
        self._ntp_status_timer.start(1000)
        self.finished.connect(self._ntp_status_timer.stop)
        self._update_ntp_page()
        return page

    def _ntp_fields(self):
        servers = [self.ntp_server.itemText(i).strip() for i in range(self.ntp_server.count())]
        servers = [host for host in servers if host]
        server = self.ntp_server.currentText().strip() or (servers[0] if servers else "")
        return dict(enabled=self.ntp_enabled.isChecked(), server=server, servers=servers,
                    interval_minutes=self.ntp_interval.value())

    def _manage_ntp_servers(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Gestionar servidores NTP")
        layout = QVBoxLayout(dialog)
        listing = QListWidget()
        listing.setAccessibleName("Servidores NTP configurados")
        for i in range(self.ntp_server.count()):
            if self.ntp_server.itemText(i).strip():
                listing.addItem(self.ntp_server.itemText(i))
        layout.addWidget(listing)
        new_server = QLineEdit()
        new_server.setPlaceholderText("Por ejemplo, time.cloudflare.com")
        new_server.setAccessibleName("Servidor NTP nuevo")
        new_server.setMaxLength(253)
        layout.addWidget(new_server)
        edit_row = [-1]
        class CancelEditFilter(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape and edit_row[0] >= 0:
                    edit_row[0] = -1
                    new_server.clear()
                    return True
                return False
        cancel_edit = CancelEditFilter(dialog)
        new_server.installEventFilter(cancel_edit)
        def add_server():
            host = new_server.text().strip()
            if not native_clock.server_valid(host):
                QMessageBox.warning(dialog, "Servidor NTP", "Escribe un nombre de servidor NTP o una dirección IP, sin protocolo ni puerto.")
                new_server.setFocus()
                return
            editing = edit_row[0]
            for i in range(listing.count()):
                if i != editing and listing.item(i).text() == host:
                    QMessageBox.warning(dialog, "Servidor NTP", "Ese servidor ya está en la lista.")
                    new_server.setFocus()
                    return
            if 0 <= editing < listing.count():
                listing.item(editing).setText(host)
                edit_row[0] = -1
            else:
                listing.addItem(host)
            new_server.clear()
            new_server.setFocus()
        def edit_server():
            current = listing.currentRow()
            if current < 0:
                return
            edit_row[0] = current
            new_server.setText(listing.item(current).text())
            new_server.selectAll()
            new_server.setFocus()
        add_button = QPushButton("Añadir servidor")
        add_button.clicked.connect(add_server)
        edit_button = QPushButton("Editar seleccionado")
        edit_button.clicked.connect(edit_server)
        remove_button = QPushButton("Quitar seleccionado")
        remove_button.clicked.connect(lambda: listing.takeItem(listing.currentRow()) if listing.currentRow() >= 0 else None)
        row = QHBoxLayout()
        row.addWidget(add_button)
        row.addWidget(edit_button)
        row.addWidget(remove_button)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        new_server.returnPressed.connect(add_server)
        if dialog.exec() != QDialog.Accepted:
            return
        preferred = self.ntp_server.currentText()
        self.ntp_server.clear()
        self.ntp_server.addItems([listing.item(i).text() for i in range(listing.count())])
        index = self.ntp_server.findText(preferred)
        self.ntp_server.setCurrentIndex(index if index >= 0 else 0)
        self._update_ntp_page()

    def _chain_fields(self):
        source = self.clock_source.currentData()
        if self.clock_follow.isChecked() and source == -1 and self.engine:
            candidates = self.engine.remote_controller.clock_candidates()
            if len(candidates) == 1:
                source = next(iter(candidates))
        return dict(send=self.clock_send.isChecked(), follow=self.clock_follow.isChecked(), source=source)

    def _update_ntp_page(self):
        fields = self._ntp_fields()
        enabled = fields["enabled"] and native_clock.AVAILABLE
        self.ntp_server.setEnabled(enabled)
        self.ntp_interval.setEnabled(enabled)
        self.ntp_manage.setEnabled(native_clock.AVAILABLE)
        code, offset, _age = native_clock.status()
        saved = all(fields[k] == self._ntp_saved[k] for k in fields)
        self.ntp_sync.setEnabled(enabled and saved and code != 1)
        states = {-1: "Reloj NTP no disponible en esta compilación", 0: "Desactivado",
                  1: "Sincronizando", 2: "Sincronizado con NTP", 3: "Sin respuesta del servidor NTP",
                  4: "Sin respuesta reciente; se conserva el último desfase"}
        base = states.get(code, "Estado desconocido")
        if code == 2:
            active = native_clock.active_server()
            if active:
                base = f"{base} ({active})"
        text = base + f". Desfase: {offset:+.1f} ms."
        if native_clock.CHAIN_AVAILABLE:
            chain_send, chain_follow, _chain_src = native_clock.chain_config()
            chain_state, chain_delta = native_clock.chain_status()
            fallback = "NTP propio" if code in (2, 4) else "reloj local"
            parts = []
            if chain_send:
                parts.append("Enviando mi hora a los equipos conectados")
            if chain_follow:
                if chain_state == 3:
                    parts.append(f"siguiendo al principal (desfase UTC {chain_delta:+.1f} ms)")
                elif chain_state == 1:
                    parts.append(f"sin recepción elegida; usando {fallback}")
                else:
                    parts.append(f"sin hora del principal; usando {fallback}")
            if parts:
                text = ". ".join(p[:1].upper() + p[1:] for p in parts) + "."
        if (not saved and native_clock.AVAILABLE) or self._chain_fields() != self._chain_saved:
            text = "Cambios sin guardar. " + text
        if text != self.ntp_status.text():
            self.ntp_status.setText(text)
            self.ntp_status.setCursorPosition(0)

    def _ntp_sync_now(self):
        if native_clock.configure(self._ntp_saved, sync_now=True):
            self._update_ntp_page()
            accessibility.speak_player(self.ntp_status.text(), interrupt=False)

    def _informativo_weekly_slots(self):
        return weekly_slots(row for event in self._informativo_draft
                            if not event.get('disabled') and not event.get('emission_dates')
                            for row in informativo.slots(event))

    def _refresh_news_list(self, row=0):
        status = programme_status(self._informativo_exclusions, self._informativo_weekly_slots())
        self._informativo_exclusions_status.setText(status)
        self._informativo_exclusions_status.setAccessibleName(status)
        self._informativo_exclusions_status.setVisible(bool(status))
        self._informativo_list.clear()
        for ev in self._informativo_draft:
            count = len(informativo.slots(ev))
            summary = f"{ev.get('name', 'Informativo')}; {count} {'pase' if count == 1 else 'pases'}"
            item = QListWidgetItem(("Desactivado; " if ev.get("disabled") else "") + summary)
            detail = informativo.describe(ev).replace("\n", "; ")
            if ev.get('action') == 'Reproducir podcast (RSS)':
                configured = getattr(self, 'podcast_fade_rules', self.engine.podcast_fades)
                settings, source = podcast_fades.effective(ev.get('param'), configured, self.engine.fade_settings)
                detail += '; Fundido ' + source
                if not settings.get('enabled'):
                    detail += ' (desactivado)'
            item.setToolTip(detail)
            item.setData(Qt.AccessibleDescriptionRole, detail)
            self._informativo_list.addItem(item)
        if self._informativo_list.count():
            self._informativo_list.setCurrentRow(max(0, min(row, self._informativo_list.count()-1)))

    def _modify_news(self, mode):
        from informativo_ui import BulletinDialog
        index = self._informativo_list.currentRow()
        if mode != "add" and not 0 <= index < len(self._informativo_draft):
            return
        old = self._informativo_draft[index] if mode != "add" else None
        if mode == "remove":
            note = "¿Quitar este informativo y sus pases?"
            if old.get("_informativo_transfer"):
                note += " El original del Planificador seguirá desactivado."
            if QMessageBox.question(self, "Informativo", note) != QMessageBox.Yes:
                return
            self._informativo_draft.pop(index)
        else:
            dialog = BulletinDialog(self, old)
            if dialog.exec() != QDialog.Accepted:
                return
            if old is None:
                index = len(self._informativo_draft)
                self._informativo_draft.append(dialog.result_event)
            else:
                self._informativo_draft[index] = dialog.result_event
        self._refresh_news_list(index)

    def _edit_news_exclusions(self):
        dialog = ExclusionsDialog(self, "Informativo", self._informativo_exclusions,
                                  recurring=self._informativo_weekly_slots(), date_fields=True)
        if dialog.exec() == QDialog.Accepted:
            self._informativo_exclusions = dialog.result_config
            self._refresh_news_list(self._informativo_list.currentRow())

    def save_settings(self, audio_engine: MultiDeckAudioEngine, playlist_items=None):
        owner = self.parentWidget()
        pending = [ev for attr in ("_pending_scheduled_events", "_blocked_events", "_dtmf_events") for ev in getattr(owner, attr, ())]
        removed_or_changed = [ev for ev in self._informativo_original if ev not in self._informativo_draft]
        if any(informativo.same_event(ev, old) for ev in pending for old in removed_or_changed):
            QMessageBox.warning(self, "Informativo", "Hay un pase en espera. Deja que termine antes de cambiarlo.")
            return
        ntp_next = self._ntp_fields()
        if native_clock.AVAILABLE and ntp_next != self._ntp_saved:
            if native_clock.configure(ntp_next):
                audio_engine.system_settings["ntp"] = ntp_next
            else:
                QMessageBox.warning(self, "Sincronización de hora", "El servidor NTP no es válido o el reloj no está disponible. Se conservan los ajustes anteriores.")
        if native_clock.CHAIN_AVAILABLE:
            chain_settings = self._chain_fields()
            if chain_settings != self._chain_saved:
                audio_engine.system_settings["clock_chain"] = chain_settings
            audio_engine.remote_controller.configure_clock_chain(audio_engine.system_settings.get("clock_chain"))
        audio_engine.tone_detector_settings["lines"] = self.line_tone_settings
        previous_vst = dict(audio_engine.vst_settings)
        previous_routes = tuple((audio_config.output_effects[n].get('vst', False), audio_config.output_device(n) != -2) for n in audio_engine.master_bus.vst_outputs)
        new_principal_dev = self.combo_principal.currentData() if self.combo_principal.currentData() is not None else -1
        audio_config.principal_device_id = new_principal_dev
        audio_config.monitor_device_id = self.combo_monitor.currentData() if self.combo_monitor.currentData() is not None else -1

        for name in ("principal", "monitor", "master2", "monitor2"):
            setattr(audio_config, name + "_enabled", getattr(self, "chk_output_" + name).isChecked())
        for name, checks in self.route_checks.items():
            audio_config.output_routes[name] = {sid: check.isChecked() for sid, check in checks.items()}
            audio_config.output_processed[name] = True
            audio_config.output_effects[name] = {effect: check.isChecked() for effect, check in self.effect_checks[name].items()}
        audio_config.monitor_effect_only = {name: {sid: True for sid, check in checks.items() if check.isChecked()}
                                            for name, checks in self.monitor_effect_only_checks.items()}
        audio_config.master2_device_id = self.combo_master2_device_id.currentData()
        audio_config.monitor2_device_id = self.combo_monitor2_device_id.currentData()
        audio_config.preview_device_id = self.preview_device.currentData()
        for name, slider in self.output_volume_sliders.items():
            audio_config.output_volumes[name] = slider.value()
        audio_config.mute_on_mic = {name: check.isChecked() for name, check in self.mute_on_mic_checks.items()}
        audio_config.preview_enabled = self.preview_enabled.isChecked()
        audio_config.principal_volume = 100
        audio_config.sintonias_volume = 100
        audio_config.auxiliar_volume = 100

        new_principal_dev = -2

        audio_config.ducking_active = self.chk_ducking.isChecked()
        audio_config.performance_profile = self.combo_performance_profile.currentData()
        audio_config.audio_buffer_ms = self.combo_audio_buffer.currentData()
        audio_config.audio_mmcss_enabled = self.chk_audio_mmcss.isChecked()
        audio_config.ducking_attenuation_pct = self.spin_duck_val.value()
        audio_config.ducking_voice_enabled = self.duck_voice_enabled.isChecked()
        audio_config.ducking_voice_sources = [sid for sid, check in self.duck_voice_sources.items() if check.isChecked()]
        for key, spin in self.ducking_controls.items():
            setattr(audio_config, key, spin.value())

        for idx, cfg in enumerate(self.mic_configs, start=1):
            raw_dev = cfg["device"].currentData()
            dev_id = raw_dev if raw_dev is not None else -1
            vol = cfg["volume"].value()
            use_dsp = cfg["use_dsp"].isChecked()
            setattr(audio_config, f"mic{idx}_device_id", dev_id)
            setattr(audio_config, f"mic{idx}_volume", vol)
            setattr(audio_config, f"mic{idx}_use_dsp", use_dsp)
            setattr(audio_config, f"mic{idx}_send_encoder", cfg["send_encoder"].isChecked())
            setattr(audio_config, f"mic{idx}_preamp_db", cfg["preamp"].value())

            mic_stream = audio_engine.mic_streams[idx]
            mic_stream.set_volume(vol)
            mic_stream.use_dsp = use_dsp
            if mic_stream.is_active and (mic_stream.in_dev_id != dev_id or mic_stream.out_dev_id != new_principal_dev):
                dsp_proc = audio_engine.dsp.mic_processors.get(idx)
                mic_stream.start(dev_id, new_principal_dev, vol, use_dsp, dsp_proc)
                setattr(audio_config, f"mic{idx}_active", mic_stream.is_active)

        for idx, cfg in enumerate(self.line_configs, start=1):
            raw_dev = cfg["device"].currentData()
            dev_id = raw_dev if raw_dev is not None else -1
            vol = cfg["volume"].value()
            use_dsp = cfg["use_dsp"].isChecked()
            setattr(audio_config, f"line{idx}_device_id", dev_id)
            setattr(audio_config, f"line{idx}_volume", vol)
            setattr(audio_config, f"line{idx}_use_dsp", use_dsp)
            setattr(audio_config, f"line{idx}_send_encoder", cfg["send_encoder"].isChecked())
            setattr(audio_config, f"line{idx}_preamp_db", cfg["preamp"].value())

            line_stream = audio_engine.line_streams[idx]
            line_stream.set_volume(vol)
            line_stream.use_dsp = use_dsp
            if line_stream.is_active and (line_stream.in_dev_id != dev_id or line_stream.out_dev_id != new_principal_dev):
                dsp_proc = audio_engine.dsp.line_processors.get(idx)
                line_stream.start(dev_id, new_principal_dev, vol, use_dsp, dsp_proc)
                setattr(audio_config, f"line{idx}_active", line_stream.is_active)

        audio_engine.recorder.output_dir = self.txt_rec_dir.text().strip()
        audio_engine.recorder.format = self.combo_rec_format.currentText()
        if self.combo_rec_bitrate.currentData() is not None:
            audio_engine.recorder.bitrate = self.combo_rec_bitrate.currentData()
        audio_engine.recorder.processed = audio_engine.recorder.use_vst = self.chk_rec_vst.isChecked()
        audio_engine.recorder.use_procesor = self.chk_rec_procesor.isChecked()
        audio_engine.recorder.use_agc = self.chk_rec_agc.isChecked()
        audio_engine.recorder.split_enabled = self.chk_split.isChecked()
        audio_engine.recorder.split_interval_minutes = self.spin_split_mins.value()

        audio_engine.event_warning = {"beep_volume": self.event_beep_volume.value(), "mode": self.event_warning_mode.currentData(), "enabled": self.event_warning_enabled.isChecked(), "lead": (self.event_warning_lead[0].value() * 60 + self.event_warning_lead[1].value()), "interval": (self.event_warning_interval[0].value() * 60 + self.event_warning_interval[1].value())}
        audio_engine.ad_warnings = {"beep_volume": self.ads_beep_volume.value(), "mode": self.ads_warning_mode.currentData(), "enabled": self.ads_enabled.isChecked(), "count": self.ads_count.value(), "starts": [int(row[0].text()) for row in self.ads_rows], "durations": [row[1].value() for row in self.ads_rows], "prewarning": (self.ads_pre[0].value() * 60 + self.ads_pre[1].value()), "interval": (self.ads_interval[0].value() * 60 + self.ads_interval[1].value())}
        if self._vst_placeholder is None:
            audio_engine.vst_settings = {"enabled": self.vst_enabled.isChecked(), "plugins": self.vst_entries, "bridge32": self.vst32.isChecked(), "bridge64": self.vst64.isChecked(), "input_db": self.vst_input_gain.value(), "output_db": self.vst_output_gain.value(), "peak_options": self.vst_peak_options, "params": self.vst_param_values, "programs": self.vst_program_values}
            for label, chain in [("Emisión", audio_engine.master_bus.vst_chain), ("Grabación", audio_engine.master_bus.vst_recording), ("Servidor remoto", audio_engine.master_bus.vst_remote_server), *audio_engine.master_bus.vst_outputs.items(), *(("Encoders procesados", c) for c in list(audio_engine.master_bus.vst_encoders.values()))]:
                opts = self.vst_peak_options.get(str(label), {})
                chain.protect_peaks = bool(opts.get("protect", False))
                chain.warn_peaks = bool(opts.get("warn", False))
                chain.warning_db = float(opts.get("threshold", -1))
        current_routes = tuple((audio_config.output_effects[n].get('vst', False), audio_config.output_device(n) != -2) for n in audio_engine.master_bus.vst_outputs)
        keys = ("enabled", "plugins", "bridge32", "bridge64")
        if any(previous_vst.get(k) != audio_engine.vst_settings.get(k) for k in keys) or previous_routes != current_routes:
            audio_engine.configure_vst()
        else:
            # También las cadenas de encoders procesados y del servidor remoto:
            # antes se quedaban con la ganancia anterior hasta reiniciar.
            for chain in [audio_engine.master_bus.vst_chain, audio_engine.master_bus.vst_recording, audio_engine.master_bus.vst_remote_server, *audio_engine.master_bus.vst_outputs.values(), *list(audio_engine.master_bus.vst_encoders.values())]:
                chain.input_db = float(audio_engine.vst_settings.get("input_db", 0.0))
                chain.output_db = float(audio_engine.vst_settings.get("output_db", 0.0))
        audio_engine.end_warning = {"beep_volume": self.warning_beep_volume.value(), "enabled": self.warning_enabled.isChecked(), "seconds": self.warning_seconds.value(), "mode": self.warning_mode.currentData(), "speech": self.warning_mode.currentData() != "beep", "beep": self.warning_mode.currentData() in ("beep", "beep_voice")}
        for settings, fields in ((audio_engine.fade_settings, self.fade_fields), (audio_engine.intro_settings, self.intro_fields)):
            for key, widget in fields.items():
                settings[key] = widget.isChecked() if isinstance(widget, QCheckBox) else widget.text().strip() if isinstance(widget, QLineEdit) else widget.currentData() if isinstance(widget, QComboBox) else widget.value()
        audio_engine.intro_settings["rules"] = [dict(rule) for rule in self.intro_rules]
        audio_engine.folder_fades = [dict(rule) for rule in self.folder_fade_rules]
        audio_engine.podcast_fades = [dict(rule) for rule in self.podcast_fade_rules]
        if self.system_start_minimized.isEnabled():
            audio_engine.system_settings["start_minimized"] = self.system_start_minimized.isChecked()
        audio_engine.system_settings["playlist_autoplay"] = self.system_playlist_autoplay.isChecked()
        audio_engine.immediate_music_handoff_seconds = (
            None if self.handoff_inherit.isChecked() else self.handoff_seconds.value())
        audio_engine.system_settings["seek_seconds"] = int(self.system_seek_seconds.currentData())
        audio_engine.system_settings["development_updates"] = self.system_development.isChecked()
        audio_engine.system_settings.pop("update_interval", None)
        import logcats
        audio_engine.system_settings["log_categories"] = {key: check.isChecked() for key, check in self.log_checks.items()}
        logcats.set_enabled(audio_engine.system_settings["log_categories"])
        if (sys.platform == "win32" and PROFILE_NAME is None
                and self.system_autostart.isChecked() != audio_engine.system_settings.get("autostart", False)):
            try:
                import winreg
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as key:
                    if self.system_autostart.isChecked():
                        args = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
                        winreg.SetValueEx(key, "ServiciosRadioBroadcaster", 0, winreg.REG_SZ, subprocess.list2cmdline(args))
                    else:
                        try:
                            winreg.DeleteValue(key, "ServiciosRadioBroadcaster")
                        except FileNotFoundError:
                            pass
                audio_engine.system_settings["autostart"] = self.system_autostart.isChecked()
            except OSError as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                QMessageBox.warning(self, "Inicio con Windows", str(exc))
        audio_engine.time_announcement_folder = self.txt_time_ann_dir.text().strip()
        audio_engine.time_announcement_format = self.time_ann_format.currentData()
        audio_engine.manual_time_folder = self.manual_time_dir.text().strip()
        audio_engine.automatic_time_minutes = list(self.auto_minutes)
        audio_engine.automatic_time_exclusions = self.auto_exclusions
        audio_engine.time_announcement_enabled = self.chk_time_ann_enabled.isChecked()
        audio_engine.time_fades = {"curve": "linear", "enabled": True, "in": self.time_fade_fields["in"].value(), "out": self.time_fade_fields["out"].value(), "overlap": self.time_advance.value()}
        _old_tk = audio_engine.toks_settings
        _half, _hour = bool(_old_tk.get("half", True)), bool(_old_tk.get("hour", True))
        if self.toks_enabled.isChecked() and not (_half or _hour):
            _half = _hour = True  # al activar, suenan en :29 y :59 como antes
        audio_engine.toks_settings = {"half": _half, "hour": _hour, "enabled": self.toks_enabled.isChecked(), "volume": self.toks_volume.value(), "generated": 1, "exclusions": self.toks_exclusions, "fade_stop": self.toks_fade_stop.isChecked(), "previous_fade_duration": self.toks_previous_duration.value(), "fades": {k: v.value() for k, v in self.toks_fade_fields.items()}}

        system = audio_engine.system_settings
        old_language = (LANGUAGE_KEY in system,system.get(LANGUAGE_KEY))
        language = normalize_ui_language(self.system_ui_language.currentData())
        if language != normalize_ui_language(old_language[1]):
            system[LANGUAGE_KEY] = language
        old_ddns = system.get('ddns_providers')
        old_promos = system.get('promos')
        old_enlatados = system.get('enlatados')
        import enlatados
        edited_enlatados = self.enlatados_panel.value()
        if edited_enlatados != enlatados.settings(old_enlatados):
            system['enlatados'] = edited_enlatados
        import promos
        if self.promos_panel.draft != promos.config_from(old_promos):
            system['promos'] = self.promos_panel.draft
        system['ddns_providers'] = self._ddns_page.providers
        old_bulletins = audio_engine.informativo_events
        old_exclusions = audio_engine.informativo_exclusions
        audio_engine.informativo_exclusions = self._informativo_exclusions
        audio_engine.informativo_events = copy.deepcopy(self._informativo_draft)
        if not ConfigManager.save(audio_engine, playlist_items=playlist_items):
            audio_engine.informativo_events = old_bulletins
            audio_engine.informativo_exclusions = old_exclusions
            if old_language[0]:
                system[LANGUAGE_KEY] = old_language[1]
            else:
                system.pop(LANGUAGE_KEY,None)
            if old_promos is None:
                system.pop('promos', None)
            else:
                system['promos'] = old_promos
            if old_enlatados is None:
                system.pop('enlatados', None)
            else:
                system['enlatados'] = old_enlatados
            if old_ddns is None:
                system.pop('ddns_providers', None)
            else:
                system['ddns_providers'] = old_ddns
            QMessageBox.warning(self, "Opciones", "No se pudieron guardar las opciones en el perfil.")
            return
        owner = self.parentWidget()
        if owner is not None and hasattr(owner, '_ddns_service'):
            owner._ddns_service.configure(system['ddns_providers'])
        accessibility.speak_player(ui_text('Configuración guardada correctamente'), interrupt=True)
        return True


# -------------------------------------------------------------
# 13. LISTA PRINCIPAL ACCESIBLE CON LECTURA DE TÍTULOS POR FLECHAS
# -------------------------------------------------------------
class RadioPlaylistWidget(QListWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QListWidget.InternalMove)
        self._pending_speech = ""
        self._speak_timer = QTimer(self)
        self._speak_timer.setSingleShot(True)
        self._speak_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._speak_timer.timeout.connect(self._flush_speech)

    def _flush_speech(self):
        fw = QApplication.focusWidget()
        if self._pending_speech and (
            self.hasFocus() or self.viewport().hasFocus() or fw is self
        ):
            message = self._pending_speech
            self._pending_speech = ""
            accessibility.speak_player(message, interrupt=True)
        else:
            self._pending_speech = ""

    def focusOutEvent(self, event):
        self._speak_timer.stop()
        self._pending_speech = ""
        super().focusOutEvent(event)

    def _schedule_speech(self, text: str, delay_ms: int = 10):
        self._pending_speech = text
        self._speak_timer.start(delay_ms)

    def _format_spoken_item(self, item: QListWidgetItem) -> str:
        if item is None:
            return "Lista Principal vacía"
        label, sep, track_type = item.text().rpartition(" | Tipo de pista: ")
        state = ", seleccionada" if item.data(Qt.UserRole + 1) else ", no seleccionada"
        return (label.replace(" | ", ", ") + state + ", Tipo de pista: " + track_type) if sep else item.text().replace(" | ", ", ") + state

    def keyboardSearch(self, search: str):
        # Evita que teclas como P, S, N, Q, R disparen búsqueda incremental en lugar de su atajo
        pass

    def focusInEvent(self, event):
        super().focusInEvent(event)
        if self.count() > 0:
            if self.currentRow() < 0:
                self.setCurrentRow(0)
            msg = self._format_spoken_item(self.currentItem())
        else:
            msg = "Lista Principal vacía"
        self._schedule_speech(msg, delay_ms=10)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.SelectAll):
            for i in range(self.count()):
                item = self.item(i)
                item.setData(Qt.UserRole + 1, True)
                item.setCheckState(Qt.Checked)
            accessibility.speak_player(f"{self.count()} pistas seleccionadas", interrupt=True)
            event.accept()
            return
        if event.key() == Qt.Key_Space:
            item = self.currentItem()
            if item is not None:
                marked = not bool(item.data(Qt.UserRole + 1))
                item.setData(Qt.UserRole + 1, marked)
                item.setCheckState(Qt.Checked if marked else Qt.Unchecked)
                accessibility.speak_player(item.text() + (", seleccionada" if marked else ", deseleccionada"), interrupt=True)
            event.accept()
            return
        nav_keys = (
            Qt.Key_Up, Qt.Key_Down,
            Qt.Key_PageUp, Qt.Key_PageDown,
            Qt.Key_Home, Qt.Key_End
        )
        if event.key() in nav_keys:
            if self.count() > 0 and self.currentRow() < 0:
                self.setCurrentRow(0)
            super().keyPressEvent(event)
            if self.count() > 0:
                # Omite el estado de la lista: lee únicamente los datos de la pista bajo el cursor
                self._schedule_speech(self._format_spoken_item(self.currentItem()), delay_ms=10)
            return
        super().keyPressEvent(event)

    def add_track_path(self, file_path: str, insert_row: int = None):
        display_name = format_track_display(file_path)
        item = QListWidgetItem(display_name)
        item.setData(Qt.UserRole, file_path)
        if insert_row is not None and 0 <= insert_row <= self.count():
            self.insertItem(insert_row, item)
        else:
            self.addItem(item)
        if self.currentRow() < 0 and self.count() > 0:
            self.setCurrentRow(0)
        return item

    def get_item_path(self, item: QListWidgetItem) -> str:
        if item is None:
            return ""
        stored = item.data(Qt.UserRole)
        return stored if stored else item.text()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            files_added = 0
            for url in event.mimeData().urls():
                p = url.toLocalFile()
                if not p or not os.path.exists(p):
                    continue
                if os.path.isdir(p):
                    self.add_track_path(f"{RANDOM_PREFIX}{p}")
                    files_added += 1
                elif os.path.splitext(p)[1].lower() in VALID_AUDIO_EXTENSIONS:
                    self.add_track_path(p)
                    files_added += 1
            event.acceptProposedAction()
            if files_added > 0:
                accessibility.speak_player(f"{files_added} pistas añadidas a la Lista Principal", interrupt=True)
                win = self.window()
                if win and hasattr(win, "_refresh_playlist_schedule"):
                    win._refresh_playlist_schedule()
            else:
                accessibility.speak_player("No se encontraron archivos de audio válidos para añadir", interrupt=True)
        else:
            super().dropEvent(event)
            win = self.window()
            if win and hasattr(win, "_refresh_playlist_schedule"):
                QTimer.singleShot(10, win._refresh_playlist_schedule)


# -------------------------------------------------------------
# 14. WORKER ASÍNCRONO DE DURACIONES
# -------------------------------------------------------------
class _DurationProbeBridge(QObject):
    duration_ready = Signal(str, float)


# -------------------------------------------------------------
# 15. VENTANA PRINCIPAL DE EMISIÓN
# -------------------------------------------------------------
def _event_programmed_this_minute(ev, now):
    """Verdadero si el evento esta programado exactamente para el minuto de now."""
    sched = ev.get("schedules", [{"time": v, "days": ev.get("days", range(7))}
                                 for v in ev.get("times", [ev.get("time", "")])])
    for rule in sched:
        t = rule.get("time", "")
        parts = t.split(":") if isinstance(t, str) else []
        if len(parts) < 2:
            continue
        try:
            hour, minute = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        if hour == now.hour and minute == now.minute and now.weekday() in rule.get("days", ()):
            return True
    return False


def _prevailing_immediate(events, now):
    """Regla de Ruben (06-12-2026): si coinciden varios eventos inmediatos, prevalece
    siempre el programado exactamente para ese minuto; si ninguno lo esta, el primero."""
    immediates = [ev for ev in events if ev.get("immediate")]
    exact = [ev for ev in immediates if _event_programmed_this_minute(ev, now)]
    return (exact or immediates or [None])[0]


class RadioAutomationMainWindow(QMainWindow):
    intro_music_started = Signal(object, str, int)
    publicidad_first_pcm = Signal(object, int, float)
    pisador_message = Signal(int, str)
    relay_state = Signal(str)
    dtmf_detected = Signal()
    connection_tone_detected = Signal()
    update_result = Signal(object)
    update_downloaded = Signal(object)
    podcast_ready = Signal(object)
    remote_receiver_state = Signal(int, str)
    remote_sender_trust = Signal(object, str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(ui_text('Servicios Radio Broadcaster - Perfil: {profile}',profile=PROFILE_NAME or ui_text('Principal')))
        self.resize(1180, 800)
        # Enumerar antes de iniciar los flujos de audio.
        try:
            self._settings_audio_devices = list(sd.query_devices())
        except Exception:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            self._settings_audio_devices = []
        self._settings_selectable_devices = _selectable_audio_devices(self._settings_audio_devices) if self._settings_audio_devices else []
        self.audio_engine = MultiDeckAudioEngine()
        self.remote_receiver_state.connect(self._announce_remote_state, Qt.QueuedConnection)
        self.remote_sender_trust.connect(self._confirm_sender_trust, Qt.QueuedConnection)
        self.audio_engine.master_bus.remote_silence_callback = self.remote_receiver_state.emit
        self._startup_marks = [("Motor de audio y dispositivos", time.perf_counter() - _STARTUP_T0)]
        self.audio_engine.signal_bridge.track_finished.connect(self._on_deck_track_finished)
        self.audio_engine.signal_bridge.transition_ready.connect(self._transition_ready)
        self._crossfading = False
        self._intro_timer = QTimer(self)
        self._intro_timer.setSingleShot(True)
        self._intro_timer.timeout.connect(self._start_intro)
        self.intro_music_started.connect(self._intro_on_music_started, Qt.QueuedConnection)
        self.publicidad_first_pcm.connect(self._publicidad_started, Qt.QueuedConnection)
        self._presenter_state = presentador.new_state()
        self._presenter_owner_path = os.path.join(_backup_data, "presenter-owner.json")
        self._presenter_owner_key = presentador.read_presenter_owner(self._presenter_owner_path)
        self._presenter_pending = None
        self._presenter_shift_intro_due = None
        self._pause_return_due = None
        self._pause_return_token = None
        self._pause_return_waiting = False
        self._presenter_timer = QTimer(self)
        self._presenter_timer.timeout.connect(self._presenter_tick)
        self._presenter_timer.start(5000)
        self.scheduler_window = None
        self._last_clock_minute = None
        self._duration_cache = {}
        self._duration_pending = set()
        self._duration_queue = queue.Queue()
        self._duration_stop = threading.Event()
        self._duration_bridge = _DurationProbeBridge(self)
        self._duration_bridge.duration_ready.connect(self._on_duration_probed)
        self._duration_refresh_timer = QTimer(self)
        self._duration_refresh_timer.setSingleShot(True)
        self._duration_refresh_timer.timeout.connect(self._refresh_playlist_schedule)
        self._duration_thread = threading.Thread(target=self._duration_worker_loop, daemon=True)
        self._duration_thread.start()

        self._silence_timer = QTimer(self)
        self._silence_timer.setSingleShot(True)
        self._silence_timer.timeout.connect(lambda: self._on_deck_track_finished(self.audio_engine.player_principal.deck_num))
        self._publicidad_runtime = None
        self._publicidad_fired = set()
        self._publicidad_cache = None
        self._publicidad_playing_deck = None
        self._publicidad_timer = QTimer(self)
        self._publicidad_timer.setInterval(250)
        self._publicidad_timer.timeout.connect(self._publicidad_tick)
        self._programme_deck = 1
        self._playing_row = -1
        self._playing_start_dt = None
        self._playing_duration_sec = 0.0
        self._consecutive_auto_failures = 0
        self._pending_scheduled_events = deque()
        self._event_lock = None
        self._hidden_event_playback = None
        self._blocked_events = deque()
        self._overlay_decks = []
        self._overlay_serial = 100
        self._shortcuts = []

        saved_playlist = ConfigManager.load(self.audio_engine)
        self._ddns_service = DdnsService()
        self._ddns_service.configure(self.audio_engine.system_settings.get('ddns_providers', []) or [])
        self._ddns_timer = QTimer(self)
        self._ddns_timer.timeout.connect(self._ddns_service.tick)
        self._ddns_timer.start(1000)
        clock_settings = self.audio_engine.system_settings.get("ntp")
        if isinstance(clock_settings, dict):
            if not native_clock.configure({**native_clock.DEFAULTS, **clock_settings}):
                logging.getLogger(__name__).warning("No se pudo aplicar la configuración del reloj NTP")
        self.audio_engine.remote_controller.configure_clock_chain(self.audio_engine.system_settings.get("clock_chain"))
        QTimer.singleShot(0, self._start_configured_remote_server)
        self.audio_engine.configure_vst()
        self._startup_marks.append(("Configuración y solicitud VST", time.perf_counter() - _STARTUP_T0))

        self.relay_live = False
        self.relay = PersistentURLStreamManager(self.audio_engine.master_bus, self.relay_state.emit)
        self.relay_state.connect(self._relay_changed)
        self.relay.tone_callback = self.dtmf_detected.emit
        self.dtmf_detected.connect(self._dtmf_break)
        self.relay.connection_callback = self.connection_tone_detected.emit
        self.connection_tone_detected.connect(self._announce_connection_tone)
        self._dtmf_events = deque()
        self._dtmf_active = False
        self._load_pisadores()
        self._create_menu_bar()
        self._setup_show_server()
        self._tone_input = []
        self._tone_messages = queue.Queue(maxsize=32)
        self._tone_timer = QTimer(self)
        self._tone_timer.timeout.connect(self._poll_tone_actions)
        self._tone_timer.start(100)
        QTimer.singleShot(1000, self._start_remote_services)
        self.update_result.connect(self._show_update_result)
        self.update_downloaded.connect(self._finish_update_download)
        self.podcast_ready.connect(self._finish_podcast_download)
        self._update_timer = QTimer(self)
        self._update_timer.timeout.connect(lambda: self._check_updates(False))
        self._configure_update_timer()
        QTimer.singleShot(4000, lambda: self._check_updates(False))

        central_widget = QWidget()
        main_layout = QVBoxLayout(central_widget)
        self._next_event_banner = QLabel()
        self._next_event_banner.setWordWrap(True)
        self._next_event_banner.setFocusPolicy(Qt.NoFocus)
        self._next_event_banner.setStyleSheet("QLabel { background: #ffe4a3; color: #382600; padding: 8px; font-weight: bold; }")
        self._next_event_banner.hide()
        main_layout.addWidget(self._next_event_banner)

        decks_layout = QHBoxLayout()

        # REPRODUCTOR PRINCIPAL (en formato de lista)
        group_principal = QGroupBox("Principal")
        group_principal.setAccessibleName("Principal")
        group_principal.setContextMenuPolicy(Qt.CustomContextMenu)
        group_principal.customContextMenuRequested.connect(self._show_deck_context_menu)
        l_p = QVBoxLayout(group_principal)
        self.deck_principal_list = DeckListWidget("Principal")
        self.deck_principal_list.activated_key.connect(self._play_principal_selection)
        self.relay_title_label = QLabel("")
        self.relay_title_label.setWordWrap(True)
        self.relay_title_label.setFocusPolicy(Qt.NoFocus)
        self.relay_title_label.setAccessibleName(" ")
        self.relay_title_label.setAccessibleDescription(" ")
        self.relay_title_label.setTextInteractionFlags(Qt.NoTextInteraction)
        self.relay_title_label.hide()
        l_p.addWidget(self.relay_title_label)
        self.relay_title_timer = QTimer(self)
        self.relay_title_timer.timeout.connect(self._refresh_relay_title)
        self.relay_title_timer.start(500)
        l_p.addWidget(self.deck_principal_list)

        h_ctrls1 = QHBoxLayout()
        btn_play1 = QPushButton("▶ Reproducir")
        btn_stop1 = QPushButton("⏹ Detener")
        btn_next1 = QPushButton("⏭ Siguiente")
        for b in (btn_play1, btn_stop1, btn_next1):
            b.setFocusPolicy(Qt.NoFocus)

        btn_play1.clicked.connect(self._play_principal_selection)
        btn_stop1.clicked.connect(lambda: self._stop_deck(1))
        btn_next1.clicked.connect(lambda: self._next_track_deck(1))
        h_ctrls1.addWidget(btn_play1)
        h_ctrls1.addWidget(btn_stop1)
        h_ctrls1.addWidget(btn_next1)
        l_p.addLayout(h_ctrls1)
        decks_layout.addWidget(group_principal)

        # REPRODUCTOR SINTONÍAS (en formato de lista)
        group_sintonias = QGroupBox("Sintonías")
        group_sintonias.setAccessibleName("Sintonías")
        l_s = QVBoxLayout(group_sintonias)
        self.deck_sintonias_list = DeckListWidget("Sintonías")
        self.deck_sintonias_list.activated_key.connect(lambda: self._play_sintonias(manual=True))
        l_s.addWidget(self.deck_sintonias_list)

        h_ctrls2 = QHBoxLayout()
        btn_load2 = QPushButton("Cargar...")
        btn_play2 = QPushButton("▶ Reproducir")
        btn_stop2 = QPushButton("⏹ Detener")
        for b in (btn_load2, btn_play2, btn_stop2):
            b.setFocusPolicy(Qt.NoFocus)

        self.current_sintonias_file = ""
        btn_load2.clicked.connect(self._load_sintonias_file)
        btn_play2.clicked.connect(lambda checked=False: self._play_sintonias(manual=True))
        btn_stop2.clicked.connect(self._stop_sintonias)
        h_ctrls2.addWidget(btn_load2)
        h_ctrls2.addWidget(btn_play2)
        h_ctrls2.addWidget(btn_stop2)
        l_s.addLayout(h_ctrls2)
        decks_layout.addWidget(group_sintonias)

        # REPRODUCTOR AUXILIAR (en formato de lista)
        group_auxiliar = QGroupBox("Auxiliar")
        group_auxiliar.setAccessibleName("Auxiliar")
        l_a = QVBoxLayout(group_auxiliar)
        self.deck_auxiliar_list = DeckListWidget("Auxiliar", group_auxiliar)
        self.deck_auxiliar_list.setObjectName("reproductorAuxiliar")
        self.deck_auxiliar_list.setAccessibleName("Auxiliar")
        self.deck_auxiliar_list.setAccessibleDescription("Lista independiente, sin cola")
        self.deck_auxiliar_list.activated_key.connect(self._play_auxiliar_selection)
        l_a.addWidget(self.deck_auxiliar_list)
        self.deck_auxiliar_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.deck_auxiliar_list.customContextMenuRequested.connect(self._auxiliar_menu)
        self.deck_auxiliar_list.setAccessibleName("Auxiliar")
        self.deck_auxiliar_list.deck_title = "Auxiliar"

        h_ctrls3 = QHBoxLayout()
        btn_play_aux = QPushButton("▶ Reproducir")
        btn_stop3 = QPushButton("⏹ Detener")
        for b in (btn_play_aux, btn_stop3):
            b.setFocusPolicy(Qt.NoFocus)

        btn_play_aux.clicked.connect(self._play_auxiliar_selection)
        btn_stop3.clicked.connect(self._stop_auxiliar)
        h_ctrls3.addWidget(btn_play_aux)
        h_ctrls3.addWidget(btn_stop3)
        l_a.addLayout(h_ctrls3)
        decks_layout.addWidget(group_auxiliar)

        main_layout.addLayout(decks_layout)

        self._input_mouse_buttons = []
        inputs_layout = QHBoxLayout()
        for kind, title, callback in (("mic", "Micrófonos", self._toggle_mic), ("line", "Líneas de entrada", self._toggle_line)):
            group = QGroupBox(title)
            controls = QHBoxLayout(group)
            for number in range(1, INPUT_COUNT + 1):
                button = QPushButton()
                button.setFocusPolicy(Qt.NoFocus)
                button.clicked.connect(lambda checked=False, n=number, cb=callback: cb(n))
                controls.addWidget(button)
                self._input_mouse_buttons.append((kind, number, button))
            inputs_layout.addWidget(group)
        main_layout.addLayout(inputs_layout)
        self._remote_monitor_bar = RemoteMonitorVisualBar(self._toggle_remote_monitor)
        main_layout.addWidget(self._remote_monitor_bar)
        cart = QGroupBox("Cartuchera de pisadores")
        cart_layout = QVBoxLayout(cart)
        page_row = QHBoxLayout()
        self._mouse_cart_page = QLabel()
        page_row.addWidget(self._mouse_cart_page)
        for n, key in enumerate("1234567890"):
            button = QPushButton(key)
            button.setFocusPolicy(Qt.NoFocus)
            button.setToolTip("Seleccionar página " + key)
            button.clicked.connect(lambda checked=False, index=n: self._select_pisador_page(index))
            page_row.addWidget(button)
        stop = QPushButton("Detener pisador")
        stop.setFocusPolicy(Qt.NoFocus)
        stop.clicked.connect(self._stop_pisador)
        page_row.addWidget(stop)
        edit_pisadores = QPushButton("Editar pisadores")
        edit_pisadores.setFocusPolicy(Qt.NoFocus)
        edit_pisadores.clicked.connect(self._manage_pisadores)
        page_row.addWidget(edit_pisadores)
        cart_layout.addLayout(page_row)
        self._mouse_cart_slots = []
        for row in range(2):
            slot_row = QHBoxLayout()
            for index in range(row * 5, row * 5 + 5):
                button = QPushButton()
                button.setFocusPolicy(Qt.NoFocus)
                button.setProperty("mousePisadorIndex", index)
                button.installEventFilter(self)
                slot_row.addWidget(button)
                self._mouse_cart_slots.append(button)
            cart_layout.addLayout(slot_row)
        main_layout.addWidget(cart)
        self._refresh_mouse_cart()
        event_group = QGroupBox("Planificador de eventos")
        event_controls = QHBoxLayout(event_group)
        for label, callback in (("Abrir planificador", self._toggle_scheduler), ("Reproducir eventos pendientes", lambda: self._run_first_pending(require_focus=False)), ("Desactivar planificador", self._toggle_scheduler_pause)):
            button = QPushButton(label)
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(callback)
            event_controls.addWidget(button)
            if label == "Desactivar planificador":
                self._mouse_scheduler_pause = button
        self._refresh_mouse_scheduler()
        main_layout.addWidget(event_group)
        self._refresh_input_mouse_buttons()
        self._input_mouse_timer = QTimer(self)
        self._input_mouse_timer.timeout.connect(self._refresh_input_mouse_buttons)
        self._input_mouse_timer.start(250)

        # Lista Principal
        group_playlist = QGroupBox("Principal")
        layout_playlist = QVBoxLayout(group_playlist)

        self.list_tracks = RadioPlaylistWidget()
        self.list_tracks.setAccessibleName("Principal")
        self.list_tracks.itemActivated.connect(lambda: self._play_manual_principal())
        self.list_tracks.setUpdatesEnabled(False)
        try:
            for item_text in saved_playlist:
                self.list_tracks.add_track_path(item_text)
        finally:
            self.list_tracks.setUpdatesEnabled(True)
        self._playlist_saved = tuple(self._get_playlist_items())
        layout_playlist.addWidget(self.list_tracks)

        pl_buttons = QHBoxLayout()
        self.btn_add = QPushButton("Añadir Pistas (Q)")
        self.btn_del = QPushButton("Quitar Pista (Shift+Q)")
        self.btn_clear = QPushButton("Vaciar Lista")
        self.btn_clear.hide()
        self.btn_time = QPushButton("Insertar Hora")

        for b in (self.btn_add, self.btn_del, self.btn_clear, self.btn_time):
            b.setFocusPolicy(Qt.NoFocus)

        self.btn_add.clicked.connect(self._menu_add_files)
        self.btn_del.clicked.connect(self._menu_remove_item)
        self.btn_clear.clicked.connect(self._menu_clear_list)
        self.btn_time.clicked.connect(self._menu_insert_time_announcement)

        pl_buttons.addWidget(self.btn_add)
        pl_buttons.addWidget(self.btn_del)
        pl_buttons.addWidget(self.btn_clear)
        pl_buttons.addWidget(self.btn_time)
        layout_playlist.addLayout(pl_buttons)

        # Botón único Grabar / Detener grabación (nombre accesible según el estado).
        self.btn_record = QPushButton("Grabar")
        self.btn_record.setObjectName("btn_record")
        self.btn_record.setFocusPolicy(Qt.NoFocus)  # visible para el ratón; no es parada de Tab (R y menú Herramientas)
        self.btn_record.setAccessibleName("Grabar")
        self.btn_record.setAccessibleDescription("Inicia o detiene la grabación local. Atajo: R")
        self.btn_record.clicked.connect(self._toggle_recording)
        main_layout.addWidget(self.btn_record)

        self._playlist_export_target = self.deck_principal_list
        QApplication.instance().focusChanged.connect(self._remember_playlist_export_target)
        self.btn_playlist_export = QPushButton('Exportar lista…')
        self.btn_playlist_export.setAccessibleName('Exportar lista')
        self.btn_playlist_export.setAccessibleDescription('Exporta el último reproductor seleccionado a TXT, PDF o Word. Atajo: Control, Mayúsculas y E.')
        self.btn_playlist_export.clicked.connect(self._playlist_export)
        main_layout.addWidget(self.btn_playlist_export)

        # La lista interna conserva los datos; solo se muestra el Principal navegable.
        group_playlist.hide()
        self.list_tracks.setFocusPolicy(Qt.NoFocus)
        self.list_tracks.setAccessibleName("Datos internos de Principal")
        main_layout.addWidget(group_playlist)

        # Tres reproductores y Exportar lista. Grabar no entra en el recorrido con Tab.
        self.setTabOrder(self.deck_principal_list, self.deck_sintonias_list)
        self.setTabOrder(self.deck_sintonias_list, self.deck_auxiliar_list)
        self.setTabOrder(self.deck_auxiliar_list, self.btn_playlist_export)
        self.setTabOrder(self.btn_playlist_export, self.deck_principal_list)

        self.setCentralWidget(central_widget)
        self._setup_global_actions()
        self._physical_output_mute_keys = PhysicalOutputMuteKeys(self)
        QApplication.instance().installEventFilter(self._physical_output_mute_keys)
        self._refresh_playlist_schedule()

        self._restore_playlist_session()
        self._playlist_session_timer = QTimer(self)
        self._playlist_session_timer.timeout.connect(self._save_playlist_session)
        self._playlist_session_timer.start(1000)

        self.clock_timer = QTimer(self)
        self.clock_timer.setInterval(50)
        self.clock_timer.setTimerType(Qt.PreciseTimer)
        self.clock_timer.timeout.connect(self._poll_programme_clock)
        self.clock_timer.start()

        # Enfocar el Reproductor Principal al iniciar y arrancar autoconexión
        QTimer.singleShot(80, self._focus_principal_list)
        self._startup_marks.append(("Interfaz y lista principal", time.perf_counter() - _STARTUP_T0))
        QTimer.singleShot(0, self._startup_services)

    def _playlist_session_state(self):
        decks = []
        for target in (self.deck_principal_list, self.deck_sintonias_list, self.deck_auxiliar_list):
            principal = target is self.deck_principal_list
            entries = self._playlist_entries(target)
            row = target.currentRow()
            if principal:
                # Las pistas insertadas por eventos no se guardan: tras reiniciar no deben reaparecer.
                skip = [i for i in range(self.list_tracks.count())
                        if self.list_tracks.item(i).data(self.EVENT_ENTRY_ROLE)]
                if skip:
                    entries = [e for i, e in enumerate(entries) if i not in skip]
                    row = max(0, row - sum(1 for i in skip if i < row)) if row >= 0 else row
                    if entries:
                        row = min(row, len(entries) - 1)
            decks.append({
                "entries": entries,
                "path": self._playlist_file if principal else getattr(target, "_playlist_path", None),
                "saved": list(self._playlist_saved if principal else getattr(target, "_saved_entries", ())),
                "row": row,
            })
        return {"version": 1, "decks": decks,
                "queue": [],  # La cola es temporal; no restaurar solicitudes antiguas.
                "sintonias_m3u": bool(getattr(self, "_sintonias_m3u", False)),
                "auxiliar_m3u": bool(getattr(self, "_auxiliar_m3u", False))}

    def _write_playlist_session(self, path, state):
        with open(path + ".tmp", "w", encoding="utf-8") as stream:
            stream.write(native_json.dumps(state))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(path + ".tmp", path)
        self._last_playlist_session = state

    def _save_playlist_session(self, sync=False):
        """Guarda la sesión. Con el temporizador (sync=False) la escritura y el fsync van en un hilo,
        para no bloquear la interfaz; al cerrar (sync=True) se escribe y se espera."""
        path = os.path.join(DATA_DIR, "playlist_session.json")
        try:
            if not sync and getattr(self, "_session_write_busy", False):
                return True
            state = self._playlist_session_state()
            if state == getattr(self, "_last_playlist_session", None):
                return True
            if sync:
                while getattr(self, "_session_write_busy", False):
                    time.sleep(0.01)
                self._write_playlist_session(path, state)
                return True
            self._session_write_busy = True

            def work():
                try:
                    self._write_playlist_session(path, state)
                except Exception:
                    logging.getLogger(__name__).exception("Error al guardar sesión de reproductores")
                finally:
                    self._session_write_busy = False
            threading.Thread(target=work, daemon=True, name="SessionSave").start()
            return True
        except Exception:
            logging.getLogger(__name__).exception("Error al guardar sesión de reproductores")
            return False

    def _restore_playlist_session(self):
        path = os.path.join(DATA_DIR, "playlist_session.json")
        try:
            with open(path, encoding="utf-8") as stream:
                state = native_json.loads(stream.read())
            decks = state["decks"]
            if state["version"] != 1 or len(decks) != 3:
                raise ValueError("Sesión de reproductores incompatible")
            for deck in decks:
                if not all(isinstance(deck.get(key), list) and all(isinstance(x, str) for x in deck[key]) for key in ("entries", "saved")):
                    raise ValueError("Lista de sesión inválida")
                if not isinstance(deck.get("row"), int) or (deck.get("path") is not None and not isinstance(deck["path"], str)):
                    raise ValueError("Posición o ruta inválida")
            if not isinstance(state.get("queue"), list) or not all(isinstance(x, str) or (isinstance(x, list) and len(x) == 2 and x[0] in (1, 2) and isinstance(x[1], str)) for x in state["queue"]):
                raise ValueError("Cola inválida")
            # Al arrancar no se anuncia nada ni se mueve el foco.
            self._restoring_session = True
            try:
                for target, deck in zip((self.deck_principal_list, self.deck_sintonias_list, self.deck_auxiliar_list), decks):
                    self._playlist_replace(deck["entries"], deck["path"], target)
                    if target is self.deck_principal_list:
                        self._playlist_saved = tuple(deck["saved"])
                        self.list_tracks.setCurrentRow(deck["row"])
                    else:
                        target._saved_entries = tuple(deck["saved"])
                    target.setCurrentRow(deck["row"])
            finally:
                self._restoring_session = False
            self._priority_queue = []
            self._sintonias_m3u = bool(state.get("sintonias_m3u"))
            self._auxiliar_m3u = bool(state.get("auxiliar_m3u"))
            self._last_playlist_session = self._playlist_session_state()
        except FileNotFoundError:
            pass
        except Exception:
            logging.getLogger(__name__).exception("Error al recuperar sesión de reproductores")

    def _startup_services(self):
        self._startup_marks.append(("Ventana mostrada", time.perf_counter() - _STARTUP_T0))
        integrated_server.auto_start_from_encoders(encoder_manager)
        self._startup_marks.append(("Servidor integrado", time.perf_counter() - _STARTUP_T0))
        QTimer.singleShot(500, encoder_manager.start_auto_connect)
        try:
            with open(os.path.join(DATA_DIR, "tiempos_arranque.txt"), "w", encoding="utf-8") as f:
                for name, elapsed in self._startup_marks:
                    f.write(f"{name}: {elapsed:.3f} s\n")
        except OSError:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            pass

    def _duration_worker_loop(self):
        while not self._duration_stop.is_set():
            try:
                file_path = self._duration_queue.get(timeout=0.25)
            except queue.Empty:
                continue
            if file_path is None:
                break
            try:
                dur = get_audio_duration_seconds(file_path)
            except Exception:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                dur = 0.0
            if not self._duration_stop.is_set():
                self._duration_bridge.duration_ready.emit(file_path, float(dur))

    def _on_duration_probed(self, file_path: str, dur: float):
        self._duration_cache[file_path] = dur
        self._duration_pending.discard(file_path)
        if not self._duration_refresh_timer.isActive():
            self._duration_refresh_timer.start({"low": 500, "balanced": 250, "high": 100, "aggressive": 100}[audio_config.performance_profile])

    def _get_cached_duration(self, file_path: str, sync: bool = True) -> float:
        if not file_path:
            return 0.0
        if file_path.startswith("[SRB-TONE:"):
            return get_audio_duration_seconds(file_path)
        if file_path.startswith("[SILENCIO: ") and file_path.endswith("]"):
            return float(file_path[11:-1])
        if file_path in self._duration_cache:
            return self._duration_cache[file_path]
        if file_path.startswith("[") or file_path.startswith(RANDOM_PREFIX) or os.path.isdir(file_path) or file_path.lower().endswith(".rot"):
            self._duration_cache[file_path] = 0.0
            return 0.0
        if sync:
            dur = get_audio_duration_seconds(file_path)
            self._duration_cache[file_path] = dur
            self._duration_pending.discard(file_path)
            return dur
        if file_path not in self._duration_pending:
            self._duration_pending.add(file_path)
            self._duration_queue.put(file_path)
        return 0.0

    def _refresh_playlist_schedule(self):
        count = self.list_tracks.count()
        if self._hidden_event_active():
            paths = self._get_playlist_items()
            visible = self.deck_principal_list
            if paths == [visible.item(i).data(Qt.UserRole) for i in range(visible.count())]:
                return
            # Las modificaciones explícitas de la lista siguen siendo visibles.
            visible.set_tracks([(path, self.list_tracks.item(i).text()) for i, path in enumerate(paths)])
            return
        if count == 0:
            self.deck_principal_list.set_tracks([])
            return

        now = native_clock.now()
        if (self.audio_engine.player_principal.is_playing
                and 0 <= self._playing_row < count
                and self._playing_start_dt is not None):
            anchor = self._playing_row
            t_cursor = self._playing_start_dt
        else:
            anchor = 0
            t_cursor = now.replace(second=0, microsecond=0)

        for offset in range(count):
            idx = (anchor + offset) % count
            item = self.list_tracks.item(idx)
            raw_path = self.list_tracks.get_item_path(item)
            playing = idx == self._playing_row and self.audio_engine.player_principal.is_playing
            # Una fila aleatoria en emision se repone al empezar a sonar: muestra la
            # siguiente seleccion precargada mientras suena la actual; la proxima pasada
            # por esa fila consume esa seleccion. Vale con cualquier numero de filas.
            repeating_random = playing and is_random_track_entry(raw_path)
            preload = self._preload_playlist_item(item, raw_path) if (not playing or repeating_random) and (offset <= 1 or idx == self.list_tracks.currentRow()) else None
            display_path = getattr(self, "_playing_resolved_path", None) if playing and not repeating_random else None
            display_path = display_path or preload or raw_path
            clean_name = format_track_display(display_path)
            is_rand = is_random_track_entry(raw_path)
            if raw_path.startswith("[ALEATORIA]"):
                folder = raw_path[len("[ALEATORIA]"):].split("?", 1)[0].strip()
                folder_name = os.path.basename(os.path.normpath(folder)) or os.path.splitdrive(folder)[0] or "Carpeta"
                clean_name = format_track_display(display_path) if display_path != raw_path else folder_name
            kind_label = "Pista aleatoria" if is_rand else "Pista"

            if offset == 0 and self.audio_engine.player_principal.is_playing and self._playing_duration_sec > 0:
                dur_sec = self._playing_duration_sec
            else:
                dur_sec = self._get_cached_duration(display_path, sync=False)

            dur_str = format_duration(dur_sec)
            play_time_str = t_cursor.strftime("%H:%M:%S")
            track_type = self.audio_engine.track_type(self.list_tracks.get_item_path(item))
            display = f"{clean_name} | {dur_str} | Hora: {play_time_str} | Tipo de pista: {track_type} | {kind_label}"
            if item.text() != display:
                item.setText(display)

            t_cursor = t_cursor + datetime.timedelta(seconds=dur_sec)
            if t_cursor < now:
                t_cursor = now

        entries = [(self.list_tracks.get_item_path(self.list_tracks.item(i)), self.list_tracks.item(i).text()) for i in range(count)]
        self.deck_principal_list.set_tracks(entries)

    def _seek_deck_from_key(self, deck_title, direction):
        """Ctrl+AvPág (+1) / Ctrl+RePág (-1): salto configurable (Opciones > Sistema, 5 s) en la pista que suena."""
        seconds = direction * seek_step_from(self.audio_engine.system_settings)
        decks = {"Principal": self.audio_engine.player_principal, "Sintonías": self.audio_engine.player_sintonias,
                 "Auxiliar": self.audio_engine.player_auxiliar}
        deck = decks.get(deck_title)
        if deck is None or not deck.seek_relative(seconds):
            accessibility.speak_player(f"{deck_title}: no hay pista sonando", interrupt=True)
            return
        pos = max(0.0, min(deck.position_seconds + seconds, deck.duration_seconds))
        accessibility.speak_player(f"{'Adelantar' if seconds > 0 else 'Retroceder'} {abs(int(seconds))} segundos, {format_duration(pos)}", interrupt=True)

    def _play_principal_selection(self):
        row = self.deck_principal_list.currentRow()
        if row >= 0:
            self.list_tracks.setCurrentRow(row)
        self._play_manual_principal()

    def _play_manual_principal(self):
        if not self.list_tracks.count():
            self._play_deck(1)
            return
        if self.relay_live or (self.relay.thread and self.relay.thread.is_alive() and not self.relay.stop_event.is_set()):
            self.relay.stop_stream()
            self.relay_live = False
            self.audio_engine.master_bus.clear_source("relay")
            if self._event_lock and self._event_lock[0] == "relay":
                self._event_lock = None
            self._dtmf_active = False
            self._dtmf_events.clear()
            self.relay.local_break.clear()
            self._relay_metadata_event = {}
            self._finish_event_recording("relay")
            accessibility.speak_player("Retransmisión detenida", interrupt=False)
        self._play_deck(1)

    def _set_deck_status(
        self,
        deck_num: int,
        track_or_status: str,
        state_label: str = "",
        duration_sec: float = 0.0,
        play_time_str: str = "",
        is_random: bool = False
    ):
        deck_map = {
            1: self.deck_principal_list,
            2: self.deck_sintonias_list,
            3: self.deck_auxiliar_list,
        }
        deck_widget = deck_map.get(deck_num)
        if deck_widget is not None:
            deck_widget.set_status(
                track_or_status=track_or_status,
                state_label=state_label,
                duration_sec=duration_sec,
                play_time_str=play_time_str,
                is_random=is_random,
            )

    def _get_playlist_items(self):
        return [
            self.list_tracks.get_item_path(self.list_tracks.item(i))
            for i in range(self.list_tracks.count())
        ]

    def _is_typing_in_input(self) -> bool:
        fw = QApplication.focusWidget()
        return isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QTimeEdit))

    def _run_if_main_active_and_not_typing(self, callback):
        if QApplication.activeModalWidget() is not None:
            return
        if not self.isActiveWindow():
            return
        if not self._is_typing_in_input():
            callback()

    def _show_deck_context_menu(self, pos):
        menu = QMenu(self)
        menu.addAction("Reproducir (P)", lambda: self._play_deck(1))
        menu.addAction("Detener (S)", lambda: self._stop_deck(1))
        menu.addAction("Siguiente Pista (N)", lambda: self._next_track_deck(1))
        menu.addSeparator()
        menu.addAction("Iniciar / Detener Grabación (R)", self._toggle_recording)
        menu.exec(self.sender().mapToGlobal(pos) if self.sender() else self.mapToGlobal(pos))

    def _play_focused_deck(self):
        fw = QApplication.focusWidget()
        if fw is self.deck_auxiliar_list:
            self._play_auxiliar_selection()
        elif fw is self.deck_sintonias_list:
            self._play_sintonias(manual=True)
        elif fw is self.deck_principal_list:
            self._play_principal_selection()
        else:
            self._play_deck(1)

    def _stop_focused_deck(self):
        if self.deck_auxiliar_list.hasFocus():
            self._stop_auxiliar()
            return
        self.relay.stop_stream()
        self.relay_live = False
        self._stop_sintonias()
        self._stop_auxiliar()
        self.audio_engine.player_hora.stop()
        self.audio_engine.player_toks.stop()
        self._stop_deck(1)

    def _toggle_stop_after_track(self):
        focus = QApplication.focusWidget()
        if focus not in (self.list_tracks, self.deck_principal_list, self.deck_sintonias_list):
            return
        number = 2 if focus is self.deck_sintonias_list else 1
        e = self.audio_engine
        deck = e.player_sintonias if number == 2 else e.player_principal
        if getattr(self, "_programme_deck", 1) != number or not deck.is_playing:
            accessibility.speak_player("No hay una pista en reproducción en este reproductor", interrupt=True)
            return
        target = (deck.deck_num, deck._play_token)
        if getattr(self, "_stop_after_track", None) == target:
            self._stop_after_track = None
            accessibility.speak_player("Parada automática cancelada", interrupt=True)
        else:
            self._stop_after_track = target
            accessibility.speak_player("Parada automática al finalizar la pista", interrupt=True)

    def _setup_global_actions(self):
        for index, key in enumerate("1234567890"):
            for prefix, callback in (("Ctrl+", self._select_pisador_page), ("", self._play_pisador)):
                shortcut = QShortcut(QKeySequence(prefix + key), self)
                shortcut.setContext(Qt.WindowShortcut)
                shortcut.setAutoRepeat(False)
                shortcut.activated.connect(lambda i=index, cb=callback: self._run_if_main_active_and_not_typing(lambda: cb(i)))
                self._shortcuts.append(shortcut)
        for i in range(1, INPUT_COUNT + 1):
            sc_m = QShortcut(QKeySequence(input_shortcut("mic", i)), self)
            sc_m.setContext(Qt.ApplicationShortcut)
            sc_m.activated.connect(lambda idx=i: self._toggle_mic(idx))
            self._shortcuts.append(sc_m)

            sc_l = QShortcut(QKeySequence(input_shortcut("line", i)), self)
            sc_l.setContext(Qt.ApplicationShortcut)
            sc_l.activated.connect(lambda idx=i: self._toggle_line(idx))
            self._shortcuts.append(sc_l)

        sc_f3 = QShortcut(QKeySequence("F3"), self)
        sc_f3.setContext(Qt.ApplicationShortcut)
        sc_f3.activated.connect(self._toggle_scheduler_pause)
        self._shortcuts.append(sc_f3)

        for key, callback in (("R", self._toggle_recording),
                              ("M", self._toggle_manual_ducking),
                              ("P", self._play_focused_deck),
                              ("Ctrl+Shift+P", lambda: self._run_first_pending(require_focus=False)),
                              ("Ctrl+Alt+P", lambda: self._run_first_pending(require_focus=False, only_publicidad=True)),
                              ("Shift+P", self._toggle_playlist_preview),
                              ("Shift+T", self._announce_current_track),
                              ("S", self._stop_focused_deck),
                              ("B", self._toggle_stop_after_track),
                              ("H", self._play_hour_background),
                              ("N", lambda: self._next_track_deck(1)),
                              ("Q", self._queue_marked),
                              ("Shift+Q", self._unqueue_marked),
                              ("Ctrl+C", lambda: self._playlist_clipboard("copy")),
                              ("Ctrl+X", lambda: self._playlist_clipboard("cut")),
                              ("Ctrl+V", lambda: self._playlist_clipboard("paste")),
                              ("Ctrl+J", self._announce_playlist_duration),
                              ("Ctrl+Delete", self._clear_focused_playlist),
                              ("Delete", self._delete_focused_track)):
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.WindowShortcut if key in ("Ctrl+C", "Ctrl+X", "Ctrl+V", "Ctrl+Delete", "Q", "Shift+Q") else Qt.ApplicationShortcut)
            if key in ("Q", "Shift+Q", "Ctrl+Alt+P"):
                sc.setAutoRepeat(False)
            sc.activated.connect(lambda cb=callback: self._run_if_main_active_and_not_typing(cb))
            self._shortcuts.append(sc)

    def _announce_playback_change(self, message, interrupt=True):
        if self.isMinimized() or not self.isVisible() or not self.isActiveWindow():
            return
        accessibility.speak_player(message, interrupt=interrupt)

    def _announce_current_track(self):
        e = self.audio_engine
        router = e.master_bus.remote_audio
        with router._lock:
            remote_names = [receiver.name for index, receiver in enumerate(router.receivers)
                            if receiver.enabled and not receiver.muted and not router._silent[index]
                            and (receiver.automatic_active or (receiver.manual_active and receiver.destinations))]
        if remote_names:
            message = "En emisión: " + ", ".join(remote_names)
        elif self.relay_live and not self.relay.stop_event.is_set():
            message = "Retransmisión en directo"
        elif self._silence_timer.isActive():
            message = "Silencio en emisión"
        else:
            decks = [(e.player_principal, "Principal"), (e.player_sintonias, "Sintonías"), (e.player_auxiliar, "Auxiliar")]
            active = [f"{name}: {format_track_display(deck.current_track)}" for deck,name in decks if deck.is_playing]
            message = "; ".join(active) or "No hay pistas en emisión"
        accessibility.speak_player(message, interrupt=True)

    def _preload_playlist_item(self, item, raw):
        if not (is_random_track_entry(raw) or raw.lower().endswith(".rot") or os.path.isdir(raw)):
            return None
        cached = item.data(Qt.UserRole + 20)
        if cached and cached[0] == raw and os.path.isfile(cached[1]):
            return cached[1]
        manager = self.audio_engine.rot_manager
        manager._load()
        indices = dict(manager.rot_indices)
        manager.suspend_persist = True
        try:
            path, _, error = self._resolve_playable_path(raw)
        finally:
            manager.suspend_persist = False
            manager.rot_indices.clear()
            manager.rot_indices.update(indices)
        if path and not error and (os.path.isfile(path) or virtual_spec(path) is not None):
            if raw.startswith(RANDOM_PREFIX) or os.path.isdir(raw):
                folder = raw[len(RANDOM_PREFIX):].split("?", 1)[0].strip() if raw.startswith(RANDOM_PREFIX) else raw
                previous = getattr(self, "_last_random_by_folder", {}).get(os.path.normcase(os.path.abspath(folder)))
                for _ in range(12):
                    if path != previous:
                        break
                    alternative = pick_random_audio_from_folder(folder)
                    if alternative:
                        path = alternative
            item.setData(Qt.UserRole + 20, [raw, path])
            return path
        return None

    def _consume_secondary_preload(self, item, raw):
        cached = item.data(Qt.UserRole + 20) if item is not None else None
        if cached and cached[0] == raw and (os.path.isfile(cached[1]) or virtual_spec(cached[1]) is not None):
            item.setData(Qt.UserRole + 20, None)
            if raw.lower().endswith(".rot"):
                self.audio_engine.rot_manager.get_next_track_from_rot(raw)
            return cached[1], True, ""
        return self._resolve_playable_path(raw)

    def _processor_preview_library(self):
        from native_mixer import _lib
        return _lib if getattr(_lib, "srb_mb_create", None) is not None else None

    def _processor_preview_store(self):
        from pathlib import Path
        return Path(DATA_DIR) / "procesor-preescucha.json"

    def _processor_master_enabled(self):
        return self.audio_engine.master_bus._processor_master_enabled()

    def _processor_set_master(self, enabled):
        self.audio_engine.master_bus._processor_set_master(enabled)

    def _procesor_live_update(self, settings):
        self.audio_engine.master_bus._procesor_live_update(settings)

    def _processor_ceiling_store(self):
        return self.audio_engine.master_bus._processor_ceiling_store()

    def _agc_store(self):
        return self.audio_engine.master_bus._agc_store()

    def _agc_save(self, settings):
        return self.audio_engine.master_bus._agc_save(settings)

    def _agc_live_update(self, settings):
        self.audio_engine.master_bus._agc_live_update(settings)

    def _toggle_playlist_preview(self):
        deck = self.audio_engine.player_preview
        if deck.is_playing:
            deck.stop()
            accessibility.speak_player("Preescucha detenida", interrupt=True)
            return
        focused = QApplication.focusWidget()
        target = next((w for w in (self.deck_principal_list, self.deck_sintonias_list, self.deck_auxiliar_list) if focused is w or (focused is not None and w.isAncestorOf(focused))), None)
        if target is self.deck_principal_list:
            row = target.currentRow()
            item = self.list_tracks.item(row) if row >= 0 else None
            path = self.list_tracks.get_item_path(item) if item else ""
        elif target is not None:
            item = target.currentItem()
            path = item.data(Qt.UserRole) if item else ""
        elif self.list_tracks.hasFocus():
            item = self.list_tracks.currentItem()
            path = self.list_tracks.get_item_path(item) if item else ""
        else:
            accessibility.speak_player("Seleccione una pista del reproductor activo", interrupt=True)
            return
        device = audio_config.preview_device_id
        occupied = {audio_config.output_device(name) for name in ("principal", "master2", "monitor", "monitor2")}
        if -1 in occupied:
            occupied.add(sd.default.device[1])
        if not audio_config.preview_enabled or device in occupied or device is None or device < 0:
            accessibility.speak_player("Configure un dispositivo independiente de preescucha", interrupt=True)
            return
        path = str(path or "").strip()
        if not path:
            accessibility.speak_player("Seleccione un archivo de audio para preescuchar", interrupt=True)
            return
        def _needs_pick(entry):
            return is_random_track_entry(entry) or os.path.isdir(entry) or entry.lower().endswith(".rot")

        # Con una fila aleatoria sonando, conserva la preescucha de la siguiente
        # fila si existe debajo. En la última, no saltar a una pista ajena.
        if item is not None and (target is None or target is self.deck_principal_list) \
                and self.audio_engine.player_principal.is_playing and _needs_pick(path):
            count = self.list_tracks.count()
            row_now = self.list_tracks.row(item)
            if 0 <= row_now < count - 1 and row_now == self._playing_row:
                item = self.list_tracks.item(row_now + 1)
                path = str(self.list_tracks.get_item_path(item) or "").strip()
        if not path:
            error = "No hay audio disponible para preescuchar"
        elif _needs_pick(path):
            cached = item.data(Qt.UserRole + 20) if item is not None else None
            if cached and cached[0] == path and os.path.isfile(cached[1]):
                path = cached[1]
            elif item is not None:
                path = self._preload_playlist_item(item, path)
            else:
                path = None
            error = "" if path else "No hay una pista preparada para preescuchar"
        else:
            path, _, error = self._resolve_playable_path(path)
        if error or not path:
            accessibility.speak_player(error or "No hay audio disponible para preescuchar", interrupt=True)
            return
        if not (os.path.isfile(path) or virtual_spec(path) is not None or path.lower().startswith(("http://", "https://", "ftp://", "ftps://"))):
            accessibility.speak_player("Seleccione un archivo de audio para preescuchar", interrupt=True)
            return
        options = {}
        factories = []
        if getattr(self, "_agc_preview_enabled", False):
            from agc import read_agc_settings, AgcProcessor
            try:
                agc_settings = self.audio_engine.master_bus._agc_live_settings or read_agc_settings(self._agc_store())
            except (OSError, ValueError):
                accessibility.speak_player("No se pudieron leer los ajustes del AGC", interrupt=True)
                return
            factories.append(lambda rate, conf=agc_settings: AgcProcessor(rate, conf))
        if getattr(self, "_processor_preview_enabled", False):
            from processor_preview import read_output_settings
            from processor_preview_engine import BlockProcessor
            library = self._processor_preview_library()
            try:
                settings = read_output_settings(self._processor_preview_store(), self._processor_ceiling_store())
            except (OSError, ValueError):
                accessibility.speak_player("No se pudieron leer los ajustes del Procesor", interrupt=True)
                settings = None  # a bad settings file must not block dry preview
            if settings is not None and library is not None:
                factories.append((lambda rate, conf=settings, lib=library: BlockProcessor(lib, rate, conf),
                                  self._processor_master_enabled))
        if factories:
            options["preview_processor"] = _compose_preview(factories)
        deck.play_track(path, device, audio_config.output_volumes["preview"], engine=None, use_dsp=False, send_to_broadcast=False,
                        on_error=lambda _error: accessibility.speak_player("No se pudo reproducir el archivo en preescucha", interrupt=True), **options)
        accessibility.speak_player("Preescucha: " + format_track_display(path), interrupt=True)

    def _run_first_pending(self, require_focus=True, *, only_publicidad=False, before_dispatch=None):
        self._check_pending_expiry()
        if require_focus and not (self.list_tracks.hasFocus() or self.deck_principal_list.hasFocus()):
            return
        if self._automatic_time_is_playing() or (only_publicidad and self._protected_hourly_in_progress()):
            accessibility.speak_player("Espere a que finalice la locución horaria", interrupt=True)
            return
        if only_publicidad:
            ev = self._take_explicit_publicidad()
            if ev is None:
                return
            if before_dispatch is not None:
                before_dispatch()
        else:
            queues = (self._pending_scheduled_events, self._dtmf_events)
            candidates = [(ev.get("_queued_at", float("inf")), i, ev) for i, q in enumerate(queues) for ev in q if not ev.get("disabled", False)]
            if not candidates:
                accessibility.speak_player("No hay eventos pendientes", interrupt=True)
                return
            _, index, ev = min(candidates, key=lambda item: (item[0], item[1]))
            queues[index].remove(ev)
        self._event_lock = None
        if self.relay_live and ("Reproducir Archivo" in ev.get("action", "") or ev.get("action") in ("Reproducir rotación (.rot)", "Emitir secuencia DTMF", "Insertar / Reproducir Locución Horaria")):
            self._dtmf_active = True
            if only_publicidad:
                self._publicidad_manual_relay_break = True
            self.relay.local_break.set()
            self.audio_engine.master_bus.clear_source("relay")
        # Explicit pending-event dispatch (keyboard or detected tone) overrides automatic waiting, not expiry.
        ev = dict(ev, _manual_dispatch=True)
        logging.getLogger("programme").warning("Ejecución explícita de pendiente: nombre=%s remoto=%s", ev.get("name"), self._automatic_remote_busy())
        if not self.relay_live and ev.get("kind") != "Superpuesto" and ("Reproducir Archivo" in ev.get("action", "") or "Locución Horaria" in ev.get("action", "") or ev.get("action") in ("Reproducir rotación (.rot)", "Emitir secuencia DTMF")):
            self._execute_immediate_event(ev)
        else:
            self._execute_scheduled_event(ev)
        label = "Reproduciendo publicidad pendiente: " if only_publicidad else "Ejecutando evento pendiente: "
        accessibility.speak_player(label + ev.get("name", ""), interrupt=True)

    def _toggle_manual_ducking(self):
        self.audio_engine.manual_ducking = not self.audio_engine.is_ducking_needed()
        self.audio_engine.master_bus.manual_ducking = self.audio_engine.manual_ducking
        accessibility.speak_player('Atenuador activado' if self.audio_engine.manual_ducking else 'Atenuador desactivado', interrupt=True)

    def _refresh_remote_monitor_buttons(self):
        self._remote_monitor_bar.set_active(self.audio_engine.master_bus.remote_monitor_slots)

    def _refresh_input_mouse_buttons(self):
        self._refresh_remote_monitor_buttons()
        for kind, number, button in self._input_mouse_buttons:
            streams = self.audio_engine.mic_streams if kind == "mic" else self.audio_engine.line_streams
            active = bool(streams[number].is_active)
            label = ("Micrófono" if kind == "mic" else "Línea") + f" {number}"
            caption = label + (" - Activo" if active else " - Inactivo")
            if button.text() != caption:
                button.setText(caption)
                button.setStyleSheet("QPushButton { background-color: #237a3b; color: white; }" if active else "")

    def _toggle_mic(self, mic_num):
        is_active = self.audio_engine.toggle_mic(mic_num)
        accessibility.speak_player(f"Micrófono {mic_num} {'activado' if is_active else 'desactivado'}", interrupt=True)

    def _toggle_line(self, line_num):
        is_active = self.audio_engine.toggle_line(line_num)
        accessibility.speak_player(f"Línea de entrada {line_num} {'activada' if is_active else 'desactivada'}", interrupt=True)

    def _toggle_recording(self):
        recorder = self.audio_engine.recorder
        if recorder.is_recording:
            self._event_recording_owned = False
            self._event_recording_owners = {}
            saved = recorder.stop_recording()
            accessibility.speak_player(f"Grabación local guardada: {os.path.basename(saved) if saved else ''}", interrupt=True)
        else:
            ok, _, fmt_info = recorder.start_recording()
            if ok:
                accessibility.speak_player(f"Grabación local iniciada: {fmt_info}", interrupt=True)
            else:
                accessibility.speak_player("Error al iniciar grabación local", interrupt=True)
        self._update_record_button()

    def _update_record_button(self):
        button = getattr(self, "btn_record", None)
        if button is None:
            return
        recording = bool(self.audio_engine.recorder.is_recording)
        text = "Detener grabación" if recording else "Grabar"
        if button.text() != text:
            button.setText(text)
            button.setAccessibleName(text)
        action = getattr(self, "act_record_menu", None)
        if action is not None:
            label = "Detener grabación (R)" if recording else "Iniciar grabación (R)"
            if action.text() != label:
                action.setText(label)

    def _ordinary_overlap_track(self, path):
        """Music and expressly configured jingles; adverts keep their own logic."""
        e = self.audio_engine
        if (not path or os.path.splitext(path)[1].lower() not in VALID_AUDIO_EXTENSIONS - {'.rot'}
                or not os.path.isfile(path)):
            return False
        kind = e.track_type(path)
        if kind == 'Música':
            return True
        rule = e.folder_rule(path) if kind == 'Indicativo' else None
        return bool(rule and rule.get('enabled', True))

    def _sintonias_return_overlap(self, source):
        queue = getattr(self, '_priority_queue', [])
        if (not queue or queue[0][0] != 1 or not self._ordinary_overlap_track(source)
                or not self._ordinary_overlap_track(queue[0][1])):
            return 0.0
        fades = self.audio_engine.fades_for(source)
        return max(0.0, float(fades.get('overlap', 0))) if fades.get('enabled') else 0.0

    def _queued_sintonias_to_principal(self, deck_num, token):
        e = self.audio_engine
        outgoing = e.player_sintonias
        if (deck_num != 2 or token is None or token != outgoing._play_token or not outgoing.is_playing
                or getattr(self, '_programme_deck', 1) != 2 or self.relay_live or self._event_lock
                or self._hidden_event_active() or self._protected_hourly_in_progress() or self._dtmf_active
                or self._pending_scheduled_events or self._automatic_remote_busy()):
            return False
        self._prune_priority_queue()
        queue = getattr(self, '_priority_queue', [])
        if not queue or queue[0][0] != 1:
            return False
        head = queue[0]
        raw = head[1]
        first = getattr(outgoing, 'first_submit_at', None)
        _, _, overlap = outgoing.fade_parameters
        overlap = min(overlap, outgoing.duration_seconds / 2)
        if (not isinstance(first, float) or overlap <= 0
                or not self._ordinary_overlap_track(raw) or not self._ordinary_overlap_track(outgoing.current_track)
                or self._event_due_soon(overlap+2) or self._hourly_due_soon(overlap+2)):
            return False
        before = [(deck, deck._play_token) for deck in e.principal_decks]
        self._principal_song_handoff_at = (raw, first + outgoing.duration_seconds - overlap)
        self._ordinary_sintonias_return = True
        self._crossfading = True
        try:
            self._play_deck(1, queued_path=raw)
        finally:
            self._crossfading = False
            self._ordinary_sintonias_return = False
            self._principal_song_handoff_at = None
        if any(deck._play_token != old for deck,old in before):
            if queue and queue[0] is head:
                queue.pop(0)
            self._refresh_queue_pcm()
            return True
        return False

    def _return_from_ordinary_event(self, deck_num, token):
        """Crossfade a scheduled music/jingle back to the playlist, not a voice bulletin."""
        e = self.audio_engine
        outgoing = e.player_principal
        state = (outgoing, token)
        if (token is None or getattr(self, '_ordinary_event_return', None) != state
                or self._hidden_event_playback != state or deck_num != outgoing.deck_num
                or not outgoing.is_playing or self._programme_deck != 1
                or self._event_lock or self.relay_live or self._dtmf_active or e.scheduler_paused
                or self._pending_scheduled_events or self._priority_queue or getattr(self, "_pause_return_due", None)
                or self._protected_hourly_in_progress() or self._automatic_remote_busy()
                or getattr(self, '_pause_return_token', None) is not None
                or self._event_m3u_remaining or self.list_tracks.count() < 1):
            return False
        first = getattr(outgoing, 'first_submit_at', None)
        overlap = min(outgoing.fade_parameters[2], outgoing.duration_seconds / 2)
        if (not isinstance(first, float) or overlap <= 0 or self._event_due_soon(overlap+2)
                or self._hourly_due_soon(overlap+2)):
            return False
        current = self._playing_row if self._playing_row >= 0 else self.list_tracks.currentRow()
        row = (current + 1) % self.list_tracks.count() if current >= 0 else 0
        item = self.list_tracks.item(row)
        raw = self.list_tracks.get_item_path(item)
        if item.data(self.EVENT_ENTRY_ROLE) or not self._ordinary_overlap_track(raw):
            return False
        deadline = first + outgoing.duration_seconds - overlap
        if any(d.is_playing for d in e.principal_decks if d is not outgoing):
            # Transition-ready comes before the audible deadline. The two decks
            # may still hold the previous song and the event. Don't cut either.
            if time.monotonic() <= deadline + .075:
                QTimer.singleShot(12, lambda: self._return_from_ordinary_event(deck_num, token))
            return False
        self._principal_song_handoff_at = (raw, deadline)
        self._crossfading = True
        try:
            self.list_tracks.setCurrentRow(row)
            self._play_deck(1, auto_advance=True)
        finally:
            self._crossfading = False
            self._principal_song_handoff_at = None
            # Preserve programme priority while the final samples of the event play.
            self._hidden_event_playback = state
        return e.player_principal is not outgoing

    def _transition_ready(self, deck_num, play_token=None):
        if play_token is not None and getattr(self, "_stop_after_track", None) == (deck_num, play_token):
            return
        if play_token is not None:
            engine = self.audio_engine
            deck = next((d for d in [*engine.principal_decks, engine.player_sintonias, engine.player_auxiliar] if d.deck_num == deck_num), None)
            if deck is None or deck._play_token != play_token:
                return
        runtime = getattr(self, "_publicidad_runtime", None)
        if (runtime is not None and play_token is not None and runtime.current is not None
                and runtime.current[0] == play_token and deck is getattr(self, "_publicidad_playing_deck", None)):
            if runtime.state.get("presenter_turn") is not None and not runtime.sequence and not runtime.actions:
                return  # Do not release the closing item at its fade marker.
            runtime.finished(play_token, native_clock.now())
            if runtime.state is not None or self._finish_publicidad_manual_relay_break():
                return
        if getattr(self, "_immediate_fade_active", False):
            return
        queued_return = getattr(self, '_queued_sintonias_to_principal', None)
        if deck_num == 2 and queued_return is not None and queued_return(deck_num, play_token):
            return
        e = self.audio_engine
        if (self._hidden_event_active() and getattr(self, "_event_m3u_remaining", None)
                and deck_num == e.player_principal.deck_num and e.player_principal.is_playing
                and not self.relay_live):
            take_break = getattr(self,'_promo_due_at_planner_m3u_boundary',None)
            if take_break is None or not take_break(e.player_principal,play_token):
                self._continue_event_m3u(crossfade=True)
            return
        return_from_event = getattr(self, '_return_from_ordinary_event', None)
        if return_from_event is not None and return_from_event(deck_num, play_token):
            return
        pending = getattr(self, "_pending_scheduled_events", ())
        if (pending and pending[0].get("m3u_principal") is True and
                _event_m3u_waits_for_end(pending[0])):
            # No overlap with the outgoing track for this opt-in event.
            return
        self._prune_priority_queue()
        hourly = getattr(self, "_time_fade_token", None) == (e.player_principal, e.player_principal._play_token)
        if hourly and getattr(self, "_protected_hourly_voice", None) == (e.player_principal, play_token):
            handoff = getattr(self, '_hourly_playlist_handoff', None)
            if handoff is not None:
                handoff(deck_num, play_token)
            return  # News and other events still wait for the entire hour voice.
        if (hourly and deck_num == e.player_principal.deck_num and e.player_principal.is_playing
                and not self._event_lock and not self.relay_live and not getattr(self, "_dtmf_active", False)
                and self._pending_scheduled_events and not e.scheduler_paused
                and not self._pending_scheduled_events[0].get("_podcast_wait")
                and self._pending_scheduled_events[0].get("action") != "Reproducir podcast (RSS)"
                and not self._pending_scheduled_events[0].get('_enlatado_show')
                and self._pending_scheduled_events[0].get("kind") != "Superpuesto"
                and e.time_fades.get("overlap", 0) > 0):
            # Tras la locución horaria con un evento en cola: el evento arranca en el
            # otro deck durante el solape, como una canción; si espera al final, el
            # arranque en frío del archivo deja un bache.
            next_ev = self._pending_scheduled_events.popleft()
            self._hidden_event_playback = None
            self._automatic_time_playback = None
            self._time_fade_token = None
            self._crossfading = True
            try:
                self._execute_scheduled_event(dict(next_ev, _crossfade_dispatch=True))
            finally:
                self._crossfading = False
            return
        pending = getattr(self, "_pending_scheduled_events", ())
        outgoing = e.player_principal
        first_submit = getattr(outgoing, 'first_submit_at', None)
        # Use the same effective settings as that playback. Folder rules can
        # enable fades when the global default is off or pick a shorter overlap.
        ordinary_event_bridge = (pending and deck_num == outgoing.deck_num
                                 and getattr(self, '_ordinary_overlap_track', lambda path: False)(
                                     getattr(outgoing, 'current_track', None))
                                 and pending[0].get('action') == 'Reproducir Archivo de Audio...'
                                 and pending[0].get('kind', 'Normal') == 'Normal'
                                 and not pending[0].get('_enlatado_show')
                                 and self._ordinary_overlap_track(pending[0].get('param')))
        overlap = (outgoing.fade_parameters[2] if ordinary_event_bridge else
                   float(e.fade_settings.get('overlap', 0)) if pending and e.fade_settings.get('enabled') else 0.)
        effective_overlap = min(overlap, outgoing.duration_seconds / 2) if ordinary_event_bridge else overlap
        if (play_token is not None and pending and not pending[0].get('_enlatado_show')
                and (pending[0].get("_wait_for_tracks") or []) == [(deck_num, play_token)]
                and self._pending_event_dispatch_blocker(ignore_wait=True) is None
                and not self._hourly_due_soon(effective_overlap + 2.0)
                and effective_overlap > 0):
            # Start the file on the other deck; its first audio cannot arrive
            # before the outgoing track's configured overlap window.
            next_ev = pending.popleft()
            handoff = {}
            if ordinary_event_bridge and isinstance(first_submit, float):
                handoff['_earliest_event_pcm_at'] = first_submit + outgoing.duration_seconds - effective_overlap
            self._crossfading = True
            try:
                self._execute_scheduled_event(dict(next_ev, _crossfade_dispatch=True, _finish_mono=time.monotonic(), **handoff))
            finally:
                self._crossfading = False
            return
        if hourly and deck_num == e.player_principal.deck_num and e.player_principal.is_playing and not self._event_lock and not self.relay_live and not self._pending_scheduled_events and (self.list_tracks.count() or self.deck_sintonias_list.count() or getattr(self, "_priority_queue", [])) and e.time_fades.get("overlap", 0) > 0:
            queue = getattr(self, "_priority_queue", [])
            if queue and queue[0][0] == 1 and getattr(self, "_programme_deck", 1) == 2:
                _, path = queue[0]
                # Only overlap playable audio; leave special actions for normal completion.
                resolved, _, error = self._resolve_playable_path(path)
                if error or not resolved or not (os.path.isfile(resolved) or resolved.lower().startswith(("http://", "https://", "ftp://"))):
                    return
                previous_deck = e.player_principal
                self._crossfading = True
                try:
                    self._play_deck(1, queued_path=path)
                    if e.player_principal is not previous_deck:
                        queue.pop(0)
                        self._hidden_event_playback = None
                        self._automatic_time_playback = None
                        self._time_fade_token = None
                finally:
                    self._crossfading = False
                return
            if getattr(self, "_programme_deck", 1) == 2 or (queue and queue[0][0] == 2):
                if getattr(self, "_programme_deck", 1) != 2:
                    _, path = queue[0]
                    self._hourly_sintonias_overlap = True
                    try:
                        if self._play_sintonias(queued_path=path):
                            queue.pop(0)
                            self._hidden_event_playback = None
                            self._automatic_time_playback = None
                            self._time_fade_token = None
                    finally:
                        self._hourly_sintonias_overlap = False
                    return
                if not queue and not self.deck_sintonias_list.count():
                    return
                self._hourly_sintonias_overlap = True
                try:
                    if self._advance_secondary_playlist(2):
                        self._hidden_event_playback = None
                        self._automatic_time_playback = None
                        self._time_fade_token = None
                finally:
                    self._hourly_sintonias_overlap = False
                return
            self._hidden_event_playback = None
            self._automatic_time_playback = None
            self._time_fade_token = None
            self._crossfading = True
            try:
                self._next_track_deck(1, auto_advance=True)
            finally:
                self._crossfading = False
            return
        if getattr(self, "_programme_deck", 1) != 1:
            return
        return_due = getattr(self, "_pause_return_due", None)
        if return_due and (len(return_due) > 2 or not getattr(self, "_priority_queue", [])):
            return  # La vuelta y la canción no se encadenan por solape.
        fades_now = getattr(self, "_current_track_fades", e.fade_settings)
        if self._hidden_event_active() or self._event_lock or deck_num != e.player_principal.deck_num or not e.player_principal.is_playing or self.relay_live or self._pending_scheduled_events or not fades_now["enabled"] or (self.list_tracks.count() < 2 and not getattr(self, "_priority_queue", [])):
            return
        if self._event_due_soon(float(fades_now.get("overlap", 0)) + 2.0) or self._hourly_due_soon(float(fades_now.get("overlap", 0)) + 2.0):
            # Un evento o la hora (toks/locución) están a punto de entrar: la
            # pista siguiente NO arranca; la actual termina su fundido y entra
            # primero el evento (Rubén, dic 2026: los eventos siempre antes que
            # la lista; la canción ni siquiera debe arrancar).
            return
        self._prune_priority_queue()
        queue = getattr(self, "_priority_queue", [])
        if queue:
            raw = queue[0][1]
        elif self.list_tracks.count() > 1:
            row = (self._playing_row + 1) % self.list_tracks.count()
            raw = self.list_tracks.get_item_path(self.list_tracks.item(row))
        else:
            return
        if not raw or (raw.startswith("[") and not raw.startswith(RANDOM_PREFIX) and raw != "[LOCUCIÓN HORARIA]") or os.path.basename(raw).startswith("SILENCIO_ZERO_"):
            return
        # Separate the outgoing fade from the incoming deadline. The file can
        # open early, but its first PCM waits for the configured overlap.
        outgoing = e.player_principal
        first_submit = getattr(outgoing, 'first_submit_at', None)
        overlap = min(outgoing.fade_parameters[2], outgoing.duration_seconds / 2) if isinstance(first_submit, float) else 0.
        ready_at = (first_submit + outgoing.duration_seconds - overlap
                    if isinstance(first_submit, float) and overlap > 0
                    and self._ordinary_overlap_track(outgoing.current_track)
                    and self._ordinary_overlap_track(raw) else None)
        if queue and queue[0][0] == 2:
            head = queue[0]
            if (ready_at is not None and not e.player_sintonias.is_playing and not self._automatic_remote_busy()
                    and not getattr(self, "_dtmf_active", False) and self._play_sintonias(queued_path=raw, handoff_pcm_at=ready_at)):
                if queue and queue[0] is head:
                    queue.pop(0)
                self._refresh_queue_pcm()
            return
        handoff = (raw, ready_at) if ready_at is not None else None
        self._principal_song_handoff_at = handoff
        self._crossfading = True
        try:
            self._next_track_deck(1, auto_advance=True)
        finally:
            self._crossfading = False
            self._principal_song_handoff_at = None

    def _manage_presenters(self):
        from presentador_ui import PresenterManagerDialog
        e = self.audio_engine
        rules = e.presenter_settings.setdefault("rules", [])
        def changed():
            try:
                ConfigManager.save(self.audio_engine, playlist_items=self._get_playlist_items())
            except Exception:
                logging.getLogger(__name__).exception("Presentador: no se pudo guardar la configuración")
                QMessageBox.warning(self, "Presentador automático", "No se pudo guardar la configuración.")
        PresenterManagerDialog(self, rules, changed, lambda text: accessibility.speak_player(text, interrupt=True),
                               on_exclusions=self._edit_presenter_exclusions).exec()

    def _edit_presenter_exclusions(self, parent):
        settings = self.audio_engine.presenter_settings
        current = settings.get("exclusions", {})
        dialog = ExclusionsDialog(parent,"Presentador automático",current,legacy_consumer=False)
        if dialog.exec() != QDialog.Accepted or dialog.result_config == current:
            return
        settings["exclusions"] = dialog.result_config
        if not ConfigManager.save(self.audio_engine,playlist_items=self._get_playlist_items()):
            if current:
                settings["exclusions"] = current
            else:
                settings.pop("exclusions",None)
            QMessageBox.warning(parent,"Presentador automático","No se pudieron guardar las exclusiones.")

    def _presenter_date_excluded(self, now):
        rules = self.audio_engine.presenter_settings.get("exclusions", {})
        return bool(rules and excluded(now,rules))

    def _presenter_shift_owner(self, rules, now):
        check = getattr(self, "_presenter_date_excluded", None)
        if check is not None and check(now):
            return None
        owner = presentador.presenter_shift_owner(rules, now, self._presenter_owner_key)
        key = owner[2] if owner is not None else None
        if key != self._presenter_owner_key:
            self._presenter_owner_key = key
            try:
                presentador.save_presenter_owner(self._presenter_owner_path, key)
            except OSError:
                logging.getLogger("programme").exception("Presentador: no se guardó el locutor del turno")
        return owner

    def _presenter_intro(self, track, deck, token):
        """Presentador automático al empezar una canción: presentación de la
        canción o, si toca, un mensaje interactivo. True si un locutor habla
        (entonces no corre AutoIntro)."""
        log = logging.getLogger("programme")
        e = self.audio_engine
        rules = e.presenter_settings.get("rules", [])
        if not rules:
            log.warning("Presentador: no hay locutores configurados (reglas vacías)")
            return False
        now = native_clock.now()
        weekday, minutes = now.weekday(), now.hour * 60 + now.minute
        state = self._presenter_state
        owner = self._presenter_shift_owner(rules, now)
        if owner is None:
            log.warning("Presentador: sin locutor de turno inequívoco")
            return False
        advertising = getattr(self, "_publicidad_runtime", None)
        if getattr(advertising, "state", None) is not None and presentador.exclude_advertising(owner[0], owner[1]):
            log.info("Presentador: no actúa durante el bloque de publicidad")
            return False
        active = [owner[0]]
        due = [r for r in active if presentador.song_interactive_due(
            r, state, slot=owner[1], weekday=weekday, minutes=minutes, consume=False)]
        picked = None
        music_match = presentador.matches_song_music_folders(track, owner[1])
        if music_match:
            picked = presentador.pick_song_presenter(active, track, weekday, minutes,
                state=state, single_voice=True, slot=owner[1])
        if picked is not None:
            rule, path = picked
            settings = presentador.effective_section(rule, "songs", owner[1])
            level = int(settings.get("level", 30))
            path, background = self._presenter_mix_bed(rule, "songs", path, now, slot=owner[1])
            self._presenter_pending = {"owner": (deck, token), "turn": owner[2], "path": path, "background": background, "level": level,
                                       "down_ms": settings.get("down_ms"), "up_ms": settings.get("up_ms")}
            log.info("Presentador %s: locución %s para %s (música al %d%%)", rule["name"], os.path.basename(path), os.path.basename(track), level)
            QTimer.singleShot(1000, self._start_presenter_voice)
            return True
        try:
            activas = presentador.active_rules(rules, weekday, minutes)
            if not activas:
                dias = "LMXJVSD"  # lunes=0 ... domingo=6
                def _franjas(r):
                    if not r.get("enabled", True):
                        return "desactivada"
                    fr = r.get("schedules", [])
                    if not fr:
                        return "0 franjas (sin franjas no actúa nunca)"
                    return ", ".join(f"[{''.join(dias[d] for d in sorted(i.get('days', [])) if 0 <= d <= 6)} {i.get('start')}-{i.get('end')}]" for i in fr)
                detalle = "; ".join(f"{r.get('name', '')!r}: {_franjas(r)}" for r in rules)
                log.warning("Presentador: ninguna regla activa en este horario (%d reglas) para %s a las %02d:%02d del día %d (%s)", len(rules), os.path.basename(track), now.hour, now.minute, weekday, detalle)
            elif not music_match:
                log.info("Presentador: canción fuera de sus carpetas de referencia")
            else:
                log.warning("Presentador: sin locución llamada igual que la canción %s en %s", os.path.basename(track),
                            "; ".join(f"{r.get('name', '')}: {r.get('songs', {}).get('own_folder', '')!r}, {r.get('songs', {}).get('folder', '')!r}" for r in activas))
        except Exception:
            log.exception("Presentador: error al registrar el motivo")
        for rule in due:
            clip = self._presenter_clip(rule, "interactive", now=now, turn=owner)
            if clip:
                clip["owner"] = (deck, token)
                clip["interactive_for"] = rule.get("name", "")
                self._presenter_pending = clip
                log.info("Presentador %s: mensaje interactivo %s (música al %d%%)", rule["name"], os.path.basename(clip["path"]), clip["level"])
                QTimer.singleShot(1000, self._start_presenter_voice)
                return True
        return False

    def _presenter_clip(self, rule, kind, *, now, turn):
        """Prepara el audio de un apartado: voz de su carpeta (al azar o en orden)
        y, si hay fondos musicales, la mezcla en un WAV temporal."""
        log = logging.getLogger("programme")
        section = presentador.effective_section(rule, kind, turn[1])
        state = self._presenter_state
        key = f"{rule.get('name', '')}:{kind}"
        voice = presentador.pick_rule_voice(rule, kind, state, key, now.weekday(), now.hour * 60 + now.minute, slot=turn[1])
        if not voice:
            log.warning("Presentador %s: %s sin audio en su carpeta", rule.get("name", ""), kind)
            return None
        path, bg = self._presenter_mix_bed(rule, kind, voice, now, slot=turn[1])
        return {"owner": None, "turn": turn[2], "path": path, "background": bg, "level": int(section.get("level", 30)),
                "down_ms": section.get("down_ms"), "up_ms": section.get("up_ms")}

    def _presenter_mix_bed(self, rule, kind, voice, now, *, slot):
        log = logging.getLogger("programme")
        path = voice
        bg = presentador.pick_rule_background(rule, kind, self._presenter_state,
            f"{rule.get('name', '')}:{kind}:fondo", now.weekday(), now.hour * 60 + now.minute, slot=slot)
        if bg:
            out = os.path.join(tempfile.gettempdir(), f"srb_presentador_{kind}.wav")
            try:
                if presentador.render_with_background(voice, bg, out):
                    path = out
                else:
                    log.warning("Presentador %s: no se pudo leer el fondo %s, suena la voz sola", rule.get("name", ""), os.path.basename(bg))
            except Exception:
                log.exception("Presentador: error al mezclar el fondo")
        return path, bg if path != voice else None

    def _presenter_tick(self):
        """Eventos por reloj del Presentador: intro de turno, aviso de pausa,
        vuelta de la pausa y despedida."""
        try:
            self._auto_pisadores_tick()
            rules = self.audio_engine.presenter_settings.get("rules", [])
            if not rules:
                return
            log = logging.getLogger("programme")
            now = native_clock.now()
            check = getattr(self, "_presenter_date_excluded", None)
            if check is not None and check(now):
                self._presenter_pause_plan = None
                self._presenter_pending = None
                self._presenter_shift_intro_due = None
                self._pause_return_due = None
                return
            owner = self._presenter_shift_owner(rules, now)
            if owner is not None:
                linked = presentador.pause_uses_advertising(owner[1])
                minute_plan = () if linked else presentador.pause_call_schedule(owner[0], owner[1])
                plan = (owner[2], minute_plan)
                if getattr(self, "_presenter_pause_plan", None) != plan:
                    self._presenter_pause_plan = plan
                    pauses = ", ".join(f":{minute:02d}" for minute, _ in minute_plan)
                    warnings = ", ".join(f":{warning:02d}" for _, warning in minute_plan)
                    if linked:
                        log.warning("Presentador %s: franja activa a las %s; aviso y vuelta por bloque de Publicidad",
                                    owner[0].get("name", ""), now.strftime("%H:%M:%S"))
                    else:
                        log.warning("Presentador %s: franja activa a las %s; pausas configuradas %s; avisos previstos cada hora %s",
                                    owner[0].get("name", ""), now.strftime("%H:%M:%S"), pauses, warnings)
            else:
                self._presenter_pause_plan = None
            for rule, kind in presentador.clock_events(rules, now, self._presenter_state, single_voice=True, owner=owner):
                label = {"shift_intro": "intro de turno", "pause_call": "aviso de pausa",
                         "pause_return": "vuelta de la pausa", "farewell": "despedida"}[kind]
                section = {"shift_intro": "shift_intro", "pause_call": "pause_call",
                           "pause_return": "pause_return", "farewell": "farewell"}[kind]
                if kind == "pause_return":
                    self._pause_return_due = (owner[2], now.replace(second=0, microsecond=0))
                    continue
                if kind == "shift_intro":
                    # El reloj de eventos decide primero, aunque este temporizador
                    # haya llegado antes. No preparar ni pisar otra locución aquí.
                    if owner is not None:
                        self._presenter_shift_intro_due = owner[2]
                    continue
                log.warning("Presentador %s: %s programada a las %s según la franja", rule["name"], label, now.strftime("%H:%M:%S"))
                advertising = getattr(self, "_publicidad_runtime", None)
                if (getattr(advertising, "state", None) is not None and owner is not None
                        and presentador.exclude_advertising(rule, owner[1])):
                    log.warning("Presentador %s: %s omitida durante publicidad", rule["name"], label)
                    continue
                if self.relay_live or self.audio_engine.player_intro.is_playing:
                    log.warning("Presentador %s: %s descartada, hay retransmisión en directo o ya habla otra locución", rule["name"], label)
                    continue
                clip = self._presenter_clip(rule, section, now=now, turn=owner)
                if clip:
                    clip["pause_clock_label"] = label
                    self._presenter_pending = clip
                    log.warning("Presentador %s: %s con %s (música al %d%%)", rule["name"], label, os.path.basename(clip["path"]), clip["level"])
                    self._start_presenter_voice()
        except Exception:
            logging.getLogger("programme").exception("Presentador: error en el reloj")

    def _presenter_m3u_music(self, path, owner):
        """Only the active locutor's reference music, never an unclassified event."""
        return (owner is not None and presentador.matches_song_music_folders(path, owner[1])
                and self.audio_engine.track_type(path) == "Música")

    def _dispatch_presenter_shift_intro(self):
        """Entregar la bienvenida de turno una sola vez y fuera de otros audios programados."""
        due = self._presenter_shift_intro_due
        if due is None:
            return
        engine = self.audio_engine
        now = native_clock.now()
        owner = self._presenter_shift_owner(engine.presenter_settings.get("rules", []), now)
        if owner is None or owner[2] != due:
            self._presenter_shift_intro_due = None
            return
        advertising = getattr(self, "_publicidad_runtime", None)
        hidden = self._hidden_event_active()
        own_m3u_music = False
        if hidden and getattr(self, "_event_m3u_principal_source", None):
            deck = engine.player_principal
            active = (deck, deck._play_token)
            lock = self._event_lock
            own_m3u_music = (getattr(self, "_hidden_event_playback", None) == active
                            and (not lock or lock[:2] == active)
                            and self._presenter_m3u_music(getattr(deck, "current_track", None), owner))
        if (self._protected_hourly_in_progress() or self._automatic_time_is_playing()
                or engine.player_hora.is_playing or engine.player_toks.is_playing
                or ((hidden or self._event_lock) and not own_m3u_music) or any(deck.is_playing for deck in self._overlay_decks)
                or self._dtmf_active or getattr(self, "_immediate_fade_active", False)
                or self.relay_live or self._automatic_remote_busy()
                or (advertising is not None and advertising.state is not None)
                or engine.player_intro.is_playing or self._presenter_pending is not None):
            return
        self._presenter_shift_intro_due = None
        rule = owner[0]
        clip = self._presenter_clip(rule, "shift_intro", now=now, turn=owner)
        if clip:
            self._presenter_pending = clip
            logging.getLogger("programme").warning("Presentador %s: intro de turno con %s (música al %d%%)",
                                                 rule["name"], os.path.basename(clip["path"]), clip["level"])
            self._start_presenter_voice()
            return engine.player_intro.is_playing

    def _pause_return_before_playlist(self):
        """Aplaza la vuelta de la pausa, sin usar ni reordenar la cola de eventos."""
        due = getattr(self, "_pause_return_due", None)
        if not due:
            return False
        e = self.audio_engine
        now = native_clock.now()
        turn = self._presenter_shift_owner(e.presenter_settings.get("rules", []), now)
        if (turn is None or turn[2] != due[0] or now < due[1] or (now - due[1]).total_seconds() >= 1800
                or (len(due) > 2 and not presentador.pause_uses_advertising(turn[1]))):
            self._pause_return_due = None
            self._pause_return_waiting = False
            return False
        if ((self._pending_scheduled_events and not e.scheduler_paused) or self._crossfading or self._programme_track_busy()
                or self._hidden_event_active() or self._automatic_time_is_playing()
                or getattr(self, "_remote_event_active", lambda: False)()
                or any(d.is_playing for d in self._overlay_decks)
                or e.player_intro.is_playing or (len(due) > 2 and (
                    self._protected_hourly_in_progress() or e.player_hora.is_playing or e.player_toks.is_playing
                    or self._dtmf_active or getattr(getattr(self, "_publicidad_runtime", None), "state", None) is not None))):
            self._pause_return_waiting = True
            return True
        self._pause_return_due = None
        self._pause_return_waiting = False
        clip = self._presenter_clip(turn[0], "pause_return", now=now, turn=turn)
        if not clip:
            return False
        self._presenter_pending = clip
        self._start_presenter_voice()
        if e.player_intro.is_playing:
            self._pause_return_token = e.player_intro._play_token
            self._pause_return_waiting = True
            return True
        return False

    def _presenter_m3u_pause_due(self, path):
        due = getattr(self, "_pause_return_due", None)
        if not due or getattr(self, "_presenter_music_resume", None) is not None:
            return False
        e = self.audio_engine
        now = native_clock.now()
        owner = self._presenter_shift_owner(e.presenter_settings.get("rules", []), now)
        return (owner is not None and owner[2] == due[0] and 0 <= (now - due[1]).total_seconds() < 1800
                and self._presenter_m3u_music(path, owner))

    def _hold_m3u_for_pause_return(self, continuation):
        e = self.audio_engine
        if (self.relay_live or self._automatic_remote_busy() or self._protected_hourly_in_progress()
                or e.player_hora.is_playing or e.player_toks.is_playing or self._dtmf_active
                or getattr(self, "_immediate_fade_active", False)
                or getattr(getattr(self, "_publicidad_runtime", None), "state", None) is not None):
            return False
        if not self._pause_return_before_playlist() or getattr(self, "_pause_return_token", None) is None:
            return False
        self._presenter_music_resume = (e.player_principal, e.player_principal._play_token, continuation)
        self._presenter_voice_drain_deadline = None
        return True

    def _resume_music_after_pause_return(self):
        pending = getattr(self, "_presenter_music_resume", None)
        if pending is None:
            return False
        e = self.audio_engine
        deck, token, resume = pending
        if deck is not e.player_principal or deck._play_token != token or self.relay_live:
            self._presenter_music_resume = None
            return False
        if (e.player_intro.is_playing or self._protected_hourly_in_progress() or self._automatic_time_is_playing()
                or e.player_hora.is_playing or e.player_toks.is_playing or self._automatic_remote_busy()
                or getattr(self, "_immediate_fade_active", False) or self._dtmf_active
                or getattr(getattr(self, "_publicidad_runtime", None), "state", None) is not None):
            return True
        deadline = getattr(self, "_presenter_voice_drain_deadline", None)
        now = time.monotonic()
        if deadline is None:
            # Producer EOF can arrive while the last voice PCM is still queued
            # for the mixer. Keep the programme lock and let those blocks drain.
            bus = e.master_bus
            rate = max(1, bus.sample_rate)
            frames = bus.source_buffer_frames(e.player_intro.source_id)
            wait = min(.5, frames / rate) + 2 * bus.block_size / rate
            self._presenter_voice_drain_deadline = now + wait
            def resume_drained():
                if getattr(self, "_presenter_music_resume", None) is not pending:
                    return
                remaining = self._presenter_voice_drain_deadline - time.monotonic()
                if remaining > 0:
                    QTimer.singleShot(max(1, math.ceil(remaining * 1000)), resume_drained)
                else:
                    self._resume_music_after_pause_return()
            QTimer.singleShot(max(1, math.ceil(wait * 1000)), resume_drained)
            return True
        if now < deadline:
            return True
        self._presenter_music_resume = None
        self._presenter_voice_drain_deadline = None
        self._pause_return_token = None
        self._pause_return_waiting = False
        resume()
        return True

    def _auto_pisadores_tick(self):
        """Pisadores automáticos: cada N minutos, dentro de las franjas del perfil,
        suena uno de su carpeta sobre la música que esté en el aire."""
        profiles = self.audio_engine.presenter_settings.get("pisadores", [])
        if not profiles:
            return
        log = logging.getLogger("programme")
        for profile in presentador.auto_pisadores_due(profiles, native_clock.now(), self._presenter_state, time.time()):
            e = self.audio_engine
            if self.relay_live or not e.player_principal.is_playing or self._pisador_deck.is_playing or e.player_intro.is_playing:
                log.warning("Pisador automático %s: descartado, no hay música en el aire o ya suena otra locución", profile["name"])
                continue
            path = presentador.pick_file(os.path.expanduser(os.path.expandvars(profile.get("folder", ""))), self._presenter_state,
                                         "pisador:" + profile["name"], profile.get("random", True))
            if not path:
                log.warning("Pisador automático %s: carpeta sin audios o no disponible", profile["name"])
                continue
            log.warning("Pisador automático %s: %s (música al %d%%)", profile["name"], os.path.basename(path), profile["music"])
            self._play_pisador_slot({"name": profile["name"], "path": path, "music": profile["music"], "volume": profile["volume"]})

    def _start_presenter_voice(self):
        e = self.audio_engine
        pending = getattr(self, "_presenter_pending", None)
        log = logging.getLogger("programme")
        if not pending:
            return
        owner = pending.get("owner")
        turn = self._presenter_shift_owner(e.presenter_settings.get("rules", []), native_clock.now())
        if turn is None or turn[2] != pending.get("turn"):
            self._presenter_pending = None
            return
        advertising = getattr(self, "_publicidad_runtime", None)
        if getattr(advertising, "state", None) is not None and presentador.exclude_advertising(turn[0], turn[1]):
            self._presenter_pending = None
            log.info("Presentador: locución pendiente omitida durante publicidad")
            return
        if self.relay_live or (owner is not None and not (owner == (e.player_principal, e.player_principal._play_token) and e.player_principal.is_playing)):
            log.warning("Presentador: descartada, la canción ya no es la actual o hay retransmisión en directo")
            return
        # Cada locución suena una sola vez: si el aviso de inicio de canción llega dos
        # veces (o el temporizador se repite) no se reinicia la voz encima de sí misma.
        self._presenter_pending = None
        if owner is not None:
            marker = (id(owner[0]), owner[1], pending["path"])
            if getattr(self, "_presenter_last_voice", None) == marker:
                log.warning("Presentador: locución repetida para la misma canción, descartada")
                return
            self._presenter_last_voice = marker
        bus = e.master_bus
        mix_alive = bool(getattr(bus, "_thread", None) and bus._thread.is_alive())
        log.warning("Presentador: reproduce %s por el reproductor de intros (música al %d%%, bucle de mezcla %s)",
                    pending["path"], pending["level"], "vivo" if mix_alive else "DETENIDO")
        clock_label = pending.get("pause_clock_label")
        start_mark = {} if clock_label is None else {
            "on_first_pcm": lambda token, at: log.warning("Presentador: %s empezó a sonar (primer audio)", clock_label)}
        prepared = pending.get("prepared_notice")
        if prepared is not None:
            start_mark["prepared_audio"] = lambda candidate: prepared[1] if candidate == prepared[0] else None
        bus.pisador_gain = pending["level"] / 100
        bus.pisador_ramp_ms = (pending.get("down_ms"), pending.get("up_ms"))
        bus.pisador_source = e.player_intro
        e.player_intro.play_track(pending["path"], -2, 100, engine=e, use_dsp=audio_config.emision_use_dsp, send_to_broadcast=True, config=audio_config,
                                  on_error=lambda error: log.error("Presentador (%s): %s", clock_label or "locución", error), **start_mark)
        self._presenter_voice_for_advertising = (e.player_intro._play_token,
                                                 presentador.exclude_advertising(turn[0], turn[1]))
        if prepared is not None:
            self._presenter_ad_notice_token = e.player_intro._play_token
        if "interactive_for" in pending:
            self._presenter_state["songs_since"][pending["interactive_for"]] = 0

    def _intro_on_music_started(self, deck, track, token):
        logging.getLogger("programme").warning("Canción empezada: %s (deck %s, token %s)", track, getattr(deck, "deck_num", "?"), token)
        for other in getattr(self.audio_engine, "principal_decks", []):
            if other is not deck and other.is_playing and getattr(other, "current_track", None) == track:
                logging.getLogger("programme").warning("Música duplicada: %s suena a la vez en deck %s y deck %s", track, getattr(other, "deck_num", "?"), getattr(deck, "deck_num", "?"))
        if deck is self.audio_engine.player_principal and deck._play_token == token and deck.is_playing and not self.relay_live:
            if (getattr(self, "_event_m3u_principal_source", None)
                    and getattr(self, "_presenter_shift_intro_due", None) is not None
                    and self._dispatch_presenter_shift_intro()):
                return
            if self._presenter_intro(track, deck, token):
                return
            self._schedule_intro(track, deck, token)
        else:
            logging.getLogger("programme").warning("AutoIntro: descartada, la pista ya no es la actual o hay retransmision en directo: %s", track)

    def _start_intro(self):
        e = self.audio_engine
        owner = getattr(self, "_intro_owner", None)
        if owner != (e.player_principal, e.player_principal._play_token) or not e.player_principal.is_playing or self.relay_live:
            logging.getLogger("programme").warning("AutoIntro: descartada al empezar, la pista cambio o hay retransmision en directo")
            return
        voice = e.player_intro
        flags = {}
        settings = getattr(self, "_intro_duck_settings", None)
        if settings is not None:
            gain = settings
            ramps = (audio_config.ducking_presenter_down_ms, audio_config.ducking_presenter_up_ms)
            token = voice._play_token + 1
            duck = e.master_bus.autointro_duck

            def started():
                if voice.is_playing and voice._play_token == token and e.player_principal is owner[0] and owner[0]._play_token == owner[1] and not self.relay_live:
                    duck.request = (voice, token, owner, gain, ramps)
            flags["on_started"] = started
        voice.play_track(self._intro_path, -2, 100, engine=e, use_dsp=audio_config.emision_use_dsp, send_to_broadcast=True, config=audio_config,
                         on_error=lambda error: logging.getLogger("programme").error("AutoIntro: %s", error), **flags)

    def _schedule_intro(self, track, deck, token):
        self._intro_timer.stop()
        self._intro_owner = None
        e = self.audio_engine
        e.player_intro.stop()
        cfg = e.intro_settings
        log = logging.getLogger("programme")
        if not cfg.get("enabled", False):
            log.warning("AutoIntro: descartada, AutoIntros desactivado")
            return
        if not os.path.isfile(track):
            log.warning("AutoIntro: pista local no encontrada: %s", track)
            return
        matches = []
        track_paths = {os.path.normcase(os.path.abspath(track)), os.path.normcase(os.path.realpath(track))}
        for rule in cfg.get("rules", [cfg]):
            music = rule.get("music", "")
            folder = rule.get("folder", "")
            if not rule.get("enabled", True) or not music:
                continue
            if "schedules" in rule:
                now_dt = native_clock.now()
                if not presentador.schedule_active(rule, now_dt.weekday(), now_dt.hour * 60 + now_dt.minute):
                    continue  # sin franjas o fuera de ellas: no actúa
            roots = {os.path.normcase(os.path.abspath(music)), os.path.normcase(os.path.realpath(music))}
            for root in roots:
                for track_path in track_paths:
                    try:
                        match = os.path.commonpath([root, track_path]) == root if rule.get("recursive", True) else os.path.dirname(track_path) == root
                        if match:
                            matches.append((len(root), rule))
                    except (ValueError, OSError):
                        continue
        if not matches:
            now_dt = native_clock.now()
            reasons = []
            for rule in cfg.get("rules", [cfg]):
                music = rule.get("music", "")
                if not rule.get("enabled", True):
                    reasons.append(f"{rule.get('name', '')!r}: desactivada")
                elif not music:
                    reasons.append(f"{rule.get('name', '')!r}: sin carpeta de música")
                elif "schedules" in rule and not presentador.schedule_active(rule, now_dt.weekday(), now_dt.hour * 60 + now_dt.minute):
                    reasons.append(f"{rule.get('name', '')!r}: fuera de horario ({len(rule.get('schedules', []))} franjas)")
                else:
                    reasons.append(f"{rule.get('name', '')!r}: su carpeta {music!r} no contiene la pista")
            log.warning("AutoIntro: ninguna regla activa coincide con %s (%s)", track, "; ".join(reasons) or "sin perfiles")
            return
        rule = max(matches, key=lambda item: item[0])[1]
        if random.random() * 100 >= float(rule.get("chance", 100)):
            log.warning("AutoIntro: descartada por probabilidad (%s%%) en %s", rule.get("chance", 100), track)
            return
        folder = rule.get("folder", "")
        if not os.path.isdir(folder):
            log.error("AutoIntro: carpeta de indicativos no disponible: %s", folder)
            return
        intro = pick_random_audio_from_folder(folder)
        if not intro:
            log.error("AutoIntro: no se encontró audio en %s", folder)
            return
        music_level = autointro_music_level(rule)
        log.warning("AutoIntro: regla elegida para %s, intro %s (música al %s%%, retardo %s s)", track, intro, music_level, rule.get("delay", 0))
        self._intro_owner = (deck, token)
        self._intro_path = intro
        self._intro_duck_settings = music_level / 100.0
        delay = max(0, int(float(rule.get("delay", 0)) * 1000))
        if delay == 0:
            self._start_intro()
        else:
            self._intro_timer.start(delay)

    def _pending_event_dispatch_blocker(self, ignore_wait=False):
        """None si el primer evento en cola puede lanzarse ya; si no, el motivo.

        La música de la lista y las sintonías NO retienen los eventos en cola:
        cuando la pista esperada termina, el evento se lanza aunque la lista ya
        haya pasado a otra pista (fundido). La locución horaria y los toks SÍ
        retienen el evento: son inevitables y suenan siempre; el evento sale
        justo después, pegado a su fin (Rubén, dic 2026). También retienen:
        otro evento sonando, relé, recepción remota automática, DTMF, un fundido
        inmediato, el bloqueo de eventos o el planificador en pausa."""
        if not self._pending_scheduled_events:
            return "sin eventos"
        if self.audio_engine.scheduler_paused:
            return "planificador pausado"
        if getattr(self, "_presenter_music_resume", None) is not None:
            return "vuelta del Presentador antes de retomar la música"
        first = self._pending_scheduled_events[0]
        if first.get("_podcast_wait"):
            return "podcast en preparación"
        if self._protected_hourly_in_progress():
            return "locución horaria prioritaria sonando o pendiente de toks"
        ad_state = getattr(getattr(self, "_publicidad_runtime", None), "state", None)
        if first.get("_informativo_due") and ad_state and ad_state.get("presenter_turn") is not None:
            return "cierre de Publicidad pendiente"
        if first.get('_enlatado_show') and ad_state is not None:
            return "cierre de Publicidad pendiente para el programa enlatado"
        # Superponer no desplaza el audio en curso; al salir de la cola
        # conserva exactamente su ruta de reproducción y su volumen.
        if first.get("kind") == "Superpuesto":
            return None
        if self._event_lock:
            return "bloqueo de eventos"
        if getattr(self, "_immediate_fade_active", False):
            return "fundido inmediato activo"
        wait = first.get("_wait_for_tracks")
        if wait and not ignore_wait:
            engine = self.audio_engine
            decks = {deck.deck_num: deck for deck in [*engine.principal_decks, engine.player_sintonias]}
            live = [pair for pair in wait
                    if (lambda deck: deck is not None and deck.is_playing and deck._play_token == pair[1])(decks.get(pair[0]))]
            if len(live) != len(wait):
                first["_wait_for_tracks"] = live
                logging.getLogger("programme").warning(
                    "Evento %s: se descarta la espera de pistas que ya no suenan; quedan %s",
                    first.get("name"), live)
            if live:
                return "esperando el fin de otra pista"
        if self._dtmf_active:
            return "dtmf en curso"
        if self.relay_live:
            return "retransmisión en curso"
        if any(r.automatic_active for r in self.audio_engine.master_bus.remote_audio.receivers):
            return "receptor remoto automático activo"
        time_state = getattr(self, "_automatic_time_playback", None)
        if time_state is not None:
            deck, token = time_state
            if deck.is_playing and deck._play_token == token:
                # La locución horaria y los toks son inevitables: suenan siempre
                # y el evento sale justo después, pegado a su fin (Rubén, dic 2026).
                return "locución horaria o toks sonando"
        state = getattr(self, "_hidden_event_playback", None)
        if state is not None:
            deck, token = state
            if deck.is_playing and deck._play_token == token:
                time_state = getattr(self, "_automatic_time_playback", None)
                if not (time_state is not None and time_state[0] is deck and time_state[1] == token):
                    return "otro evento sonando"
        return None

    def _on_deck_track_finished(self, deck_num, play_token=None):
        if deck_num == 6:
            if play_token is not None and play_token == getattr(self, "_pause_return_token", None):
                self._pause_return_token = None
                if getattr(self, "_presenter_music_resume", None) is None:
                    deck = self.audio_engine.player_principal
                    def advance_normal_playlist():
                        if self.audio_engine.scheduler_paused:
                            self._next_track_deck(1, auto_advance=True)
                        else:
                            self._resume_programme_if_idle()
                    self._presenter_music_resume = (deck, deck._play_token, advance_normal_playlist)
                    self._presenter_voice_drain_deadline = None
                self._resume_music_after_pause_return()
            return
        retiring = getattr(self, '_ordinary_event_return', None)
        if retiring is not None and retiring[0].deck_num == deck_num and retiring[1] == play_token:
            self._ordinary_event_return = None
            if retiring[0] is not self.audio_engine.player_principal and self._hidden_event_playback == retiring:
                self._hidden_event_playback = None
                if self.audio_engine.master_bus.scheduled_event_deck == retiring:
                    self.audio_engine.master_bus.scheduled_event_deck = None
        if play_token is not None:
            logging.getLogger("programme").warning("Fin de pista: deck=%s token=%s eventos_en_cola=%d", deck_num, play_token, len(self._pending_scheduled_events))
        if play_token is not None:
            for queue in (self._pending_scheduled_events, self._blocked_events, self._dtmf_events):
                for ev in queue:
                    if "_wait_for_tracks" in ev:
                        if (deck_num, play_token) in ev["_wait_for_tracks"]:
                            logging.getLogger("programme").warning("Evento %s: final natural deck=%s token=%s", ev.get("name"), deck_num, play_token)
                        ev["_wait_for_tracks"] = [pair for pair in ev["_wait_for_tracks"] if pair != (deck_num, play_token)]
        resume_tanda = getattr(self,'_on_planner_promo_track_finished',None)
        if resume_tanda is not None and resume_tanda(deck_num,play_token):
            return
        # Cualquier fin de pista da oportunidad a los eventos en cola (las mismas
        # condiciones del reintento del reloj): antes solo lo hacía el fin del deck
        # principal actual, y si una salida silenciosa lo saltaba, el reintento exige
        # que nada suene, así que con música seguida el evento esperaba hasta caducar.
        # Un Superpuesto no reemplaza la pista que terminó. Su despacho lo hace
        # el reloj y la ruta de fin de pista conserva la continuidad de la lista.
        if (self._pending_scheduled_events and (self._pending_scheduled_events[0].get("kind") != "Superpuesto"
                or getattr(self, "_protected_hourly_voice", None) == (self.audio_engine.player_principal, play_token))
                and self._pending_event_dispatch_blocker() is None):
            logging.getLogger("programme").warning("Fin de pista: se lanza el evento en cola (deck=%s token=%s eventos=%d)", deck_num, play_token, len(self._pending_scheduled_events))
            self._execute_scheduled_event(dict(self._pending_scheduled_events.popleft(), _queue_dispatch=True, _finish_mono=time.monotonic()))
            return
        if play_token is not None:
            engine = self.audio_engine
            deck = next((d for d in [*engine.principal_decks, engine.player_sintonias, engine.player_auxiliar] if d.deck_num == deck_num), None)
            if deck is None or deck._play_token != play_token:
                if self._pending_scheduled_events:
                    logging.getLogger("programme").warning("Fin de pista ignorado: deck=%s token=%s motivo=token cambiado o deck desconocido (eventos_en_cola=%d)", deck_num, play_token, len(self._pending_scheduled_events))
                return
        runtime = getattr(self, "_publicidad_runtime", None)
        if (runtime is not None and play_token is not None and runtime.current is not None
                and runtime.current[0] == play_token and deck is getattr(self, "_publicidad_playing_deck", None)):
            runtime.finished(play_token, native_clock.now())
            if runtime.state is not None or self._finish_publicidad_manual_relay_break():
                return
        if deck_num == 2 and getattr(self, "_programme_deck", 1) != 2:
            return
        if deck_num in (1, 2, 5) and any(r.automatic_active for r in self.audio_engine.master_bus.remote_audio.receivers):
            if self._pending_scheduled_events:
                logging.getLogger("programme").warning("Fin de pista ignorado: deck=%s token=%s motivo=receptor remoto automático activo (eventos_en_cola=%d)", deck_num, play_token, len(self._pending_scheduled_events))
            return
        if deck_num in (1, 2, 5) and getattr(self, "_immediate_fade_active", False):
            if self._pending_scheduled_events:
                logging.getLogger("programme").warning("Fin de pista ignorado: deck=%s token=%s motivo=fundido inmediato activo (eventos_en_cola=%d)", deck_num, play_token, len(self._pending_scheduled_events))
            return
        if play_token is not None and getattr(self, "_stop_after_track", None) == (deck_num, play_token):
            self._stop_after_track = None
            self._silence_timer.stop()
            self._intro_timer.stop()
            self.audio_engine.player_intro.stop()
            self._finish_event_recording("principal")
            self._hidden_event_playback = None
            getattr(self, "_secondary_playing_rows", {}).pop(2, None)
            self._set_deck_status(2 if deck_num == 2 else 1, "Detenido")
            accessibility.speak_player("Parada automática ejecutada", interrupt=False)
            return
        tok = getattr(self, "_deferred_hourly_announcement", None)
        if tok and tok[0].deck_num == deck_num and self._finish_deferred_hourly_announcement():
            if self._pending_scheduled_events:
                logging.getLogger("programme").warning("Fin de pista: deck=%s token=%s inicia la locución horaria diferida (eventos_en_cola=%d)", deck_num, play_token, len(self._pending_scheduled_events))
            return
        if deck_num in (1, 5):
            if deck_num != self.audio_engine.player_principal.deck_num:
                if self._pending_scheduled_events:
                    logging.getLogger("programme").warning("Fin de pista ignorado: deck=%s token=%s motivo=el deck principal actual es el %s (eventos_en_cola=%d)", deck_num, play_token, self.audio_engine.player_principal.deck_num, len(self._pending_scheduled_events))
                if (self.audio_engine.player_principal.is_playing
                        or any(d.is_playing for d in self.audio_engine.principal_decks)
                        or self.audio_engine.player_sintonias.is_playing
                        or self._silence_timer.isActive()):
                    return
                # El fin viene de un deck retirado, pero no suena nada: seguir
                # (eventos pendientes o avance) en vez de dejar el aire muerto.
                logging.getLogger("programme").warning("Fin de pista: el deck %s no es el principal pero el aire está libre: se continúa (eventos_en_cola=%d)", deck_num, len(self._pending_scheduled_events))
            if self.audio_engine.player_principal.is_playing:
                if self._pending_scheduled_events:
                    logging.getLogger("programme").warning("Fin de pista ignorado: deck=%s token=%s motivo=el deck principal sigue sonando (eventos_en_cola=%d)", deck_num, play_token, len(self._pending_scheduled_events))
                return
            interrupted_programme = bool(self._hidden_event_playback) or getattr(self, "_automatic_time_playback", None) is not None
            if getattr(self, "_programme_deck", 1) == 2 and not interrupted_programme:
                # A retired Principal deck must never advance Sintonías.
                if self._pending_scheduled_events:
                    logging.getLogger("programme").warning("Fin de pista ignorado: deck=%s token=%s motivo=programa en Sintonías (eventos_en_cola=%d)", deck_num, play_token, len(self._pending_scheduled_events))
                return
            if self._hidden_event_playback and getattr(self, "_event_m3u_remaining", None):
                if self._continue_event_m3u():
                    return
            self._finish_event_recording("principal")
            self._event_m3u_remaining = deque()
            self._event_m3u_principal_source = None
            self._hidden_event_playback = None
            if interrupted_programme:
                self.audio_engine.master_bus.scheduled_event_deck = None
            if self._check_event_lock():
                return
            if self._dtmf_active:
                self._dtmf_next()
                return
            if self.relay_live:
                if self._pending_scheduled_events:
                    logging.getLogger("programme").warning("Fin de pista ignorado: deck=%s token=%s motivo=retransmisión en curso (eventos_en_cola=%d)", deck_num, play_token, len(self._pending_scheduled_events))
                return
            if (self._pending_scheduled_events and not self.audio_engine.scheduler_paused
                    and self._pending_scheduled_events[0].get("kind") != "Superpuesto"):
                blocker = self._pending_event_dispatch_blocker()
                if blocker is not None:
                    # P. ej. suena la locución horaria o los toks: el evento espera
                    # a su fin y sale pegado (Rubén, dic 2026).
                    logging.getLogger("programme").warning("Fin de pista: evento en cola retenido: motivo=%s (eventos_en_cola=%d)", blocker, len(self._pending_scheduled_events))
                    return
                next_ev = self._pending_scheduled_events.popleft()
                self._execute_scheduled_event(dict(next_ev, _queue_dispatch=True, _finish_mono=time.monotonic()))
                return
            if getattr(self, "_programme_deck", 1) == 2:
                if not self.audio_engine.player_sintonias.is_playing:
                    self._advance_secondary_playlist(2)
            else:
                self._next_track_deck(1, auto_advance=True)
        elif deck_num == 2:
            if getattr(self, "_programme_deck", 1) != 2:
                return
            if self.audio_engine.player_sintonias.is_playing:
                return
            if self.audio_engine.player_principal.is_playing or self._silence_timer.isActive() or self._hidden_event_active() or self.relay_live:
                getattr(self, "_secondary_playing_rows", {}).pop(2, None)
                getattr(self, "_secondary_replaced_playing", set()).discard(2)
                self._set_deck_status(2, "Detenido")
                return
            if (not self._event_lock and self._pending_scheduled_events and not self.audio_engine.scheduler_paused
                    and self._pending_scheduled_events[0].get("kind") != "Superpuesto"):
                self._execute_scheduled_event(dict(self._pending_scheduled_events.popleft(), _queue_dispatch=True, _finish_mono=time.monotonic()))
                return
            if self._advance_secondary_playlist(2):
                return
            self._set_deck_status(2, "Detenido")
        elif deck_num == 3:
            getattr(self, "_secondary_playing_rows", {}).pop(3, None)
            getattr(self, "_secondary_replaced_playing", set()).discard(3)
            self._set_deck_status(3, "Detenido")

    def _resolve_playable_path(self, raw_entry: str, rot_position=0, rot_random=False):
        """Resuelve entradas especiales (RANDOM:, carpeta, .rot) a ruta de audio real y flag is_random."""
        track_text = raw_entry
        is_random = is_random_track_entry(raw_entry)

        try:
            if virtual_spec(track_text) is not None:
                return track_text, False, ""
        except (ValueError, KeyError, TypeError) as exc:
            return None, False, str(exc)

        if track_text.startswith(RANDOM_PREFIX):
            folder = track_text[len(RANDOM_PREFIX):].split("?", 1)[0].strip()
            resolved = pick_random_audio_from_folder(folder)
            if not resolved:
                return None, True, "La carpeta aleatoria no contiene archivos de audio válidos"
            return resolved, True, ""

        if os.path.isdir(track_text):
            resolved = pick_random_audio_from_folder(track_text)
            if not resolved:
                return None, True, "La carpeta aleatoria no contiene archivos de audio válidos"
            return resolved, True, ""

        if track_text.lower().endswith(".rot"):
            resolved = self.audio_engine.rot_manager.get_next_track_from_rot(track_text, rot_position, rot_random)
            if not resolved:
                return None, True, "Archivo de rotación vacío o inaccesible"
            if resolved.startswith(RANDOM_PREFIX):
                resolved = resolved[len(RANDOM_PREFIX):].split("?", 1)[0].strip()
            if os.path.isdir(resolved):
                resolved = pick_random_audio_from_folder(resolved)
                if not resolved:
                    return None, True, "La carpeta de la rotación no contiene archivos de audio válidos"
            return resolved, True, ""

        return track_text, is_random, ""

    def _play_deck(self, deck_num, auto_advance: bool = False, queued_path=None):
        if auto_advance and getattr(self, "_programme_deck", 1) != 1:
            return
        if auto_advance and any(r.automatic_active for r in self.audio_engine.master_bus.remote_audio.receivers):
            return
        if getattr(self, 'relay_live', False):
            return
        if not auto_advance:
            self._consecutive_auto_failures = 0

        count = self.list_tracks.count()
        if count == 0 and queued_path is None:
            accessibility.speak_player("La Lista Principal está vacía", interrupt=True)
            return

        if queued_path is None and self.list_tracks.currentRow() < 0:
            self.list_tracks.setCurrentRow(0)

        curr_row = self._playing_row if queued_path is not None else self.list_tracks.currentRow()
        selected = self.list_tracks.currentItem() if queued_path is None else None
        raw_entry = queued_path if queued_path is not None else (self.list_tracks.get_item_path(selected) if selected else "")

        def activate_principal():
            if self._programme_deck != 1:
                logging.getLogger("programme").warning("Cambio Sintonías -> Principal: %s", "cola" if queued_path is not None else "orden manual")
            self._programme_deck = 1
            if not auto_advance and not self._crossfading and (self._hidden_event_active() or self._remote_event_active()
                    or getattr(self,'_planner_m3u_suspended',None) is not None):
                self._cancel_manual_event_playback()
            self._finish_event_recording("principal")
            self._hidden_event_playback = None
            self._silence_timer.stop()
            # Cancel secondary continuation even if its completion signal is already queued.
            getattr(self, "_secondary_playing_rows", {}).pop(2, None)
            getattr(self, "_secondary_replaced_playing", set()).discard(2)
            if self.audio_engine.player_sintonias.is_playing and not getattr(self, "_ordinary_sintonias_return", False):
                # Traspaso Sintonías -> Principal con el fundido de la pista que sale.
                self._stop_decks_with_fade([self.audio_engine.player_sintonias], use_track_fades=True)
                self._set_deck_status(2, "Detenido")

        now = native_clock.now()
        play_time_str = now.strftime("%H:%M:%S")

        if raw_entry.startswith("[SILENCIO: ") and raw_entry.endswith("]"):
            activate_principal()
            self._intro_timer.stop()
            self.audio_engine.player_intro.stop()
            self._current_track_fades = self.audio_engine.fades_for(raw_entry)
            self.audio_engine.stop_principal()
            duration = int(raw_entry[11:-1])
            self._playing_row = curr_row
            self._playing_start_dt = now
            self._playing_duration_sec = duration
            self._set_deck_status(1, "Silencio", "En emisión", duration, play_time_str, False)
            self._silence_timer.start(duration * 1000)
            self._refresh_playlist_schedule()
            return

        if raw_entry == "[LOCUCIÓN HORARIA]":
            activate_principal()
            self._playing_row = curr_row
            self._playing_start_dt = now
            self._playing_duration_sec = 0.0
            self._set_deck_status(1, "Locución Horaria", "En emisión", 0.0, play_time_str, False)
            played = self._play_time_announcement_action(advance_playlist=True, from_playlist=True)
            if played:
                self._consecutive_auto_failures = 0
            self._refresh_playlist_schedule()
            return

        if raw_entry.startswith("[DTMF: ") and raw_entry.endswith("]"):
            activate_principal()
            key = raw_entry[7:-1]
            self._consecutive_auto_failures = 0
            self._playing_row = curr_row
            self._playing_start_dt = now
            self._playing_duration_sec = 0.5
            self._set_deck_status(1, f"Tono DTMF {key}", "En emisión", 0.5, play_time_str, False)
            self.audio_engine.dtmf.play_tone(
                key, -2, master_bus=self.audio_engine.master_bus
            )
            self._announce_playback_change(
                f"Tono DTMF {key}, duración 00:01, hora {play_time_str}, Pista, En emisión en Reproductor Principal",
                interrupt=True
            )
            self._refresh_playlist_schedule()
            QTimer.singleShot(500, lambda: self._on_deck_track_finished(1))
            return

        cached = selected.data(Qt.UserRole + 20) if selected else None
        used_preload = bool(cached and cached[0] == raw_entry and os.path.isfile(cached[1]))
        if used_preload:
            track_text, is_random, err_msg = cached[1], True, ""
            selected.setData(Qt.UserRole + 20, None)
            if raw_entry.lower().endswith(".rot"):
                self.audio_engine.rot_manager.get_next_track_from_rot(raw_entry)
        else:
            track_text, is_random, err_msg = self._resolve_playable_path(raw_entry)
        if not err_msg and track_text and (raw_entry.startswith(RANDOM_PREFIX) or os.path.isdir(raw_entry)):
            folder = raw_entry[len(RANDOM_PREFIX):].strip() if raw_entry.startswith(RANDOM_PREFIX) else raw_entry
            key = os.path.normcase(os.path.abspath(folder))
            history = getattr(self, "_last_random_by_folder", {})
            previous = history.get(key)
            if not used_preload and previous == track_text:
                for _ in range(12):
                    alternative = pick_random_audio_from_folder(folder)
                    if alternative and alternative != previous:
                        track_text = alternative
                        break
            history[key] = track_text
            self._last_random_by_folder = history
            if selected:
                selected.setData(Qt.UserRole + 20, None)
        if err_msg or not track_text:
            self._mark_event_entry_played(curr_row)
            accessibility.speak_player(err_msg or "Elemento de audio inválido", interrupt=True)
            self._handle_auto_track_failure(count, auto_advance)
            return

        if not (os.path.exists(track_text) or virtual_spec(track_text) is not None or track_text.lower().startswith(('http://', 'https://', 'ftp://'))):
            self._mark_event_entry_played(curr_row)
            accessibility.speak_player(f"Archivo no encontrado: {os.path.basename(track_text)}", interrupt=True)
            self._handle_auto_track_failure(count, auto_advance)
            return

        activate_principal()
        self._consecutive_auto_failures = 0
        filename = format_track_display(track_text)
        dur_sec = self._get_cached_duration(track_text, sync=True)
        dur_str = format_duration(dur_sec)
        kind_label = "Pista aleatoria" if is_random else "Pista"

        self._playing_row = curr_row
        _played = self.list_tracks.item(curr_row) if 0 <= curr_row < self.list_tracks.count() else None
        if _played is not None and _played.data(self.EVENT_ENTRY_ROLE):
            _played.setData(self.EVENT_PLAYED_ROLE, True)
        self._playing_start_dt = now
        self._playing_duration_sec = dur_sec

        self._set_deck_status(1, filename, "En emisión", dur_sec, play_time_str, is_random)
        self._announce_playback_change(
            f"{filename}, duración {dur_str}, hora {play_time_str}, {kind_label}, En emisión en Reproductor Principal",
            interrupt=True
        )

        e = self.audio_engine
        # Preserve the configured origin folder even when a random entry resolves to a nested file.
        origin_rule = e.folder_rule(raw_entry) if raw_entry.startswith(RANDOM_PREFIX) or os.path.isdir(raw_entry) else None
        fades = e.fades_for(track_text)
        if origin_rule is not None and e.folder_rule(track_text) is None:
            fades = {**e.fade_settings, **origin_rule}
        self._current_track_fades = dict(fades)
        self._current_fade_origin = raw_entry
        _playing_now = [d for d in e.principal_decks if d.is_playing]
        _free_deck = next((d for d in e.principal_decks if not d.is_playing), None)
        _fade_secs = float(e.fade_settings.get("out", 0)) if e.fade_settings.get("enabled") else 0.0
        if self._crossfading:
            e.player_principal = next(deck for deck in e.principal_decks if deck is not e.player_principal)
        elif _playing_now and _free_deck is not None and _fade_secs > 0 and len(_playing_now) == 1:
            # Cambio manual de pista (o salto) sobre una pista que suena: la
            # anterior baja con el fundido global de salida en el otro deck
            # en vez de cortarse en seco (Rubén, dic 2026).
            self._stop_decks_with_fade([*_playing_now])
            e.player_principal = _free_deck
        else:
            e.stop_principal()
        self._intro_timer.stop()
        e.player_intro.stop()
        e.master_bus.clear_source(e.player_intro.source_id)
        intro_deck = e.player_principal
        song_handoff = getattr(self, "_principal_song_handoff_at", None)
        handoff_audio = {"earliest_pcm_at": song_handoff[1]} if song_handoff and song_handoff[0] == track_text else {}
        preview_pcm = getattr(self, '_playlist_audio_prep', None)
        if preview_pcm is not None:
            handoff_audio['prepared_audio'] = preview_pcm.take
        self.audio_engine.player_principal.play_track(
            track_text,
            -2,
            audio_config.principal_volume,
            engine=self.audio_engine,
            use_dsp=audio_config.emision_use_dsp,
            send_to_broadcast=True,
            config=audio_config,
            on_started=lambda deck=intro_deck, path=track_text: self.intro_music_started.emit(deck, path, deck._play_token),
            fade_curve=fades.get("curve", e.fade_settings.get("curve", "linear")),
            fade_in=fades["in"] if fades["enabled"] else 0,
            fade_out=fades["out"] if fades["enabled"] else 0,
            overlap=fades["overlap"] if fades["enabled"] else 0,
            trim_silence=e.should_trim_silence(track_text),
            silence_db=e.fade_settings.get("silence_db", -50),
            **handoff_audio,
        )
        self._playing_resolved_path = track_text
        # Preload the likely next local file without consuming the queue.
        queue = getattr(self, '_priority_queue', [])
        if getattr(self, '_ordinary_sintonias_return', False) and queue and queue[0][1] == queued_path:
            queue = queue[1:]
        if queue:
            origin, queued_raw = queue[0]
            source_list = self.list_tracks if origin == 1 else self.deck_sintonias_list
            queued_item = next((source_list.item(i) for i in range(source_list.count()) if (self.list_tracks.get_item_path(source_list.item(i)) if origin == 1 else source_list.item(i).data(Qt.UserRole)) == queued_raw), None)
            next_path = (self._preload_playlist_item(queued_item, queued_raw) if queued_item is not None else None) or queued_raw
        elif self.list_tracks.count() and curr_row >= 0:
            next_item = self.list_tracks.item((curr_row + 1) % self.list_tracks.count())
            next_raw = self.list_tracks.get_item_path(next_item)
            next_path = self._preload_playlist_item(next_item, next_raw) or next_raw
        else:
            next_path = None
        if next_path and not self._offer_playlist_audio(next_path) and not next_path.lower().endswith('.rot'):
            threading.Thread(target=preload_audio_file, args=(next_path, {"low": 8, "balanced": 16, "high": 32, "aggressive": 32}[audio_config.performance_profile]), daemon=True).start()
        if e.track_type(track_text) == "Música":
            encoder_manager.update_music_metadata(os.path.splitext(os.path.basename(track_text))[0])
        self._refresh_playlist_schedule()

    def _offer_playlist_audio(self, path, *, allow_mp3=False, streaming=False):
        from scheduled_audio_prep import ScheduledAudioPrep, safe_local_audio
        if not safe_local_audio(path, allow_mp3=allow_mp3):
            return False
        cache = getattr(self, '_playlist_audio_prep', None)
        if cache is None:
            cache = self._playlist_audio_prep = ScheduledAudioPrep()
        cache.offer(path, allow_mp3=allow_mp3, streaming=streaming)
        return True

    def _hourly_playlist_handoff(self, deck_num, token):
        """Open the ordinary next song against the voice's existing timeline.

        The voice stays on its own deck, with its complete tail and configured
        envelope. Keep full priority over any waiting news or scheduled event.
        """
        from scheduled_audio_prep import safe_local_audio
        e = self.audio_engine
        voice = e.player_principal
        state = (voice, token)
        duration = voice.duration_seconds
        played_at = getattr(voice, 'first_submit_at', None)
        queue = getattr(self, '_priority_queue', [])
        if (voice.deck_num != deck_num or voice._play_token != token or not voice.is_playing
                or self._hidden_event_playback != state or played_at is None or duration <= 0
                or getattr(self, '_programme_deck', 1) != 1 or self._event_lock or self.relay_live
                or self._dtmf_active or self._automatic_remote_busy() or getattr(self, '_immediate_fade_active', False)
                or self._pending_scheduled_events or queue or self.list_tracks.count() == 0
                or getattr(self, '_pause_return_due', None) or getattr(self, '_pause_return_waiting', False)
                or getattr(self, '_presenter_music_resume', None) is not None
                or (getattr(self, '_stop_after_track', None) == (deck_num, token))
                or any(d is not voice and d.is_playing for d in e.principal_decks)):
            return False
        spare = next((d for d in e.principal_decks if d is not voice),None)
        if spare is None:
            return False
        overlap = max(0., min(float(e.time_fades.get('overlap', 0)),duration/2))
        if overlap <= 0 and getattr(e.master_bus,'_ndriver',None) is None:
            return False  # Do not approximate a zero crossover against a wall clock.
        if self._event_due_soon(overlap + 2) or self._hourly_due_soon(overlap + 2):
            return False
        current = self._playing_row if self._playing_row >= 0 else self.list_tracks.currentRow()
        row = (current+1) % self.list_tracks.count() if current >= 0 else 0
        item = self.list_tracks.item(row)
        raw = self.list_tracks.get_item_path(item)
        if (item.data(self.EVENT_ENTRY_ROLE) or not safe_local_audio(raw, allow_mp3=True)
                or not self._ordinary_overlap_track(raw) or e.track_type(raw) != "Música"):
            return False
        anchor = threading.Event()
        times = []
        period = e.master_bus.block_size / e.master_bus.sample_rate
        def tail_arrival(at, offset):
            arm = getattr(e.master_bus,'arm_local_ingress',None)
            if arm is not None and arm(voice.source_id,spare.source_id,offset):
                times.append(0.)  # The mixer, not the producer's clock, starts the samples.
            else:
                times.append(at - period / 2 if overlap > 0 else at + period)
            anchor.set()
        if not voice.schedule_tail_anchor(token, overlap, tail_arrival):
            return False
        def release_song():
            anchor.wait(.30)
            return times[0] if times else played_at + duration + period
        self._principal_song_handoff_at = (raw, release_song)
        self._crossfading = True
        self._hidden_event_playback = None
        self._automatic_time_playback = None
        try:
            self.list_tracks.setCurrentRow(row)
            self._play_deck(1, auto_advance=True)
        finally:
            self._crossfading = False
            self._principal_song_handoff_at = None
            self._automatic_time_playback = state
            self._hidden_event_playback = state
            if e.player_principal is not voice:
                self._ordinary_event_return = state
                e.master_bus.scheduled_event_deck = state
        return e.player_principal is not voice

    def _prepare_programme_return(self, *, stream_playlist=False):
        """Look at the next visible file; do not advance the row or the queue."""
        queue = getattr(self, '_priority_queue', [])
        if queue:
            self._offer_playlist_audio(queue[0][1], allow_mp3=True)
            return
        if getattr(self, '_programme_deck', 1) == 2:
            listing = self.deck_sintonias_list
            if listing.count():
                current = getattr(self, '_secondary_playing_rows', {}).get(2, -1)
                self._offer_playlist_audio(listing.item((current+1) % listing.count()).data(Qt.UserRole), allow_mp3=True)
            return
        count = self.list_tracks.count()
        if count:
            current = self._playing_row if self._playing_row >= 0 else self.list_tracks.currentRow()
            next_row = (current+1) % count if current >= 0 else 0
            self._offer_playlist_audio(self.list_tracks.get_item_path(self.list_tracks.item(next_row)), allow_mp3=True, streaming=stream_playlist)

    def _refresh_queue_pcm(self):
        deck = getattr(self, '_programme_deck', 1)
        queue = getattr(self, '_priority_queue', [])
        if self._hidden_event_active() or self.relay_live:
            return
        if deck == 2 and self.audio_engine.player_sintonias.is_playing:
            secondary = self.audio_engine.player_sintonias
            fade_in, fade_out, _ = secondary.fade_parameters
            secondary.fade_parameters = (fade_in, fade_out, self._sintonias_return_overlap(secondary.current_track))
        if queue:
            self._offer_playlist_audio(queue[0][1])
        elif deck == 1 and self.audio_engine.player_principal.is_playing and self.list_tracks.count() > 1 and self._playing_row >= 0:
            row = (self._playing_row + 1) % self.list_tracks.count()
            self._offer_playlist_audio(self.list_tracks.get_item_path(self.list_tracks.item(row)))
        elif deck == 2 and self.audio_engine.player_sintonias.is_playing and self.deck_sintonias_list.count() > 1:
            row = (getattr(self, '_secondary_playing_rows', {}).get(2, -1) + 1) % self.deck_sintonias_list.count()
            self._offer_playlist_audio(self.deck_sintonias_list.item(row).data(Qt.UserRole))

    def _handle_auto_track_failure(self, count: int, auto_advance: bool):
        if not auto_advance or count <= 1:
            self._consecutive_auto_failures = 0
            self._playing_row = -1
            self._playing_start_dt = None
            self._playing_duration_sec = 0.0
            self._set_deck_status(1, "Detenido")
            self._refresh_playlist_schedule()
            return
        self._consecutive_auto_failures += 1
        if self._consecutive_auto_failures < count:
            QTimer.singleShot(200, lambda: self._next_track_deck(1, auto_advance=True))
        else:
            self._consecutive_auto_failures = 0
            self._playing_row = -1
            self._playing_start_dt = None
            self._playing_duration_sec = 0.0
            self._set_deck_status(1, "Detenido")
            self._refresh_playlist_schedule()
            accessibility.speak_player("No se pudieron reproducir las pistas de la Lista Principal", interrupt=True)

    def _remote_event_active(self):
        return (any(r.automatic_active for r in self.audio_engine.master_bus.remote_audio.receivers)
                or any(k[0] >= 0 for k in getattr(self, "_remote_event_tones", {})))

    def _cancel_remote_event_playback(self):
        self.audio_engine.master_bus.remote_previous_transition = None
        self._remote_event_generation = getattr(self, "_remote_event_generation", 0) + 1
        for index in range(10):
            self._clear_event_tones(index)
            self._set_automatic_remote(index, False, resume=False)
        self._remote_resume_programme = False

    def _cancel_manual_event_playback(self):
        self._planner_m3u_owner = None
        self._planner_m3u_promo = None
        self._planner_m3u_suspended = None
        self._promo_playout_sources = {}
        self._presenter_music_resume = None
        self._cancel_remote_event_playback()
        self._hidden_event_playback = None
        self.audio_engine.master_bus.scheduled_event_deck = None
        self._event_m3u_remaining = deque()
        self._event_lock = None
        self._dtmf_active = False
        self._dtmf_events.clear()
        self.relay.local_break.clear()
        self._finish_event_recording("principal")
        self.audio_engine.stop_principal()

    def _stop_overlay_decks_for_immediate(self):
        """El inmediato de audio corta todo, también los Superpuestos que suenan
        (Rubén, 10-12-2026). Fuera de este corte los Superpuestos no cambian."""
        for deck in list(self._overlay_decks):
            self._finish_event_recording(id(deck))
            deck.stop()
            self.audio_engine.master_bus.clear_source(deck.source_id)
        self._overlay_decks.clear()

    def _stop_deck(self, deck_num):
        self._pause_return_due = None
        self._pause_return_token = None
        self._pause_return_waiting = False
        self._cancel_manual_event_playback()
        self._finish_event_recording("principal")
        for deck in self._overlay_decks:
            self._finish_event_recording(id(deck))
        self._hidden_event_playback = None
        self._intro_timer.stop()
        self._silence_timer.stop()
        self._consecutive_auto_failures = 0
        self._event_lock = None
        self._blocked_events.clear()
        self._pending_scheduled_events.clear()
        for deck in self._overlay_decks:
            deck.stop()
            self.audio_engine.master_bus.clear_source(deck.source_id)
        self._overlay_decks.clear()
        _stop_fades = self.audio_engine.fade_settings
        _stop_seconds = float(_stop_fades.get("out", 0)) if _stop_fades.get("enabled") and _stop_fades.get("fade_on_stop") else 0.0
        _stop_playing = [d for d in [*self.audio_engine.principal_decks, self.audio_engine.player_intro] if d.is_playing]
        if _stop_seconds > 0 and _stop_playing:
            # Fundido al parar a mano (casilla de Fundidos): baja con el fundido
            # de salida global en vez de cortar en seco (Rubén, dic 2026).
            self._fade_out_decks_then(_stop_seconds, self.audio_engine.stop_principal, decks=_stop_playing, curve=_stop_fades.get("curve", "linear"))
        else:
            self.audio_engine.stop_principal()
        self._playing_row = -1
        self._drop_played_event_entry(self.list_tracks.count(), self.list_tracks.currentRow())
        self._playing_start_dt = None
        self._playing_duration_sec = 0.0
        self._set_deck_status(1, "Detenido")
        self._refresh_playlist_schedule()
        accessibility.speak_player("Detenido - Reproductor Principal", interrupt=True)

    def _mark_event_entry_played(self, row):
        """Una entrada de evento que no se puede reproducir tambien cuenta como usada: se quita en el
        siguiente avance y no se reintenta en cada vuelta de la lista."""
        item = self.list_tracks.item(row) if 0 <= row < self.list_tracks.count() else None
        if item is not None and item.data(self.EVENT_ENTRY_ROLE):
            item.setData(self.EVENT_PLAYED_ROLE, True)

    EVENT_ENTRY_ROLE = Qt.UserRole + 31
    EVENT_PLAYED_ROLE = Qt.UserRole + 32

    def _drop_played_event_entry(self, count, curr_row):
        """Las pistas que inserta un evento ("Insertar pista aleatoria" / rotacion) no son de la lista:
        suenan una vez y se quitan (al terminar, al saltar, al parar). Antes se quedaban y, al dar la
        vuelta la lista, el informativo volvia a sonar fuera de hora y se acumulaba una por hora.
        Devuelve (total, fila actual) ya ajustados."""
        lw = self.list_tracks
        remove = []
        for i in range(count):
            item = lw.item(i)
            if item is None or not item.data(self.EVENT_ENTRY_ROLE):
                continue
            if i == self._playing_row or item.data(self.EVENT_PLAYED_ROLE):
                remove.append(i)
        if not remove:
            return count, curr_row
        cur_removed = curr_row in remove
        kept_before = curr_row - sum(1 for i in remove if i < curr_row)
        for i in reversed(remove):
            lw.takeItem(i)
        count -= len(remove)
        if self._playing_row in remove:
            self._playing_row = -1
        elif self._playing_row > 0:
            self._playing_row -= sum(1 for i in remove if i < self._playing_row)
        if count <= 0:
            return 0, -1
        curr_row = (kept_before - 1) % count if cur_removed else kept_before
        lw.setCurrentRow(curr_row)
        return count, curr_row

    def _next_track_deck(self, deck_num, auto_advance: bool = False):
        if auto_advance and getattr(self, "_programme_deck", 1) != 1:
            return
        if auto_advance and any(r.automatic_active for r in self.audio_engine.master_bus.remote_audio.receivers):
            return
        if not auto_advance and (self._hidden_event_active() or self._remote_event_active()):
            self._cancel_manual_event_playback()
        if auto_advance and getattr(self, "_pause_return_token", None) is not None:
            if self.audio_engine.player_intro.is_playing:
                return
            self._pause_return_token = None
        # No consumir la cola mientras una retransmisión impide reproducir Principal.
        if self.relay_live or self._hidden_event_active() or self._automatic_time_is_playing():
            return
        if auto_advance and deck_num == 1:
            if self._event_lock or self._dtmf_active:
                if self._pending_scheduled_events:
                    logging.getLogger("programme").warning("Avance detenido con eventos en cola (%d): motivo=bloqueo=%s dtmf=%s", len(self._pending_scheduled_events), bool(self._event_lock), self._dtmf_active)
                return
            if (self._pending_scheduled_events and not self.audio_engine.scheduler_paused
                    and self._pending_scheduled_events[0].get("kind") != "Superpuesto"):
                if not self._programme_track_busy():
                    self._execute_scheduled_event(self._pending_scheduled_events.popleft())
                else:
                    logging.getLogger("programme").warning("Avance detenido con eventos en cola (%d): motivo=programa ocupado", len(self._pending_scheduled_events))
                return
        self._prune_priority_queue()
        count = self.list_tracks.count()
        if count == 0 and not getattr(self, "_priority_queue", []):
            return
        curr_row = self._playing_row if self._playing_row >= 0 else self.list_tracks.currentRow()
        count, curr_row = self._drop_played_event_entry(count, curr_row)
        if count == 0 and not getattr(self, "_priority_queue", []):
            return
        queue = getattr(self, "_priority_queue", [])
        return_due = getattr(self, "_pause_return_due", None)
        if auto_advance and queue and return_due and len(return_due) > 2 and self._pause_return_before_playlist():
            return
        while queue and queue[0][0] not in (1, 2):
            queue.pop(0)
        if queue:
            origin, path = queue.pop(0)
            logging.getLogger("programme").warning("Cola consumida por Principal: origen=%s, restantes=%s, fundido=%s", origin, len(queue), getattr(self, "_crossfading", False))
            if origin == 2:
                if not self._play_sintonias(queued_path=path):
                    self._next_track_deck(deck_num, auto_advance=auto_advance)
            else:
                row = next((i for i in range(count) if self.list_tracks.get_item_path(self.list_tracks.item(i)) == path), -1)
                if row >= 0:
                    self.list_tracks.setCurrentRow(row)
                    self._play_deck(1, auto_advance=auto_advance)
                else:
                    self._play_deck(1, auto_advance=auto_advance, queued_path=path)
            return
        if not count:
            return
        if auto_advance and getattr(self, "_pause_return_due", None) and self._pause_return_before_playlist():
            return
        self._pause_return_waiting = False
        next_row = (curr_row + 1) % count if curr_row >= 0 else 0
        self.list_tracks.setCurrentRow(next_row)
        # Normal playlist wrap is always Principal, independent of UI focus.
        self._play_deck(1, auto_advance=auto_advance)

    def _restore_m3u_tone(self, spec):
        entry = "[SRB-TONE:"+json.dumps(spec, ensure_ascii=True, separators=(",",":"))+"]"
        virtual_spec(entry)
        return entry

    def _clean_playlist_entry(self, entry):
        if entry.lower().startswith("randomdir://"):
            return RANDOM_PREFIX + entry[len("randomdir://"):].split("?", 1)[0].strip()
        if entry.upper().startswith("[ALEATORIA]"):
            return RANDOM_PREFIX + entry[len("[ALEATORIA]"):].split("?", 1)[0].strip()
        if entry.startswith(RANDOM_PREFIX):
            return RANDOM_PREFIX + entry[len(RANDOM_PREFIX):].split("?", 1)[0].strip()
        if not entry.startswith("[") and ("://" not in entry or entry.lower().startswith("file://")):
            return entry.split("?", 1)[0] if not entry.lower().startswith("file://") else entry
        return entry

    def _m3u_stamp(self, path):
        info = os.stat(path)
        return (os.path.normcase(os.path.abspath(path)), info.st_mtime_ns, info.st_size)

    def _expand_m3u_files(self, files, active=None, quiet=False):
        if active is not None:
            return self._expand_m3u_files_core(files, active, quiet=quiet)
        started = time.perf_counter()
        cacheable = len(files) == 1 and str(files[0]).lower().endswith(".m3u")
        cache = self.__dict__.setdefault("_m3u_cache", {})
        hit = False
        result = None
        if cacheable:
            entry = cache.get(os.path.normcase(os.path.abspath(files[0])))
            if entry is not None:
                try:
                    if all(self._m3u_stamp(path) == stamp for path, stamp in entry[1]):
                        result, hit = list(entry[0]), True
                except OSError:
                    pass
        if result is None:
            stamps = []
            result = self._expand_m3u_files_core(files, set(), quiet=quiet, stamps=stamps)
            if cacheable and stamps and result and None not in stamps:
                cache[os.path.normcase(os.path.abspath(files[0]))] = (list(result), [(s[0], s) for s in stamps])
        elapsed = time.perf_counter() - started
        if not quiet and (elapsed >= 0.05 or cacheable):
            logging.getLogger("programme").info("M3U leido: archivos=%s pistas=%s tiempo=%.3fs desde_cache=%s", len(files), len(result), elapsed, hit)
        return result

    def _prefetch_event_podcasts(self):
        """Descarga en segundo plano el episodio de los eventos de podcast que
        vencen en los próximos minutos, para que al vencer entren al instante."""
        now = native_clock.now()
        horizon = now + datetime.timedelta(minutes=10)
        try:
            due = native_scheduler.due_events(self.audio_engine.scheduled_events, horizon, now)
            due += informativo.upcoming(self.audio_engine, now, horizon)
            import enlatados
            config = enlatados.settings(self.audio_engine.system_settings.get('enlatados'))
            due.extend(enlatados.upcoming_downloads(config,now,horizon))
        except Exception:
            logging.getLogger("programme").warning("Podcast: no se pudo calcular la precarga", exc_info=True)
            return
        for ev in due:
            if ev.get("action") == "Reproducir podcast (RSS)" and ev.get("podcast_download") and ev.get("param") and not ev.get("disabled", False):
                self._download_podcast_event(dict(ev), prefetch=True)

    def _prefetch_event_m3u(self):
        """Lee en segundo plano los .m3u de los eventos para que al vencer el evento no haya lectura en el hilo de la interfaz."""
        paths = sorted({ev.get("param", "") for ev in (*self.audio_engine.scheduled_events, *self.audio_engine.informativo_events)
                        if ev.get("param", "").lower().endswith(".m3u") and not ev.get("disabled", False)})
        if not paths or getattr(self, "_m3u_prefetching", False):
            return
        self._m3u_prefetching = True
        def worker():
            try:
                for path in paths:
                    try:
                        self._expand_m3u_files([path], quiet=True)
                    except Exception:
                        logging.getLogger("programme").warning("M3U: no se pudo precargar %s", path)
            finally:
                self._m3u_prefetching = False
        threading.Thread(target=worker, daemon=True).start()

    def _expand_m3u_files_core(self, files, active, quiet=False, stamps=None):
        result = []
        for path in files:
            if not path.lower().endswith(".m3u"):
                result.append(self._clean_playlist_entry(path))
                continue
            key = os.path.normcase(os.path.abspath(path))
            if key in active or len(active)>=16:
                continue
            try:
                if stamps is not None:
                    stamps.append(self._m3u_stamp(path))
                with open(path,"rb") as f:
                    raw=f.read()
                if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
                    content = raw.decode("utf-32")
                elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                    content = raw.decode("utf-16")
                elif b"\x00" in raw[:256]:
                    content = raw.decode("utf-16-le" if raw[1::2].count(0) >= raw[::2].count(0) else "utf-16-be")
                else:
                    try:
                        content = raw.decode("utf-8-sig")
                    except UnicodeDecodeError:
                        import locale
                        for encoding in (locale.getpreferredencoding(False), "cp1252", "latin-1"):
                            try:
                                content = raw.decode(encoding)
                                break
                            except (UnicodeError, LookupError):
                                continue
                entries=[]
                for line in content.splitlines():
                    line=line.strip()
                    if line.startswith("#SRB-TONE:"):
                        try:
                            entries.append(self._restore_m3u_tone(native_json.loads(line[len("#SRB-TONE:"):])))
                        except (ValueError, KeyError, TypeError, OSError) as exc:
                            if not quiet:
                                accessibility.speak_player("Error de tono M3U: "+str(exc), interrupt=False)
                        continue
                    if not line or line.startswith("#"):
                        continue
                    line = line.strip('"')
                    if line.lower().startswith("randomdir://"):
                        folder = line[len("randomdir://"):].split("?", 1)[0].strip()
                        line = "[ALEATORIA]" + folder
                    if line.upper().startswith("[ALEATORIA]"):
                        folder = line[len("[ALEATORIA]"):].strip().strip('"')
                        folder = folder.split("?", 1)[0].strip()
                        folder = os.path.expanduser(os.path.expandvars(folder))
                        if os.sep == "/":
                            folder = folder.replace("\\", "/")
                        if not os.path.isabs(folder):
                            folder = os.path.join(os.path.dirname(os.path.abspath(path)), folder)
                        line = RANDOM_PREFIX + os.path.normpath(folder)
                    if line.lower().startswith("file://"):
                        uri = urllib.parse.urlsplit(line)
                        line = urllib.request.url2pathname(uri.path)
                        if uri.netloc and uri.netloc.lower() != "localhost":
                            line = "//" + uri.netloc + line
                    if not (line.startswith("[") or line.startswith(RANDOM_PREFIX) or "://" in line):
                        line = os.path.expanduser(os.path.expandvars(line))
                        if os.sep == "/":
                            line = line.replace("\\", "/")
                        if not os.path.isabs(line):
                            line = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(path)), line))
                    entries.append(self._clean_playlist_entry(line))
                result.extend(self._expand_m3u_files_core(entries,active|{key},quiet,stamps))
            except (OSError, UnicodeError) as exc:
                if stamps is not None:
                    stamps.append(None)
                if not quiet:
                    QMessageBox.warning(self,"Lista M3U",str(exc))
        return result

    def _advance_secondary_playlist(self, number):
        if number == 2 and getattr(self, "_programme_deck", 1) != 2:
            return False
        row = getattr(self, "_secondary_playing_rows", {}).get(number, -1)
        if number == 2:
            self._prune_priority_queue()
        while number == 2 and getattr(self, "_priority_queue", []):
            origin, path = self._priority_queue.pop(0)
            logging.getLogger("programme").warning("Cola consumida por Sintonías: origen=%s, restantes=%s", origin, len(self._priority_queue))
            if origin == 1:
                resolved, _, error = self._resolve_playable_path(path)
                if error or not resolved or not (os.path.isfile(resolved) or virtual_spec(resolved) is not None or resolved.lower().startswith(("http://", "https://", "ftp://"))):
                    continue
                self._play_deck(1, queued_path=path)
                return True
            if origin == 2 and self._play_sintonias(queued_path=path):
                return True
        if number != 2 and row < 0 and number not in getattr(self, "_secondary_replaced_playing", set()):
            return False
        getattr(self, "_secondary_replaced_playing", set()).discard(number)
        widget = self.deck_sintonias_list if number == 2 else self.deck_auxiliar_list
        rows = [(row + offset + 1) % widget.count() for offset in range(widget.count())] if number == 2 else range(row+1, widget.count())
        for next_row in rows:
            path=widget.item(next_row).data(Qt.UserRole)
            if os.path.isfile(path) or virtual_spec(path) is not None or is_random_track_entry(path) or (number == 2 and (os.path.isdir(path) or path.lower().startswith(('http://', 'https://', 'ftp://')))):
                widget.setCurrentRow(next_row)
                if number==2:
                    if not self._play_sintonias(auto_advance=True):
                        continue
                else:
                    self._play_auxiliar_selection()
                return True
        self._secondary_playing_rows.pop(number,None)
        return False

    def _secondary_track_label(self, path):
        name = format_track_display(path)
        duration = format_duration(self._get_cached_duration(path, sync=True))
        track_type = self.audio_engine.track_type(path)
        return f"{name} | {duration} | Tipo de pista: {track_type}" + (" | Pista aleatoria" if is_random_track_entry(path) else "")

    def _load_sintonias_file(self, checked=False, *, append=False):
        files, _ = QFileDialog.getOpenFileNames(self, "Cargar audio en Sintonías", "", "Audio y listas (*.mp3 *.wav *.ogg *.flac *.aac *.m4a *.alac *.aiff *.aif *.wma *.opus *.m3u)")
        if files:
            self._sintonias_m3u = any(f.lower().endswith(".m3u") for f in files) or (append and getattr(self, "_sintonias_m3u", False))
        files = self._expand_m3u_files(files)
        if files:
            entries = [(f, self._secondary_track_label(f)) for f in files]
            if append:
                widget = self.deck_sintonias_list
                previous_count = widget.count()
                entries = [(widget.item(i).data(Qt.UserRole), widget.item(i).text()) for i in range(previous_count)] + entries
                widget.set_tracks(entries)
                widget.setCurrentRow(previous_count)
                widget.setFocus()
                accessibility.speak_player(f"{len(files)} pistas añadidas al Reproductor Sintonías", interrupt=True)
                return
            queue = getattr(self, "_priority_queue", [])
            queue[:] = [entry for entry in queue if entry[0] != 2]
            self.deck_sintonias_list.set_tracks(entries)
            f = self.deck_sintonias_list.currentItem().data(Qt.UserRole)
            self.current_sintonias_file = f
            filename = format_track_display(f)
            dur_sec = self._get_cached_duration(f, sync=True)
            dur_str = format_duration(dur_sec)
            self._set_deck_status(2, filename, "Cargado", dur_sec, "", False)
            accessibility.speak_player(
                f"{filename}, duración {dur_str}, Pista, Cargado en Reproductor Sintonías",
                interrupt=True
            )

    def _play_sintonias(self, checked=False, queued_path=None, auto_advance=False, *, manual=False, handoff_pcm_at=None):
        if queued_path is None and not manual and not auto_advance:
            logging.getLogger("programme").warning("Activación de Sintonías rechazada: sin orden manual ni cola")
            return False
        if auto_advance and getattr(self, "_programme_deck", 1) != 2:
            return False
        item = self.deck_sintonias_list.currentItem()
        if queued_path is not None:
            self.current_sintonias_file = queued_path
        elif item is not None:
            self.current_sintonias_file = item.data(Qt.UserRole)
        raw = self.current_sintonias_file or ""
        if queued_path is not None:
            item = next((self.deck_sintonias_list.item(i) for i in range(self.deck_sintonias_list.count()) if self.deck_sintonias_list.item(i).data(Qt.UserRole) == raw), None)
        resolved, is_random, error = self._consume_secondary_preload(item, raw)
        if error or not resolved or not (os.path.isfile(resolved) or virtual_spec(resolved) is not None or resolved.lower().startswith(('http://', 'https://', 'ftp://'))):
            accessibility.speak_player("No hay audio cargado en el reproductor de Sintonías", interrupt=True)
            return False

        if queued_path is None and self._remote_event_active():
            self._cancel_manual_event_playback()
        if self._programme_deck != 2:
            logging.getLogger("programme").warning("Cambio Principal -> Sintonías: %s", "cola" if queued_path is not None else "orden manual")
        self._programme_deck = 2
        self._silence_timer.stop()
        self._intro_timer.stop()
        if (self.audio_engine.player_principal.is_playing and handoff_pcm_at is None
                and not getattr(self, "_hourly_sintonias_overlap", False)):
            # El Principal baja con el fundido de la pista mientras entra Sintonías.
            self._stop_decks_with_fade([*self.audio_engine.principal_decks], use_track_fades=True)
            self._stop_decks_with_fade([self.audio_engine.player_intro])
            self._playing_start_dt = None
            self._playing_duration_sec = 0.0
            self._set_deck_status(1, "Detenido")
        else:
            self.audio_engine.player_intro.stop()

        filename = format_track_display(resolved)
        dur_sec = self._get_cached_duration(resolved, sync=True)
        dur_str = format_duration(dur_sec)
        play_time_str = native_clock.now().strftime("%H:%M:%S")

        self._set_deck_status(2, filename, "En emisión", dur_sec, play_time_str, False)
        self._announce_playback_change(
            f"{filename}, duración {dur_str}, hora {play_time_str}, Pista, En emisión en Reproductor Sintonías",
            interrupt=True
        )

        if not hasattr(self,"_secondary_playing_rows"):
            self._secondary_playing_rows={}
        self._secondary_playing_rows[2] = next((i for i in range(self.deck_sintonias_list.count()) if self.deck_sintonias_list.item(i).data(Qt.UserRole) == queued_path), -1) if queued_path is not None else self.deck_sintonias_list.currentRow()
        def _start_sintonias_track():
            sintonias_fades = self.audio_engine.playback_fade_options(resolved)
            sintonias_fades['overlap'] = self._sintonias_return_overlap(resolved)
            self.audio_engine.player_sintonias.play_track(
                resolved,
                -2,
                audio_config.sintonias_volume,
                engine=self.audio_engine,
                use_dsp=audio_config.emision_use_dsp,
                send_to_broadcast=True,
                config=audio_config,
                earliest_pcm_at=handoff_pcm_at,
                **sintonias_fades,
                **({'prepared_audio': self._playlist_audio_prep.take} if getattr(self, '_playlist_audio_prep', None) is not None else {}),
            )
        _sint = self.audio_engine.player_sintonias
        _fades = self.audio_engine.fade_settings
        _secs = float(_fades.get("out", 0)) if _fades.get("enabled") else 0.0
        if _sint.is_playing and _secs > 0 and not auto_advance:
            # Cambio de pista dentro de Sintonías (un solo deck): la actual baja
            # con el fundido global de salida y entonces arranca la nueva, en
            # vez de cortarse en seco (Rubén, dic 2026).
            self._sintonias_switch_gen = getattr(self, "_sintonias_switch_gen", 0) + 1
            _gen = self._sintonias_switch_gen
            _tok = _sint._play_token
            def _after_fade():
                if _gen != self._sintonias_switch_gen:
                    return
                if _sint._play_token == _tok:
                    _sint.stop()
                    self.audio_engine.master_bus.clear_source(_sint.source_id)
                _start_sintonias_track()
            self._fade_out_decks_then(_secs, _after_fade, decks=[_sint], curve=_fades.get("curve", "linear"))
        else:
            _start_sintonias_track()
        if handoff_pcm_at is None:
            self._refresh_queue_pcm()
        return True

    def _stop_sintonias(self):
        getattr(self,"_secondary_playing_rows",{}).pop(2,None)
        getattr(self, "_secondary_replaced_playing", set()).discard(2)
        self.audio_engine.player_sintonias.stop()
        self._set_deck_status(2, "Detenido")
        if not getattr(self, "_restoring_session", False):
            accessibility.speak_player("Detenido - Reproductor Sintonías", interrupt=True)

    def _auxiliar_menu(self, pos):
        menu = QMenu(self)
        menu.addAction("Añadir pistas al Auxiliar", self._load_auxiliar_files)
        menu.addAction("Quitar pista seleccionada", self._remove_auxiliar_track)
        menu.exec(self.deck_auxiliar_list.mapToGlobal(pos))

    def _remove_auxiliar_track(self):
        row = self.deck_auxiliar_list.currentRow()
        if row >= 0:
            self.deck_auxiliar_list.takeItem(row)

    def _load_auxiliar_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Añadir pistas al Auxiliar", "", "Audio y listas (*.mp3 *.wav *.ogg *.flac *.aac *.m4a *.alac *.aiff *.aif *.wma *.opus *.m3u)")
        if any(f.lower().endswith(".m3u") for f in files):
            self._auxiliar_m3u=True
        files=self._expand_m3u_files(files)
        if not files:
            return
        w = self.deck_auxiliar_list
        entries = [(w.item(i).data(Qt.UserRole), w.item(i).text()) for i in range(w.count())]
        entries.extend((path, self._secondary_track_label(path)) for path in files)
        w.set_tracks(entries)
        w.setFocus()

    def _play_auxiliar_selection(self):
        selected = self.deck_auxiliar_list.currentItem()
        if not selected:
            accessibility.speak_player("No hay ninguna pista seleccionada en el Reproductor Auxiliar", interrupt=True)
            return
        raw_entry = selected.data(Qt.UserRole)
        track, is_random, err_msg = self._consume_secondary_preload(selected, raw_entry)

        if not err_msg and track and (os.path.exists(track) or virtual_spec(track) is not None):
            filename = format_track_display(track)
            dur_sec = self._get_cached_duration(track, sync=True)
            dur_str = format_duration(dur_sec)
            play_time_str = native_clock.now().strftime("%H:%M:%S")
            kind_label = "Pista aleatoria" if is_random else "Pista"

            self._set_deck_status(3, filename, "En emisión", dur_sec, play_time_str, is_random)
            self._announce_playback_change(
                f"{filename}, duración {dur_str}, hora {play_time_str}, {kind_label}, En emisión en Reproductor Auxiliar",
                interrupt=True
            )
            if not hasattr(self,"_secondary_playing_rows"):
                self._secondary_playing_rows={}
            self._secondary_playing_rows[3]=self.deck_auxiliar_list.currentRow() if getattr(self,"_auxiliar_m3u",False) else -1
            self.audio_engine.player_auxiliar.play_track(
                track,
                -2,
                audio_config.auxiliar_volume,
                engine=self.audio_engine,
                use_dsp=audio_config.emision_use_dsp,
                send_to_broadcast=True,
                config=audio_config,
                fade_in=0, fade_out=0, overlap=0,
                trim_silence=self.audio_engine.should_trim_silence(track),
                silence_db=self.audio_engine.fade_settings.get("silence_db", -50),
            )
        else:
            accessibility.speak_player(err_msg or "El elemento seleccionado no es un archivo de audio", interrupt=True)

    def _stop_auxiliar(self):
        getattr(self,"_secondary_playing_rows",{}).pop(3,None)
        self.audio_engine.player_auxiliar.stop()
        self._set_deck_status(3, "Detenido")
        if not getattr(self, "_restoring_session", False):
            accessibility.speak_player("Detenido - Reproductor Auxiliar", interrupt=True)

    def _refresh_mouse_scheduler(self):
        if hasattr(self, "_mouse_scheduler_pause"):
            self._mouse_scheduler_pause.setText("Activar planificador" if self.audio_engine.scheduler_paused else "Desactivar planificador")

    def _toggle_scheduler_pause(self):
        self.audio_engine.scheduler_paused = not self.audio_engine.scheduler_paused
        self._refresh_mouse_scheduler()
        status = "Pausados" if self.audio_engine.scheduler_paused else "Reanudados"
        ConfigManager.save(self.audio_engine, self._get_playlist_items())
        accessibility.speak_player(f"Eventos programados {status}", interrupt=True)

    def _open_dtmf_generator(self):
        if QApplication.activeModalWidget() is not None:
            return
        target = self._focused_playlist()
        self._stop_tone_detector()
        dialog = DTMFGeneratorDialog(self)
        dialog.target_playlist = target
        try:
            dialog.exec()
        finally:
            dialog._stop()
            if dialog.worker and dialog.worker.is_alive():
                dialog.worker.join(timeout=1)
            QTimer.singleShot(500, self._start_tone_detector)

    def _toggle_scheduler(self):
        if QApplication.activeModalWidget() is not None:
            return
        if self.scheduler_window is not None and self.scheduler_window.isVisible():
            self.scheduler_window.hide()
            accessibility.speak_player("Planificador de eventos cerrado", interrupt=True)
        else:
            if self.scheduler_window is None:
                self.scheduler_window = RadioScheduler(self.audio_engine, self)
            else:
                self.scheduler_window._refresh_list()
            self.scheduler_window.show()
            self.scheduler_window.raise_()
            self.scheduler_window.activateWindow()
            accessibility.speak_player("Planificador de eventos abierto", interrupt=True)

    def _marked_paths(self):
        widget = QApplication.focusWidget()
        if widget not in (self.list_tracks, self.deck_principal_list, self.deck_sintonias_list, self.deck_auxiliar_list):
            return []
        items = [widget.item(i) for i in range(widget.count()) if widget.item(i).data(Qt.UserRole + 1)]
        if not items and widget.currentItem() is not None:
            items = [widget.currentItem()]
        return [item.data(Qt.UserRole) for item in items]

    def _prune_priority_queue(self):
        queue = getattr(self, "_priority_queue", [])
        if not queue:
            return
        allowed = {
            1: {self.list_tracks.get_item_path(self.list_tracks.item(i)) for i in range(self.list_tracks.count())},
            2: {self.deck_sintonias_list.item(i).data(Qt.UserRole) for i in range(self.deck_sintonias_list.count())},
        }
        queue[:] = [entry for entry in queue if isinstance(entry, (list, tuple)) and len(entry) == 2 and entry[0] in allowed and entry[1] in allowed[entry[0]]]

    def _queue_for_focus(self):
        widget = QApplication.focusWidget()
        if widget is self.deck_auxiliar_list:
            accessibility.speak_player("El reproductor Auxiliar no tiene cola", interrupt=True)
            return None, ""
        if widget in (self.list_tracks, self.deck_principal_list, self.deck_sintonias_list):
            if not hasattr(self, "_priority_queue"):
                self._priority_queue = []
            return self._priority_queue, "Principal y Sintonías"
        return None, ""

    def _queue_marked(self):
        queue, name = self._queue_for_focus()
        if queue is None:
            return
        paths = self._marked_paths()
        if paths:
            origin = 2 if QApplication.focusWidget() is self.deck_sintonias_list else 1
            previous = queue[0] if queue else None
            queue.extend([origin, path] for path in paths if path)
            if (queue[0] if queue else None) != previous:
                self._refresh_queue_pcm()
            logging.getLogger("programme").warning("Cola: orden Q, origen=%s, total=%s", origin, len(queue))
            accessibility.speak_player(f"{len(paths)} pistas añadidas a la cola de {name}. Total {len(queue)}", interrupt=True)

    def _unqueue_marked(self):
        queue, name = self._queue_for_focus()
        if queue is None:
            return
        paths = set(self._marked_paths())
        old_count = len(queue)
        origin = 2 if QApplication.focusWidget() is self.deck_sintonias_list else 1
        previous = queue[0] if queue else None
        queue[:] = [entry for entry in queue if entry[0] != origin or entry[1] not in paths]
        if (queue[0] if queue else None) != previous:
            self._refresh_queue_pcm()
        accessibility.speak_player(f"{old_count - len(queue)} pistas retiradas de la cola de {name}", interrupt=True)

    def _playlist_clipboard(self, mode):
        focus = QApplication.focusWidget()
        widget = next((w for w in (self.deck_principal_list, self.deck_sintonias_list, self.deck_auxiliar_list, self.list_tracks)
                       if focus is w or (focus is not None and w.isAncestorOf(focus))), None)
        if widget is None:
            return
        principal = widget in (self.list_tracks, self.deck_principal_list)
        target = self.list_tracks if principal else widget
        number = 1 if principal else 2 if widget is self.deck_sintonias_list else 3
        secondary = getattr(self, "_secondary_playing_rows", {})
        playing = self._playing_row if principal else secondary.get(number, -1)
        if mode == "paste":
            mime = QApplication.clipboard().mimeData()
            if mime is not None and mime.hasFormat("application/x-srb-tracks"):
                try:
                    paths = json.loads(bytes(mime.data("application/x-srb-tracks")).decode("utf-8"))
                except (ValueError, TypeError):
                    paths = []
            elif mime is not None and mime.hasUrls():
                paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
                paths = [path for path in paths if os.path.isfile(path) and os.path.splitext(path)[1].lower() in VALID_AUDIO_EXTENSIONS | {".m3u", ".m3u8"}]
            else:
                paths = []
            if not paths:
                accessibility.speak_player("No hay pistas válidas en el portapapeles", interrupt=True)
                return
            row = widget.currentRow() + 1 if widget.currentRow() >= 0 else target.count()
            for offset, path in enumerate(paths):
                if principal:
                    target.add_track_path(path, insert_row=row + offset)
                else:
                    item = QListWidgetItem(format_track_display(path))
                    item.setData(Qt.UserRole, path)
                    item.setData(Qt.UserRole + 1, False)
                    item.setCheckState(Qt.Unchecked)
                    target.insertItem(row + offset, item)
            if playing >= row:
                playing += len(paths)
            count = len(paths)
        else:
            rows = [i for i in range(widget.count())
                    if widget.item(i).data(Qt.UserRole + 1) or widget.item(i).checkState() == Qt.Checked]
            if not rows:
                rows = sorted({widget.row(item) for item in widget.selectedItems()})
            if not rows and widget.currentRow() >= 0:
                rows = [widget.currentRow()]
            if not rows:
                return
            self._track_clipboard = [widget.item(i).data(Qt.UserRole) for i in rows]
            mime = QMimeData()
            mime.setData("application/x-srb-tracks", json.dumps(self._track_clipboard).encode("utf-8"))
            mime.setUrls([QUrl.fromLocalFile(path) for path in self._track_clipboard if isinstance(path, str) and os.path.isfile(path)])
            QApplication.clipboard().setMimeData(mime)
            count = len(rows)
            if mode == "cut":
                if number in (1, 2):
                    removed_paths = set(self._track_clipboard)
                    queue = getattr(self, "_priority_queue", [])
                    queue[:] = [entry for entry in queue if entry[0] != number or entry[1] not in removed_paths]
                for row in reversed(rows):
                    target.takeItem(row)
                    if playing == row:
                        playing = -1
                    elif playing > row:
                        playing -= 1
        if mode != "copy":
            if principal:
                self._playing_row = playing
                self._refresh_playlist_schedule()
            elif number in secondary:
                secondary[number] = playing
        action = {"copy": "copiadas", "cut": "cortadas", "paste": "pegadas"}[mode]
        accessibility.speak_player(f"{count} pistas {action}", interrupt=True)

    def _delete_focused_track(self):
        if QApplication.focusWidget() in (self.list_tracks, self.deck_principal_list, self.deck_sintonias_list, self.deck_auxiliar_list):
            self._menu_remove_item()

    def _menu_remove_item(self):
        widget = QApplication.focusWidget()
        if widget in (self.deck_auxiliar_list, self.deck_sintonias_list):
            row = widget.currentRow()
            if row >= 0:
                item = widget.takeItem(row)
                if widget is self.deck_sintonias_list:
                    queue = getattr(self, "_priority_queue", [])
                    queue[:] = [entry for entry in queue if entry[0] != 2 or entry[1] != item.data(Qt.UserRole)]
                accessibility.speak_player(f"{item.text()} eliminada de {widget.deck_title}", interrupt=True)
            else:
                accessibility.speak_player("No hay ninguna pista seleccionada para eliminar", interrupt=True)
            return
        row = self.deck_principal_list.currentRow() if widget is self.deck_principal_list else self.list_tracks.currentRow()
        if row >= 0:
            item = self.list_tracks.takeItem(row)
            track_label = format_track_display(self.list_tracks.get_item_path(item)) if item else "Pista"
            if item is not None:
                queue = getattr(self, "_priority_queue", [])
                path = self.list_tracks.get_item_path(item)
                queue[:] = [entry for entry in queue if entry[0] != 1 or entry[1] != path]
            if row == self._playing_row:
                self._playing_row = -1
            elif row < self._playing_row:
                self._playing_row -= 1
            self._refresh_playlist_schedule()
            accessibility.speak_player(f"{track_label} eliminada de la Lista Principal", interrupt=True)
        else:
            accessibility.speak_player("No hay ninguna pista seleccionada para eliminar", interrupt=True)

    def _play_rot_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Seleccionar archivo de rotación (.rot)", "",
            "Archivos de Rotación (*.rot);;Todos los archivos (*.*)"
        )
        if file_path:
            track, _random, _err = self._resolve_playable_path(file_path)
            if track and (os.path.exists(track) or virtual_spec(track) is not None):
                if self.audio_engine.player_sintonias.is_playing:
                    self.audio_engine.player_sintonias.stop()
                    self._set_deck_status(2, "Detenido")

                self._playing_row = -1
                self._playing_start_dt = None
                self._playing_duration_sec = 0.0

                filename = format_track_display(track)
                dur_sec = self._get_cached_duration(track, sync=True)
                dur_str = format_duration(dur_sec)
                play_time_str = native_clock.now().strftime("%H:%M:%S")

                self._set_deck_status(1, filename, "En emisión", dur_sec, play_time_str, True)
                self._announce_playback_change(
                    f"{filename}, duración {dur_str}, hora {play_time_str}, Pista aleatoria, En emisión en Reproductor Principal",
                    interrupt=True
                )
                self.audio_engine.player_principal.play_track(
                    track, -2, audio_config.principal_volume,
                    engine=self.audio_engine, use_dsp=audio_config.emision_use_dsp,
                    send_to_broadcast=True, config=audio_config,
                )
            else:
                accessibility.speak_player("El archivo de rotación está vacío o no contiene rutas válidas", interrupt=True)

    def _time_fade_args(self):
        return {"fade_curve": "linear", "fade_in": self.audio_engine.time_fades.get("in", 0.0), "fade_out": self.audio_engine.time_fades.get("out", 0.0), "overlap": self.audio_engine.time_fades.get("overlap", 0.0), "trim_silence": False, "silence_db": self.audio_engine.fade_settings.get("silence_db", -50.0)}

    _TIME_ANNOUNCEMENT_EXTENSIONS = (".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".wma", ".opus")

    def _time_announcement_filename(self, now):
        hour = now.hour
        if self.audio_engine.time_announcement_format == 12:
            hour = hour % 12
        return f"h{hour:02d}m{now.minute:02d}.mp3"

    def _time_announcement_names(self, now):
        """Nombres posibles del archivo, primero el del formato configurado.
        Tolera archivos nombrados en el otro formato (12 o 24 horas) y las
        extensiones de audio habituales, no solo .mp3."""
        if self.audio_engine.time_announcement_format == 12:
            hours = [now.hour % 12]
            if now.hour % 12 == 0:
                hours.append(12)
            hours.append(now.hour)
        else:
            hours = [now.hour, now.hour % 12]
            if now.hour % 12 == 0:
                hours.append(12)
        names = []
        for hour in dict.fromkeys(hours):
            for ext in self._TIME_ANNOUNCEMENT_EXTENSIONS:
                names.append(f"h{hour:02d}m{now.minute:02d}{ext}")
        return names

    def _find_time_announcement(self, now, *folders):
        """Busca la locucion en las carpetas dadas (la primera con el archivo gana).
        Tolera mayusculas/minusculas, espacios en el nombre, extensiones de audio
        habituales y nombres en formato 12 u 24 horas."""
        names = self._time_announcement_names(now)
        for folder in dict.fromkeys(f for f in folders if f):
            for name in names:
                candidate = os.path.join(folder, name)
                if os.path.isfile(candidate):
                    return candidate
            try:
                listing = {}
                for entry in os.listdir(folder):
                    listing.setdefault(entry.lower(), entry)
                    listing.setdefault(entry.lower().replace(" ", ""), entry)
            except OSError:
                continue
            for name in names:
                match = listing.get(name.lower()) or listing.get(name.replace(" ", "").lower())
                if match:
                    return os.path.join(folder, match)
        return ""

    def _play_hour_background(self):
        now = native_clock.now()
        path = self._find_time_announcement(now, self.audio_engine.manual_time_folder, self.audio_engine.time_announcement_folder)
        if not path:
            accessibility.speak_player("Locución horaria no encontrada", interrupt=True)
            return
        self.audio_engine.player_hora.play_track(path, -2, audio_config.principal_volume, engine=self.audio_engine, use_dsp=audio_config.emision_use_dsp, send_to_broadcast=True, config=audio_config, **self._time_fade_args())

    def _play_time_announcement_action(self, advance_playlist=False, from_playlist=False, hidden=False, scheduled_time=None, exclusive=False):
        now = scheduled_time if scheduled_time is not None else native_clock.now()
        filename = self._time_announcement_filename(now)
        play_time_str = now.strftime("%H:%M:%S")
        if not hidden:
            accessibility.speak_player(f"Locución horaria: {now.hour:02d} horas {now.minute:02d} minutos", interrupt=True)
        filepath = self._find_time_announcement(now, getattr(self.audio_engine, 'manual_time_folder', ''), getattr(self.audio_engine, 'time_announcement_folder', ''))
        if filepath:
            filename = os.path.basename(filepath)
            if exclusive:
                self._interrupt_for_hourly_voice()
            if self.audio_engine.player_sintonias.is_playing:
                self.audio_engine.player_sintonias.stop()
                self._set_deck_status(2, "Detenido")

            if not from_playlist:
                self._playing_start_dt = None
                self._playing_duration_sec = 0.0

            dur_sec = self._get_cached_duration(filepath, sync=True)
            self._current_track_fades = dict(self.audio_engine.time_fades)
            if from_playlist:
                self._playing_duration_sec = dur_sec
                if self._crossfading:
                    e = self.audio_engine
                    e.player_principal = next(deck for deck in e.principal_decks if deck is not e.player_principal)
                else:
                    self.audio_engine.stop_principal()
            elif self._crossfading:
                # Evento de locución horaria en solape: arranca en el otro deck.
                e = self.audio_engine
                e.player_principal = next(deck for deck in e.principal_decks if deck is not e.player_principal)
            self._time_fade_token = None
            if not hidden:
                self._set_deck_status(1, filename, "En emisión", dur_sec, play_time_str, False)
            self.audio_engine.player_principal.play_track(
                filepath, -2, audio_config.principal_volume,
                engine=self.audio_engine, use_dsp=audio_config.emision_use_dsp,
                send_to_broadcast=True, config=audio_config,
                **self._time_fade_args(),
                **({'transition_on_tail': True} if exclusive else {}),
            )
            deck = self.audio_engine.player_principal
            self._time_fade_token = (deck, deck._play_token)
            self._programme_deck = 1
            getattr(self, "_secondary_playing_rows", {}).pop(2, None)
            if hidden:
                self._mark_hidden_event()
            return True

        accessibility.speak_player(f"{filename} no encontrado para locución horaria", interrupt=True)
        if advance_playlist:
            count = self.list_tracks.count()
            if count > 1 and self._consecutive_auto_failures < count - 1:
                self._consecutive_auto_failures += 1
                QTimer.singleShot(200, lambda: self._next_track_deck(1, auto_advance=True))
            else:
                self._consecutive_auto_failures = 0
                self._playing_row = -1
                self._playing_start_dt = None
                self._playing_duration_sec = 0.0
                self._set_deck_status(1, "Detenido")
        return False

    def _check_end_warning(self):
        e = self.audio_engine
        deck = e.player_principal
        cfg = e.end_warning
        if not cfg["enabled"] or not deck.is_playing or self._hidden_event_active() or self.relay_live or self._silence_timer.isActive():
            return
        duration = getattr(deck, "duration_seconds", 0.0)
        remaining = duration - deck.position_seconds
        key = (deck.deck_num, deck._play_token)
        if duration <= 0 or deck.position_seconds <= 0 or not 0 < remaining <= cfg["seconds"] or getattr(self, "_last_end_warning", None) == key:
            return
        self._last_end_warning = key
        mode = cfg.get("mode", "beep_voice" if cfg.get("speech") and cfg.get("beep") else "beep" if cfg.get("beep") else "reader")
        if "mode" in cfg or cfg.get("speech") or cfg.get("beep"):
            accessibility.announce_warning(f"Fin de canción en {max(1, int(remaining + 0.99))} segundos", mode, interrupt=True, beep_volume=cfg.get("beep_volume", 50))

    @staticmethod
    def _spoken_warning_duration(remaining):
        minutes, seconds = divmod(max(0, int(remaining + 0.999999)), 60)
        return (f"{minutes} " + ("minuto" if minutes == 1 else "minutos") + " y " if minutes else "") + f"{seconds} " + ("segundo" if seconds == 1 else "segundos")

    def _check_ad_warnings(self):
        cfg = self.audio_engine.ad_warnings
        if not cfg["enabled"]:
            self._ad_last = {}
            return
        now = time.time()
        local = time.localtime(now)
        hour = now - local.tm_min * 60 - local.tm_sec - (now % 1)
        seen = getattr(self, "_ad_last", {})
        messages = []
        for offset in (-3600, 0, 3600):
            for i in range(cfg["count"]):
                start = hour + offset + cfg["starts"][i] * 60
                end = start + cfg["durations"][i] * 60
                key = (start, i)
                remaining = start - now
                if 0 < remaining <= cfg["prewarning"]:
                    phase = "pre"
                    msg = f"Pauta {i+1} en {self._spoken_warning_duration(remaining)}"
                elif start <= now < end:
                    phase = "active"
                    msg = f"Pauta {i+1} en curso, quedan {self._spoken_warning_duration(end-now)}"
                elif end <= now < end + 2 and key in seen:
                    phase = "end"
                    msg = f"Fin de pauta {i+1}"
                else:
                    continue
                last_phase, last_time = seen.get(key, ("", 0))
                if phase != last_phase or (phase != "end" and now-last_time >= cfg["interval"]):
                    seen[key] = (phase, now)
                    messages.append(msg)
        self._ad_last = {key: val for key, val in seen.items() if key[0] > now - 7200}
        if messages:
            accessibility.announce_warning(". ".join(messages), cfg.get("mode", "reader"), interrupt=True, beep_volume=cfg.get("beep_volume", 50))

    def _check_next_event_warning(self):
        e = self.audio_engine
        cfg = e.event_warning
        if e.scheduler_paused:
            self._event_warning_last = None
            self._next_event_banner.hide()
            return
        now = native_clock.now()
        candidates = []
        for ev in e.scheduled_events:
            if ev.get("disabled", False):
                continue
            try:
                days = ev.get("days", range(7))
                dates = ev.get("emission_dates", [])
                if not days and not dates:
                    continue
                for schedule in ev.get("schedules", [{"time": v, "days": days} for v in (ev.get("times") or [ev.get("time", "")])]):
                    value = schedule["time"]
                    days = schedule["days"]
                    if not days and not dates:
                        continue
                    h, m, sec = map(int, (value + ":00" if len(value) == 5 else value).split(":"))
                    if dates:
                        for date in dates:
                            when = datetime.datetime.combine(datetime.date.fromisoformat(date), datetime.time(h, m, sec))
                            if when > now:
                                candidates.append((when, ev.get("name") or ev.get("action") or "Evento"))
                        continue
                    when = now.replace(hour=h, minute=m, second=sec, microsecond=0)
                    if when <= now:
                        when += datetime.timedelta(days=1)
                    for _ in range(7):
                        if when.weekday() in days:
                            break
                        when += datetime.timedelta(days=1)
                    candidates.append((when, ev.get("name") or ev.get("action") or "Evento"))
            except (ValueError, KeyError, TypeError):
                continue
        if not candidates:
            self._event_warning_last = None
            self._next_event_banner.hide()
            return
        when = min(x[0] for x in candidates)
        names = ", ".join(x[1] for x in candidates if x[0] == when)
        remaining = (when-now).total_seconds()
        if 0 < remaining <= 300:
            mins, secs = divmod(int(remaining + 0.999999), 60)
            message = f"Próximo evento: {names} | {when:%H:%M:%S} | Faltan {mins:02d}:{secs:02d}"
            if self._next_event_banner.text() != message:
                self._next_event_banner.setText(message)
            self._next_event_banner.show()
        else:
            self._next_event_banner.hide()
        if not cfg["enabled"]:
            self._event_warning_last = None
            return
        if remaining > cfg["lead"]:
            return
        key = (when, names)
        last = getattr(self, "_event_warning_last", None)
        stamp = time.monotonic()
        if last and last[0] == key and stamp-last[1] < cfg["interval"]:
            return
        self._event_warning_last = (key, stamp)
        duration = self._spoken_warning_duration(remaining)
        accessibility.announce_warning(f"Próximo evento: {names}, en {duration}", cfg.get("mode", "reader"), interrupt=False, beep_volume=cfg.get("beep_volume", 50))

    def _check_vst_peak_warnings(self):
        bus = self.audio_engine.master_bus
        if not bus.vst_enabled:
            return
        now = time.monotonic()
        if now - getattr(self, "_last_vst_peak_notice", -100.0) < 10:
            return
        notices = []
        for label, chain in [("Emisión", bus.vst_chain), ("Grabación", bus.vst_recording), ("Servidor remoto", bus.vst_remote_server), *bus.vst_outputs.items(), *((f"Encoder {i}", c) for i, c in enumerate(list(bus.vst_encoders.values()), 1))]:
            if chain.warn_peaks and chain.last_warning_time > 0 and now - chain.last_warning_time < 1.5 and chain.has_active():
                peak = chain.last_warning_peak
                if peak > 0:
                    notices.append(f"{label}: {20 * np.log10(peak):.1f} dBFS")
        if notices:
            self._last_vst_peak_notice = now
            accessibility.speak_player("Aviso de pico VST. " + "; ".join(notices), interrupt=False)

    @staticmethod
    def _toks_virtual_path(toks):
        import json as _json
        return "[SRB-PIPS:" + _json.dumps({"freq": 1000, "duration": 100, "volume": 100}, separators=(",", ":")) + "]"

    def _poll_programme_clock(self):
        """Consulta corta: procesa un segundo nuevo sin repetir trabajo cada 50 ms."""
        now = native_clock.now()
        stamp = (now.replace(microsecond=0), native_clock.offset_us(), now.astimezone().utcoffset())
        mono = time.monotonic()
        if stamp == getattr(self, '_programme_poll_stamp', None) and mono < getattr(self, '_programme_poll_at', 0.0):
            return
        self._programme_poll_stamp = stamp
        self._programme_poll_at = mono + 0.5
        self._on_clock_tick()

    def _prepare_upcoming_event_audio(self, now):
        from scheduled_audio_prep import ScheduledAudioPrep, safe_local_audio
        if self.audio_engine.scheduler_paused or self._event_lock:
            return
        second = now.replace(microsecond=0)
        if second == getattr(self, '_scheduled_prep_second', None):
            return
        self._scheduled_prep_second = second
        future = second + datetime.timedelta(seconds=2)
        pending = tuple(self._pending_scheduled_events)[:1]
        due = native_scheduler.due_events(self.audio_engine.scheduled_events, future, second)
        waiting_for_m3u = False
        for ev in (*pending, *due):
            path = ev.get('param')
            if ev.get('action') != 'Reproducir Archivo de Audio...' or ev.get('kind', 'Normal') != 'Normal':
                continue
            if (isinstance(path, str) and os.path.isabs(path) and path.lower().endswith('.m3u')
                    and not path.startswith(('//', chr(92)*2))):
                # The list cache is parsed in a worker. Do not resolve random or
                # missing entries early. If the list changes, the regular
                # dispatcher validates it; the prepared PCM is only used for
                # that exact file identity.
                cache = getattr(self, '_m3u_cache', {})
                entry = cache.get(os.path.normcase(os.path.abspath(path)))
                if not entry:
                    self._prefetch_event_m3u()
                    waiting_for_m3u = True
                    continue
                candidates = entry[0]
                path = candidates[0] if candidates else None
            if not safe_local_audio(path, allow_mp3=True):
                continue
            prep = getattr(self, '_scheduled_audio_prep', None)
            if prep is None:
                prep = self._scheduled_audio_prep = ScheduledAudioPrep()
            prep.offer(path, allow_mp3=True, streaming=True)
            return
        if waiting_for_m3u:
            # One ordinary planner pulse can land before its list finishes reading.
            # Try on the next pulse even if that is still the scheduled second.
            self._scheduled_prep_second = None

    def _on_clock_tick(self):
        if time.monotonic() >= getattr(self, "_m3u_prefetch_at", 0):
            self._m3u_prefetch_at = time.monotonic() + 300
            self._prefetch_event_m3u()
            self._prefetch_event_podcasts()
        self._finish_deferred_hourly_announcement()
        prepare = getattr(self, '_prepare_upcoming_event_audio', None)
        if prepare is not None:
            prepare(native_clock.now())
        self._check_vst_peak_warnings()
        self._check_event_recording()
        publicidad_clock = getattr(self, "_publicidad_clock", None)
        if publicidad_clock is not None:
            publicidad_clock()
        self._update_record_button()
        if not self.audio_engine.scheduler_paused and not self._protected_hourly_in_progress():
            for pending_queue in (self._pending_scheduled_events, self._dtmf_events):
                ad_state = getattr(getattr(self, "_publicidad_runtime", None), "state", None)
                advertising_active = ad_state is not None
                urgent = next((ev for ev in pending_queue
                               if ev.get("immediate") and not ev.get("_after_hourly_voice") and not ev.get("disabled", False)
                               and not (ev.get("_informativo_due") and ad_state and ad_state.get("presenter_turn") is not None)
                               and not (ev.get('_enlatado_show') and advertising_active)
                               and (not self._event_lock or ev.get("kind") == "Superpuesto")
                               and (not ev.get("_promo_quantity") or not advertising_active)
                               and (ev.get("action") in _REMOTE_RECEPTION_ACTIONS or not getattr(self, "_immediate_fade_active", False))), None)
                if urgent is not None:
                    pending_queue.remove(urgent)
                    self._execute_immediate_event(urgent)
                    break
        self._check_pending_expiry()
        dispatched = self._check_event_lock()
        clock_dispatched = self._clock_due_events()
        promos_clock = getattr(self, "_promos_clock", None)
        if promos_clock is not None:
            # La hora y los tocks registran primero su protección en este latido.
            promos_clock()
        if not clock_dispatched and not dispatched:
            self._dispatch_pending_clock_event()
        notice = getattr(self, '_presenter_notice_before_publicidad', None)
        if notice is not None and (self._pending_scheduled_events or getattr(self, "_presenter_ad_notice_job", None)):
            notice(native_clock.now())
        sync_handoff = getattr(self, '_sync_delayed_music_handoff', None)
        if sync_handoff is not None:
            sync_handoff()
        if getattr(self, "_presenter_music_resume", None) is not None and self._resume_music_after_pause_return():
            return
        if getattr(self, "_presenter_shift_intro_due", None) is not None:
            self._dispatch_presenter_shift_intro()
        if (getattr(self, "_pause_return_waiting", False) and (not self._pending_scheduled_events or self.audio_engine.scheduler_paused)
                and not self.audio_engine.player_intro.is_playing
                and not any(d.is_playing for d in self._overlay_decks)):
            self._resume_programme_if_idle()

    def _dispatch_pending_clock_event(self):
        blocker = self._pending_event_dispatch_blocker()
        if blocker is None:
            self._execute_scheduled_event(dict(self._pending_scheduled_events.popleft(), _queue_dispatch=True))
        elif blocker != "sin eventos":
            now_mono = time.monotonic()
            last_reason, last_at = getattr(self, "_pending_blocker_log", (None, 0.0))
            if blocker != last_reason or now_mono - last_at >= 10:
                self._pending_blocker_log = (blocker, now_mono)
                logging.getLogger("programme").warning("Evento en cola sin lanzar: nombre=%s motivo=%s", self._pending_scheduled_events[0].get("name"), blocker)

    def _clock_due_events(self):
        """Devuelve True si ya tomó el turno de despacho de este tick."""
        self._force_deferred_hourly_after_deadline()
        self._overlay_decks = [d for d in self._overlay_decks if d.is_playing]
        self._check_next_event_warning()
        self._check_end_warning()
        self._check_ad_warnings()
        now = native_clock.now()
        current_hm = now.strftime("%H:%M")
        current_hms = now.strftime("%H:%M:%S")
        second_key = now.replace(microsecond=0)
        toks = self.audio_engine.toks_settings
        bus = self.audio_engine.master_bus
        # Arm the fade ahead of time; the audio mixer follows a monotonic deadline
        # independently of the GUI clock tick at second 50.
        toks_due = toks.get("enabled", False) and ((now.minute == 29 and toks.get("half", True)) or (now.minute == 59 and toks.get("hour", True)))
        if toks_due and now.second < 55 and toks.get("fade_stop", False):
            rules = native_scheduler.rules_match_at(toks.get("exclusions", []), now, (29, 59))
            if not self._event_lock and True and not any(rule.get("mode", "Desactivar toks horarios") in ("Desactivar toks horarios", "Reproducir en superposición") for rule in rules):
                bus.toks_music_sources = frozenset(deck.source_id for deck in (*self.audio_engine.principal_decks, self.audio_engine.player_sintonias))
                bus.toks_intro_source = self.audio_engine.player_intro.source_id
                bus.toks_fade_duration = max(0.0, min(55.0, float(toks.get("previous_fade_duration", 5.0))))
                if not bus.toks_fade_deadline:
                    bus.toks_fade_deadline = time.monotonic() + 55 - now.second - now.microsecond / 1000000
            else:
                bus.toks_fade_deadline = 0.0
        elif not toks_due or not toks.get("fade_stop", False) or now.second >= 56:
            bus.toks_fade_deadline = 0.0
        # Diagnóstico del fundido previo a los toks: una línea por minuto de toks
        # con el resultado de la evaluación del armado.
        if toks_due and now.second < 56:
            _toks_diag_key = now.strftime("%H:%M")
            if getattr(self, "_toks_diag_logged", None) != _toks_diag_key:
                self._toks_diag_logged = _toks_diag_key
                logging.getLogger("programme").warning(
                    "Toks diag: minuto=%s fade_stop=%s bloqueo=%s reglas=%s duracion_previa=%s vencimiento=%.3f",
                    _toks_diag_key, toks.get("fade_stop"), bool(self._event_lock),
                    [rule.get("mode") for rule in native_scheduler.rules_match_at(toks.get("exclusions", []), now, (29, 59))],
                    toks.get("previous_fade_duration"), bus.toks_fade_deadline)
        # Naive civil stamps feed the scheduler; use the timezone offset of this
        # occurrence (including fold) to distinguish clock jumps from short stalls.
        zone = now.astimezone().utcoffset()
        correction = (native_clock.offset_us(), zone)
        previous_second = getattr(self, "_last_event_second", None)
        previous_correction = getattr(self, "_last_clock_correction", correction)
        if second_key == previous_second and correction == previous_correction:
            return
        self._last_clock_correction = correction
        self._last_event_second = second_key
        if correction != previous_correction:
            previous_second = None  # un ajuste NTP no es un cuelgue del equipo
            self._ntp_repeat_guard = True
        due_seconds = [second_key]
        if previous_second is not None:
            elapsed = int((second_key - previous_second).total_seconds())
            if 1 < elapsed <= 60:
                due_seconds = [previous_second + datetime.timedelta(seconds=n) for n in range(1, elapsed + 1)]
        # En un retroceso del reloj solo se omiten segundos ya procesados; no
        # se paraliza el planificador esperando a que el reloj se ponga al día.
        recent = self.__dict__.setdefault("_clock_recent_seconds", {})
        cutoff = time.monotonic() - 10800
        while recent and next(iter(recent.values())) < cutoff:
            del recent[next(iter(recent))]
        if getattr(self, "_ntp_repeat_guard", False):
            due_seconds = [stamp for stamp in due_seconds if stamp not in recent]
            if second_key not in due_seconds:
                return
        stamp_time = time.monotonic()
        for stamp in due_seconds:
            recent.pop(stamp, None)
            recent[stamp] = stamp_time
        toks = self.audio_engine.toks_settings
        bus = self.audio_engine.master_bus
        if toks.get("enabled", False) and any(stamp.second == 55 and ((stamp.minute == 29 and toks.get("half", True)) or (stamp.minute == 59 and toks.get("hour", True))) for stamp in due_seconds):
            matching_rules = native_scheduler.rules_match_at(toks.get("exclusions", []), now, (29, 59))
            disabled = any(rule.get("mode", "Desactivar toks horarios") == "Desactivar toks horarios" for rule in matching_rules)
            overlay = any(rule.get("mode") == "Reproducir en superposición" for rule in matching_rules)
            if not disabled and (overlay or not self._event_lock) and True:
                if overlay:
                    deck = self.audio_engine.player_toks
                else:
                    self._silence_timer.stop()
                    self._intro_timer.stop()
                    self.audio_engine.stop_principal()
                    self.audio_engine.player_sintonias.stop()
                    self.audio_engine.player_intro.stop()
                    self._event_m3u_remaining = deque()
                    deck = self.audio_engine.player_principal
                logging.getLogger("programme").warning(
                    "Toks diag: disparo (modo=%s, deck=%s, fundido_armado=%s)",
                    "superposición" if overlay else "normal", deck.deck_num, bool(bus.toks_fade_deadline))
                bus.toks_fade_deadline = 0.0
                deck.play_track(self._toks_virtual_path(toks), -2, toks["volume"], engine=self.audio_engine, use_dsp=audio_config.emision_use_dsp, send_to_broadcast=True, config=audio_config, fade_in=toks.get("fades", {}).get("in", 0.0), fade_out=toks.get("fades", {}).get("out", 0.0), overlap=0)
                self._hourly_tok_playback = (deck, deck._play_token)
                bus.hourly_tok_exclusive = None if overlay else self._hourly_tok_playback
                if not overlay:
                    self._mark_hidden_event()
                    self._automatic_time_playback = (deck, deck._play_token)
        if now.second == 55:
            bus.toks_fade_deadline = 0.0
        new_minute = current_hm != self._last_clock_minute
        self._last_clock_minute = current_hm

        if new_minute and not self.audio_engine.player_principal.is_playing and not self.audio_engine.player_sintonias.is_playing and not self._automatic_time_is_playing():
            self._refresh_playlist_schedule()

        time_ann_started = False
        ad_state = getattr(getattr(self, "_publicidad_runtime", None), "state", None)
        linked_ad = bool(ad_state and ad_state.get("presenter_turn") is not None)
        if new_minute and self.audio_engine.time_announcement_enabled and now.minute in self.audio_engine.automatic_time_minutes and not native_scheduler.rules_match_at(self.audio_engine.automatic_time_exclusions, now, range(60)) and not self._event_lock and not (self.relay_live and self.relay.detector is not None):
            tok = getattr(self, "_hourly_tok_playback", None)
            if linked_ad:
                ad_state["hour_after_closing"] = now
                time_ann_started = True
            elif tok and tok[0].is_playing and tok[0]._play_token == tok[1]:
                self._deferred_hourly_announcement = tok
                self._deferred_hourly_time = now
                duration = getattr(tok[0], "duration_seconds", 0) or 0
                position = getattr(tok[0], "position_seconds", 0) or 0
                remaining = max(0.0, duration - position) if duration > 0 else 1.0
                self._deferred_hourly_deadline = time.monotonic() + remaining + 0.5
                time_ann_started = True
            else:
                time_ann_started = self._start_automatic_hourly_announcement()

        if not self.audio_engine.scheduler_paused:
            matching_events = native_scheduler.due_events(
                self.audio_engine.scheduled_events, second_key, stamps=due_seconds)
            due_news = informativo.eligible_at(self.audio_engine.informativo_events, second_key,
                                               due_seconds, self.audio_engine.informativo_exclusions)
            news_ids = {id(ev) for ev in due_news}
            shows_due = getattr(self, '_enlatados_due', None)
            matching_events = due_news + matching_events + (shows_due(due_seconds, now) if shows_due is not None else [])
            def event_key(ev):
                if ev.get('_enlatado_stamp') is not None:
                    return ('enlatado', ev['_enlatado_show']['id'], ev['_enlatado_stamp'].isoformat())
                return json.dumps({k: v for k, v in ev.items() if not k.startswith("_")}, sort_keys=True, default=str)
            waiting = {ev.get("_podcast_event_key") or event_key(ev)
                       for pending in (self._pending_scheduled_events, self._blocked_events, self._dtmf_events) for ev in pending}
            unique_events = []
            ranked_clock = any(any('planner_position' in rule for rule in ev.get('schedules', ()))
                               for ev in matching_events)
            due_rank_rows = []
            for ev in matching_events:
                key = event_key(ev)
                if key not in waiting:
                    waiting.add(key)
                    queued_ev = dict(ev, _queued_at=time.monotonic(), _queued_wall=time.time())
                    if ev.get("action") == "Reproducir podcast (RSS)":
                        queued_ev["_podcast_event_key"] = key
                    due_stamp = second_key
                    is_news = id(ev) in news_ids
                    if is_news:
                        queued_ev["_informativo_due"] = True
                    if ev.get('_enlatado_stamp') is not None:
                        due_stamp = ev['_enlatado_stamp']
                        lateness = max(0.0, (second_key - due_stamp).total_seconds())
                        queued_ev['_queued_at'] -= lateness
                        queued_ev['_queued_wall'] -= lateness
                    elif len(due_seconds) > 1:
                        # Recuperado tras un cuelgue: cuenta desde su segundo programado real.
                        for stamp in due_seconds:
                            if (informativo.eligible_at([ev], second_key, [stamp], self.audio_engine.informativo_exclusions)
                                    if is_news else native_scheduler.due_events([ev], stamp, None)):
                                due_stamp = stamp
                                lateness = max(0.0, (second_key - stamp).total_seconds())
                                queued_ev["_queued_at"] -= lateness
                                queued_ev["_queued_wall"] -= lateness
                                break
                    unique_events.append(queued_ev)
                    if ranked_clock and not is_news and not ev.get('_enlatado_show'):
                        due_rank_rows.append((queued_ev, due_stamp))
            if ranked_clock:
                from planner_positions import rank_due
                dated_ranks = rank_due(due_rank_rows,
                                       native_scheduler.order_by_priority, native_scheduler.event_priority)
                for index, rank in dated_ranks.items():
                    due_rank_rows[index][0]['_planner_position_rank'] = rank
            matching_events = unique_events
            if self._event_lock:
                # A pass due during a lock is missed, not pending. Classify it
                # before the hourly, priority, or immediate paths can enqueue it.
                admitted = []
                for ev in matching_events:
                    if ev.get("kind") == "Superpuesto":
                        admitted.append(ev)
                    else:
                        logging.getLogger("programme").warning(
                            "Evento descartado: nombre=%s accion=%s motivo=bloqueo a la hora programada",
                            ev.get("name"), ev.get("action"))
                        accessibility.speak_player(f"Evento {ev.get('name', 'sin nombre')} descartado por bloqueo", interrupt=False)
                matching_events = admitted
            if linked_ad:
                # News due inside the actual block is held until its closing items end,
                # including immediate news. Manual/DTMF and other events keep their paths.
                news_after = [ev for ev in matching_events if ev.get("_informativo_due")]
                if news_after:
                    self._queue_pending_events(dict(ev, _after_hourly_voice=True) for ev in news_after)
                    matching_events = [ev for ev in matching_events if not ev.get("_informativo_due")]
                    if not matching_events:
                        return True
            if ad_state is not None:
                shows_after = [ev for ev in matching_events if ev.get('_enlatado_show')]
                if shows_after:
                    self._queue_pending_events(dict(ev, _after_hourly_voice=True) for ev in shows_after)
                    matching_events = [ev for ev in matching_events if not ev.get('_enlatado_show')]
                    if not matching_events:
                        return True
            priority_active = self._high_priority_pending() or any(
                not ev.get("immediate") and native_scheduler.queued_event_priority(ev) for ev in matching_events)
            if self._protected_hourly_in_progress():
                self._queue_pending_events(dict(ev, _after_hourly_voice=True) for ev in matching_events)
                return bool(matching_events)
            for ev in matching_events[:]:
                if ev.get("kind") == "Superpuesto" and (ev.get("immediate") or not priority_active):
                    self._execute_scheduled_event(ev)
                    matching_events.remove(ev)
            active_time = getattr(self, "_automatic_time_playback", None)
            if active_time is not None:
                deck, token = active_time
                if not deck.is_playing or deck._play_token != token:
                    self._automatic_time_playback = None
                    active_time = None
            if any(ev.get("immediate") for ev in matching_events):
                winner = _prevailing_immediate(matching_events, now)
                for ev in matching_events:
                    if ev is winner or not ev.get("immediate"):
                        continue
                    logging.getLogger("programme").warning("Evento descartado: nombre=%s accion=%s motivo=coincide con el inmediato %s", ev.get("name"), ev.get("action"), winner.get("name"))
                    accessibility.speak_player(f"Evento {ev.get('name', 'sin nombre')} descartado por coincidir con {winner.get('name', 'sin nombre')}", interrupt=False)
                self._queue_pending_events(ev for ev in matching_events if ev is not winner and not ev.get("immediate"))
                logging.getLogger("programme").warning(
                    "Evento %s: detección del reloj +%d ms en el segundo procesado (%d segundos revisados)",
                    winner.get("name"), now.microsecond // 1000, len(due_seconds))
                self._execute_immediate_event(winner)
                return True
            if matching_events and priority_active:
                # Un Superpuesto en cabeza puede arrancar sobre la emisión, pero
                # nunca adelantarse a un Alta que siga esperando (incluido RSS).
                self._queue_pending_events(matching_events)
                return False
            if time_ann_started or active_time is not None:
                self._queue_pending_events(matching_events)
                return
            if matching_events:
                logging.getLogger("programme").warning("Estado al vencer evento: pistas=%s silencio=%s remoto_automatico=%s", [(d.deck_num, d.is_playing, d._play_token) for d in (*self.audio_engine.principal_decks, self.audio_engine.player_sintonias)], self._silence_timer.isActive(), self._automatic_remote_busy())
                if self._programme_track_busy() or self._automatic_remote_busy() or (self.relay_live and self.relay.detector is not None):
                    self._queue_pending_events(matching_events)
                else:
                    direct_ranks = {id(ev): ev['_planner_position_rank'] for ev in matching_events
                                    if '_planner_position_rank' in ev}
                    if direct_ranks:
                        from planner_positions import apply_frozen_ranks
                        matching_events = apply_frozen_ranks(matching_events, direct_ranks)
                    first_ev = matching_events[0]
                    if len(matching_events) > 1:
                        self._queue_pending_events(matching_events[1:])
                    self._execute_scheduled_event(first_ev)
                    return True
        return False

    def _event_due_soon(self, seconds):
        """True si vence un evento no Superpuesto en los próximos `seconds`."""
        now = native_clock.now()
        later = now + datetime.timedelta(seconds=seconds)
        due = native_scheduler.due_events(self.audio_engine.scheduled_events, later, now)
        due += informativo.upcoming(self.audio_engine, now, later)
        return any(not ev.get("disabled", False) and ev.get("kind") != "Superpuesto" for ev in due)

    def _hourly_due_soon(self, seconds):
        """True si en los próximos `seconds` entran unos toks horarios o la
        locución horaria automática."""
        engine = self.audio_engine
        now = native_clock.now()
        later = now + datetime.timedelta(seconds=seconds)
        toks = engine.toks_settings
        if toks.get("enabled", False):
            for step in range(1, int(seconds) + 2):
                stamp = now + datetime.timedelta(seconds=step)
                if stamp.second == 55 and ((stamp.minute == 29 and toks.get("half", True)) or (stamp.minute == 59 and toks.get("hour", True))):
                    matching_rules = native_scheduler.rules_match_at(toks.get("exclusions", []), stamp, (29, 59))
                    if not any(rule.get("mode", "Desactivar toks horarios") == "Desactivar toks horarios" for rule in matching_rules):
                        return True
        if engine.time_announcement_enabled and later.minute != now.minute and later.minute in engine.automatic_time_minutes:
            if not native_scheduler.rules_match_at(engine.automatic_time_exclusions, later, range(60)):
                return True
        return False

    def _stop_decks_with_fade(self, decks, *, use_track_fades=False):
        """Stop only the captured play tokens; switches use the outgoing track's fade."""
        e = self.audio_engine
        decks = [d for d in decks if d.is_playing]
        if not decks:
            return
        def stop_group(group, fades):
            seconds = max(0.0, float(fades.get("out", 0))) if fades.get("enabled") else 0.0
            tokens = [(deck, deck._play_token) for deck in group]
            def finish():
                for deck, token in tokens:
                    if deck._play_token == token:
                        deck.stop()
                        e.master_bus.clear_source(deck.source_id)
            self._fade_out_decks_then(seconds, finish, decks=group, curve=fades.get("curve", "linear"))
        if use_track_fades:
            for deck in decks:
                path = getattr(deck, "current_track", None)
                current = getattr(self, "_current_track_fades", None)
                fades = (current if deck is e.player_principal and current is not None
                         else e.fades_for(path) if path else e.fade_settings)
                stop_group([deck], fades)
            return
        # The ordinary stop command keeps its original global policy.
        stop_group(decks, e.fade_settings)

    def _fade_out_decks_then(self, seconds, after, decks=None, curve="linear"):
        """Baja el volumen de los decks que suenan durante `seconds` y ejecuta
        `after` al final (que los para ya en silencio): la entrada de un evento
        nunca corta la música en seco (Rubén, dic 2026). La rampa sigue la
        misma curva configurada que el fundido de las pistas del motor."""
        e = self.audio_engine
        if decks is None:
            decks = [d for d in [*e.principal_decks, e.player_sintonias, e.player_intro] if d.is_playing]
        volumes = [(d, d._play_token, d.volume_pct) for d in decks]
        if seconds <= 0 or not volumes:
            after()
            return
        start = time.monotonic()
        def fade_step():
            fraction = min(1.0, (time.monotonic() - start) / seconds)
            remaining = 1.0 - fraction
            for deck, token, volume in volumes:
                if deck._play_token == token:
                    deck.volume_pct = volume * fade_envelope_shape(remaining, curve)
            if fraction < 1 and any(d.is_playing and d._play_token == t for d, t, v in volumes):
                QTimer.singleShot(20, fade_step)
                return
            for deck, token, volume in volumes:
                if deck._play_token == token:
                    deck.volume_pct = volume
            after()
        fade_step()

    def _protected_hourly_in_progress(self):
        if getattr(self, "_deferred_hourly_announcement", None) is not None:
            return True
        state = getattr(self, "_protected_hourly_voice", None)
        return bool(state and state[0].is_playing and state[0]._play_token == state[1])

    def _interrupt_for_hourly_voice(self):
        self._planner_m3u_owner = None
        self._planner_m3u_promo = None
        self._planner_m3u_suspended = None
        self._promo_playout_sources = {}
        e = self.audio_engine
        self._intro_timer.stop()
        self._silence_timer.stop()
        self._presenter_pending = None
        self._stop_overlay_decks_for_immediate()
        self._finish_event_recording("principal")
        self._event_m3u_remaining = deque()
        self._event_m3u_principal_source = None
        for deck in (*e.principal_decks, e.player_sintonias, e.player_intro, e.player_hora, e.player_toks):
            deck.stop()
            e.master_bus.clear_source(deck.source_id)

    def _start_automatic_hourly_announcement(self, scheduled_time=None):
        played = self._play_time_announcement_action(hidden=True, scheduled_time=scheduled_time, exclusive=True)
        if played:
            e = self.audio_engine
            deck = e.player_principal
            self._automatic_time_playback = (deck, deck._play_token)
            self._protected_hourly_voice = self._automatic_time_playback
            spare = next((candidate for candidate in getattr(e,'principal_decks',()) if candidate is not deck),None)
            reserve = getattr(getattr(e,'master_bus',None),'reserve_local_source',None)
            if spare is not None and reserve is not None:
                reserve(spare.source_id)
            self._drop_hourly_fade_out_for_events()
            prepare_return = getattr(self, '_prepare_programme_return', None)
            if prepare_return is not None:
                prepare_return(stream_playlist=True)
        return played

    def _finish_deferred_hourly_announcement(self):
        tok = getattr(self, "_deferred_hourly_announcement", None)
        if tok is None:
            return False
        deck, token = tok
        if deck._play_token != token:
            self._deferred_hourly_announcement = None
            self._deferred_hourly_deadline = None
            return False
        if deck.is_playing:
            return False
        self._deferred_hourly_announcement = None
        self._deferred_hourly_deadline = None
        scheduled_time = getattr(self, "_deferred_hourly_time", None)
        self._deferred_hourly_time = None
        return self._start_automatic_hourly_announcement(scheduled_time)

    def _force_deferred_hourly_after_deadline(self):
        """Vencido el margen tras el fin esperado de los toks, corta el deck y
        arranca la locución horaria: entra justo tras el tock, sin bache (Rubén,
        dic 2026; el fin natural puede tardar segundos de más en un tirón)."""
        tok = getattr(self, "_deferred_hourly_announcement", None)
        if tok is None:
            return False
        deadline = getattr(self, "_deferred_hourly_deadline", None)
        if deadline is None or time.monotonic() < deadline:
            return False
        deck, token = tok
        if deck._play_token != token:
            self._deferred_hourly_announcement = None
            self._deferred_hourly_deadline = None
            return False
        if deck.is_playing:
            logging.getLogger("programme").warning(
                "Locución horaria diferida: fin de toks forzado tras el margen (deck=%s token=%s)",
                deck.deck_num, token)
            deck.stop()
        self._deferred_hourly_announcement = None
        self._deferred_hourly_deadline = None
        scheduled_time = getattr(self, "_deferred_hourly_time", None)
        self._deferred_hourly_time = None
        return self._start_automatic_hourly_announcement(scheduled_time)

    def _automatic_time_is_playing(self):
        state = getattr(self, "_automatic_time_playback", None)
        if state is None:
            return False
        deck, token = state
        if deck.is_playing and deck._play_token == token:
            return True
        self._automatic_time_playback = None
        return False

    def _queue_pending_events(self, events, front=False):
        events = list(events)
        incoming_ranks = {id(ev): ev['_planner_position_rank'] for ev in events if '_planner_position_rank' in ev}
        if len(incoming_ranks) > 1:
            from planner_positions import apply_frozen_ranks
            events = apply_frozen_ranks(native_scheduler.order_by_priority(events), incoming_ranks)
        for ev in events:
            ev = dict(ev)
            ev.setdefault("_queued_at", time.monotonic())
            ev.setdefault("_queued_wall", time.time())
            if not ev.get("immediate") and ev.get("kind") != "Superpuesto" and "_wait_for_tracks" not in ev:
                engine = getattr(self, "audio_engine", None)
                if engine is not None:
                    # Incluye el deck de la locución horaria/toks si suena: son
                    # inevitables y el evento sale pegado a su fin (Rubén, dic 2026).
                    ev["_wait_for_tracks"] = [(d.deck_num, d._play_token) for d in [*engine.principal_decks, engine.player_sintonias]
                                              if d.is_playing]
            if not ev.get("_waiting_announced"):
                ev["_waiting_announced"] = True
                logging.getLogger("programme").warning("Evento en espera: nombre=%s inmediato=%s accion=%s pistas=%s", ev.get("name"), ev.get("immediate"), ev.get("action"), ev.get("_wait_for_tracks"))
                accessibility.speak_player(f"Evento {ev.get('name', 'sin nombre')} en espera", interrupt=False)
            if front:
                self._pending_scheduled_events.appendleft(ev)
            else:
                self._pending_scheduled_events.append(ev)
        self._sort_pending_events_by_priority()
        self._drop_hourly_fade_out_for_events()
        sync_handoff = getattr(self, '_sync_delayed_music_handoff', None)
        if sync_handoff is not None:
            sync_handoff()

    def _sync_delayed_music_handoff(self):
        """Use the Planner's outgoing fade for a pending normal local file.

        Keep the song's natural end and the event's wait guard. If a music
        overlap is permitted, do not start before this outgoing fade window.
        """
        e = self.audio_engine
        previous = getattr(self, '_delayed_music_handoff', None)
        pending = self._pending_scheduled_events
        current = e.player_principal
        configured = e.immediate_music_handoff_seconds
        ev = pending[0] if pending else None
        if (previous is not None and ev is previous[0] and current is previous[1]
                and current._play_token == previous[2] and configured == previous[4]):
            if self._pending_event_dispatch_blocker(ignore_wait=True) is None:
                return
        if previous is not None:
            _, deck, token, original, configured_out = previous
            if deck.is_playing and deck._play_token == token and deck is current:
                fade_in, old_out, overlap = original
                if deck.fade_parameters == (fade_in, configured_out, min(overlap, configured_out)):
                    deck.fade_parameters = original
            self._delayed_music_handoff = None
        if (configured is None or ev is None or ev.get('immediate') or ev.get('disabled')
                or ev.get('kind', 'Normal') != 'Normal' or ev.get('_publicidad') or ev.get('_enlatado_show')
                or ev.get('action') != 'Reproducir Archivo de Audio...'
                or not current.is_playing or (ev.get('_wait_for_tracks') or []) != [(current.deck_num, current._play_token)]
                or self._pending_event_dispatch_blocker(ignore_wait=True) is not None
                or not self._ordinary_overlap_track(current.current_track)
                or not self._ordinary_overlap_track(ev.get('param'))):
            return
        original = current.fade_parameters
        fade_in, _, overlap = original
        self._delayed_music_handoff = ev, current, current._play_token, original, configured
        current.fade_parameters = fade_in, configured, min(overlap, configured)

    def _sort_pending_events_by_priority(self):
        """Cola de eventos: prioridad Alta delante, Baja detrás, respetando el orden
        de llegada dentro de cada una (ordenación en C++, native_scheduler)."""
        pending = self._pending_scheduled_events
        if len(pending) < 2:
            return
        ranks = {id(ev): ev['_planner_position_rank'] for ev in pending if '_planner_position_rank' in ev}
        if ranks:
            # The event takes the previous slot's queue priority. Sorting on
            # its own priority again could move other seconds on each redraw.
            from planner_positions import apply_frozen_ranks
            ordered = apply_frozen_ranks(sorted(pending, key=native_scheduler.queued_event_priority,
                                                reverse=True), ranks)
        else:
            ordered = native_scheduler.order_by_priority(pending)
        # El informativo en espera tras la hora va delante; no altera las posiciones
        # relativas de los eventos ordinarios del Planificador.
        ordered = sorted(ordered, key=lambda ev: bool(ev.get('_informativo_due') and ev.get('_after_hourly_voice')), reverse=True)
        # Keep the existing queue order, except for waiting shows that would
        # otherwise come before a still-pending bulletin. Do not reorder ads.
        last_news = max((i for i, ev in enumerate(ordered) if ev.get('_informativo_due')), default=-1)
        if last_news >= 0:
            head, tail = ordered[:last_news+1], ordered[last_news+1:]
            waiting_show = lambda ev: ev.get('_enlatado_show') and not ev.get('immediate')
            ordered = [ev for ev in head if not waiting_show(ev)] + [ev for ev in head if waiting_show(ev)] + tail
        if any(a is not b for a, b in zip(ordered, pending)):
            pending.clear()
            pending.extend(ordered)

    def _high_priority_pending(self):
        return any(not ev.get("immediate") and native_scheduler.queued_event_priority(ev)
                   and not self._event_wait_expired(ev)
                   for ev in self._pending_scheduled_events)

    def _drop_hourly_fade_out_for_events(self):
        """Con eventos en cola detrás de la locución horaria, la locución no baja de volumen
        al final: el evento arranca en cuanto acaba (sin bache de fundido)."""
        if not self._pending_scheduled_events:
            return False
        state = getattr(self, "_automatic_time_playback", None)
        if state is None:
            return False
        deck, token = state
        if not deck.is_playing or deck._play_token != token:
            return False
        fade_in, fade_out, overlap = deck.fade_parameters
        if not fade_out:
            return False
        deck.fade_parameters = without_fade_out(deck.fade_parameters)
        logging.getLogger("programme").warning("Locución horaria: fundido de salida quitado (hay eventos en cola)")
        return True

    def _programme_track_busy(self):
        return bool(any(deck.is_playing for deck in self.audio_engine.principal_decks)
                    or self.audio_engine.player_sintonias.is_playing
                    or self._silence_timer.isActive())

    def _automatic_remote_busy(self):
        bus = getattr(self.audio_engine, "master_bus", None)
        remote = getattr(bus, "remote_audio", None)
        return any(r.automatic_active for r in getattr(remote, "receivers", ()))

    def _resume_programme_if_idle(self):
        # Tras un evento caducado o fallido, no dejar la emisión parada: si no
        # suena nada, volver a la playlist como si no hubiera evento (pedido de
        # Rubén, dic 2026).
        if (self.audio_engine.scheduler_paused or self._event_lock
                or self._programme_track_busy() or self._automatic_remote_busy()
                or self.relay_live or self._hidden_event_active()
                or self._automatic_time_is_playing()
                or getattr(self, "_dtmf_active", False)
                or getattr(self, "_immediate_fade_active", False)
                or self._silence_timer.isActive()):
            return
        if getattr(self, "_programme_deck", 1) == 2:
            if not self.audio_engine.player_sintonias.is_playing:
                self._advance_secondary_playlist(2)
        else:
            self._next_track_deck(1, auto_advance=True)

    def _event_wait_expired(self, ev, now=None):
        limit = int(ev.get("wait_minutes", 0)) * 60 + int(ev.get("wait_seconds", 0))
        started = ev.get("_queued_at")
        if limit <= 0:
            return False
        # Reloj monotónico y reloj de pared: tras un cuelgue o una suspensión del
        # equipo el monotónico puede no avanzar, y un evento caducado no debe sonar nunca.
        if started is not None and (time.monotonic() if now is None else now) - started >= limit:
            return True
        wall = ev.get("_queued_wall")
        return bool(wall is not None and time.time() - wall >= limit)

    def _check_pending_expiry(self):
        now = time.monotonic()
        for queue in (self._blocked_events, self._pending_scheduled_events, self._dtmf_events):
            kept = []
            for ev in queue:
                ev.setdefault("_queued_at", now)
                ev.setdefault("_queued_wall", time.time())
                if not self._event_wait_expired(ev, now):
                    kept.append(ev)
                else:
                    logging.getLogger("programme").warning("Evento descartado: nombre=%s accion=%s inmediato=%s motivo=tiempo de espera agotado espera_real=%.3fs limite=%ss", ev.get("name"), ev.get("action"), ev.get("immediate"), now - ev["_queued_at"], int(ev.get("wait_minutes", 0))*60 + int(ev.get("wait_seconds", 0)))
                    accessibility.speak_player(f"Evento {ev.get('name', 'sin nombre')}: tiempo de espera agotado. Evento descartado.", interrupt=False)
            queue.clear()
            queue.extend(kept)

    def _check_event_lock(self):
        self._check_pending_expiry()
        lock = self._event_lock
        if lock:
            owner, token, deadline = lock
            alive = (self.relay.thread is not None and self.relay.thread.is_alive() and not self.relay.stop_event.is_set()) if owner == "relay" else (owner.is_playing and owner._play_token == token)
            held_music = getattr(self, "_presenter_music_resume", None)
            if (not alive and owner != "relay" and held_music is not None and held_music[:2] == (owner, token)
                    and self.audio_engine.player_principal is owner and owner._play_token == token):
                # The interpista pause does not release the M3U's lock or extend its deadline.
                alive = True
            if not alive or (deadline is not None and time.monotonic() >= deadline):
                self._event_lock = None
                accessibility.speak_player("Bloqueo de eventos finalizado", interrupt=False)
        if not self._event_lock and self._blocked_events:
            # Los eventos que vencieron durante el bloqueo se descartan: no se ejecutan al desbloquear.
            for ev in self._blocked_events:
                logging.getLogger("programme").warning("Evento descartado: nombre=%s accion=%s motivo=bloqueo de eventos", ev.get("name"), ev.get("action"))
                accessibility.speak_player(f"Evento {ev.get('name', 'sin nombre')} descartado por bloqueo", interrupt=False)
            self._blocked_events.clear()
        return False

    def _send_event_metadata(self, ev):
        if ev.get("event_metadata", False):
            encoder_manager.update_music_metadata(ev.get("name", "Evento"))

    def _play_overlay_event(self, ev):
        action, param = ev.get("action", ""), ev.get("param", "")
        try:
            if action == "Insertar / Reproducir Locución Horaria":
                now = native_clock.now()
                param = self._find_time_announcement(now, self.audio_engine.manual_time_folder, self.audio_engine.time_announcement_folder) or os.path.join(self.audio_engine.time_announcement_folder, self._time_announcement_filename(now))
            elif action == "Emitir secuencia DTMF":
                gen = DTMFGenerator()
                sequence = param.strip().upper()
                if not sequence or len(sequence) > 128 or any(c not in gen.key_mapping for c in sequence):
                    raise ValueError("Secuencia DTMF inválida")
                folder = os.path.join(DATA_DIR, "tonos_dtmf")
                os.makedirs(folder, exist_ok=True)
                param = os.path.join(folder, "evento_" + uuid.uuid5(uuid.NAMESPACE_OID, sequence).hex + ".wav")
                with wave.open(param, "wb") as wav:
                    wav.setnchannels(1)
                    wav.setsampwidth(2)
                    wav.setframerate(gen.sample_rate)
                    wav.writeframes(gen.sequence_pcm(sequence))
            elif not (action.startswith("Reproducir Archivo") or action == "Reproducir rotación (.rot)"):
                raise ValueError("Acción no compatible con superposición")
            if param.lower().endswith(".m3u"):
                raise ValueError("Las listas M3U requieren un evento normal")
            path, _, error = self._resolve_playable_path(param, int(ev.get("rot_position", 0)), ev.get("rot_mode") == "Aleatoria")
            if error or not path or not (path.startswith("stream+") or os.path.isfile(path) or virtual_spec(path) is not None):
                raise ValueError(error or "Archivo no disponible")
            self._overlay_serial += 1
            deck = AudioPlayerDeck("Superpuesto", deck_num=self._overlay_serial)
            self._overlay_decks.append(deck)
            feed = ev.get('_podcast_fade_feed')
            podcast_options = self.audio_engine.podcast_fade_options(feed)[1] if feed is not None else {}
            if ev.get('_podcast_reader') is not None:
                podcast_options['prepared_stream'] = ev['_podcast_reader']
            deck.play_track(path, -2, int(ev.get("overlay_volume", 80)), engine=self.audio_engine,
                            use_dsp=audio_config.emision_use_dsp, send_to_broadcast=True, config=audio_config,
                            **podcast_options)
            self._send_event_metadata(ev)
        except Exception as exc:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            accessibility.speak_player(f"Error en evento superpuesto: {exc}", interrupt=True)

    def _hidden_event_active(self):
        state = getattr(self, "_hidden_event_playback", None)
        if state is None:
            return False
        deck, token = state
        return deck.is_playing and deck._play_token == token

    def _mark_hidden_event(self):
        deck = self.audio_engine.player_principal
        self._hidden_event_playback = (deck, deck._play_token)
        self.audio_engine.master_bus.scheduled_event_deck = self._hidden_event_playback

    def _try_prepared_immediate_music_handoff(self, ev, seconds, decks, *, blend=None):
        """Crossfade only verified local music, with the two decks intact.

        If look-ahead missed the exact file, try preparing it without touching
        the outgoing audio. Keep the ordinary fallback for an unready file.
        """
        from scheduled_audio_prep import ScheduledAudioPrep, safe_local_audio
        e = self.audio_engine
        prep = getattr(self, '_scheduled_audio_prep', None)
        path = ev.get('_prepared_m3u_first') or ev.get('param')
        if (seconds <= 0 or (blend is not None and blend <= 0) or len(decks) != 1 or decks[0][0] is not e.player_principal
                or ev.get('kind', 'Normal') != 'Normal' or ev.get('action') != 'Reproducir Archivo de Audio...'
                or any(ev.get(key) for key in ('_publicidad', '_publicidad_explicit_block', '_informativo_due', '_promo_quantity', '_enlatado_show', 'block', 'record_event'))
                or self._protected_hourly_in_progress() or self._automatic_remote_busy()
                or not self._ordinary_overlap_track(e.player_principal.current_track)
                or not self._ordinary_overlap_track(path)):
            return False
        old, token, _ = decks[0]
        spare = next((d for d in e.principal_decks if d is not old and not d.is_playing),None)
        if not old.is_playing or spare is None:
            return False
        reserve_source = getattr(e.master_bus,'reserve_local_source',None)
        if reserve_source is not None:
            reserve_source(spare.source_id)
        offered = ev.get('_music_handoff_decoded')
        ready = offered if offered is not None else prep.take(path) if prep is not None else None
        if ready is None:
            if (ev.get('_music_handoff_checked') or not safe_local_audio(path, allow_mp3=True)
                    or getattr(old, 'first_submit_at', None) is None):
                return False
            # Disk readiness is independent of the chosen overlap duration.
            budget = .32
            if (old.first_submit_at + old.duration_seconds - time.monotonic() < seconds + budget + .20
                    or self._hourly_due_soon(seconds + budget)):
                return False
            probe = ScheduledAudioPrep()
            if not probe.offer(path, allow_mp3=True, streaming=True):
                return False
            check_until = time.monotonic() + budget
            self._immediate_fade_active = True
            def retry_ready():
                payload = probe.take(path)
                if (payload is None and time.monotonic() < check_until and old._play_token == token
                        and old.is_playing and not self._protected_hourly_in_progress()
                        and not self._automatic_remote_busy() and not self.relay_live):
                    QTimer.singleShot(10, retry_ready)
                    return
                self._immediate_fade_active = False
                if old._play_token != token or self.relay_live or self._automatic_remote_busy():
                    return  # Do not take back a programme switched by the operator/receiver.
                self._execute_immediate_event(dict(ev, _music_handoff_checked=True, _music_handoff_decoded=payload))
            QTimer.singleShot(10, retry_ready)
            return True
        bus = e.master_bus
        reserve = min(.5, bus.source_buffer_frames(old.source_id) / max(1, bus.sample_rate))
        wanted = seconds if blend is None else min(seconds,blend)
        period = bus.block_size / bus.sample_rate
        estimates = []
        fade_submitted = threading.Event()
        fallback_at = time.monotonic() + max(0., reserve + seconds - wanted - period)
        def anchor(at, queued):
            # Use the first samples of the real outgoing ramp, not the moment
            # the Planificador posted the command to the producer thread.
            arm = getattr(bus,'arm_local_ingress',None)
            if arm is not None and arm(old.source_id,spare.source_id,seconds-wanted):
                estimates.append(0.)
            else:
                estimates.append(at + max(0., queued + seconds - wanted - period))
            fade_submitted.set()
        if not old.begin_handoff_fade(token, seconds, anchor):
            return False
        def entry_at():
            fade_submitted.wait(.10)
            return estimates[0] if estimates else fallback_at
        self._crossfading = True
        try:
            self._execute_scheduled_event(dict(ev, _immediate_faded=True, _crossfade_dispatch=True,
                                               _earliest_event_pcm_at=entry_at, _decoded_immediate=(path, ready),
                                               _prepared_music_handoff=True))
        finally:
            self._crossfading = False
        def retire_old():
            if old._play_token == token:
                old.stop()
                bus.clear_source(old.source_id)
        # The music producer has already applied the fade to its own PCM. Its
        # final queued block must reach the mixer before the old source is freed.
        # Readiness is signalled by the producer; only retire after its actual
        # ramp has been submitted and the remaining buffered audio has drained.
        started = time.monotonic()
        def retire_after_ramp():
            if old._play_token != token:
                return
            if not old.handoff_fade_finished(token) and time.monotonic() - started < seconds + .5:
                QTimer.singleShot(10, retire_after_ramp)
                return
            queued = min(.5,bus.source_buffer_frames(old.source_id) / max(1,bus.sample_rate))
            QTimer.singleShot(max(1,math.ceil((queued + period)*1000)),retire_old)
        QTimer.singleShot(max(1,math.ceil(seconds*1000)),retire_after_ramp)
        return True

    def _execute_immediate_event(self, ev):
        ev = play_instead_of_insert(ev)
        if ev.get('_enlatado_show'):
            if not self._enlatado_still_eligible(ev):
                return
            if getattr(getattr(self, '_publicidad_runtime', None), 'state', None) is not None:
                self._queue_pending_events([dict(ev, _after_hourly_voice=True)])
                return
        if not ev.get("_manual_dispatch") and self._protected_hourly_in_progress():
            self._queue_pending_events([dict(ev, _after_hourly_voice=True)])
            return
        if self._event_wait_expired(ev) and not ev.get("_manual_dispatch"):
            logging.getLogger("programme").warning("Evento descartado antes de ejecutar: nombre=%s accion=%s motivo=tiempo de espera agotado", ev.get("name"), ev.get("action"))
            accessibility.speak_player(f"Evento {ev.get('name', 'sin nombre')}: tiempo de espera agotado. Evento descartado.", interrupt=False)
            return
        if ev.get("disabled", False):
            return
        if self._event_lock and ev.get("kind") != "Superpuesto" and not ev.get("_manual_dispatch"):
            self._blocked_events.append(dict(ev, _queued_at=ev.get("_queued_at", time.monotonic())))
            accessibility.speak_player(f"Evento bloqueado: {ev.get('name', 'sin nombre')}", interrupt=False)
            return
        if ev.get('_promo_quantity'):
            was_parked = ev.get('_planner_m3u_checked')
            ev = self._prepare_promos_event(ev)
            if ev is None:
                if was_parked:
                    self._restore_planner_after_promo(self.audio_engine.player_principal)
                return
            if self.relay_live:
                # Usa el corte de retransmisión de un evento normal, sin tirar el enlace.
                self._execute_scheduled_event(dict(ev, _immediate_dispatch=True))
                return
        if ev.get("action") in _REMOTE_RECEPTION_ACTIONS:
            # Activar/desactivar recepción remota no suena: entra en el acto, sin
            # esperar a un evento en curso (Rubén, 10-12-2026). El bloqueo de eventos
            # ya se ha comprobado arriba.
            self._execute_event_action(ev)
            return
        # Doble evento a la misma hora: el segundo espera al primero en la cola
        # y sale pegado a su fin, sin cortarlo (Rubén, dic 2026).
        # Rubén 10-12-2026 19:05: el inmediato corta todo lo que suene (eventos, lista,
        # locución horaria y toks). Solo lo frena el bloqueo de eventos (arriba).
        ev = dict(ev, _immediate_dispatch=True)
        # Immediate insertion of audio must play it, not just enqueue it.
        if ev.get("action") in ("Insertar pista aleatoria", "Insertar rotación (.rot)"):
            ev["action"] = "Reproducir Archivo de Audio..."
        if ev.get("kind") != "Superpuesto":
            if "_prepared_m3u_first" not in ev and "Reproducir Archivo" in ev.get("action", "") and ev.get("param", "").lower().endswith(".m3u"):
                entries = deque(self._expand_m3u_files([ev["param"]]))
                if not entries:
                    accessibility.speak_player("Evento inmediato: lista M3U vacía o inaccesible", interrupt=True)
                    return
                load_principal = ev.get("m3u_principal") is True and _supports_event_m3u_principal(
                    ev.get("action"), ev["param"], ev.get("kind"))
                visible_entries = list(entries) if load_principal else None
                while entries:
                    raw = entries.popleft()
                    path, _, error = self._resolve_playable_path(raw)
                    if not error and path and (os.path.isfile(path) or virtual_spec(path) is not None):
                        ev["_prepared_m3u_first"] = path
                        ev["_prepared_m3u"] = list(entries)
                        if visible_entries is not None:
                            ev["_prepared_m3u_visible"] = visible_entries
                        break
                else:
                    accessibility.speak_player("Evento inmediato: ninguna pista M3U accesible", interrupt=True)
                    return
            action = ev.get("action", "")
            interrupts = ("Reproducir Archivo" in action or "Locución Horaria" in action
                          or action in ("Reproducir rotación (.rot)", "Emitir secuencia DTMF"))
            if interrupts and not ev.get("_immediate_faded") and not self.relay_live:
                if getattr(self, "_immediate_fade_active", False):
                    self._pending_scheduled_events.append(ev)
                    return
                e = self.audio_engine
                fades = getattr(self, "_current_track_fades", e.fade_settings)
                seconds = float(fades.get("out", 0)) if fades.get("enabled") else 0
                if ev.get("_manual_dispatch"):
                    seconds = max(1.0, seconds)
                decks = [(d, d._play_token, d.volume_pct) for d in
                         [*e.principal_decks, e.player_sintonias, e.player_intro] if d.is_playing]
                # Only scheduled file events taking over ordinary music
                # use the independent handoff. Other routes retain their rules.
                configured = getattr(e, "immediate_music_handoff_seconds", None)
                music_handoff = (
                    ev.get("immediate") and not ev.get("_manual_dispatch")
                    and "Reproducir Archivo" in action
                    and not self._hidden_event_active()
                    and not any(state and state[0].is_playing and state[0]._play_token == state[1]
                                for state in (getattr(self, "_automatic_time_playback", None),
                                              getattr(self, "_hourly_tok_playback", None)))
                    and not getattr(self, "_dtmf_active", False)
                    and not getattr(self, "_overlay_decks", ())
                )
                independent_handoff = music_handoff and configured is not None
                if independent_handoff:
                    seconds = configured
                if music_handoff:
                    try_prepared = getattr(self, '_try_prepared_immediate_music_handoff', None)
                    blend = seconds if independent_handoff else float(fades.get('overlap', 0))
                    if try_prepared is not None and try_prepared(ev, seconds, decks, blend=blend):
                        return
                if independent_handoff:
                    if seconds == 0 and e.player_sintonias.is_playing:
                        e.player_sintonias.stop()
                        e.master_bus.clear_source(e.player_sintonias.source_id)
                if seconds > 0 and decks:
                    self._immediate_fade_active = True
                    self._intro_timer.stop()
                    start = time.monotonic()

                    def finish_handoff():
                        park = getattr(self,'_park_planner_for_immediate_promo',None)
                        if not self._protected_hourly_in_progress() and park is not None and park(ev,finish_handoff):
                            return
                        if ev.get("_publicidad_explicit_block") is not None and self._event_wait_expired(ev):
                            for deck, token, volume in decks:
                                if deck._play_token == token:
                                    deck.volume_pct = volume
                            self._immediate_fade_active = False
                            accessibility.speak_player("La publicidad pendiente ha caducado", interrupt=True)
                            return
                        if self._protected_hourly_in_progress():
                            self._immediate_fade_active = False
                            self._queue_pending_events([dict(ev, _after_hourly_voice=True)])
                            return
                        logging.getLogger("programme").warning(
                            "Evento %s: relevo de música previo a la apertura +%d ms (fundido configurado %d ms)",
                            ev.get("name"), round((time.monotonic() - start) * 1000), round(seconds * 1000))
                        try:
                            e.stop_principal()
                            e.player_sintonias.stop()
                            if independent_handoff:
                                e.master_bus.clear_source(e.player_sintonias.source_id)
                            e.player_hora.stop()
                            e.player_toks.stop()
                            self._stop_overlay_decks_for_immediate()
                        finally:
                            if not independent_handoff:
                                for deck, token, volume in decks:
                                    deck.volume_pct = volume
                            self._immediate_fade_active = False
                        self._execute_immediate_event(dict(ev, _immediate_faded=True))

                    def wait_for_independent_handoff():
                        if (time.monotonic() - start < seconds + 0.5 and any(
                                not d.handoff_fade_finished(t) for d, t, _ in decks)):
                            QTimer.singleShot(10, wait_for_independent_handoff)
                            return
                        # The last block is already queued. Let the buffered fade
                        # reach the mixer before clearing the outgoing sources.
                        bus = e.master_bus
                        rate = max(1, bus.sample_rate)
                        queued = max((bus.source_buffer_frames(d.source_id)
                                      for d, t, _ in decks if d._play_token == t), default=0)
                        tail_seconds = min(0.5, queued / rate)
                        QTimer.singleShot(max(1, math.ceil(1000 * (tail_seconds + bus.block_size / rate))), finish_handoff)

                    if independent_handoff:
                        for deck, token, _ in decks:
                            deck.begin_handoff_fade(token, seconds)
                        wait_for_independent_handoff()
                        return

                    def fade_step():
                        fraction = min(1.0, (time.monotonic() - start) / seconds)
                        for deck, token, volume in decks:
                            if deck._play_token == token:
                                deck.volume_pct = volume * (1.0 - fraction)
                        if fraction < 1 and any(d.is_playing and d._play_token == t for d, t, v in decks):
                            QTimer.singleShot(20, fade_step)
                            return
                        finish_handoff()
                    fade_step()
                    return
            park = getattr(self,'_park_planner_for_immediate_promo',None)
            if park is not None and park(ev,lambda: self._execute_immediate_event(ev)):
                return
            self._deferred_hourly_announcement = None
            self._automatic_time_playback = None
            self._event_lock = None
            self._crossfading = False
            action = ev.get("action", "")
            if ("Reproducir Archivo" in action or "Locución Horaria" in action
                    or action in ("Reproducir rotación (.rot)", "Emitir secuencia DTMF")):
                self._silence_timer.stop()
                self._intro_timer.stop()
                self._event_m3u_remaining = deque()
                self._hidden_event_playback = None
                if self.relay_live or (self.relay.thread and self.relay.thread.is_alive()):
                    self.relay_live = False
                    self._dtmf_active = False
                    self._dtmf_events.clear()
                    self.relay.stop_stream()
                    self.audio_engine.master_bus.clear_source("relay")
                if "_prepared_m3u_first" not in ev or ev.get("_prepared_m3u_visible"):
                    self.audio_engine.stop_principal()
                    self.audio_engine.player_sintonias.stop()
                    self.audio_engine.player_hora.stop()
                    self.audio_engine.player_toks.stop()
                    self._stop_overlay_decks_for_immediate()
        self._execute_scheduled_event(ev)

    def _download_podcast_event(self, ev, prefetch=False):
        """Descarga feed y episodio. Con prefetch=True solo llena la caché, sin emitir.
        Si ya hay una descarga en curso del mismo feed, el evento se suma a ella
        en vez de empezar otra descarga paralela."""
        log = logging.getLogger("programme")
        feed_param = ev.get("param", "")
        job_key = (feed_param,bool(ev.get("podcast_download")))
        inflight = self.__dict__.setdefault("_podcast_inflight", {})
        if job_key in inflight:
            if not prefetch:
                inflight[job_key].append(dict(ev))
                log.warning("Podcast: descarga ya en curso, el evento se suma: nombre=%s url=%s", ev.get("name"), feed_param)
            return
        inflight[job_key] = []
        if prefetch:
            log.warning("Podcast: precargando episodio antes del evento: url=%s", feed_param)
        else:
            log.warning("Podcast: descargando feed: nombre=%s url=%s", ev.get("name"), ev.get("param"))
        def worker():
            temp_path = None
            try:
                request = urllib.request.Request(ev["param"], headers={"User-Agent": "Servicios Radio Broadcaster"})
                with urllib.request.urlopen(request, timeout=30) as response:
                    feed_url = response.geturl()
                    data = response.read(8 * 1024 * 1024 + 1)
                if len(data) > 8 * 1024 * 1024:
                    raise ValueError("RSS demasiado grande")
                root = ET.fromstring(data)
                url = ""
                duration_text = ""
                for item in root.findall(".//item"):
                    for enclosure in item.findall("enclosure"):
                        candidate = enclosure.get("url", "")
                        mime = enclosure.get("type", "").lower()
                        if candidate and (mime.startswith("audio/") or not mime):
                            url = urllib.parse.urljoin(feed_url, candidate)
                            break
                    if url:
                        dur_el = item.find("{http://www.itunes.com/dtds/podcast-1.0.dtd}duration")
                        duration_text = dur_el.text.strip() if dur_el is not None and dur_el.text else ""
                        break
                if not url.lower().startswith(("http://", "https://")):
                    raise ValueError("RSS sin episodio de audio disponible")
                if not ev.get("podcast_download", False):
                    # Streaming (por defecto): nada se guarda en disco; la duración
                    # sale del propio feed o de una lectura parcial de la cabecera.
                    seconds = _parse_feed_duration(duration_text)
                    if not seconds:
                        seconds = _probe_remote_mp3_duration(url)
                    if seconds:
                        register_stream_duration(url, seconds)
                    subscribers = inflight.pop(job_key, [])
                    log.warning("Podcast en streaming: nombre=%s duracion=%ss", ev.get("name"), seconds or "?")
                    for sub in ([] if prefetch else [ev]) + subscribers:
                        try:
                            # Prime the requested fade lookahead before releasing the
                            # event to the scheduler, so the running audio can continue.
                            engine = getattr(self, 'audio_engine', None)
                            options = engine.podcast_fade_options(sub.get('param'))[1] if engine is not None else {}
                            if options.get('fade_out', 0) > 0:
                                from player import PrimedPodcast
                                decoder = PrimedPodcast(url, engine.master_bus.sample_rate, options['fade_out'])
                                sub = dict(sub, _podcast_reader=decoder)
                            self.podcast_ready.emit((sub, "stream+" + url, ""))
                        except Exception:
                            self.podcast_ready.emit((sub, "", "No se pudo preparar el audio del episodio RSS"))
                    return
                folder = os.path.join(DATA_DIR, "podcasts")
                os.makedirs(folder, exist_ok=True)
                ext = os.path.splitext(urllib.parse.urlsplit(url).path)[1].lower()
                if ext not in VALID_AUDIO_EXTENSIONS or ext == ".rot":
                    ext = ".mp3"
                path = os.path.join(folder, hashlib.sha256(url.encode()).hexdigest() + ext)
                if not os.path.isfile(path):
                    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as out:
                        temp_path = out.name
                        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Servicios Radio Broadcaster"}), timeout=30) as response:
                            size = 0
                            announced = str(getattr(response,'headers',{}).get('Content-Length','')).strip()
                            expected = int(announced) if announced.isascii() and announced.isdigit() else None
                            while True:
                                chunk = response.read(65536)
                                if not chunk:
                                    break
                                size += len(chunk)
                                if size > 1024 * 1024 * 1024:
                                    raise ValueError("Episodio demasiado grande")
                                out.write(chunk)
                        if not size:
                            raise ValueError("Episodio vacío")
                        if expected is not None and size != expected:
                            raise ValueError(f"Descarga incompleta del episodio: {size} de {expected} bytes")
                    with open(temp_path, "rb") as check:
                        magic = check.read(16)
                    if not (magic.startswith(b"ID3") or magic.startswith(b"OggS") or magic.startswith(b"fLaC")
                            or magic.startswith(b"RIFF") or (len(magic) > 1 and magic[0] == 0xFF and magic[1] & 0xE0 == 0xE0)):
                        raise ValueError("El episodio descargado no es audio (la URL no sirvió un mp3)")
                    os.replace(temp_path, path)
                    temp_path = None
                subscribers = inflight.pop(job_key, [])
                log.warning("Podcast descargado: nombre=%s archivo=%s", ev.get("name"), path)
                if not prefetch:
                    self.podcast_ready.emit((ev, path, ""))
                for sub in subscribers:
                    self.podcast_ready.emit((sub, path, ""))
            except Exception as exc:
                subscribers = inflight.pop(job_key, [])
                log.error("Podcast: error al descargar: nombre=%s url=%s error=%s", ev.get("name"), ev.get("param"), exc, exc_info=True)
                if not prefetch:
                    self.podcast_ready.emit((ev, "", str(exc)))
                for sub in subscribers:
                    self.podcast_ready.emit((sub, "", str(exc)))
            finally:
                if temp_path:
                    try:
                        os.unlink(temp_path)
                    except OSError:
                        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                        pass
        threading.Thread(target=worker, daemon=True).start()

    def _finish_podcast_download(self, result):
        ev, path, error = result
        ticket = ev.get("_podcast_wait")
        if ticket is not None:
            pending = self._pending_scheduled_events
            index = next((i for i, item in enumerate(pending) if item.get("_podcast_wait") is ticket), None)
            if index is None:  # caducó, se canceló o ya se procesó el resultado
                return
            if self._event_wait_expired(pending[index]):
                self._check_pending_expiry()
                return
            if not error:
                ready = dict(pending[index], action="Reproducir Archivo de Audio...", param=path,
                             _podcast_fade_feed=ev.get('param'))
                ready.pop("_podcast_wait", None)
                if ev.get('_podcast_reader') is not None:
                    ready['_podcast_reader'] = ev['_podcast_reader']
                pending[index] = ready
                return
            del pending[index]
        if error:
            logging.getLogger("programme").warning("Podcast no reproducido: nombre=%s motivo=%s", ev.get("name"), error)
            accessibility.speak_player("Error en podcast: " + error, interrupt=True)
            return
        ready = dict(ev, action="Reproducir Archivo de Audio...", param=path, _podcast_fade_feed=ev.get('param'))
        if ready.get("immediate"):
            self._execute_immediate_event(ready)
        elif ready.get("kind") != "Superpuesto" and (self._automatic_time_is_playing() or self._hidden_event_active()):
            self._queue_pending_events([ready])
        else:
            self._execute_scheduled_event(ready)

    def _execute_scheduled_event(self, ev):
        ev = play_instead_of_insert(ev)
        logging.getLogger("programme").warning("Evento solicitado: nombre=%s accion=%s inmediato=%s manual=%s espera=%s relay=%s dtmf=%s", ev.get("name"), ev.get("action"), ev.get("immediate"), ev.get("_manual_dispatch"), ev.get("_wait_for_tracks"), getattr(self, "relay_live", False), getattr(self, "_dtmf_active", False))
        if self._event_wait_expired(ev) and not ev.get("_manual_dispatch"):
            logging.getLogger("programme").warning("Evento descartado antes de ejecutar: nombre=%s accion=%s motivo=tiempo de espera agotado", ev.get("name"), ev.get("action"))
            accessibility.speak_player(f"Evento {ev.get('name', 'sin nombre')}: tiempo de espera agotado. Evento descartado.", interrupt=False)
            self._resume_programme_if_idle()
            return
        if ev.get("disabled", False):
            return
        if ev.get('_promo_quantity') and not self._promos_still_eligible(ev):
            if ev.get('_planner_m3u_checked'):
                self._restore_planner_after_promo(self.audio_engine.player_principal)
            return
        if ev.get('_enlatado_show') and not self._enlatado_still_eligible(ev):
            self._resume_programme_if_idle()
            return
        delayed = not ev.get("immediate") and not ev.get("_manual_dispatch")
        if delayed and ev.get("_podcast_wait"):
            # Algunos caminos antiguos sacan directamente la cabeza de la cola.
            # Un resultado pendiente vuelve al mismo lugar, sin repetir descarga.
            self._queue_pending_events([ev], front=True)
            return
        if delayed and not native_scheduler.queued_event_priority(ev) and self._high_priority_pending():
            self._queue_pending_events([ev])
            return
        if ev.get("action") in ("Activar recepción remota", "Desactivar recepción remota", "Activar todas las recepciones remotas", "Desactivar todas las recepciones remotas"):
            # La casilla de grabar también vale para recepciones remotas: la
            # grabación dura lo que dure la recepción (Rubén, dic 2026).
            self._finish_event_recording("principal")
            self._start_event_recording(ev)
            self._execute_event_action(ev)
            if ev.get("record_event") and getattr(self, "_event_recording_owned", False):
                activate = ev.get("action", "").startswith("Activar")
                receivers = self.audio_engine.master_bus.remote_audio.receivers
                try:
                    indices = range(10) if "todas" in ev.get("action", "") else (int(ev.get("param")) - 1,)
                except (TypeError, ValueError):
                    indices = ()
                for index in indices:
                    if activate and 0 <= index < 10 and receivers[index].automatic_active:
                        self._event_recording_owners[("remote", index)] = index
            self._check_event_recording()
            return
        if ev.get("immediate") and not ev.get("_immediate_dispatch"):
            self._execute_immediate_event(ev)
            return
        if ev.get("action") == "Reproducir podcast (RSS)":
            if self._event_lock and ev.get("kind") != "Superpuesto":
                self._blocked_events.append(dict(ev, _queued_at=ev.get("_queued_at", time.monotonic())))
                accessibility.speak_player(f"Evento bloqueado: {ev.get('name', 'sin nombre')}", interrupt=False)
            elif delayed:
                ev = dict(ev, _podcast_wait=object())
                self._queue_pending_events([ev], front=True)
                self._download_podcast_event(ev)
            else:
                self._download_podcast_event(dict(ev))
            return
        overlay = ev.get("kind") == "Superpuesto"
        if (ev.get("m3u_principal") is True and _event_m3u_waits_for_end(ev) and
                not ev.get("_manual_dispatch") and
                (self._programme_track_busy() or self._automatic_time_is_playing() or
                 self._automatic_remote_busy() or getattr(self, "relay_live", False))):
            wait = dict(ev)
            for key in ("_wait_for_tracks", "_queue_dispatch", "_crossfade_dispatch"):
                wait.pop(key, None)
            self._queue_pending_events([wait], front=True)
            return
        # All delayed non-overlay events must respect active programme playback.
        if (not overlay and not ev.get("immediate") and not ev.get("_manual_dispatch") and not ev.get("_crossfade_dispatch")
                and ((self._programme_track_busy() and not ev.get("_queue_dispatch")) or self._automatic_remote_busy() or ev.get("_wait_for_tracks"))):
            logging.getLogger("programme").warning("Evento recolocado: nombre=%s motivo=ocupado programa=%s remoto=%s espera=%s", ev.get("name"), self._programme_track_busy(), self._automatic_remote_busy(), ev.get("_wait_for_tracks"))
            self._queue_pending_events([ev], front=True)
            return
        if not overlay and self._event_lock:
            self._blocked_events.append(dict(ev, _queued_at=ev.get("_queued_at", time.monotonic())))
            accessibility.speak_player(f"Evento bloqueado: {ev.get('name', 'sin nombre')}", interrupt=False)
            return
        if ev.get("_publicidad"):
            self._execute_publicidad_event(ev)
            return
        if ev.get('_promo_quantity'):
            ev = self._prepare_promos_event(ev)
            if ev is None:
                deck = self.audio_engine.player_principal
                if (getattr(self,'_planner_m3u_owner',None) == (deck,deck._play_token)
                        and not deck.is_playing and self._continue_event_m3u()):
                    return
                self._resume_programme_if_idle()
                return
        action = ev.get("action", "")
        if not overlay and ("Reproducir Archivo" in action or "Locución Horaria" in action
                            or action in ("Reproducir rotación (.rot)", "Emitir secuencia DTMF", "Iniciar retransmisión")):
            self._cancel_remote_event_playback()
        if (not overlay and self.relay_live and self.relay.thread and self.relay.thread.is_alive()
                and ("Reproducir Archivo" in action or "Locución Horaria" in action
                     or action in ("Reproducir rotación (.rot)", "Emitir secuencia DTMF"))):
            self._dtmf_active = True
            self._pause_relay_for_event()
        logging.getLogger("programme").warning("Evento ejecutado: nombre=%s accion=%s inmediato=%s", ev.get("name"), action, ev.get("immediate"))
        self._check_event_recording()
        if not overlay and ev.get("action") != "Detener retransmisión":
            self._finish_event_recording("principal")
        before = set(id(d) for d in self._overlay_decks)
        self._start_event_recording(ev)
        try:
            if overlay:
                self._play_overlay_event(ev)
            else:
                self._execute_event_action(ev)
        finally:
            if ev.get("record_event") and getattr(self, "_event_recording_owned", False):
                owners = self._event_recording_owners
                if overlay:
                    for deck in self._overlay_decks:
                        if id(deck) not in before and deck.is_playing:
                            owners[id(deck)] = (deck, deck._play_token)
                elif ev.get("action") == "Iniciar retransmisión":
                    if self.relay.thread and self.relay.thread.is_alive():
                        owners["relay"] = self.relay.thread
                elif self._hidden_event_active():
                    owners["principal"] = self._hidden_event_playback
                self._check_event_recording()
            if self._dtmf_active and not self._hidden_event_active() and not self.audio_engine.player_principal.is_playing:
                QTimer.singleShot(0, self._dtmf_next)

    def _pause_relay_for_event(self):
        """Pausa la retransmisión para que entre un evento: con fundidos
        globales activos baja con el fundido de salida mientras el evento
        entra, en vez de cortarla en seco (Rubén, dic 2026); sin fundido,
        la pausa en el acto como antes."""
        fades = self.audio_engine.fade_settings
        seconds = max(0.0, float(fades.get("out", 0))) if fades.get("enabled") else 0.0
        if seconds > 0 and self.relay.pause_stream(seconds):
            delay_ms = int(seconds * 1000) + 400
            QTimer.singleShot(delay_ms, self._clear_relay_source_if_paused)
        else:
            self.relay.local_break.set()
            self.audio_engine.master_bus.clear_source("relay")

    def _clear_relay_source_if_paused(self):
        if self.relay.local_break.is_set():
            self.audio_engine.master_bus.clear_source("relay")

    def _start_event_recording(self, ev):
        if ev.get("record_event", False) and not self.audio_engine.recorder.is_recording:
            self._toggle_recording()
            self._event_recording_owned = self.audio_engine.recorder.is_recording
            self._event_recording_owners = {}

    def _finish_event_recording(self, key):
        getattr(self, "_event_recording_owners", {}).pop(key, None)
        self._check_event_recording()

    def _check_event_recording(self):
        if not getattr(self, "_event_recording_owned", False):
            return
        owners = self._event_recording_owners
        for key, state in list(owners.items()):
            if key == "relay":
                alive = state is self.relay.thread and state.is_alive() and not self.relay.stop_event.is_set()
            elif isinstance(key, tuple):
                alive = self.audio_engine.master_bus.remote_audio.receivers[state].automatic_active
            else:
                deck, token = state
                alive = deck.is_playing and deck._play_token == token
            if not alive:
                owners.pop(key, None)
        if not owners:
            self._event_recording_owned = False
            if self.audio_engine.recorder.is_recording:
                self._toggle_recording()

    @staticmethod
    def _event_scheduled_elapsed(ev):
        """Segundos desde la hora programada del evento (0 si no la tiene).
        Usa el mayor de los relojes monotónico y de pared, como la espera."""
        values = []
        queued = ev.get("_queued_at")
        if queued is not None:
            values.append(time.monotonic() - queued)
        wall = ev.get("_queued_wall")
        if wall is not None:
            values.append(time.time() - wall)
        return max(0.0, *values) if values else 0.0

    def _protect_event(self, ev, owner):
        if ev.get("block"):
            duration = max(0, int(ev.get("block_duration_seconds", int(ev.get("block_minutes", 0)) * 60)))
            deadline = None
            if duration:
                # El plazo cuenta desde la hora PROGRAMADA del evento, no desde
                # que suena. Sin hora programada (ejecutado a mano desde la
                # lista) cuenta desde que empieza.
                elapsed = self._event_scheduled_elapsed(ev)
                remaining = duration - elapsed
                if remaining <= 0:
                    logging.getLogger("programme").warning("Bloqueo no activado: nombre=%s ya pasó el plazo desde la hora programada (%.1fs de %ss)", ev.get("name"), elapsed, duration)
                    return
                deadline = time.monotonic() + remaining
            self._event_lock = (owner, None if owner == "relay" else owner._play_token, deadline)
            accessibility.speak_player("Bloqueo de eventos activado", interrupt=False)

    def _event_m3u_started_marks(self, marks, deck, path):
        """Envuelve la marca de inicio de un evento M3U para que cada pista de
        la lista pase por el Presentador y las AutoIntros, igual que cuando
        suena desde la Lista Principal (Rubén, dic 2026)."""
        prev_mark = marks["started"]
        def started(prev_mark=prev_mark, deck=deck, path=path):
            prev_mark()
            self.intro_music_started.emit(deck, path, deck._play_token)
        marks["started"] = started

    def _event_track_fades(self, path, podcast_feed=None):
        e = self.audio_engine
        if podcast_feed is not None:
            fades, options = e.podcast_fade_options(podcast_feed)
            self._current_track_fades = dict(fades)
            return options
        fades = e.fades_for(path)
        self._current_track_fades = dict(fades)
        return dict(fade_curve=fades.get("curve", e.fade_settings.get("curve", "linear")),
                    fade_in=fades["in"] if fades["enabled"] else 0,
                    fade_out=fades["out"] if fades["enabled"] else 0,
                    overlap=fades["overlap"] if fades["enabled"] else 0,
                    trim_silence=e.should_trim_silence(path),
                    silence_db=e.fade_settings.get("silence_db", -50))

    def _replace_principal_for_event_m3u(self, entries, source, first_row):
        self._playlist_replace(entries, source, self.deck_principal_list, announce=False)
        self._event_m3u_principal_source = source
        self._programme_deck = 1
        self._playing_row = first_row
        self.list_tracks.setCurrentRow(first_row)

    def _track_principal_event_m3u_row(self, raw):
        source = getattr(self, "_event_m3u_principal_source", None)
        if not source or self._playlist_file != source:
            return
        for row in range(self._playing_row + 1, self.list_tracks.count()):
            if self.list_tracks.get_item_path(self.list_tracks.item(row)) == raw:
                self._playing_row = row
                self.list_tracks.setCurrentRow(row)
                break

    def _promo_due_at_planner_m3u_boundary(self,deck,token):
        if (getattr(self,'_planner_m3u_owner',None) != (deck,token)
                or self._event_lock or self.audio_engine.scheduler_paused
                or self._protected_hourly_in_progress() or self._automatic_remote_busy()
                or not self._pending_scheduled_events or getattr(self,'_stop_after_track',None)==(deck.deck_num,token)
                or getattr(getattr(self,'_publicidad_runtime',None),'state',None) is not None):
            return False
        head = self._pending_scheduled_events[0]
        waiting = list(head.get('_wait_for_tracks') or ())
        return (head.get('_promo_quantity') and not head.get('immediate')
                and waiting in ([],[(deck.deck_num,token)]) and self._promos_still_eligible(head))

    def _save_planner_m3u_for_promo(self,deck,token,current_path=None,start_seconds=None,options=None):
        if (getattr(self,'_planner_m3u_owner',None) != (deck,token) or token != deck._play_token
                or getattr(self,'_stop_after_track',None)==(deck.deck_num,token)):
            return None
        entries = tuple(self._event_m3u_remaining)
        if not entries and current_path is None:
            return None
        state = dict(remaining=entries,source=getattr(self,'_event_m3u_principal_source',None),
                     row=self._playing_row, path=current_path, offset=start_seconds, options=options)
        self._planner_m3u_suspended = state
        return state

    @staticmethod
    def _planner_m3u_item_signature(path):
        try:
            stat = os.stat(path)
        except OSError:
            return None
        return stat.st_size,stat.st_mtime_ns

    def _planner_m3u_item_unchanged(self,path,signature):
        if signature is not None and self._planner_m3u_item_signature(path) == signature:
            return True
        if signature is None and virtual_spec(path) is not None:
            return True
        logging.getLogger('programme').warning('M3U del Planificador: no se retoma una pista que cambió durante la tanda')
        return False

    def _park_planner_for_immediate_promo(self,event,after):
        """Consume precisely the PCM already offered before switching sources."""
        if not event.get('_promo_tracks') or event.get('_planner_m3u_checked'):
            return False
        deck = self.audio_engine.player_principal
        token = deck._play_token
        if getattr(self,'_planner_m3u_owner',None) != (deck,token):
            return False
        if not deck.is_playing:
            self._save_planner_m3u_for_promo(deck,token)
            return False
        path = deck.current_track
        options = self._event_track_fades(path)
        state = self._save_planner_m3u_for_promo(deck,token,path,0.,options)
        if state is None:
            return False
        saved = deck.park_for_promo(token)
        if saved is None:
            state['path'] = None  # Finished naturally while we captured the boundary.
            return False
        position,at_end = saved
        state.update(offset=position,path=None if at_end else path,stat=self._planner_m3u_item_signature(path))
        bus = self.audio_engine.master_bus
        self._immediate_fade_active = True
        since = time.monotonic()
        def drain():
            if self._planner_m3u_suspended is not state or deck._play_token != token+1:
                self._immediate_fade_active = False
                return  # Manual changes must not be undone by a pending promo.
            if self.relay_live or self._automatic_remote_busy() or self._protected_hourly_in_progress():
                self._planner_m3u_suspended = None
                self._immediate_fade_active = False
                return
            waiting = bus.source_buffer_frames(deck.source_id)
            if waiting and time.monotonic()-since < .55:
                QTimer.singleShot(8,drain)
                return
            if waiting:
                state['offset'] = max(0.,position-waiting/bus.sample_rate)
                state['path'] = path
            self._immediate_fade_active = False
            event['_planner_m3u_checked'] = True
            after()
        QTimer.singleShot(0,drain)
        return True

    def _on_planner_promo_track_finished(self,deck_num,token):
        promo = getattr(self,'_planner_m3u_promo',None)
        if not promo or promo[0].deck_num != deck_num or promo[1] != token:
            return False
        if (promo[0] is not self.audio_engine.player_principal or promo[0]._play_token != token
                or promo[0].is_playing or self.relay_live or self._automatic_remote_busy()
                or self._protected_hourly_in_progress() or getattr(self,'_stop_after_track',None)==(deck_num,token)):
            return False
        head = self._pending_scheduled_events[0] if self._pending_scheduled_events else None
        if (head and (head.get('_informativo_due') or head.get('_publicidad') or native_scheduler.queued_event_priority(head))
                and not self._event_wait_expired(head) and self._pending_event_dispatch_blocker() is None):
            self._planner_m3u_suspended = None
            self._planner_m3u_promo = None
            return False  # Preserve the existing news/ads/high-priority takeover.
        if self._event_m3u_remaining and self._continue_event_m3u():
            return True
        return self._restore_planner_after_promo(promo[0])

    def _restore_planner_after_promo(self,deck):
        state = getattr(self,'_planner_m3u_suspended',None)
        self._planner_m3u_suspended = None
        self._planner_m3u_promo = None
        if not state:
            return False
        if state['source'] and self._playlist_file != state['source']:
            return False  # The operator replaced Principal while the promo played.
        self._event_m3u_remaining = deque(state['remaining'])
        self._promo_playout_sources = {}
        self._event_m3u_principal_source = state['source']
        if state['source'] and 0 <= state['row'] < self.list_tracks.count():
            self._playing_row = state['row']
            self.list_tracks.setCurrentRow(state['row'])
        self._planner_m3u_owner = (deck,deck._play_token)
        path = state['path']
        if path and self._planner_m3u_item_unchanged(path,state.get('stat')):
            e = self.audio_engine
            self._event_track_fades(path)
            deck.play_track(path,-2,audio_config.principal_volume,engine=e,use_dsp=audio_config.emision_use_dsp,
                            send_to_broadcast=True,config=audio_config,resume_at=state['offset'],**state['options'])
            self._mark_hidden_event()
            self._planner_m3u_owner = self._hidden_event_playback
            logging.getLogger('programme').warning('M3U del Planificador: retoma la pista en %.3fs',state['offset'])
            return True
        if self._continue_event_m3u():
            logging.getLogger('programme').warning('M3U del Planificador: continúa después de la tanda de promos')
            return True
        self._planner_m3u_owner = None
        return False

    def _continue_event_m3u(self, crossfade=False):
        old = self.audio_engine.player_principal
        token = old._play_token
        planner = getattr(self,'_planner_m3u_owner',None) == (old,token)
        promo = getattr(self,'_planner_m3u_promo',None) == (old,token)
        if crossfade and (planner or promo) and any(
                deck is not old and deck.is_playing for deck in self.audio_engine.principal_decks):
            # Two adjacent overlap windows can be longer than a short clip.
            # The normally retiring deck still owns the end of the earlier file.
            return False
        while self._event_m3u_remaining:
            raw = self._event_m3u_remaining.popleft()
            source = getattr(self,'_promo_playout_sources',{}).get(raw)
            if source and not self._promo_source_valid_now(source):
                continue
            path, _, error = self._resolve_playable_path(raw)
            if error or not path or not (os.path.isfile(path) or virtual_spec(path) is not None):
                continue
            if getattr(self, "_event_m3u_principal_source", None):
                if getattr(self, "_pause_return_due", None) and self._presenter_m3u_pause_due(path):
                    # Let the current indicativo finish first, then place the voice before the song.
                    if crossfade or self._hold_m3u_for_pause_return(self._continue_event_m3u):
                        self._event_m3u_remaining.appendleft(raw)
                        return True
                self._track_principal_event_m3u_row(raw)
            previous = self.audio_engine.player_principal
            if crossfade:
                self.audio_engine.player_principal = next(d for d in self.audio_engine.principal_decks if d is not previous)
            deck = self.audio_engine.player_principal
            deck.play_track(path, -2, audio_config.principal_volume, engine=self.audio_engine, use_dsp=audio_config.emision_use_dsp, send_to_broadcast=True, config=audio_config,
                            on_started=lambda deck=deck, path=path: self.intro_music_started.emit(deck, path, deck._play_token),
                            **self._event_track_fades(path))
            self._mark_hidden_event()
            if planner:
                self._planner_m3u_owner = self._hidden_event_playback
            if promo:
                self._planner_m3u_promo = self._hidden_event_playback
            if "principal" in getattr(self, "_event_recording_owners", {}):
                self._event_recording_owners["principal"] = self._hidden_event_playback
            if self._event_lock and self._event_lock[0] is previous:
                self._event_lock = (deck, deck._play_token, self._event_lock[2])
            return True
        return False

    def _execute_event_action(self, ev):
        ev = play_instead_of_insert(ev)
        self.audio_engine.master_bus.remote_previous_transition = None
        action = ev.get("action", "")
        param = ev.get("param", "")

        if action in ("Activar recepción remota", "Desactivar recepción remota", "Activar todas las recepciones remotas", "Desactivar todas las recepciones remotas"):
            try:
                activate = action.startswith("Activar")
                receivers = self.audio_engine.master_bus.remote_audio.receivers
                indices = range(10) if "todas" in action else (int(param)-1,)
                for index in indices:
                    if not 0 <= index < 10:
                        raise ValueError("Recepción fuera de rango")
                    receiver = receivers[index]
                    if activate and "todas" in action and not (receiver.token and (receiver.address or receiver.bridge_host)):
                        continue
                    if activate and action == "Activar recepción remota" and (ev.get("connection_enabled") or ev.get("dtmf_enabled")):
                        self._arm_remote_event_tones(index, ev)
                    else:
                        self._clear_event_tones(index)
                        self._transition_remote_event(index, activate, ev)
                # El nombre del evento llega al encoder también al activar o
                # desactivar un receptor (Rubén, dic 2026).
                self._send_event_metadata(ev)
            except Exception:
                logging.getLogger(__name__).exception("Error en evento de recepción remota")
            return

        if action == "Activar y desactivar línea de entrada":
            try:
                code = ev.get("dtmf_code", "*").upper()
                if (ev.get("dtmf_enabled", False) and ev.get("tone_type", "DTMF") == "DTMF"
                        and (not code or any(c not in "0123456789ABCD*#" for c in code))):
                    raise ValueError("Secuencia DTMF inválida")
                connect_code = ev.get("connection_code", "#").upper()
                connection_mf = ev.get("connection_type", ev.get("tone_type", "DTMF")) == "MF"
                if (ev.get("connection_enabled", False) and not connection_mf
                        and (not connect_code or any(c not in "0123456789ABCD*#" for c in connect_code))):
                    raise ValueError("Secuencia de conexión inválida")
                line = max(1, min(INPUT_COUNT, int(ev.get("connection_line", 1))))
                self._arm_line_event_tones(line, ev)
                self._send_event_metadata(ev)
            except Exception:
                logging.getLogger(__name__).exception("Error en evento de línea de entrada")
            return

        if action in ("Emitir secuencia DTMF", "Iniciar retransmisión", "Detener retransmisión"):
            relay_started = False
            try:
                if action == "Emitir secuencia DTMF":
                    gen = DTMFGenerator()
                    sequence = param.strip().upper()
                    if not sequence or len(sequence) > 128 or any(c not in gen.key_mapping for c in sequence):
                        raise ValueError("Secuencia DTMF inválida")
                    folder = os.path.join(DATA_DIR, "tonos_dtmf")
                    os.makedirs(folder, exist_ok=True)
                    path = os.path.join(folder, "evento_" + uuid.uuid5(uuid.NAMESPACE_OID, sequence).hex + ".wav")
                    with wave.open(path, "wb") as wav:
                        wav.setnchannels(1)
                        wav.setsampwidth(2)
                        wav.setframerate(gen.sample_rate)
                        wav.writeframes(gen.sequence_pcm(sequence))
                    self._silence_timer.stop()
                    self._intro_timer.stop()
                    self.audio_engine.stop_principal()
                    self._execute_scheduled_event(dict(ev, action="Reproducir Archivo de Audio...", param=path))
                    return
                elif action == "Iniciar retransmisión":
                    if not param.lower().startswith(("http://", "https://")) or not urllib.parse.urlsplit(param).netloc:
                        raise ValueError("No se pudo iniciar la retransmisión")
                    keep_relay = (self.relay_live and self.relay.thread is not None
                                  and self.relay.thread.is_alive()
                                  and not self.relay.stop_event.is_set()
                                  and getattr(self, "_relay_url", "") == param)
                    if not keep_relay and self.relay.thread and self.relay.thread.is_alive():
                        self.relay.shutdown()
                        if self.relay.thread.is_alive():
                            raise ValueError("La retransmisión anterior todavía se está cerrando")
                        self.relay_live = False
                    code = ev.get("dtmf_code", "*").upper()
                    if ev.get("dtmf_enabled", False) and ev.get("tone_type", "DTMF") == "DTMF" and (not code or any(c not in "0123456789ABCD*#" for c in code)):
                        raise ValueError("Secuencia DTMF inválida")
                    mf = ev.get("tone_type") == "MF"
                    self.relay.latency_ms = ev.get("relay_latency_ms", 600)
                    self.relay.silence_enabled = ev.get("silence_enabled", False)
                    self.relay.silence_threshold = max(-80, min(-10, int(ev.get("silence_threshold", -45))))
                    self.relay.silence_seconds = max(1, min(300, int(ev.get("silence_seconds", 5))))
                    self.relay.tone_action = ev.get("tone_action", "Ejecutar eventos pendientes")
                    self.relay.connection_open_line = ev.get("connection_open_line", self.relay.tone_action == "Activar línea de entrada")
                    self.relay.disconnect_close_line = ev.get("disconnect_close_line", self.relay.tone_action == "Desactivar línea de entrada")
                    self.relay.connection_line = max(1, min(3, int(ev.get("connection_line", ev.get("tone_line", 1)))))
                    if self.relay.tone_action in ("Detener retransmisión", "Activar línea de entrada", "Desactivar línea de entrada"):
                        self.relay.tone_action = "Sin acción"
                    self.relay.tone_line = max(1, min(3, int(ev.get("tone_line", 1))))
                    self.relay.detector = (LowMFSequenceDetector([ev.get("mf_d_hz",50)],ev.get("mf_d_seconds",2)) if mf else DTMFDetector(code)) if ev.get("dtmf_enabled", False) else None
                    connect_code = ev.get("connection_code", "#").upper()
                    connection_mf = ev.get("connection_type", ev.get("tone_type", "DTMF")) == "MF"
                    if ev.get("connection_enabled", False) and not connection_mf and (not connect_code or any(c not in "0123456789ABCD*#" for c in connect_code)):
                        raise ValueError("Secuencia de conexión inválida")
                    self.relay.connection_detector = (LowMFSequenceDetector([ev.get("mf_c_hz",25)],ev.get("mf_c_seconds",2)) if connection_mf else DTMFDetector(connect_code)) if ev.get("connection_enabled", False) else None
                    self.relay.connection_timeout = max(1, min(1440, int(ev.get("connection_wait", 5)))) * 60
                    self.relay.external_connection = bool(ev.get("connection_enabled") and ev.get("connection_source","url") != "url")
                    self.relay.external_disconnect = bool(ev.get("dtmf_enabled") and ev.get("disconnect_source","url") != "url")
                    self.relay.external_connection_ready.clear()
                    self._arm_remote_event_tones(-1, ev, relay_event=True)
                    if not keep_relay and not self.relay.start_stream(param, -2):
                        raise ValueError("No se pudo iniciar la retransmisión")
                    self._relay_url = param
                    self._relay_metadata_event = dict(ev)
                    self._send_event_metadata(ev)
                    self._protect_event(ev, "relay")
                    relay_started = True
                elif action == "Detener retransmisión":
                    fades = self.audio_engine.fade_settings
                    seconds = max(0.0, float(fades.get("out", 0))) if fades.get("enabled") and self.relay_live else 0
                    self._resume_after_relay_stop = bool(seconds and self.relay.thread and self.relay.thread.is_alive())
                    self.relay.stop_stream(fade_seconds=seconds)
                    if not self._resume_after_relay_stop:
                        self.relay_live = False
                        if not self._pending_scheduled_events and not self._blocked_events and not self.audio_engine.player_principal.is_playing:
                            if getattr(self, "_priority_queue", []):
                                self._next_track_deck(1, auto_advance=True)
                            elif self.list_tracks.count():
                                self._play_deck(1)
            except Exception as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                accessibility.speak_player(f"Error en evento: {exc}", interrupt=True)
            # Con la retransmisión recién iniciada los eventos en cola esperan a que
            # acabe (antes se lanzaba el siguiente encima, p. ej. el informativo).
            if self._pending_scheduled_events and not relay_started:
                self._execute_scheduled_event(self._pending_scheduled_events.popleft())
            return

        if ("Reproducir Archivo" in action or action == "Reproducir rotación (.rot)") and param:
            promo_tracks = ev.get('_promo_tracks')
            if promo_tracks:
                deck = self.audio_engine.player_principal
                preserve = getattr(self,'_save_planner_m3u_for_promo',None)
                if preserve is not None and not deck.is_playing and not getattr(self,'_planner_m3u_suspended',None):
                    preserve(deck,deck._play_token)
            else:
                self._planner_m3u_suspended = None
            self._planner_m3u_owner = None
            self._planner_m3u_promo = None
            self._promo_playout_sources = ev.get('_promo_sources',{}) if promo_tracks else {}
            self._event_m3u_remaining = deque()
            self._event_m3u_principal_source = None
            if param.lower().endswith(".m3u") or promo_tracks:
                load_principal = (ev.get("m3u_principal") is True and
                                  _supports_event_m3u_principal(action, param, ev.get("kind")))
                prepared = ev.get("_prepared_m3u")
                entries = deque(promo_tracks or (prepared if prepared is not None else self._expand_m3u_files([param])))
                if ev.get("_prepared_m3u_first"):
                    entries.appendleft(ev["_prepared_m3u_first"])
                visible_entries = ev.get("_prepared_m3u_visible", list(entries)) if load_principal else None
                first_row = len(visible_entries) - len(entries) if visible_entries is not None else 0
                while entries:
                    raw_entry = entries.popleft()
                    source = self._promo_playout_sources.get(raw_entry)
                    if source and not self._promo_source_valid_now(source):
                        first_row += 1
                        continue
                    resolved_path, is_random, err_msg = self._resolve_playable_path(raw_entry)
                    if not err_msg and resolved_path and (os.path.isfile(resolved_path) or virtual_spec(resolved_path) is not None):
                        if (visible_entries is not None and not ev.get("immediate") and not ev.get("_manual_dispatch")
                                and getattr(self, "_pause_return_due", None) and self._presenter_m3u_pause_due(resolved_path)
                                and self._hold_m3u_for_pause_return(lambda ev=dict(ev): self._execute_event_action(ev))):
                            return
                        self._event_m3u_remaining = entries
                        if visible_entries is not None:
                            self._replace_principal_for_event_m3u(visible_entries, param, first_row)
                        break
                    first_row += 1
                else:
                    resolved_path, is_random, err_msg = None, False, "Lista vacía o inaccesible"
            else:
                resolved_path, is_random, err_msg = self._resolve_playable_path(param, int(ev.get("rot_position", 0)), ev.get("rot_mode") == "Aleatoria")
            if not err_msg and resolved_path and (resolved_path.startswith("stream+") or os.path.exists(resolved_path) or virtual_spec(resolved_path) is not None):
                if self.audio_engine.player_sintonias.is_playing:
                    self.audio_engine.player_sintonias.stop()
                    self._set_deck_status(2, "Detenido")

                self._silence_timer.stop()
                self._intro_timer.stop()
                if ev.get("_prepared_m3u_first") and not ev.get("_prepared_music_handoff"):
                    active_deck = self.audio_engine.player_principal
                    for other in self.audio_engine.principal_decks:
                        if other is not active_deck:
                            other.stop()
                            self.audio_engine.master_bus.clear_source(other.source_id)
                    self.audio_engine.player_intro.stop()
                    self.audio_engine.master_bus.clear_source(self.audio_engine.player_intro.source_id)
                elif self._crossfading:
                    # Solape (p. ej. tras la locución horaria): el evento arranca en el
                    # otro deck de Principal y la locución termina su cola en el suyo.
                    e = self.audio_engine
                    self._intro_timer.stop()
                    e.player_intro.stop()
                    e.master_bus.clear_source(e.player_intro.source_id)
                    e.player_principal = next(deck for deck in e.principal_decks if deck is not e.player_principal)
                else:
                    e = self.audio_engine
                    displaced = [d for d in [*e.principal_decks, e.player_intro] if d.is_playing]
                    free = next((d for d in e.principal_decks if not d.is_playing), None)
                    fades = getattr(self, "_current_track_fades", None) or e.fade_settings
                    seconds = float(fades.get("out", 0)) if fades.get("enabled") else 0
                    if displaced and free is not None and seconds > 0 and ev.get("_queue_dispatch"):
                        # La pista desplazada (la siguiente de la lista, que ya había
                        # arrancado en el otro deck) baja con fundido y se para ya en
                        # silencio: el evento entra sin corte brusco (Rubén, dic 2026).
                        e.player_principal = free
                        def _stop_displaced(decks=displaced):
                            for d in decks:
                                d.stop()
                                e.master_bus.clear_source(d.source_id)
                        self._fade_out_decks_then(seconds, _stop_displaced, decks=displaced, curve=fades.get("curve", "linear"))
                    else:
                        e.stop_principal()
                # Preserve the programme cursor while the scheduled file plays.
                self._playing_start_dt = None
                self._playing_duration_sec = 0.0

                marks = event_start_marks(ev.get("name"), logging.getLogger("programme"))
                if ev.get("immediate") and not ev.get("_manual_dispatch") and ev.get("_queued_at") is not None:
                    after_first_submit = marks["started"]
                    def record_first_submit():
                        after_first_submit()
                        logging.getLogger("programme").warning(
                            "Evento %s: detección/cola -> primer audio enviado al mezclador +%d ms",
                            ev.get("name"), round((time.monotonic() - ev["_queued_at"]) * 1000))
                    marks["started"] = record_first_submit
                finish_mono = ev.get("_finish_mono")
                if finish_mono is not None:
                    prev_started_mark = marks["started"]
                    def started_mark_with_gap(prev_mark=prev_started_mark, t0=finish_mono, ev_name=ev.get("name")):
                        logging.getLogger("programme").warning(
                            "Evento %s: fin de pista -> primer audio en %d ms",
                            ev_name, round((time.monotonic() - t0) * 1000))
                        prev_mark()
                    marks["started"] = started_mark_with_gap
                if param.lower().endswith(".m3u"):
                    self._event_m3u_started_marks(marks, self.audio_engine.player_principal, resolved_path)
                enlatado = bool(ev.get('_enlatado_show'))
                if enlatado:
                    def mark_enlatado_started(mark=marks['started'], event=ev):
                        mark()
                        self._send_event_metadata(event)
                    marks['started'] = mark_enlatado_started
                ready_immediate = ev.pop('_decoded_immediate', None)
                if ready_immediate is not None and ready_immediate[0] == resolved_path:
                    prepared_audio = {'prepared_audio': lambda candidate: ready_immediate[1] if candidate == resolved_path else None}
                elif (getattr(self, '_scheduled_audio_prep', None) is not None
                      and not ev.get('_manual_dispatch') and ev.get('_queued_at') is not None):
                    prepared_audio = {'prepared_audio': self._scheduled_audio_prep.take}
                else:
                    prepared_audio = {}
                if ev.get('_podcast_reader') is not None:
                    prepared_audio['prepared_stream'] = ev['_podcast_reader']
                podcast_feed = ev.get('_podcast_fade_feed')
                track_fades = (self._event_track_fades(resolved_path, podcast_feed) if podcast_feed is not None
                               else self._event_track_fades(resolved_path))
                marks["called"]()
                self.audio_engine.player_principal.play_track(
                    resolved_path, -2, audio_config.principal_volume,
                    engine=self.audio_engine, use_dsp=audio_config.emision_use_dsp,
                    send_to_broadcast=True, config=audio_config,
                    on_opened=marks["opened"], on_started=marks["started"],
                    earliest_pcm_at=ev.get('_earliest_event_pcm_at'),
                    **prepared_audio,
                    # Los eventos suenan con los fundidos globales (+ la regla de su
                    # carpeta), igual que la lista de reproducción (Rubén, dic 2026).
                    **track_fades,
                )
                self._mark_hidden_event()
                if promo_tracks and getattr(self,'_planner_m3u_suspended',None) is not None:
                    self._planner_m3u_promo = self._hidden_event_playback
                elif param.lower().endswith('.m3u') and not any(ev.get(k) for k in (
                        '_informativo_due','_promo_quantity','_enlatado_show','_publicidad')):
                    self._planner_m3u_owner = self._hidden_event_playback
                # No filename guess: only files the user classified as music or
                # a jingle. Unclassified events may be spoken bulletins.
                folder_rule = getattr(self.audio_engine, 'folder_rule', lambda path: None)(resolved_path)
                if (folder_rule and folder_rule.get('type') in ('Música', 'Indicativo')
                        and ev.get('kind', 'Normal') == 'Normal' and ev.get('_queued_at') is not None
                        and not any(ev.get(key) for key in ('immediate', 'block', 'record_event', '_manual_dispatch', '_enlatado_show'))
                        and param == resolved_path and self._ordinary_overlap_track(resolved_path)):
                    self._ordinary_event_return = self._hidden_event_playback
                if not enlatado:
                    self._send_event_metadata(ev)
                self._protect_event(ev, self.audio_engine.player_principal)
                prepare_return = getattr(self, '_prepare_programme_return', None)
                if prepare_return is not None and ev.get('_queued_at') is not None:
                    prepare_return()
                return
            accessibility.speak_player("Error en evento: " + (err_msg or "Archivo inaccesible"), interrupt=True)
            if promo_tracks and getattr(self,'_planner_m3u_suspended',None) is not None:
                if self._restore_planner_after_promo(self.audio_engine.player_principal):
                    return
            if self._pending_scheduled_events:
                next_ev = self._pending_scheduled_events.popleft()
                self._execute_scheduled_event(next_ev)
            else:
                self._resume_programme_if_idle()
        elif "Locución Horaria" in action:
            played = self._play_time_announcement_action(hidden=True)
            if played:
                self._send_event_metadata(ev)
                self._protect_event(ev, self.audio_engine.player_principal)
            if not played and self._pending_scheduled_events:
                next_ev = self._pending_scheduled_events.popleft()
                self._execute_scheduled_event(next_ev)
        elif "Vaciar Lista Principal" in action:
            accessibility.speak_player("Evento de vaciado de lista deshabilitado", interrupt=True)
            if self._pending_scheduled_events:
                next_ev = self._pending_scheduled_events.popleft()
                self._execute_scheduled_event(next_ev)
        elif "Eliminar Pista" in action:
            self._menu_remove_item()
            if self._pending_scheduled_events:
                next_ev = self._pending_scheduled_events.popleft()
                self._execute_scheduled_event(next_ev)
        elif "Lista Principal" in action:
            if getattr(self, "_priority_queue", []):
                self._next_track_deck(1, auto_advance=True)
            else:
                self._play_deck(1)

    def _show_build_info(self):
        try:
            with open(os.path.join(BASE_DIR, "build_info.json"), encoding="utf-8-sig") as f:
                info = json.load(f)
            message = "Versión: " + info["version"] + "\nRama: " + info["branch"] + "\nRevisión: " + info["commit"]
        except (OSError, ValueError, KeyError):
            message = "Compilación sin información de rama y revisión."
        QMessageBox.information(self, "Acerca de Servicios Radio Broadcaster", message)

    def _configure_update_timer(self):
        if not self._update_timer.isActive():
            self._update_timer.start(24 * 60 * 60 * 1000)

    def _update_asset_names(self):
        if sys.platform == "darwin":
            import platform
            arch = platform.machine()
            return (f"ServiciosRadioBroadcaster-macOS-{arch}.dmg",)
        return ("ServiciosRadioBroadcaster_Setup.exe", "ServiciosRadioBroadcaster_Setup_DEV.exe")

    def _check_updates(self, manual=True):
        if PROFILE_NAME is not None:
            if manual:
                QMessageBox.information(self, "Actualizaciones", "Actualice desde el perfil principal con los demás perfiles cerrados.")
            return
        if getattr(self, "_checking_updates", False) or getattr(self, "_downloading_update", False) or getattr(self, "_update_prompt_open", False):
            return
        if time.time() < getattr(self, "_update_retry_at", 0):
            if manual:
                minutes = max(1, int((self._update_retry_at - time.time() + 59) // 60))
                QMessageBox.information(self, "Actualizaciones", f"Límite de GitHub alcanzado. Próxima consulta en aproximadamente {minutes} minutos.")
            return
        self._checking_updates = True
        development = self.audio_engine.system_settings.get("development_updates", False)
        def worker():
            try:
                path = os.path.join(BASE_DIR, "version.txt")
                with open(path, encoding="utf-8") as f:
                    current = f.read().strip()
                endpoint = "releases?per_page=100" if development or sys.platform == "darwin" else "releases/latest"
                req = urllib.request.Request("https://api.github.com/repos/rubenwilson1/ServiciosRadioBroadcaster-Updates/" + endpoint, headers={"User-Agent": "ServiciosRadioBroadcaster", "Accept": "application/vnd.github+json"})
                with urllib.request.urlopen(req, timeout=12) as response:
                    payload = json.load(response)
                    if response.headers.get("X-RateLimit-Remaining") == "0":
                        self._update_retry_at = float(response.headers.get("X-RateLimit-Reset", time.time() + 3600)) + 5
                release = payload
                def version_key(value):
                    import re
                    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(-dev)?", value)
                    if not match:
                        return (-1, -1, -1, -1)
                    return tuple(int(match.group(i)) for i in (1,2,3)) + (0 if match.group(4) else 1,)
                if development or sys.platform == "darwin":
                    candidates = [x for x in payload if not x.get("draft") and (not x.get("prerelease") or x.get("tag_name", "").endswith("-dev")) and version_key(x.get("tag_name", ""))[0] >= 0]
                    candidates = [x for x in candidates if (development or not x.get("prerelease")) and any(a.get("name") in self._update_asset_names() for a in x.get("assets", []))]
                    if not candidates:
                        raise ValueError("No hay versiones disponibles para esta plataforma")
                    release = max(candidates, key=lambda x: version_key(x["tag_name"]))
                latest = release["tag_name"].lstrip("v")
                newer = version_key(latest) > version_key(current) or (not development and current.endswith("-dev") and not latest.endswith("-dev"))
                self.update_result.emit((manual, newer, latest, None, release.get("assets", [])))
            except urllib.error.HTTPError as exc:
                if exc.code == 429 or (exc.code == 403 and (exc.headers.get("X-RateLimit-Remaining") == "0" or exc.headers.get("Retry-After"))):
                    now = time.time()
                    try:
                        self._update_retry_at = max(now + 60, float(exc.headers.get("X-RateLimit-Reset", now + 3600)), now + float(exc.headers.get("Retry-After", "0"))) + 5
                    except ValueError:
                        logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                        self._update_retry_at = now + 3600
                    self.update_result.emit((manual, False, "", "Límite de consultas de GitHub alcanzado. Se reanudará automáticamente cuando se restablezca.", []))
                else:
                    self.update_result.emit((manual, False, "", str(exc), []))
            except Exception as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                self.update_result.emit((manual, False, "", str(exc), []))
        threading.Thread(target=worker, daemon=True).start()

    def _confirm_update_es(self, title, message):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setIcon(QMessageBox.Question)
        box.setText(message)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        yes = box.button(QMessageBox.Yes)
        no = box.button(QMessageBox.No)
        yes.setText("&Sí")
        no.setText("&No")
        box.setDefaultButton(yes)
        box.setEscapeButton(no)
        for key, button in (("S", yes), ("N", no)):
            shortcut = QShortcut(QKeySequence(key), box)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(button.click)
        box.exec()
        return QMessageBox.Yes if box.clickedButton() is yes else QMessageBox.No

    def _show_update_result(self, result):
        self._checking_updates = False
        manual, newer, latest, error, assets = result
        if error:
            if manual:
                QMessageBox.warning(self, "Actualizaciones", error)
            return
        if newer:
            if not manual and getattr(self, "_last_update_notice", None) == latest:
                return
            self._last_update_notice = latest
            self._update_prompt_open = True
            try:
                answer = self._confirm_update_es("Actualización disponible", f"Versión {latest} ({'desarrollo experimental' if latest.endswith('-dev') else 'estable'}) disponible. Si acepta, se descargará e instalará sola: el programa se cerrará (aunque haya emisión) y se reiniciará al terminar.")
                if answer == QMessageBox.Yes:
                    self._download_update(assets)
            finally:
                self._update_prompt_open = False
        elif manual:
            QMessageBox.information(self, "Actualizaciones", "No hay una versión más reciente.")

    def _download_update(self, assets):
        if getattr(self, "_downloading_update", False):
            return
        asset = next((x for x in assets if x.get("name") in self._update_asset_names()), None)
        if not asset or not asset.get("digest", "").startswith("sha256:"):
            QMessageBox.warning(self, "Actualizaciones", "No hay un instalador con suma SHA-256 verificable.")
            return
        self._downloading_update = True
        accessibility.speak_player("Descargando actualización", interrupt=True)
        def worker():
            folder = None
            try:
                url = asset["browser_download_url"]
                if not url.startswith("https://github.com/rubenwilson1/ServiciosRadioBroadcaster-Updates/releases/download/"):
                    raise ValueError("Origen de descarga inválido")
                folder = tempfile.mkdtemp(prefix=UPDATE_PREFIX)
                path = os.path.join(folder, asset["name"])
                digest = hashlib.sha256()
                with urllib.request.urlopen(url, timeout=30) as response, open(path, "wb") as out:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        digest.update(chunk)
                        out.write(chunk)
                if digest.hexdigest() != asset["digest"][7:].lower():
                    raise ValueError("La suma SHA-256 no coincide")
                self.update_downloaded.emit((path, None))
            except Exception as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                if folder:
                    shutil.rmtree(folder, ignore_errors=True)
                self.update_downloaded.emit((None, str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _finish_update_download(self, result):
        self._downloading_update = False
        path, error = result
        if error:
            QMessageBox.warning(self, "Error de actualización", error)
            return
        # Aceptar la actualizacion ya es aceptar instalarla: sin segunda pregunta (pedido de Ruben).
        handed_to_installer = False
        try:
            if not ConfigManager.save(self.audio_engine, playlist_items=self._get_playlist_items()):
                raise RuntimeError("No se pudo guardar el perfil. Actualización cancelada.")
            if not encoder_manager.save():
                raise RuntimeError("No se pudo guardar la configuración de los encoders. Actualización cancelada.")
            shutil.copy2(ENCODERS_JSON_PATH, ENCODERS_JSON_PATH + ".preupdate.bak")
            if os.path.isfile(CONFIG_JSON_PATH):
                shutil.copy2(CONFIG_JSON_PATH, CONFIG_JSON_PATH + ".preupdate.bak")
            accessibility.speak_player("Actualizando", interrupt=True)
            if sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                # Instalacion desatendida: sin asistente ni cuadros; espera a que esta app termine de cerrar y relanza al acabar.
                script = windows_update_script(path, BASE_DIR, os.getpid())
                subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script], cwd=tempfile.gettempdir(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            handed_to_installer = True
            accessibility.speak_player("Reiniciando", interrupt=False)
            self._exit_application()
        except Exception as exc:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            if not handed_to_installer and sys.platform == "win32":
                cleanup_download(path)
            QMessageBox.warning(self, "Error de instalación", str(exc))

    def _stop_tone_detector(self, preserve_events=False):
        if not preserve_events:
            self._clear_event_tones()
        for stream in self._tone_input:
            try:
                stream.close()
            except Exception:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                pass
        self._tone_input = []
        self.audio_engine.master_bus.remote_tone_callbacks = {}
        while not self._tone_messages.empty():
            try:
                self._tone_messages.get_nowait()
            except queue.Empty:
                break

    def _start_tone_detector(self):
        bus = self.audio_engine.master_bus
        wrappers = {slot: cb for slot, cb in getattr(bus, 'remote_tone_callbacks', {}).items() if getattr(cb, '_event_tone_wrapper', False)}
        self._stop_tone_detector(preserve_events=True)
        for line in range(1, INPUT_COUNT + 1):
            cfg = self.audio_engine.tone_detector_settings.get("lines", {}).get(str(line), {})
            if cfg.get("enabled") and cfg.get("rules"):
                self._start_line_tone_detector(dict(cfg, device=getattr(audio_config, f"line{line}_device_id", -1)), line)

        for index in range(10):
            cfg = self.audio_engine.tone_detector_settings.get("lines", {}).get(f"remote:{index}", {})
            if cfg.get("enabled") and cfg.get("rules"):
                self._start_line_tone_detector(cfg, f"remote:{index}")
        for slot, wrapper in wrappers.items():
            wrapper._previous_callback = bus.remote_tone_callbacks.get(slot)
            bus.remote_tone_callbacks[slot] = wrapper

    def _start_line_tone_detector(self, cfg, line):
        if not cfg["enabled"] or not cfg["rules"]:
            return
        sr, n = 16000, 640
        remote_source = isinstance(line, str) and line.startswith("remote:")
        freqs = [697,770,852,941,1209,1336,1477,1633]
        bank = None if remote_source else np.exp(-2j*np.pi*np.array(freqs)[:,None]*np.arange(n)/sr)
        tone_power = None if remote_source else TonePowerBank(bank)
        window = None if remote_source else np.hanning(n)
        local_state = (ctypes.c_double*4)(-1,0,-1,0)
        rules = sorted(cfg["rules"], key=lambda r: -len(r["code"]))
        local_rules = [r for r in rules if r["kind"] == "DTMF"]
        local_matcher = DTMFRuleMatcher([r["code"] for r in local_rules])
        low_detectors = []
        for rule in rules:
            if rule["kind"] == "MF":
                try:
                    low_detectors.append((rule, LowMFSequenceDetector(parse_low_mf(rule["code"]), cfg.get("mf_duration",2.0), cfg.get("mf_gap",5.0), sr, min(cfg["threshold"], -50) if remote_source else cfg["threshold"])))
                except ValueError:
                    logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                    continue
        sample_clock = [0.0]
        dtmf_rules = [(rule, DTMFDetector(rule["code"], sr, duration_ms=cfg["duration"], gap_ms=cfg["gap"], threshold=cfg["threshold"])) for rule in rules if rule["kind"] == "DTMF"]
        def callback(indata, frames, timing, status):
            if frames != n:
                return
            x = indata[:,0].astype(float)*cfg["gain"]/100
            for rule, detector in low_detectors:
                if detector.process_chunk(x):
                    try:
                        self._tone_messages.put_nowait(rule)
                    except queue.Full:
                        pass
            if remote_source:
                for rule, detector in dtmf_rules:
                    if detector.process_chunk(x):
                        try:
                            self._tone_messages.put_nowait(rule)
                        except queue.Full:
                            pass
                return
            w, energy = tone_prepare(x, window)
            p = tone_power.power(w)
            total = tone_energy(w)*n
            index = local_dtmf_key(p, energy, 10**(cfg["threshold"]/10), total)
            sample_clock[0] += n / sr
            flags = local_dtmf_step(local_state,index,sample_clock[0],cfg["gap"]/1000,(cfg["duration"]+39)//40)
            match = local_matcher.step(index, flags)
            if match >= 0:
                try:
                    self._tone_messages.put_nowait(local_rules[match])
                except queue.Full:
                    pass
        if isinstance(line, str) and line.startswith("remote:"):
            index = int(line.split(":")[1])
            from remote_controller import StreamingResampler
            pending = ToneSampleBuffer(n*2, dtype=np.float32)
            converter = None
            def feed(pcm, source_sr):
                nonlocal pending, converter
                raw = np.asarray(pcm)
                x = raw.astype(np.float32, copy=False)
                if np.issubdtype(raw.dtype, np.integer):
                    x /= max(abs(np.iinfo(raw.dtype).min), np.iinfo(raw.dtype).max)
                if not len(x):
                    return
                if x.ndim == 1:
                    stereo = input_stereo_gain(x, 1.0)
                    x = stereo if stereo is not None else np.column_stack((x, x))
                if converter is None or converter.source_rate != source_sr:
                    converter = StreamingResampler(source_sr, sr)
                    pending = ToneSampleBuffer(n*2, dtype=np.float32)
                x = converter.convert(x)
                if not len(x):
                    return
                x = x[:, loudest_channel(x)]
                pending.append(x)
                while len(pending) >= n:
                    block = pending.window(n, n)
                    callback(block[:, None], n, None, None)
            self.audio_engine.master_bus.remote_tone_callbacks[index] = feed
            logging.getLogger(__name__).warning("Detector DTMF/MF activo en receptor %s, %s reglas", index+1, len(rules))
            return
        try:
            device = None if cfg["device"] < 0 else cfg["device"]
            stream = _open_tone_input(
                callback, device=device, samplerate=sr, blocksize=n, channels=1, dtype="float32",
                extra_settings=_shared_audio_settings(device, "input"),
            )
            try:
                stream.start()
            except Exception:
                stream.close()
                raise
            self._tone_input.append(stream)
        except Exception as exc:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            accessibility.speak_player(f"Error de detector de línea {line}: "+str(exc),interrupt=True)

    def _clear_event_tones(self, index=None):
        jobs = getattr(self, "_remote_event_tones", {})
        for key in list(jobs):
            if index is None or key[0] == index:
                jobs.pop(key, None)
        callbacks = getattr(self, "_external_event_tone_callbacks", {})
        streams = getattr(self, "_event_tone_streams", {})
        for slot in list(callbacks):
            if any(key[2] == slot for key in jobs):
                continue
            callbacks.pop(slot, None)
            stream = streams.pop(slot, None)
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    logging.exception("Error cerrando detector de evento")
            if slot == 13:
                self.relay.external_tone_feed = None
        remote = getattr(self.audio_engine.master_bus, "remote_tone_callbacks", {})
        for slot, callback in list(remote.items()):
            if getattr(callback, "_event_tone_wrapper", False) and not any(key[2] == slot for key in jobs):
                previous = getattr(callback, "_previous_callback", None)
                if previous is None:
                    remote.pop(slot, None)
                else:
                    remote[slot] = previous

    def _arm_remote_event_tones(self, index, ev, relay_event=False):
        bus = self.audio_engine.master_bus
        jobs = getattr(self, "_remote_event_tones", None)
        if jobs is None:
            jobs = self._remote_event_tones = {}
        self._clear_event_tones(index)
        waiting = bool(ev.get("connection_enabled"))
        if not relay_event:
            # Repeated activation must not mute an already active receiver.
            waiting = waiting and not bus.remote_audio.receivers[index].automatic_active
            self._transition_remote_event(index, not waiting, ev)
            if not bus.remote_audio.receivers[index].enabled:
                # Activación por evento: conecta sin marcar la activación
                # manual (pedido de Rubén, dic 2026).
                self._toggle_remote_reception(index, desired=False, mark_manual=False)
        for prefix, enabled, kind, code, hz, seconds in (
            ("connection", waiting, ev.get("connection_type", "DTMF"), ev.get("connection_code", "#"), ev.get("mf_c_hz",25), ev.get("mf_c_seconds",2)),
            ("disconnect", ev.get("dtmf_enabled"), ev.get("tone_type","DTMF"), ev.get("dtmf_code","*"), ev.get("mf_d_hz",50), ev.get("mf_d_seconds",2))):
            if not enabled:
                continue
            source = ev.get(prefix+"_source", "remote")
            number = int(ev.get(prefix+"_source_number", index+1))
            if relay_event and source == "url":
                continue
            slot = number-1 if source == "remote" else (line_tone_slot(number) if source == "line" else 13)
            if not 0 <= slot <= 14 or (source == "line" and not 1 <= number <= INPUT_COUNT):
                continue
            job = {"detector":None, "rate":None, "kind":kind, "code":code, "hz":hz, "seconds":seconds, "deadline":time.monotonic()+max(1,int(ev.get("connection_wait",5)))*60, "event":dict(ev), "relay_event":relay_event}
            jobs[index,prefix,slot] = job
            logging.getLogger("programme").warning("Detector de evento armado: receptor=%s fuente=%s fase=%s tipo=%s frecuencia=%s duracion=%s", index+1, slot, prefix, kind, hz, seconds)
        self._install_event_tone_feeds(jobs)

    def _arm_line_event_tones(self, line, ev):
        """Evento 'Activar y desactivar línea de entrada': activa la línea y
        espera los tonos DTMF/MF configurados, con el mismo patrón que la
        retransmisión y las recepciones remotas. Destino 100+línea."""
        jobs = getattr(self, "_remote_event_tones", None)
        if jobs is None:
            jobs = self._remote_event_tones = {}
        target = 100 + line
        self._clear_event_tones(target)
        waiting = bool(ev.get("connection_enabled")) and not self.audio_engine.line_streams[line].is_active
        if waiting:
            accessibility.speak_player(f"Esperando el tono de conexión para activar la línea de entrada {line}", interrupt=False)
        else:
            self._set_tone_line(line, True)
        for prefix, enabled, kind, code, hz, seconds in (
            ("connection", waiting, ev.get("connection_type", "DTMF"), ev.get("connection_code", "#"), ev.get("mf_c_hz", 25), ev.get("mf_c_seconds", 2)),
            ("disconnect", ev.get("dtmf_enabled"), ev.get("tone_type", "DTMF"), ev.get("dtmf_code", "*"), ev.get("mf_d_hz", 50), ev.get("mf_d_seconds", 2))):
            if not enabled:
                continue
            source = ev.get(prefix + "_source", "line")
            number = int(ev.get(prefix + "_source_number", line))
            if source == "url":
                continue  # Esta acción no escucha en una URL
            slot = number - 1 if source == "remote" else line_tone_slot(number)
            if not 0 <= slot <= 14 or (source == "line" and not 1 <= number <= INPUT_COUNT):
                continue
            job = {"detector": None, "rate": None, "kind": kind, "code": code, "hz": hz, "seconds": seconds,
                   "deadline": time.monotonic() + max(1, int(ev.get("connection_wait", 5))) * 60,
                   "event": dict(ev), "relay_event": False, "line_event": True}
            jobs[target, prefix, slot] = job
            logging.getLogger("programme").warning("Detector de evento de línea armado: línea=%s fuente=%s fase=%s tipo=%s", line, slot, prefix, kind)
        self._install_event_tone_feeds(jobs)

    def _install_event_tone_feeds(self, jobs):
        bus = self.audio_engine.master_bus
        for slot in {key[2] for key in jobs}:
            callbacks = bus.remote_tone_callbacks if slot < 10 else getattr(self, "_external_event_tone_callbacks", {})
            if slot >= 10:
                self._external_event_tone_callbacks = callbacks
            previous = callbacks.get(slot)
            if getattr(previous, "_event_tone_wrapper", False):
                continue
            def feed(pcm, rate, slot=slot):
                previous = (bus.remote_tone_callbacks if slot < 10 else self._external_event_tone_callbacks).get(slot)
                previous = getattr(previous, '_previous_callback', None)
                if previous:
                    previous(pcm,rate)
                for key, job in list(jobs.items()):
                    target, prefix, source = key
                    if source != slot:
                        continue
                    if prefix == "connection" and time.monotonic() > job["deadline"]:
                        continue
                    if prefix == "disconnect" and job["event"].get("tone_action") not in ("Ejecutar eventos pendientes", "Reproducir publicidad"):
                        if job["relay_event"]:
                            live = self.relay_live
                        elif job.get("line_event"):
                            line_no = target - 100
                            live = 1 <= line_no <= INPUT_COUNT and self.audio_engine.line_streams[line_no].is_active
                        else:
                            live = bus.remote_audio.receivers[target].automatic_active
                        if not live:
                            continue
                    if job["rate"] != rate:
                        job["rate"] = rate
                        job["detector"] = LowMFSequenceDetector([job["hz"]],job["seconds"],5,rate,-50) if job["kind"]=="MF" else DTMFDetector(job["code"],rate)
                    if job["detector"].process_chunk(pcm):
                        try:
                            self._tone_messages.put_nowait({"kind":job["kind"],"code":str(job["hz"]) if job["kind"]=="MF" else job["code"],"action":"line_event_tone" if job.get("line_event") else "remote_event_tone","line":target if job.get("line_event") else target+1,"prefix":prefix,"event":job["event"],"relay_event":job["relay_event"],"generation":getattr(self, "_remote_event_generation", 0)})
                        except queue.Full:
                            continue
                        if prefix == "connection":
                            jobs.pop(key,None)
            feed._event_tone_wrapper = True
            feed._previous_callback = previous
            callbacks[slot] = feed
            if line_for_tone_slot(slot):
                device = getattr(audio_config, f"line{line_for_tone_slot(slot)}_device_id", -1)
                def input_callback(indata, frames, timing, status, feed=feed):
                    feed(indata.copy(), 16000)
                device = None if device < 0 else device
                stream = _open_tone_input(
                    input_callback, device=device, samplerate=16000, channels=1, dtype="float32",
                    extra_settings=_shared_audio_settings(device, "input"),
                )
                try:
                    stream.start()
                except Exception:
                    stream.close()
                    raise
                if not hasattr(self, "_event_tone_streams"):
                    self._event_tone_streams = {}
                self._event_tone_streams[slot] = stream
            elif slot == 13:
                self.relay.external_tone_feed = feed

    def _poll_tone_actions(self):
        jobs = getattr(self, "_remote_event_tones", {})
        expired = {key[0] for key, job in list(jobs.items()) if key[1] == "connection" and time.monotonic() > job["deadline"]}
        for target in expired:
            self._clear_event_tones(target)
        while True:
            try:
                rule=self._tone_messages.get_nowait()
            except queue.Empty:
                return
            logging.getLogger("programme").warning("Tono detectado: tipo=%s codigo=%s accion=%s", rule.get("kind"), rule.get("code"), rule.get("action"))
            accessibility.speak_player(f"Tono {rule['kind']} detectado: {rule['code']}", interrupt=False)
            action=rule["action"]
            if action=="remote_event_tone":
                if not rule.get("relay_event") and rule.get("generation", 0) != getattr(self, "_remote_event_generation", 0):
                    continue
                ev = rule["event"]
                connecting = rule["prefix"] == "connection"
                if rule.get("relay_event"):
                    if connecting:
                        self.relay.external_connection_ready.set()
                    else:
                        self._dtmf_break()
                    continue
                if not connecting and ev.get("tone_action") == "Reproducir publicidad":
                    if not self.audio_engine.scheduler_paused:
                        close = (lambda: self._set_tone_line(int(ev.get("tone_line", 1)), False)) if ev.get("disconnect_close_line") else None
                        self._run_first_pending(require_focus=False, only_publicidad=True, before_dispatch=close)
                    continue
                if not connecting and ev.get("tone_action") == "Ejecutar eventos pendientes":
                    queues = (self._pending_scheduled_events, self._dtmf_events)
                    if not any(not pending.get("disabled", False) for q in queues for pending in q):
                        accessibility.speak_player("No hay eventos pendientes", interrupt=False)
                        continue
                    if self._automatic_time_is_playing() or self.audio_engine.scheduler_paused:
                        continue
                    if ev.get("disconnect_close_line"):
                        self._set_tone_line(int(ev.get("tone_line",1)), False)
                    self._run_first_pending(require_focus=False)
                    continue
                self._transition_remote_event(int(rule["line"])-1, connecting, ev)
                if connecting and ev.get("connection_open_line"):
                    self._set_tone_line(int(ev.get("connection_line",1)), True)
                if not connecting:
                    self._clear_event_tones(int(rule["line"])-1)
                    if ev.get("disconnect_close_line"):
                        self._set_tone_line(int(ev.get("tone_line",1)), False)
                    if ev.get("tone_action") == "Ejecutar eventos pendientes":
                        self._run_first_pending(require_focus=False)
            elif action=="line_event_tone":
                if rule.get("generation", 0) != getattr(self, "_remote_event_generation", 0):
                    continue
                ev = rule["event"]
                target = int(rule["line"])
                line_no = target - 100
                if not 1 <= line_no <= INPUT_COUNT:
                    continue
                if rule["prefix"] == "connection":
                    accessibility.speak_player(f"Conexión detectada en la línea de entrada {line_no}", interrupt=False)
                    self._set_tone_line(line_no, True)
                    continue
                if ev.get("tone_action") == "Reproducir publicidad":
                    if not self.audio_engine.scheduler_paused:
                        def close():
                            self._set_tone_line(line_no, False)
                            self._clear_event_tones(target)
                        self._run_first_pending(require_focus=False, only_publicidad=True, before_dispatch=close)
                    continue
                if ev.get("tone_action") == "Ejecutar eventos pendientes":
                    queues = (self._pending_scheduled_events, self._dtmf_events)
                    if not any(not pending.get("disabled", False) for q in queues for pending in q):
                        accessibility.speak_player("No hay eventos pendientes", interrupt=False)
                        continue
                    if self._automatic_time_is_playing() or self.audio_engine.scheduler_paused:
                        continue
                self._set_tone_line(line_no, False)
                self._clear_event_tones(target)
                if ev.get("tone_action") == "Ejecutar eventos pendientes":
                    self._run_first_pending(require_focus=False)
            elif action=="Ejecutar primer evento pendiente":
                self._run_first_pending(require_focus=False)
            elif action=="Reproducir publicidad":
                self._run_first_pending(require_focus=False, only_publicidad=True)
            elif action in ("Activar recepción remota", "Silenciar recepción remota"):
                index = int(rule["line"]) - 1
                receiver = self.audio_engine.master_bus.remote_audio.receivers[index]
                self._set_automatic_remote(index, action.startswith("Activar"))
            elif action!="Sin acción":
                line=rule["line"]
                active=self.audio_engine.line_streams[line].is_active
                if action=="Alternar línea" or (action=="Abrir línea" and not active) or (action=="Cerrar línea" and active):
                    self._toggle_line(line)

    def _tone_detector_dialog(self, line, settings_dialog):
        dlg=QDialog(settings_dialog)
        source_name = f"Recepción remota {int(line.split(':')[1])+1}" if isinstance(line, str) else f"Línea {line}"
        dlg.setWindowTitle(f"Detector DTMF y MF: {source_name}")
        form=QFormLayout(dlg)
        cfg=dict(enabled=False, gain=100, threshold=-35, duration=80, gap=2000, rules=[])
        cfg.update(settings_dialog.line_tone_settings.get(str(line), {}))
        enabled=QCheckBox("Activar detector")
        enabled.setChecked(cfg["enabled"])
        form.addRow(enabled)
        fields={}
        for key,label,low,high in (("gain","Ganancia (%)",0,300),("threshold","Umbral (dBFS)",-80,0),("duration","Duración mínima (ms)",40,5000),("gap","Intervalo máximo (ms)",40,10000)):
            field=QSpinBox()
            field.setRange(low,high)
            field.setValue(cfg[key])
            field.setAccessibleName(label)
            form.addRow(label,field)
            fields[key]=field
        for key,label,default,minimum in (("mf_duration","Duración mínima MF (segundos)",2.0,2.0),("mf_gap","Intervalo máximo MF (segundos)",5.0,0.0)):
            field=QDoubleSpinBox()
            field.setRange(minimum,60.0)
            field.setDecimals(2)
            field.setValue(cfg.get(key,default))
            form.addRow(label,field)
            fields[key]=field
        rules=[dict(r) for r in cfg["rules"]]
        listing=QListWidget()
        listing.setAccessibleName("Secuencias y acciones")
        form.addRow(listing)
        def refresh():
            listing.clear()
            for r in rules:
                target_label = "" if r["action"] == "Reproducir publicidad" else " - Línea " + str(r["line"])
                listing.addItem(r["kind"] + " " + r["code"] + " - " + r["action"] + target_label)
        def edit(index=-1):
            old=rules[index] if index>=0 else {}
            sub=QDialog(dlg)
            sub.setWindowTitle("Secuencia y acción")
            f=QFormLayout(sub)
            kind=QComboBox()
            kind.addItems(["DTMF","MF"])
            kind.setCurrentText(old.get("kind","DTMF"))
            code=QLineEdit(old.get("code",""))
            code.setMaxLength(128)
            code.setPlaceholderText("MF: 10;25;50 (Hz)")
            action=QComboBox()
            action.addItems(["Ejecutar primer evento pendiente","Reproducir publicidad","Abrir línea","Cerrar línea","Alternar línea","Sin acción"])
            action.addItems(["Activar recepción remota", "Silenciar recepción remota"])
            action.setCurrentText(old.get("action","Ejecutar primer evento pendiente"))
            action.setAccessibleDescription("Acción al detectar esta secuencia DTMF o MF")
            line=QSpinBox()
            def update_target():
                selected = action.currentText()
                line.setMaximum(10 if "recepción remota" in selected else 3)
                line.setEnabled(selected != "Reproducir publicidad")
            line.setMinimum(1)
            update_target()
            line.setValue(old.get("line",1))
            action.currentTextChanged.connect(lambda _: update_target())
            for label,field in (("Sistema:",kind),("Secuencia:",code),("Acción:",action),("Número de línea o receptor:",line)):
                field.setAccessibleName(label)
                f.addRow(label,field)
            buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
            buttons.accepted.connect(sub.accept)
            buttons.rejected.connect(sub.reject)
            f.addRow(buttons)
            if sub.exec()!=QDialog.Accepted:
                return
            value=code.text().strip().upper()
            try:
                if kind.currentText()=="MF":
                    value=";".join(format(f,"g") for f in parse_low_mf(value))
                elif not value or any(c not in "0123456789ABCD*#" for c in value):
                    raise ValueError()
                if any(i!=index and r["kind"]==kind.currentText() and r["code"]==value for i,r in enumerate(rules)):
                    raise ValueError()
            except ValueError:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                QMessageBox.warning(dlg,"Detector","Secuencia inválida, duplicada o con prefijo ambiguo.")
                return
            rule=dict(kind=kind.currentText(),code=value,action=action.currentText(),line=line.value())
            if index<0:
                rules.append(rule)
            else:
                rules[index]=rule
            refresh()
        def remove():
            i=listing.currentRow()
            if i>=0:
                rules.pop(i)
                refresh()
        for label,cb in (("Añadir secuencia",lambda:edit()),("Editar secuencia",lambda:edit(listing.currentRow()) if listing.currentRow()>=0 else None),("Eliminar secuencia",remove)):
            b=QPushButton(label)
            b.clicked.connect(cb)
            form.addRow(b)
        refresh()
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec()==QDialog.Accepted:
            cfg.update(enabled=enabled.isChecked(),rules=rules,**{k:v.value() for k,v in fields.items()})
            settings_dialog.line_tone_settings[str(line)] = cfg

    def _announce_connection_tone(self):
        kind = "MF" if isinstance(self.relay.connection_detector, LowMFSequenceDetector) else "DTMF"
        accessibility.speak_player(f"Tono {kind} de conexión detectado", interrupt=False)
        if getattr(self.relay, "connection_open_line", False):
            self._set_tone_line(getattr(self.relay, "connection_line", 1), True)

    def _set_tone_line(self, line, desired):
        if self.audio_engine.line_streams[line].is_active != desired:
            self.audio_engine.toggle_line(line)
        active = self.audio_engine.line_streams[line].is_active
        verb = "activar" if desired else "desactivar"
        accessibility.speak_player(f"Línea de entrada {line} {'activada' if active else 'desactivada'}" if active == desired else f"No se pudo {verb} la línea de entrada {line}", interrupt=False)

    def _dtmf_break(self):
        kind = "MF" if isinstance(self.relay.detector, LowMFSequenceDetector) else "DTMF"
        accessibility.speak_player(f"Tono {kind} de desconexión detectado", interrupt=False)
        action = getattr(self.relay, "tone_action", "Ejecutar eventos pendientes")
        close = None
        if getattr(self.relay, "disconnect_close_line", False):
            close = lambda: self._set_tone_line(getattr(self.relay, "tone_line", 1), False)
            if action != "Reproducir publicidad":
                close()
        if (self._event_lock and self._event_lock[0] != "relay") or not self.relay_live or self._dtmf_active or self.audio_engine.scheduler_paused or self.relay.detector is None:
            return
        if action == "Sin acción":
            return
        if action == "Reproducir publicidad":
            self._run_first_pending(require_focus=False, only_publicidad=True, before_dispatch=close)
            return
        ready = []
        for ev in self._pending_scheduled_events:
            if not ("Reproducir Archivo" in ev.get("action", "") or ev.get("action") in ("Reproducir rotación (.rot)", "Insertar / Reproducir Locución Horaria", "Emitir secuencia DTMF")):
                continue
            path = ev.get("param", "")
            if os.path.isfile(path) or ev.get("action") in ("Insertar / Reproducir Locución Horaria", "Emitir secuencia DTMF"):
                ready.append((ev, path))
        if not ready:
            accessibility.speak_player("No hay eventos de audio pendientes", interrupt=False)
            return
        if self._event_lock and self._event_lock[0] == "relay":
            self._event_lock = None
        paths = {id(ev): path for ev, path in ready}
        for ev in native_scheduler.order_by_priority(ev for ev, _ in ready):
            path = paths[id(ev)]
            self._pending_scheduled_events.remove(ev)
            self._dtmf_events.append(dict(ev, param=path))
        self._dtmf_active = True
        self.relay.local_break.set()
        self.audio_engine.master_bus.clear_source("relay")
        self._dtmf_next()

    def _dtmf_next(self):
        if getattr(self, "_publicidad_manual_relay_break", False):
            return
        self._check_pending_expiry()
        if not self._dtmf_active or self._hidden_event_active() or self._programme_track_busy():
            return
        if self._dtmf_events:
            ev = self._dtmf_events.popleft()
            if os.path.isfile(ev["param"]) or ev.get("action") in ("Insertar / Reproducir Locución Horaria", "Emitir secuencia DTMF"):
                self._execute_scheduled_event(ev)
                if self.audio_engine.player_principal.is_playing:
                    return
            QTimer.singleShot(0, self._dtmf_next)
            return
        if (self._pending_scheduled_events and not self._pending_scheduled_events[0].get("_podcast_wait")
                and not self._event_lock and not self.audio_engine.scheduler_paused and not self._programme_track_busy()):
            self._execute_scheduled_event(self._pending_scheduled_events.popleft())
            if not self._hidden_event_active():
                QTimer.singleShot(0, self._dtmf_next)
            return
        self._dtmf_active = False
        self.relay.local_break.clear()
        if self.relay_live:
            self._set_deck_status(1, getattr(self, "_relay_metadata_event", {}).get("name", "Retransmisión"), "En emisión")
            self._send_event_metadata(getattr(self, "_relay_metadata_event", {}))
            accessibility.speak_player("Retransmisión recuperada", interrupt=False)
        elif not self.audio_engine.player_principal.is_playing and not self._silence_timer.isActive():
            self._next_track_deck(1, auto_advance=True)

    def _refresh_relay_title(self):
        active = self.relay_live and not self._dtmf_active
        self.relay_title_label.setVisible(active)
        if not active:
            return
        name = getattr(self, "_relay_metadata_event", {}).get("name", "Retransmisión")
        title = self.relay.stream_title or "Sin título recibido"
        label = name + "\n" + title
        if self.relay_title_label.text() != label:
            self.relay_title_label.setText(label)

    def _relay_changed(self, state):
        logging.getLogger("programme").warning("Retransmision: estado=%s anterior=%s desconexion=%s pendientes=%s", state, self.relay_live, self._dtmf_active, len(self._pending_scheduled_events))
        if state == "live" and not self.relay.stop_event.is_set():
            self.relay_live = True
            if self._dtmf_active:
                self.relay.ready.set()
                return
            self._silence_timer.stop()
            e = self.audio_engine
            generation = getattr(self, "_relay_transition_generation", 0) + 1
            self._relay_transition_generation = generation
            decks = []
            for deck in [*e.principal_decks, e.player_sintonias, e.player_intro]:
                if deck.is_playing:
                    fades = e.fades_for(deck.current_track or "")
                    seconds = min(3.5, max(0.0, float(fades.get("out", 0)))) if fades.get("enabled") else 0
                    decks.append((deck, deck._play_token, deck.volume_pct, seconds))
            start = time.monotonic()
            def finish_connection():
                valid = (generation == self._relay_transition_generation and self.relay_live
                         and not self.relay.stop_event.is_set() and not self._dtmf_active
                         and not self.relay.local_break.is_set())
                elapsed = time.monotonic() - start
                waiting = False
                for deck, token, volume, seconds in decks:
                    if deck._play_token != token:
                        continue
                    if not valid:
                        deck.volume_pct = volume
                        continue
                    fraction = min(1.0, elapsed / seconds) if seconds else 1.0
                    deck.volume_pct = volume * (1.0 - fraction)
                    waiting |= fraction < 1 and deck.is_playing
                if not valid:
                    return
                if waiting:
                    QTimer.singleShot(20, finish_connection)
                    return
                # Stop only the playback generations captured when recovery began.
                for deck, token, volume, seconds in decks:
                    if deck._play_token == token:
                        deck.stop()
                        e.master_bus.clear_source(deck.source_id)
                        deck.volume_pct = volume
                self._set_deck_status(1, getattr(self, "_relay_metadata_event", {}).get("name", "Retransmisión"), "En emisión")
                accessibility.speak_player("Retransmisión recuperada", interrupt=True)
                self.relay.ready.set()
            finish_connection()
        elif state in ("backup", "silence", "stopped"):
            self._relay_transition_generation = getattr(self, "_relay_transition_generation", 0) + 1
            if state == "stopped":
                self._clear_event_tones(-1)
                self._relay_metadata_event = {}
                self._finish_event_recording("relay")
            if self._dtmf_active:
                self.relay_live = False
                return
            was_live = self.relay_live
            self.relay_live = False
            if state in ("backup", "silence") and not self.relay.stop_event.is_set() and self.list_tracks.count() and (was_live or (not self.audio_engine.player_principal.is_playing and not self._silence_timer.isActive())):
                accessibility.speak_player("Silencio en retransmisión, Lista Principal de respaldo" if state == "silence" else "Retransmisión no disponible, Lista Principal de respaldo", interrupt=True)
                if getattr(self, "_priority_queue", []) and not self._event_lock and not self._pending_scheduled_events:
                    self._next_track_deck(1, auto_advance=True)
                else:
                    self._play_deck(1)
            elif state == "stopped":
                accessibility.speak_player("Retransmisión detenida", interrupt=True)
                if getattr(self, "_resume_after_relay_stop", False):
                    self._resume_after_relay_stop = False
                    if not self._pending_scheduled_events and not self._blocked_events and not self.audio_engine.player_principal.is_playing:
                        if getattr(self, "_priority_queue", []):
                            self._next_track_deck(1, auto_advance=True)
                        elif self.list_tracks.count():
                            self._play_deck(1)

    def _announce_remote_state(self, index, state):
        receiver = self.audio_engine.master_bus.remote_audio.receivers[index]
        last = getattr(self, "_remote_state_logged", None)
        if last is None:
            last = self._remote_state_logged = {}
        if last.get(index) != state:
            last[index] = state
            logging.getLogger("programme").warning("Recepción remota %d (%s): %s", index + 1, receiver.name, state)
        if receiver.enabled:
            if state.startswith("certificado pendiente:"):
                _, endpoint, pin = state.split(":", 2)
                field = "bridge_fingerprint" if endpoint == "puente" else "fingerprint"
                if getattr(receiver, field) or getattr(self, "_remote_trust_prompt", False):
                    return
                self._remote_trust_prompt = True
                try:
                    answer = QMessageBox.question(self, "Confianza del servidor remoto",
                        f"{receiver.name}: certificado de {endpoint}, {receiver.bridge_host if endpoint == 'puente' else receiver.address}\nEl certificado no está reconocido. "
                        f"Comprueba esta huella con el administrador antes de confiar:\n{pin}\n"
                        "¿Confiar permanentemente en este certificado?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No)
                    if answer == QMessageBox.StandardButton.Yes and receiver.enabled and not getattr(receiver, field):
                        setattr(receiver, field, pin)
                        try:
                            if not ConfigManager.save(self.audio_engine):
                                raise RuntimeError("No se pudo guardar la confianza")
                        except Exception:
                            setattr(receiver, field, "")
                            raise
                        manual = receiver.manual_active
                        automatic = receiver.automatic_active
                        self.audio_engine.remote_controller.stop_receiver(index)
                        self._toggle_remote_reception(index, desired=manual)
                        self.audio_engine.master_bus.remote_audio.set_receiver_automatic(index, automatic)
                    else:
                        self.audio_engine.remote_controller.stop_receiver(index)
                finally:
                    self._remote_trust_prompt = False
                return
            accessibility.speak_player(f"{receiver.name}, {state}", interrupt=True)

    def _select_remote_reception(self, index):
        self._toggle_remote_monitor(index)

    def _toggle_remote_monitor(self, index):
        bus = self.audio_engine.master_bus
        receiver = bus.remote_audio.receivers[index]
        # Solo el conjunto manual: el monitoreo automatico de los eventos
        # vive aparte y no se toca aqui (pedido de Ruben, dic 2026).
        if index in bus.remote_monitor_slots:
            bus.remote_monitor_slots.discard(index)
            accessibility.speak_player(f"Monitor remoto {index+1} desactivado", interrupt=True)
        elif receiver.monitor_destinations:
            # Keep the monitor request armed while the asynchronous receiver connects.
            bus.remote_monitor_slots.add(index)
            if not receiver.enabled:
                self._toggle_remote_reception(index, desired=False)
            accessibility.speak_player(f"Monitor remoto {index+1} activado", interrupt=True)
        else:
            accessibility.speak_player("Seleccione salidas de monitorización en recepciones remotas", interrupt=True)
        self._refresh_remote_monitor_buttons()

    def _start_remote_services(self):
        try:
            self._start_tone_detector()
        except Exception:
            logging.getLogger(__name__).exception("Error al iniciar detector de tonos remoto")
        for index, receiver in enumerate(self.audio_engine.master_bus.remote_audio.receivers):
            if not receiver.enabled and receiver.username and receiver.token and (receiver.address or receiver.bridge_host):
                # Autoconexión al arrancar: tampoco marca la activación manual
                # (pedido de Rubén, dic 2026).
                self._toggle_remote_reception(index, desired=False, mark_manual=False)

    def _transition_remote_event(self, index, active, ev):
        bus = self.audio_engine.master_bus
        if not hasattr(bus, "remote_event_envelopes"):
            bus.remote_event_envelopes = {}
        receiver = bus.remote_audio.receivers[index]
        duration = max(0.0, min(60.0, float(ev.get("remote_fade_in" if active else "remote_fade_out", receiver.fade_in if active else receiver.fade_out))))
        if active:
            if receiver.automatic_active:
                bus.remote_audio.set_receiver_automatic(index, True, event=ev)
                envelope = bus.remote_event_envelopes.get(index)
                if envelope is not None and not envelope[2]:
                    bus.remote_event_envelopes[index] = (time.monotonic(), duration, True) if duration else (time.monotonic(), 0.0, True)
                return
            previous_duration = max(0.0, min(60.0, float(ev.get("remote_previous_fade", 0.0))))
            if previous_duration:
                pending = (time.monotonic() + previous_duration, previous_duration)
                bus.remote_previous_transition = pending
                def enter():
                    if getattr(bus, "remote_previous_transition", None) == pending:
                        bus.remote_previous_transition = None
                        self._transition_remote_event(index, True, {**ev, "remote_previous_fade": 0.0})
                QTimer.singleShot(round(previous_duration * 1000), enter)
                return
            self._set_automatic_remote(index, True, event=ev)
            if receiver.automatic_active and duration:
                bus.remote_event_envelopes[index] = (time.monotonic(), duration, True)
        elif receiver.automatic_active and duration:
            bus.remote_previous_transition = None
            envelope = (time.monotonic(), duration, False)
            bus.remote_event_envelopes[index] = envelope
            def finish():
                if bus.remote_event_envelopes.get(index) == envelope:
                    self._set_automatic_remote(index, False)
            QTimer.singleShot(round(duration * 1000), finish)
        else:
            bus.remote_previous_transition = None
            self._set_automatic_remote(index, False)

    def _set_automatic_remote(self, index, active, resume=True, event=None):
        bus = self.audio_engine.master_bus
        if not hasattr(bus, "remote_event_envelopes"):
            bus.remote_event_envelopes = {}
        bus.remote_event_envelopes.pop(index, None)
        e = self.audio_engine
        router = e.master_bus.remote_audio
        was_active = any(r.automatic_active for r in router.receivers)
        router.set_receiver_automatic(index, active, event=event)
        if active and not router.receivers[index].enabled:
            # Activación por evento: conecta sin marcar la activación manual.
            self._toggle_remote_reception(index, desired=False, mark_manual=False)
        if active and not router.receivers[index].enabled:
            router.set_receiver_automatic(index, False)
            return
        if not active and getattr(self, "_event_recording_owned", False):
            # Al acabar la recepción termina también su grabación (Rubén, dic 2026).
            self._finish_event_recording(("remote", index))
        try:
            self._refresh_remote_monitor_buttons()
        except Exception:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
        if active:
            if not was_active:
                self._remote_resume_programme = bool(e.player_principal.is_playing or e.player_sintonias.is_playing or self._silence_timer.isActive())
                self._remote_resume_deck = getattr(self, "_programme_deck", 1)
                self._remote_resume_sintonias_row = getattr(self, "_secondary_playing_rows", {}).get(2, -1)
            self._silence_timer.stop()
            self._intro_timer.stop()
            e.player_intro.stop()
            getattr(self, "_secondary_playing_rows", {}).pop(2, None)
            getattr(self, "_secondary_replaced_playing", set()).discard(2)
            e.player_sintonias.stop()
            e.stop_principal()
            self._set_deck_status(2, "Detenido")
            self._set_deck_status(1, router.receivers[index].name, "Recepción remota")
        elif was_active and not any(r.automatic_active for r in router.receivers):
            should_resume = getattr(self, "_remote_resume_programme", False)
            self._remote_resume_programme = False
            if resume and should_resume:
                def resume_programme():
                    if not any(r.automatic_active for r in router.receivers) and not e.player_principal.is_playing and not e.player_sintonias.is_playing and not self.relay_live:
                        self._programme_deck = getattr(self, "_remote_resume_deck", 1)
                        if self._programme_deck == 2:
                            self._secondary_playing_rows[2] = getattr(self, "_remote_resume_sintonias_row", -1)
                            self._advance_secondary_playlist(2)
                        else:
                            self._next_track_deck(1, auto_advance=True)
                QTimer.singleShot(0, resume_programme)

    def _toggle_remote_reception(self, index, desired=None, mark_manual=True):
        engine = self.audio_engine
        controller = engine.remote_controller
        receiver = engine.master_bus.remote_audio.receivers[index]
        try:
            if receiver.enabled:
                # Los eventos conectan sin marcar la activación manual
                # (mark_manual=False): su estado vive en automatic_active.
                if mark_manual:
                    engine.master_bus.remote_audio.set_receiver_muted(index, receiver.manual_active if desired is None else not desired)
                message = f"{receiver.name}, manual {'activada' if receiver.manual_active else 'silenciada'}"
            else:
                bridge = None
                if not receiver.username or not receiver.token:
                    raise ValueError("Configura el usuario y contraseña del servidor de origen")
                host, port = "", 8765
                if receiver.mode != "bridge" and receiver.address.strip():
                    address = receiver.address.strip()
                    parsed = urllib.parse.urlsplit(address if "://" in address else "tls://" + address)
                    host, port = parsed.hostname, parsed.port or 8765
                    if not host:
                        raise ValueError("Dirección del servidor inválida")
                if receiver.mode == "bridge" or (receiver.mode == "automatic" and receiver.bridge_host):
                    bridge_port = int(receiver.bridge_port)
                    if not 1 <= bridge_port <= 65535 or not all((receiver.bridge_host, receiver.bridge_room)) or not (receiver.bridge_username and receiver.bridge_password):
                        raise ValueError("Completa los datos y credenciales del puente")
                    bridge = dict(host=receiver.bridge_host, port=bridge_port,
                                  fingerprint=receiver.bridge_fingerprint, room=receiver.bridge_room,
                                  username=receiver.bridge_username or None, password=receiver.bridge_password)
                if not host and bridge is None:
                    raise ValueError("Configura la dirección del servidor o del puente")
                controller.start_receiver(index, host, port, receiver.token,
                    on_state=lambda state: self.remote_receiver_state.emit(index, state),
                    fingerprint=receiver.fingerprint, bridge=bridge, automatic=receiver.mode == "automatic", bitrate=receiver.bitrate, username=receiver.username)
                if mark_manual:
                    engine.master_bus.remote_audio.set_receiver_muted(index, desired is False)
                message = f"{receiver.name}, {'silenciada' if receiver.muted else 'activada'}, conectando"
            accessibility.speak_player(message, interrupt=True)
        except Exception as exc:
            logging.getLogger(__name__).exception("Error al activar recepción remota")
            accessibility.speak_player(f"{receiver.name}: {exc}", interrupt=True)

    def _manage_bridge_senders(self):
        from PySide6.QtWidgets import QListWidget, QFormLayout, QLineEdit, QPushButton
        import re
        settings = self.audio_engine.system_settings
        controller = self.audio_engine.remote_controller
        drafts = [{k: v for k, v in x.items() if k != "token"} for x in settings.get("remote_bridge_senders", [])]
        dialog = QDialog(self)
        dialog.setWindowTitle("Puentes de emisión remota")
        layout = QVBoxLayout(dialog)
        entries = QListWidget()
        entries.setAccessibleName("Túneles de emisión configurados")
        layout.addWidget(entries)
        def refresh():
            entries.clear()
            for item in drafts:
                entries.addItem(f"{item['host']}:{item['port']} — {item['room']}")
        def edit():
            index = entries.currentRow()
            data = drafts[index] if index >= 0 else {}
            editor = QDialog(dialog)
            editor.setWindowTitle("Configurar túnel de emisión")
            form = QFormLayout(editor)
            fields = {}
            for key, label in (("host", "IP o nombre DNS del puente"), ("port", "Puerto"),
                               ("username", "Usuario del puente"), ("password", "Contraseña del puente"),
                               ("room", "Identificador de conexión")):
                field = QLineEdit(str(data.get(key, 8766 if key == "port" else "")))
                field.setAccessibleName(label)
                if key in ("token", "password"):
                    field.setEchoMode(QLineEdit.EchoMode.Password)
                fields[key] = field
                form.addRow(label, field)
            def save():
                try:
                    value = {**data, **{k: (f.text() if k == "password" else f.text().strip()) for k, f in fields.items()}}
                    value.pop("token", None)
                    value.setdefault("fingerprint", "")
                    value["port"] = int(value["port"])
                    if index >= 0 and (value["host"], value["port"]) != (data["host"], int(data["port"])):
                        value["fingerprint"] = ""
                    if not 1 <= value["port"] <= 65535 or not value["host"] or not (value["username"] and value["password"]):
                        raise ValueError("Completa la dirección, puerto y credenciales")
                    if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", value["room"]):
                        raise ValueError("Identificador: entre 16 y 128 caracteres alfanuméricos, guiones o subrayados")
                    if value["fingerprint"] and not re.fullmatch(r"[0-9a-fA-F]{64}", value["fingerprint"].replace(":", "")):
                        raise ValueError("Huella SHA-256 inválida")
                    if index >= 0:
                        drafts[index] = value
                    else:
                        drafts.append(value)
                    editor.accept()
                except ValueError as exc:
                    QMessageBox.warning(editor, "Puente", str(exc))
            button = QPushButton("Guardar túnel")
            button.clicked.connect(save)
            form.addRow(button)
            cancel = QPushButton("Cancelar")
            cancel.clicked.connect(editor.reject)
            form.addRow(cancel)
            if editor.exec() == QDialog.DialogCode.Accepted:
                refresh()
        def add():
            entries.setCurrentRow(-1)
            edit()
        def remove():
            index = entries.currentRow()
            if index >= 0:
                drafts.pop(index)
                refresh()
        for label, callback in (("Añadir túnel", add), ("Editar túnel", edit), ("Eliminar túnel", remove),
                                ("Guardar configuración", dialog.accept), ("Cancelar", dialog.reject)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            layout.addWidget(button)
        refresh()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            def tunnel_key(item):
                return (item["host"], int(item["port"]), item["room"])
            desired = {tunnel_key(item): item for item in drafts}
            if len(desired) != len(drafts):
                QMessageBox.warning(self, "Puentes de emisión", "Hay identificadores de túnel duplicados para el mismo servidor.")
                return
            previous = settings.get("remote_bridge_senders", [])
            settings["remote_bridge_senders"] = drafts
            if not ConfigManager.save(self.audio_engine):
                settings["remote_bridge_senders"] = previous
                QMessageBox.warning(self, "Puentes de emisión", "No se pudieron guardar los túneles.")
                return
            for key, (sender, thread) in list(controller.bridge_senders.items()):
                if key not in desired or sender.bridge != desired[key]:
                    controller.stop_bridge_sender(key)
            self._start_configured_bridge_senders()

    def _confirm_sender_trust(self, key, pin):
        controller = self.audio_engine.remote_controller
        item = controller.bridge_senders.get(key)
        if not item or getattr(self, "_remote_trust_prompt", False):
            return
        bridge = next((b for b in self.audio_engine.system_settings.get("remote_bridge_senders", [])
                       if (b["host"], int(b["port"]), b["room"]) == key), None)
        if bridge is None or bridge.get("fingerprint"):
            return
        self._remote_trust_prompt = True
        try:
            answer = QMessageBox.question(self, "Confianza del puente de emisión",
                f"Puente {key[0]}:{key[1]}. Comprueba la huella con el administrador:\n{pin}\n¿Confiar permanentemente?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if controller.bridge_senders.get(key) is not item:
                return
            controller.stop_bridge_sender(key)
            if answer == QMessageBox.StandardButton.Yes:
                bridge["fingerprint"] = pin
                if not ConfigManager.save(self.audio_engine):
                    bridge["fingerprint"] = ""
                    QMessageBox.warning(self, "Puente", "No se pudo guardar la confianza.")
                    return
                controller.start_bridge_sender(bridge, lambda value, k=key: self.remote_sender_trust.emit(k, value))
        finally:
            self._remote_trust_prompt = False

    def _start_configured_bridge_senders(self):
        for bridge in self.audio_engine.system_settings.get("remote_bridge_senders", []):
            bridge.pop("token", None)
            try:
                key = (bridge['host'], int(bridge['port']), bridge['room'])
                self.audio_engine.remote_controller.start_bridge_sender(bridge, lambda pin, k=key: self.remote_sender_trust.emit(k, pin))
            except Exception:
                logging.getLogger(__name__).exception("Error al iniciar túnel de emisión")

    def _remote_users(self):
        from remote_users import RemoteUsers
        if not hasattr(self, "_remote_user_store"):
            self._remote_user_store = RemoteUsers(os.path.join(DATA_DIR, "remote_users.json"))
        return self._remote_user_store

    def _configure_remote_port(self):
        from PySide6.QtWidgets import QInputDialog
        config = self.audio_engine.system_settings.setdefault("remote_server", {})
        dialog = QDialog(self)
        dialog.setWindowTitle("Configurar servidor de audio remoto")
        form = QFormLayout(dialog)
        enabled = QCheckBox("Activar servidor de audio remoto")
        enabled.setChecked(bool(config.get("enabled", False)))
        port = QSpinBox()
        port.setRange(1, 65535)
        port.setValue(int(config.get("port", 8765)))
        port.setAccessibleName("Puerto de escucha")
        form.addRow(enabled)
        form.addRow("Puerto de escucha:", port)
        use_vst = QCheckBox("Enviar señal procesada por VST")
        use_vst.setChecked(bool(config.get("use_vst", False)))
        form.addRow(use_vst)
        use_procesor = QCheckBox("Enviar señal procesada por Servicios de Radio Procesor")
        use_procesor.setChecked(bool(config.get("use_procesor", False)) and not bool(config.get("use_vst", False)))
        form.addRow(use_procesor)
        use_agc = QCheckBox("Enviar señal procesada por AGC")
        use_agc.setAccessibleName(use_agc.text())
        use_agc.setAccessibleDescription("Aplica el AGC de Broadcaster al envío directo y al puente cuando su interruptor general está activado.")
        use_agc.setChecked(bool(config.get("use_agc", False)))
        form.addRow(use_agc)
        use_vst.toggled.connect(lambda checked: use_procesor.setChecked(False) if checked else None)
        use_procesor.toggled.connect(lambda checked: use_vst.setChecked(False) if checked else None)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.Accepted:
            previous = dict(config)
            config["enabled"] = enabled.isChecked()
            config["port"] = port.value()
            config["use_vst"] = use_vst.isChecked()
            config["use_procesor"] = use_procesor.isChecked()
            config["use_agc"] = use_agc.isChecked()
            if not ConfigManager.save(self.audio_engine, playlist_items=self._get_playlist_items()):
                config.clear()
                config.update(previous)
                QMessageBox.warning(self, "Servidor remoto", "No se pudo guardar la configuración.")
                return
            engine = self.audio_engine
            engine.master_bus.remote_server_use_vst = config["use_vst"]
            engine.master_bus.remote_server_use_agc = config["use_agc"]
            engine.master_bus.remote_server_use_procesor = _procesor_aplica(config["use_vst"], config["use_procesor"])
            controller = engine.remote_controller
            if not config["enabled"]:
                if controller.server is not None:
                    controller.stop_server()
            elif controller.server is None or controller.server.stop_event.is_set():
                self._start_configured_remote_server()
            elif int(previous.get("port", 8765)) != config["port"]:
                controller.stop_server()
                self._start_configured_remote_server()
            accessibility.speak_player("Configuración del servidor remoto guardada", interrupt=True)

    def _manage_remote_users(self):
        from PySide6.QtWidgets import QInputDialog
        store = self._remote_users()
        dialog = QDialog(self)
        dialog.setWindowTitle("Gestionar usuarios de audio remoto")
        layout = QVBoxLayout(dialog)
        listing = QListWidget()
        listing.setAccessibleName("Usuarios del servidor de esta instancia")
        layout.addWidget(listing)
        def selected():
            item = listing.currentItem()
            return item.data(Qt.UserRole) if item else None
        def refresh():
            current = selected()
            listing.clear()
            server = self.audio_engine.remote_controller.server
            active = {}
            if server:
                with server.lock:
                    for rate, _, name in server.clients.values():
                        active.setdefault(name, []).append(f'{wire_bitrate(rate)/1000:g}')
            for name, entry in sorted(store.read().items()):
                item = QListWidgetItem(name + (" - Activo" if entry["enabled"] else " - Desactivado") + f" - Máximo {wire_bitrate(entry['maximum'])/1000:g} kbps" + (" - Conexiones: " + ", ".join(active[name]) + " kbps" if name in active else " - Sin conexiones"))
                item.setData(Qt.UserRole, name)
                listing.addItem(item)
                if name == current:
                    listing.setCurrentItem(item)
            if listing.currentRow() < 0 and listing.count():
                listing.setCurrentRow(0)
        def disconnect(name, maximum=None):
            server = self.audio_engine.remote_controller.server
            if server and name:
                server.disconnect_user(name, maximum)
        def edit(create):
            name = None if create else selected()
            if not create and not name:
                return
            entry = store.read().get(name, {})
            editor = QDialog(dialog)
            editor.setWindowTitle("Crear usuario" if create else "Editar usuario")
            form = QFormLayout(editor)
            user = QLineEdit(name or "")
            user.setAccessibleName("Nombre de usuario")
            user.setReadOnly(not create)
            password = QLineEdit()
            password.setAccessibleName("Contraseña" if create else "Nueva contraseña, dejar vacía para conservar")
            password.setEchoMode(QLineEdit.EchoMode.Password)
            enabled = QCheckBox("Usuario activo")
            enabled.setChecked(entry.get("enabled", True))
            maximum = QComboBox()
            maximum.setAccessibleName("Bitrate máximo autorizado")
            from remote_pcm import PCM_FORMATS, MP3_FORMATS, remote_format_label
            for code in sorted((*PCM_FORMATS, *MP3_FORMATS), key=wire_bitrate):
                maximum.addItem(remote_format_label(code), code)
            stored = entry.get("maximum", 256000)
            maximum.setCurrentIndex(maximum.findData(stored))
            form.addRow("Usuario", user)
            form.addRow("Contraseña", password)
            form.addRow(enabled)
            form.addRow("Bitrate máximo", maximum)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.accepted.connect(editor.accept)
            buttons.rejected.connect(editor.reject)
            form.addRow(buttons)
            if editor.exec() == QDialog.Accepted:
                try:
                    selected_maximum = maximum.currentData()
                    if selected_maximum is None:
                        if create:
                            raise ValueError("Selecciona un formato PCM o MP3.")
                        selected_maximum = stored
                    store.put(user.text(), password.text(), enabled.isChecked(), selected_maximum, create=create)
                    if not create:
                        if not enabled.isChecked() or password.text():
                            disconnect(name)
                        else:
                            disconnect(name, selected_maximum)
                    refresh()
                except Exception as exc:
                    QMessageBox.warning(dialog, "Usuario", str(exc))
        def remove():
            name = selected()
            if name and QMessageBox.question(dialog, "Eliminar usuario", "¿Eliminar " + name + "?") == QMessageBox.Yes:
                store.remove(name)
                disconnect(name)
                refresh()
        for label, callback in (("Crear usuario", lambda: edit(True)), ("Editar usuario", lambda: edit(False)), ("Eliminar usuario", remove), ("Desconectar usuario", lambda: disconnect(selected())), ("Actualizar conexiones", refresh), ("Cerrar", dialog.accept)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            layout.addWidget(button)
        refresh()
        dialog.exec()

    def _show_remote_server_identity(self):
        import hashlib
        import ssl
        import socket
        from PySide6.QtWidgets import QFormLayout, QLineEdit, QPushButton
        config = getattr(self, "_remote_server_identity", None)
        if not config:
            QMessageBox.warning(self, "Servidor remoto", "La identidad del servidor todavía no está disponible. Consulta error.log.")
            return
        try:
            with open(config["certificate"], encoding="ascii") as stream:
                fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(stream.read())).hexdigest()
        except Exception:
            logging.getLogger(__name__).exception("Error al consultar certificado remoto")
            QMessageBox.warning(self, "Servidor remoto", "No se pudo leer el certificado.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Datos del servidor de audio remoto")
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        layout.addLayout(form)
        host = config.get("host", "0.0.0.0")
        if host in ("0.0.0.0", "::", ""):
            host = socket.gethostname()
        port = str(config.get("port", 8765))
        fields = (("Nombre local del servidor", host), ("Puerto", port),
                  ("Huella SHA-256", fingerprint))
        for label, value in fields:
            field = QLineEdit(value)
            field.setReadOnly(True)
            field.setAccessibleName(label)
            if label == "Token de acceso":
                field.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow(label, field)
            copy_button = QPushButton("Copiar " + label.lower())
            copy_button.clicked.connect(lambda checked=False, v=value: QApplication.clipboard().setText(v))
            form.addRow("", copy_button)
        layout.addWidget(QLabel("Para conexiones externas utiliza la dirección pública o DNS alcanzable. Comparte las credenciales individuales y la huella por un canal de confianza."))
        close_button = QPushButton("Cerrar")
        close_button.clicked.connect(dialog.accept)
        layout.addWidget(close_button)
        dialog.exec()

    def _manage_remote_sources(self):
        engine = self.audio_engine
        router = engine.master_bus.remote_audio
        dialog = QDialog(self)
        dialog.setWindowTitle("Fuentes del servidor de audio remoto")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Selecciona únicamente las fuentes que deseas transmitir."))
        scroll = QScrollArea(dialog)
        scroll.setWidgetResizable(True)
        panel = QWidget()
        items = QVBoxLayout(panel)
        sources = [
            ("Principal", ("deck_1_Principal", "deck_5_Principal B")),
            ("Sintonías", ("deck_2_Sintonías",)),
            ("Auxiliar", ("deck_3_Auxiliar",)),
            ("Locuciones horarias", ("deck_4_Hora",)),
            ("Toks", ("deck_90_Toks",)),
            ("AutoIntros", ("deck_6_AutoIntro",)),
            ("Cartuchera", ("deck_92_Pisador",)),
            ("Retransmisión", ("relay",)),
        ]
        sources.extend((f"Micrófono {i}", (f"mic_{i}",)) for i in range(1, INPUT_COUNT + 1))
        sources.extend((f"Línea de entrada {i}", (f"line_{i}",)) for i in range(1, INPUT_COUNT + 1))
        sources.extend((f"Recepción {i+1}: {receiver.name}", (f"remote:{i+1}",))
                       for i, receiver in enumerate(router.receivers))
        selected = set(router.export_config()["send_sources"])
        checks = []
        for label, keys in sources:
            check = QCheckBox(label)
            check.setAccessibleName(label)
            check.setChecked(any(key in selected for key in keys))
            items.addWidget(check)
            checks.append((check, keys))
        scroll.setWidget(panel)
        layout.addWidget(scroll)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Guardar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            new_sources = {key for check, keys in checks if check.isChecked() for key in keys}
            if any(key.startswith("remote:") for key in new_sources):
                if QMessageBox.question(self, "Retorno de audio",
                    "Has seleccionado recepciones remotas para transmitir. Esto puede producir un bucle de audio. ¿Guardar igualmente?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return
            with router._lock:
                router.send_sources = new_sources
            ConfigManager.save(engine)

    def _manage_remote_receptions(self):
        engine = self.audio_engine
        labels = {"principal": "Master 1", "master2": "Master 2",
                  "monitor": "Monitor 1", "monitor2": "Monitor 2"}
        destinations = [(key, labels.get(key, key)) for key in audio_config.output_routes]
        destinations.extend((f"encoder:{enc.id}", f"Encoder: {enc.name}")
                            for enc in encoder_manager.encoders)
        dialog = RemoteReceptionDialog(engine.master_bus.remote_audio, destinations, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            router = engine.master_bus.remote_audio
            previous = router.export_config()
            restart = []
            manual_states = {}
            changed = set()
            def connection_key(data):
                mode = data.get("mode", "automatic")
                common = (mode, data.get("username", ""), data.get("token", ""), data.get("fingerprint", ""), int(data.get("bitrate", 128000)))
                direct = (str(data.get("address", "")).strip(),) if mode != "bridge" else ()
                bridge = tuple(str(data.get(k, "8766" if k == "bridge_port" else "")) for k in ("bridge_host", "bridge_port", "bridge_username", "bridge_password", "bridge_fingerprint", "bridge_room")) if mode != "direct" else ()
                return common + direct + bridge
            # Reuse only an already trusted pin for the exact same direct endpoint.
            def direct_endpoint(data):
                address = str(data.get("address", "")).strip()
                if not address:
                    return None
                try:
                    parsed = urllib.parse.urlsplit(address if "://" in address else "tls://" + address)
                    return (parsed.hostname, parsed.port or 8765) if parsed.hostname else None
                except ValueError:
                    return None
            for new in dialog.drafts["receivers"]:
                if new.get("mode") != "direct" or new.get("fingerprint"):
                    continue
                endpoint = direct_endpoint(new)
                if endpoint is None:
                    continue
                pins = {old.get("fingerprint", "").replace(":", "").strip().lower()
                        for old in previous["receivers"]
                        if old.get("mode") == "direct" and direct_endpoint(old) == endpoint
                        and old.get("fingerprint")}
                if len(pins) == 1:
                    pin = next(iter(pins))
                    if len(pin) == 64 and all(c in "0123456789abcdef" for c in pin):
                        new["fingerprint"] = pin
            for index, (old, new) in enumerate(zip(previous["receivers"], dialog.drafts["receivers"])):
                if old == new:
                    continue
                changed.add(index)
                if router.receivers[index].enabled and connection_key(old) != connection_key(new):
                    manual_states[index] = router.receivers[index].manual_active
                    engine.remote_controller.stop_receiver(index)
                    restart.append(index)
            with router._lock:
                for index, new in enumerate(dialog.drafts["receivers"]):
                    if index not in changed:
                        continue
                    receiver = router.receivers[index]
                    receiver.name = new["name"]
                    receiver.address = new["address"]
                    receiver.token = new.get("token", "")
                    receiver.username = new.get("username", "")
                    receiver.fingerprint = new.get("fingerprint", "")
                    for key in ("bridge_host", "bridge_port", "bridge_username", "bridge_password", "bridge_fingerprint", "bridge_room"):
                        setattr(receiver, key, new.get(key, "8766" if key == "bridge_port" else ""))
                    receiver.mode = new["mode"]
                    receiver.bitrate = new.get("bitrate", 128000)
                    receiver.monitor_destinations = set(new.get("monitor_destinations", []))
                    receiver.volume = new["volume"]
                    receiver.fade_in = new.get("fade_in", 0.0)
                    receiver.fade_out = new.get("fade_out", 0.0)
                    receiver.buffer_ms = REMOTE_BUFFER_DEFAULT_MS
                    receiver.silence_enabled = new.get("silence_enabled", False)
                    receiver.silence_db = new.get("silence_db", -55.0)
                    receiver.silence_seconds = new.get("silence_seconds", 2.0)
                    router._silence_settings(index, receiver)
                    receiver.destinations = set(new["destinations"])
            ConfigManager.save(engine)
            for index in changed:
                receiver = router.receivers[index]
                if not receiver.enabled and receiver.username and receiver.token and (receiver.address or receiver.bridge_host):
                    self._toggle_remote_reception(index, desired=manual_states.get(index, False))

    def _create_menu_bar(self):
        menu_bar = self.menuBar()
        menu_lista = menu_bar.addMenu("&Lista")
        self._playlist_file = None
        self._playlist_saved = ()
        files_menu = menu_lista.addMenu("Gestionar listas")
        for label, callback, shortcut in (("Nuevo", self._playlist_new, "Ctrl+Shift+N"), ("Abrir...", self._playlist_open, "Ctrl+Shift+O"), ("Guardar", self._playlist_save, "Ctrl+S"), ("Guardar como...", self._playlist_save_as, "Ctrl+Shift+S")):
            files_menu.addAction(QAction(label, self, shortcut=QKeySequence(shortcut), shortcutContext=Qt.WindowShortcut, triggered=callback))
        files_menu.addAction(QAction('Exportar lista…', self, shortcut=QKeySequence('Ctrl+Shift+E'),
                                     shortcutContext=Qt.WindowShortcut, triggered=self._playlist_export))
        menu_lista.addSeparator()
        self._setup_window_actions(menu_lista)

        menu_lista.addAction(QAction("1. Añadir Archivos de Audio al Reproductor Seleccionado...", self, shortcut=QKeySequence("O"), shortcutContext=Qt.WindowShortcut, triggered=lambda: self._run_if_main_active_and_not_typing(self._menu_add_files)))
        menu_lista.addAction(QAction("Abrir URL de audio...\tU", self, triggered=lambda: self._run_if_main_active_and_not_typing(self._menu_add_audio_url)))
        menu_lista.addAction(QAction("2. Insertar Locución Horaria", self, triggered=self._menu_insert_time_announcement))
        menu_lista.addAction(QAction("Insertar silencio...", self, shortcut=QKeySequence("F5"), shortcutContext=Qt.WindowShortcut, triggered=self._insert_silence))
        menu_lista.addAction(QAction("3. Eliminar Pista Seleccionada", self, triggered=self._menu_remove_item))
        menu_lista.addAction(QAction("5. Insertar Pista Aleatoria (Carpeta)...", self, shortcut=QKeySequence("Ctrl+L"), shortcutContext=Qt.WindowShortcut, triggered=self._menu_add_random_folder))

        menu_config = menu_bar.addMenu(ui_text('&Configuración'))
        menu_config.addAction(QAction(ui_text('Gestionar perfiles...'), self, shortcut=QKeySequence("Ctrl+N"), triggered=self._manage_profiles))
        menu_config.addAction(QAction(ui_text('Ajustes de Audio, Dispositivos y Encoders...'), self, shortcut=QKeySequence("Ctrl+O"), triggered=self._open_settings))

        menu_tools = menu_bar.addMenu("&Herramientas")
        menu_tools.addAction(QAction("Recepciones de audio remoto...", self, triggered=self._manage_remote_receptions))
        menu_tools.addAction(QAction("Fuentes del servidor de audio remoto...", self, triggered=self._manage_remote_sources))
        menu_tools.addAction(QAction("Datos del servidor de audio remoto...", self, triggered=self._show_remote_server_identity))
        menu_tools.addAction(QAction("Gestionar usuarios de audio remoto...", self, triggered=self._manage_remote_users))
        menu_tools.addAction(QAction("Configurar servidor de audio remoto...", self, triggered=self._configure_remote_port))
        menu_tools.addAction(QAction("Puentes de emisión remota...", self, triggered=self._manage_bridge_senders))
        remote_menu = menu_tools.addMenu("Seleccionar recepción remota")
        for index in range(10):
            digit = (index + 1) % 10
            action = QAction(f"Recepción remota {index+1}", self)
            action.setShortcut(QKeySequence(f"Shift+{digit}"))
            action.setShortcutContext(Qt.WindowShortcut)
            action.triggered.connect(lambda checked=False, i=index: self._select_remote_reception(i))
            remote_menu.addAction(action)

        self.act_record_menu = QAction("Iniciar grabación (R)", self, triggered=self._toggle_recording)
        menu_tools.addAction(self.act_record_menu)
        menu_tools.addAction(QAction("Gestor de pisadores...", self, shortcut=QKeySequence("Ctrl+K"), shortcutContext=Qt.WindowShortcut, triggered=self._manage_pisadores))
        menu_tools.addAction(QAction("Detener pisador", self, shortcut=QKeySequence("Escape"), shortcutContext=Qt.WindowShortcut, triggered=self._stop_pisador))

        act_dtmf = QAction("Generador de tonos DTMF y MF...", self, triggered=self._open_dtmf_generator)
        act_dtmf.setShortcut(QKeySequence("F4"))
        act_dtmf.setShortcutContext(Qt.ApplicationShortcut)
        menu_tools.addAction(act_dtmf)

        act_sched = QAction("Planificador de Eventos...", self, triggered=self._toggle_scheduler)
        act_sched.setShortcut(QKeySequence("F2"))
        act_sched.setShortcutContext(Qt.ApplicationShortcut)
        menu_tools.addAction(act_sched)

        menu_tools.addAction(QAction("Servidores Integrados y Oyentes...", self, triggered=lambda: IntegratedServerDialog(encoder_manager, self).exec()))

        menu_help = menu_bar.addMenu("&Ayuda")
        menu_help.addAction(QAction("Acerca de...", self, triggered=self._show_build_info))
        update_action = QAction("Buscar actualizaciones...", self, triggered=lambda: self._check_updates(True))
        update_action.setShortcut(QKeySequence("Ctrl+Alt+U"))
        update_action.setShortcutContext(Qt.WindowShortcut)
        menu_help.addAction(update_action)
        help_action = QAction("Manual de ayuda...", self, triggered=self._show_help_manual)
        help_action.setShortcut(QKeySequence("F1"))
        help_action.setShortcutContext(Qt.WindowShortcut)
        menu_help.addAction(help_action)
        menu_help.addAction(QAction("Historial de cambios...", self, triggered=self._show_change_history))
        menu_help.addAction(QAction("Contactar por e-mail...", self, triggered=lambda: webbrowser.open("mailto:radio@serviciosderadio.com")))
        # Con un menú abierto, las teclas sueltas (S, N, P, Q...) no deben activar los atajos globales.
        def set_global_shortcuts(enabled):
            for shortcut in getattr(self, "_shortcuts", []):
                shortcut.setEnabled(enabled)
        def after_menu_hide():
            # 150 ms: NVDA procesa el cierre del menú después de Qt y cancela
            # los avisos en cola al creer que el foco no cambió; si hablamos en
            # el mismo instante, nuestro aviso muere antes de oírse (337).
            all_closed = QApplication.activePopupWidget() is None
            set_global_shortcuts(all_closed)
            if all_closed:
                self._announce_menu_closed_focus()
        for top_menu in menu_bar.findChildren(QMenu):
            top_menu.aboutToShow.connect(lambda: set_global_shortcuts(False))
            top_menu.aboutToHide.connect(lambda: QTimer.singleShot(150, after_menu_hide))

    def _announce_menu_closed_focus(self):
        # NVDA no avisa al cerrar los menús de Qt con Escape (Qt 6 usa UIA y
        # los menús clásicos de Windows sí lo hacen; pedido de Rubén, dic 2026).
        # El evento de foco reenviado no basta (NVDA lo descarta al creer que
        # el foco no cambió), así que se anuncia por voz el nombre del control
        # que recupera el foco, por el mismo canal NVDA que usa speak_player.
        widget = QApplication.focusWidget()
        name = widget.accessibleName() if widget is not None else ""
        if not name and widget is not None:
            name = widget.objectName()
        if not name:
            name = self.windowTitle()
        if name:
            accessibility.speak_player(name, interrupt=True)

    def _load_pisadores(self):
        self._pisador_path = os.path.join(DATA_DIR, "pisadores.json")
        self._pisador_pages = [{"name": "Página " + key, "slots": [{"name": "", "path": "", "music": 30, "volume": 100} for _ in range(10)]} for key in "1234567890"]
        self._pisador_page = 0
        self._pisador_deck = AudioPlayerDeck("Pisador", deck_num=92)
        from cart_audio_prep import CartAudioPrep
        self._pisador_cache = CartAudioPrep()
        self._pisador_generation = 0
        self.pisador_message.connect(self._show_pisador_message, Qt.ConnectionType.QueuedConnection)
        try:
            with open(self._pisador_path, encoding="utf-8") as f:
                saved = json.load(f)
            for i, page in enumerate(saved.get("pages", [])[:10]):
                self._pisador_pages[i]["name"] = str(page.get("name", self._pisador_pages[i]["name"]))
                for j, slot in enumerate(page.get("slots", [])[:10]):
                    self._pisador_pages[i]["slots"][j] = {"name": str(slot.get("name", "")), "path": str(slot.get("path", "")), "music": max(0, min(100, int(slot.get("music", 30)))), "volume": max(0, min(100, int(slot.get("volume", 100))))}
            self._pisador_page = max(0, min(9, int(saved.get("active", 0))))
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        self._prepare_pisador_page()

    def _prepare_pisador_page(self):
        slots = self._pisador_pages[self._pisador_page]['slots']
        self._pisador_cache.replace_page(os.path.expanduser(os.path.expandvars(slot['path'])) for slot in slots)

    def _save_pisadores(self):
        with open(self._pisador_path + ".tmp", "w", encoding="utf-8") as f:
            f.write(native_json.dumps({"pages": self._pisador_pages, "active": self._pisador_page}, indent=2))
        os.replace(self._pisador_path + ".tmp", self._pisador_path)

    def _refresh_mouse_cart(self):
        if not hasattr(self, "_mouse_cart_slots"):
            return
        page = self._pisador_pages[self._pisador_page]
        self._mouse_cart_page.setText(page["name"])
        for index, button in enumerate(self._mouse_cart_slots):
            slot = page["slots"][index]
            label = slot["name"] or os.path.basename(os.path.normpath(slot["path"])) if slot["path"] else slot["name"] or "Sin asignar"
            button.setText("1234567890"[index] + " - " + label)
            button.setToolTip("Doble clic para reproducir: " + label)

    def eventFilter(self, obj, event):
        if obj is getattr(self, "list_encoders", None) and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space:
            self._toggle_selected_encoder()
            return True
        index = obj.property("mousePisadorIndex")
        if index is not None and event.type() == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
            self._play_pisador(int(index))
            return True
        return super().eventFilter(obj, event)

    def _select_pisador_page(self, index):
        self._pisador_page = index
        self._refresh_mouse_cart()
        self._prepare_pisador_page()
        try:
            self._save_pisadores()
        except OSError:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            accessibility.speak_player("No se pudo guardar la página activa", interrupt=True)
        accessibility.speak_player(self._pisador_pages[index]["name"], interrupt=True)

    def _show_pisador_message(self, generation, message):
        if generation == self._pisador_generation:
            accessibility.speak_player(message, interrupt=True)

    def _stop_pisador(self):
        self._pisador_generation += 1
        self._pisador_deck.stop()
        self.audio_engine.master_bus.clear_source(self._pisador_deck.source_id)

    def _play_pisador(self, index):
        slot = self._pisador_pages[self._pisador_page]["slots"][index]
        self._play_pisador_slot(slot)

    def _play_pisador_slot(self, slot):
        path = os.path.expanduser(os.path.expandvars(slot["path"]))
        direct = bool(path) and not os.path.isdir(path)
        if not direct and path:
            path = pick_random_audio_from_folder(path)
        if not path or not os.path.isfile(path):
            accessibility.speak_player("Pisador no configurado, archivo no disponible o carpeta sin audios", interrupt=True)
            return
        self._stop_pisador()
        generation = self._pisador_generation
        label = slot["name"] or os.path.basename(path)
        bus = self.audio_engine.master_bus
        bus.pisador_gain = slot["music"] / 100
        bus.pisador_ramp_ms = (None, None)  # pisadores manuales: rampa general de Ducking
        bus.pisador_source = self._pisador_deck
        self._pisador_deck.play_track(path, -2, slot["volume"], engine=self.audio_engine,
            use_dsp=audio_config.emision_use_dsp, send_to_broadcast=True, config=audio_config,
            trim_silence=self.audio_engine.should_trim_silence(path), silence_db=self.audio_engine.fade_settings.get("silence_db", -50),
            prepared_audio=self._pisador_cache.get if direct else None,
            on_started=lambda: self.pisador_message.emit(generation, label),
            on_error=lambda error: self.pisador_message.emit(generation, "Error reproduciendo pisador " + label + ": " + error))

    def _manage_pisadores(self):
        pages = json.loads(json.dumps(self._pisador_pages))
        dlg = QDialog(self)
        dlg.setWindowTitle("Gestor de pisadores")
        form = QFormLayout(dlg)
        page = QComboBox()
        for i, p in enumerate(pages):
            page.addItem("1234567890"[i] + " - " + p["name"])
        page.setCurrentIndex(self._pisador_page)
        form.addRow("Página:", page)
        name = QLineEdit()
        form.addRow("Nombre de la página:", name)
        slots = QListWidget()
        slots.setAccessibleName("Pisadores de la página")
        form.addRow(slots)
        def refresh():
            i = page.currentIndex()
            name.setText(pages[i]["name"])
            slots.clear()
            for j, slot in enumerate(pages[i]["slots"]):
                slots.addItem("1234567890"[j] + " - " + (slot["name"] or os.path.basename(slot["path"]) or "Sin asignar"))
            slots.setCurrentRow(0)
        def rename():
            i = page.currentIndex()
            pages[i]["name"] = name.text().strip() or ("Página " + "1234567890"[i])
            page.setItemText(i, "1234567890"[i] + " - " + pages[i]["name"])
        name.textEdited.connect(lambda _: rename())
        page.currentIndexChanged.connect(refresh)
        def edit():
            i, j = page.currentIndex(), slots.currentRow()
            if j < 0:
                return
            slot = pages[i]["slots"][j]
            sub = QDialog(dlg)
            sub.setWindowTitle("Configurar pisador " + "1234567890"[j])
            f = QFormLayout(sub)
            label = QLineEdit(slot["name"])
            path = QLineEdit(slot["path"])
            browse = QPushButton("Buscar archivo de audio...")
            def choose():
                file, _ = QFileDialog.getOpenFileName(sub, "Archivo del pisador", "", "Audio (*.mp3 *.wav *.ogg *.flac *.aac *.m4a *.alac *.aiff *.aif *.wma *.opus)")
                if file:
                    path.setText(file)
            browse.clicked.connect(choose)
            folder = QPushButton("Seleccionar carpeta de audios...")
            def choose_folder():
                directory = QFileDialog.getExistingDirectory(sub, "Carpeta de pisadores", path.text() if os.path.isdir(path.text()) else "")
                if directory:
                    path.setText(directory)
            folder.clicked.connect(choose_folder)
            music = QSpinBox()
            music.setRange(0, 100)
            music.setSuffix(" %")
            music.setValue(slot["music"])
            volume = QSpinBox()
            volume.setRange(0, 100)
            volume.setSuffix(" %")
            volume.setValue(slot["volume"])
            f.addRow("Nombre:", label)
            f.addRow("Archivo o carpeta:", path)
            f.addRow(browse)
            f.addRow(folder)
            f.addRow("Volumen restante de Principal y Sintonías:", music)
            f.addRow("Volumen del pisador:", volume)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.accepted.connect(sub.accept)
            buttons.rejected.connect(sub.reject)
            f.addRow(buttons)
            if sub.exec() == QDialog.Accepted:
                pages[i]["slots"][j] = {"name": label.text().strip(), "path": path.text().strip(), "music": music.value(), "volume": volume.value()}
                refresh()
                slots.setCurrentRow(j)
        def remove():
            i, j = page.currentIndex(), slots.currentRow()
            if j >= 0:
                pages[i]["slots"][j] = {"name": "", "path": "", "music": 30, "volume": 100}
                refresh()
                slots.setCurrentRow(j)
        def test_slot():
            i, j = page.currentIndex(), slots.currentRow()
            if j >= 0:
                self._play_pisador_slot(pages[i]["slots"][j])
        for label, cb in (("Editar pisador...", edit), ("Probar pisador (en emisión)", test_slot), ("Detener pisador", self._stop_pisador), ("Quitar asignación", remove)):
            button = QPushButton(label)
            button.clicked.connect(cb)
            form.addRow(button)
        slots.itemActivated.connect(lambda _: edit())
        refresh()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec() == QDialog.Accepted:
            self._pisador_pages = pages
            self._pisador_page = page.currentIndex()
            self._refresh_mouse_cart()
            self._prepare_pisador_page()
            try:
                self._save_pisadores()
            except OSError as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                QMessageBox.warning(self, "Pisadores", str(exc))

    def _save_rotation(self):
        return self._playlist_save_as(self._focused_playlist(), rotation=True)

    def _playlist_write_rotation(self, path, target):
        entries = self._playlist_entries(target)
        tracks, invalid = rotation_tracks_from_entries(entries, self._clean_playlist_entry)
        for entry in invalid:
            logging.getLogger("programme").warning("Entrada ROT no válida: original=%r existe=%s", entry, os.path.exists(str(entry)))
        if not tracks:
            QMessageBox.warning(self, "Guardar rotaciones", "No hay pistas de audio válidas en el reproductor seleccionado.")
            return False
        if invalid:
            QMessageBox.warning(self, "Guardar rotaciones", "La rotación contiene entradas especiales o archivos no disponibles. Elimina esas entradas antes de guardar como ROT.")
            return False
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                f.write("".join(p + "\n" for p in tracks))
            os.replace(path + ".tmp", path)
            self.audio_engine.rot_manager.reset(path)
            if target is self.deck_principal_list:
                self._playlist_file = path
                self._playlist_saved = tuple(entries)
            else:
                target._playlist_path = path
                target._saved_entries = tuple(entries)
            accessibility.speak_player(f"Rotación guardada, {len(tracks)} pistas", interrupt=True)
            return True
        except OSError as exc:
            logging.getLogger(__name__).exception("Error al guardar rotación")
            QMessageBox.warning(self, "Guardar rotaciones", str(exc))
            return False

    def _playlist_confirm_replace(self, target):
        if tuple(self._playlist_entries(target)) == (self._playlist_saved if target is self.deck_principal_list else getattr(target, "_saved_entries", ())):
            return True
        answer = QMessageBox.question(self, "Cambios sin guardar", "¿Guardar la lista actual antes de continuar?", QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if answer == QMessageBox.Save:
            return self._playlist_save(target)
        return answer == QMessageBox.Discard

    def _playlist_replace(self, entries, path, target, *, announce=True):
        if target is not self.deck_principal_list:
            if not hasattr(self, "_secondary_playing_rows"):
                self._secondary_playing_rows = {}
            if target is self.deck_sintonias_list:
                queue = getattr(self, "_priority_queue", [])
                queue[:] = [entry for entry in queue if entry[0] != 2]
                if not self.audio_engine.player_sintonias.is_playing:
                    self._stop_sintonias()
                self._secondary_playing_rows[2] = -1
                if self.audio_engine.player_sintonias.is_playing:
                    self._secondary_replaced_playing = getattr(self, "_secondary_replaced_playing", set()) | {2}
                self.current_sintonias_file = None
                self._sintonias_m3u = bool(path)
            else:
                if not self.audio_engine.player_auxiliar.is_playing:
                    self._stop_auxiliar()
                self._secondary_playing_rows[3] = -1
                if self.audio_engine.player_auxiliar.is_playing:
                    self._secondary_replaced_playing = getattr(self, "_secondary_replaced_playing", set()) | {3}
                self._auxiliar_m3u = bool(path)
            target.set_tracks([(entry, self._secondary_track_label(entry)) for entry in entries])
            target._saved_entries = tuple(entries)
            target._playlist_path = path
            if announce and not getattr(self, "_restoring_session", False):
                target.setFocus()
                accessibility.speak_player(f"{target.deck_title}, {len(entries)} pistas", interrupt=True)
            return
        self._event_m3u_principal_source = None
        self._playing_row = -1
        if not self.audio_engine.player_principal.is_playing:
            self._playing_start_dt = None
            self._playing_duration_sec = 0.0
        queue = getattr(self, "_priority_queue", [])
        self._priority_queue = [entry for entry in queue if entry[0] != 1]
        self.list_tracks.clear()
        for entry in entries:
            self.list_tracks.add_track_path(entry)
        self._playlist_file = path
        self._playlist_saved = tuple(entries)
        self._refresh_playlist_schedule()
        if announce and not getattr(self, "_restoring_session", False):
            self.deck_principal_list.setFocus()
            accessibility.speak_player(f"Lista {os.path.basename(path) if path else 'nueva'}, {len(entries)} pistas", interrupt=True)

    def _playlist_new(self):
        target = self._focused_playlist()
        if self._playlist_confirm_replace(target):
            self._playlist_replace([], None, target)

    def _playlist_open(self):
        target = self._focused_playlist()
        path, _ = QFileDialog.getOpenFileName(self, "Abrir lista", "", "Listas y rotaciones (*.m3u *.rot);;Listas M3U (*.m3u);;Rotaciones ROT (*.rot)")
        if not path or not self._playlist_confirm_replace(target):
            return
        if not path.lower().endswith((".m3u", ".rot")):
            QMessageBox.warning(self, "Abrir lista", "Selecciona un archivo .m3u o .rot.")
            return
        try:
            if path.lower().endswith(".rot"):
                with open(path, encoding="utf-8-sig") as f:
                    entries = [os.path.join(os.path.dirname(path), line.strip()) for line in f if line.strip() and not line.lstrip().startswith("#")]
            else:
                entries = self._expand_m3u_files([path])
            if not entries:
                QMessageBox.warning(self, "Abrir lista", "Lista o rotación vacía o inaccesible.")
                return
            self._playlist_replace(entries, path, target)
        except Exception as exc:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            QMessageBox.warning(self, "Abrir lista", str(exc))

    def _playlist_entries(self, target):
        return self._get_playlist_items() if target is self.deck_principal_list else [target.item(i).data(Qt.UserRole) for i in range(target.count())]

    def _remember_playlist_export_target(self, _previous, focus):
        if focus is None:
            return
        for deck in (self.deck_principal_list,self.deck_sintonias_list,self.deck_auxiliar_list):
            if focus is deck or deck.isAncestorOf(focus):
                self._playlist_export_target=deck
                return

    def _playlist_export(self):
        target=self._playlist_export_target
        entries=self._playlist_entries(target)
        if not entries:
            accessibility.speak_player(f'La lista {target.deck_title} está vacía',interrupt=True)
            return False
        title=f'Exportar lista {target.deck_title}'
        path,selected=QFileDialog.getSaveFileName(self,title,target.deck_title,PLAYLIST_EXPORT_FILTER)
        if not path:
            return False
        destination,fmt=export_destination(path,selected)
        # The dialog confirms overwrite for its own path, not for an extension
        # it did not append or for any corrected suffix.
        if destination!=path and os.path.exists(destination):
            message=f'¿Reemplazar «{os.path.basename(destination)}»?'
            if QMessageBox.question(self,title,message,QMessageBox.Yes | QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                return False
        try:
            write_playlist_export(destination,fmt,entries,target.deck_title)
        except (OSError,ValueError,RuntimeError) as exc:
            QMessageBox.warning(self,title,str(exc))
            return False
        out={'txt':'TXT','pdf':'PDF','docx':'Word'}[fmt]
        unit = 'pista' if len(entries)==1 else 'pistas'
        accessibility.speak_player(f'Lista {target.deck_title} exportada a {out}: {len(entries)} {unit}',interrupt=True)
        return True

    def _playlist_save(self, target=None):
        target = self._focused_playlist() if target is None or isinstance(target, bool) else target
        path = self._playlist_file if target is self.deck_principal_list else getattr(target, "_playlist_path", None)
        if not path:
            return self._playlist_save_as(target)
        return self._playlist_write(path, target)

    def _playlist_save_as(self, target=None, rotation=False):
        target = self._focused_playlist() if target is None or isinstance(target, bool) else target
        current_path = self._playlist_file if target is self.deck_principal_list else getattr(target, "_playlist_path", None)
        filters = "Rotación ROT (*.rot);;Lista M3U (*.m3u)" if rotation or (current_path or "").lower().endswith(".rot") else "Lista M3U (*.m3u);;Rotación ROT (*.rot)"
        path, selected = QFileDialog.getSaveFileName(self, "Guardar lista como", current_path or "", filters)
        if not path:
            return False
        extension = ".rot" if "(*.rot)" in selected else ".m3u"
        if not path.lower().endswith(extension):
            if path.lower().endswith((".m3u", ".rot")):
                path = os.path.splitext(path)[0]
            path += extension
            if os.path.exists(path) and QMessageBox.question(self, "Guardar lista", "¿Reemplazar el archivo existente?") != QMessageBox.Yes:
                return False
        return self._playlist_write(path, target)

    def _playlist_write(self, path, target):
        if path.lower().endswith(".rot"):
            return self._playlist_write_rotation(path, target)
        entries = self._playlist_entries(target)
        try:
            with open(path + ".tmp", "w", encoding="utf-8", newline="") as f:
                f.write("#EXTM3U\n")
                for entry in entries:
                    entry = self._clean_playlist_entry(entry)
                    if entry.startswith("[SRB-TONE:"):
                        f.write("#SRB-TONE:"+entry[10:-1]+"\n")
                    elif os.path.basename(os.path.dirname(entry)) == "tonos_dtmf" and os.path.isfile(entry+".json"):
                        with open(entry+".json", encoding="utf-8") as meta:
                            spec = json.load(meta)
                        f.write("#SRB-TONE:"+json.dumps(spec, ensure_ascii=True)+"\n")
                    else:
                        f.write(entry+"\n")
            os.replace(path + ".tmp", path)
            if target is self.deck_principal_list:
                self._playlist_file = path
                self._playlist_saved = tuple(entries)
            else:
                target._playlist_path = path
                target._saved_entries = tuple(entries)
            accessibility.speak_player("Lista guardada: " + os.path.basename(path), interrupt=True)
            return True
        except Exception as exc:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            QMessageBox.warning(self, "Guardar lista", str(exc))
            return False

    def _show_help_manual(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Manual de ayuda - Servicios Radio Broadcaster")
        dialog.resize(700, 500)
        layout = QVBoxLayout(dialog)
        manual = QPlainTextEdit()
        manual.setLineWrapMode(QPlainTextEdit.NoWrap)
        manual.setReadOnly(True)
        manual.setTextInteractionFlags(Qt.TextSelectableByKeyboard | Qt.TextSelectableByMouse)
        manual.setFocusPolicy(Qt.StrongFocus)
        manual.setTabChangesFocus(True)
        manual.setAccessibleName("Manual de ayuda")
        manual.setPlainText("""SERVICIOS RADIO BROADCASTER

1.
Reproducción
Tab permite recorrer los controles.
Selecciona una pista en Principal, Sintonías o Auxiliar.
P reproduce y S detiene el reproductor enfocado.
N avanza en Principal.
Suprimir elimina la pista seleccionada de la lista, no del disco.
O añade archivos al reproductor enfocado.
Ctrl+L añade una pista aleatoria de una carpeta.
Ctrl+J anuncia la duración de las pistas marcadas con Espacio.
F5 abre el generador de silencio.
Ctrl+Suprimir vacía la lista enfocada.
Espacio marca pistas.
Q y Mayús+Q gestionan la cola de prioridad de Principal y Sintonías.

2.
Listas
Lista > Gestionar listas: Ctrl+Mayús+N crea una lista nueva.
Ctrl+Mayús+O abre M3U.
U abre una URL de audio desde la ventana principal.
Ctrl+S guarda.
Ctrl+Mayús+S guarda como.
Ctrl+Mayús+E exporta la lista del último reproductor seleccionado a TXT, PDF o Word.
Las acciones afectan al reproductor enfocado y Nuevo y Abrir solicitan guardar cambios pendientes.


3.
Audio
Ctrl+O abre Configuración.
Activa los dispositivos de Master 1, Master 2, Monitor 1, Monitor 2 y preescucha según tus necesidades.
Ajusta sus volúmenes independientes.
En Salidas, Enrrutado, selecciona las entradas y efectos de cada salida.
Cada micrófono y línea dispone de volumen y preamplificación manual en dB.
Ctrl+Mayús+1 a 4 activa o desactiva los micrófonos 1 a 4.
Ctrl+Mayús+5 a 8 controla las líneas de entrada 1 a 4.
M alterna la atenuación manual.
En la ventana principal, Ctrl+M y Mayús+M silencian o reactivan el Monitor 1 y 2. Ctrl+U y Mayús+U hacen lo mismo con las salidas físicas Master 1 y 2, sin cortar los encoders de Broadcaster.

4.
Emisión y grabación
En Configuración, Encoders, crea o edita una conexión y establece servidor, puerto, credenciales, códec y bitrate.
Elige si recibe procesamiento DSP y VST.
R inicia o detiene la grabación local.

5.
Procesamiento
Configura el DSP general y los efectos de entrada.
En VST añade plugins compatibles y activa el procesamiento.
Selecciona VST por salida en Salidas, Enrrutado.
Evita ganancias excesivas que produzcan saturación.

6.
Automatización
F2 abre el planificador.
Añade eventos con hora, acción y categoría; selecciona Reproducir Archivo de Audio para emitir audio, ROT o listas M3U; edita o ejecuta manualmente un evento seleccionado.
F3 alterna la pausa del planificador.
H reproduce una locución horaria en segundo plano.
La retransmisión por URL se inicia y detiene mediante eventos del planificador.
Los eventos de retransmisión admiten detección de tonos DTMF o MF.
F4 abre el generador DTMF.

7.
Comandos adicionales
Mayús+P: preescucha.
Ctrl+Mayús+P: ejecutar evento pendiente.
Mayús+T: anunciar pista actual.
Números 1 a 0: reproducir pisadores.
Ctrl+1 a Ctrl+0: cambiar página de pisadores.
Configuración > Sistema: búsqueda automática de actualizaciones cada 24 horas.
La búsqueda manual sigue disponible.

8.
Ayuda
Consulta el historial de cambios, busca actualizaciones o contacta con radio@serviciosderadio.com.
""")
        layout.addWidget(manual)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        manual.moveCursor(QTextCursor.Start)
        QTimer.singleShot(0, manual.setFocus)
        dialog.exec()

    def _show_change_history(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Historial de cambios - Servicios Radio Broadcaster")
        dialog.resize(640, 480)
        layout = QVBoxLayout(dialog)
        history = QTextEdit()
        history.setReadOnly(True)
        history.setTextInteractionFlags(Qt.TextSelectableByKeyboard | Qt.TextSelectableByMouse)
        history.setFocusPolicy(Qt.StrongFocus)
        history.setTabChangesFocus(True)
        history.setAccessibleName("Historial de cambios")
        initial = """Novedades incorporadas recientemente

- Volumen independiente de Master 1, Master 2, Monitor 1, Monitor 2 y preescucha.
- Selección de procesamiento DSP y VST por encoder.
- Preamplificación manual de micrófonos y líneas.
- Anuncios de estado de casillas de verificación.
- Ajustes de búfer de retransmisión.
- Planificador con edición, categorías y ejecución manual.
- Detección de tonos DTMF y MF.
- Puentes VST de 32 y 64 bits.
- Menú Ayuda al final, historial y contacto por correo."""
        try:
            with open(os.path.join(BASE_DIR, "historial_cambios.txt"), encoding="utf-8-sig") as f:
                initial = f.read() + "\n\n" + initial
        except OSError:
            logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
            pass
        history.setPlainText(initial)
        layout.addWidget(history)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        history.moveCursor(QTextCursor.Start)
        QTimer.singleShot(0, history.setFocus)
        dialog.exec()

    def _focused_playlist(self):
        focus = QApplication.focusWidget()
        for widget in (self.deck_sintonias_list, self.deck_auxiliar_list, self.deck_principal_list):
            if focus is widget or (focus is not None and widget.isAncestorOf(focus)):
                return widget
        return self.deck_principal_list

    def _menu_add_random_folder(self):
        target = self._focused_playlist()
        folder = QFileDialog.getExistingDirectory(self, "Seleccionar Carpeta para Pista Aleatoria")
        if not folder:
            return
        entry = f"{RANDOM_PREFIX}{folder}"
        if target is not self.deck_principal_list:
            entries = [(target.item(i).data(Qt.UserRole), target.item(i).text()) for i in range(target.count())]
            row = target.currentRow() + 1
            entries.insert(row, (entry, self._secondary_track_label(entry)))
            target.set_tracks(entries)
            target.setCurrentRow(row)
            target.setFocus()
        else:
            row = target.currentRow() + 1
            self.list_tracks.add_track_path(entry, insert_row=row)
            self.list_tracks.setCurrentRow(row)
            self._refresh_playlist_schedule()
            target.setCurrentRow(row)
            target.setFocus()
        accessibility.speak_player(f"Pista aleatoria añadida a {target.deck_title}", interrupt=True)

    def _insert_generated_track(self, entry, target):
        row = target.currentRow() + 1
        if target is self.deck_principal_list:
            self.list_tracks.add_track_path(entry, insert_row=row)
            self.list_tracks.setCurrentRow(row)
            self._refresh_playlist_schedule()
        else:
            entries = [(target.item(i).data(Qt.UserRole), target.item(i).text()) for i in range(target.count())]
            entries.insert(row, (entry, self._secondary_track_label(entry)))
            target.set_tracks(entries)
        target.setCurrentRow(row)
        QTimer.singleShot(0, target.setFocus)

    def _insert_silence(self):
        target = self._focused_playlist()
        dialog = QDialog(self)
        dialog.setWindowTitle("Generador de silencio")
        layout = QFormLayout(dialog)
        seconds = QLineEdit("10")
        seconds.setAccessibleName("Duración en segundos")
        layout.addRow("Duración en segundos:", seconds)
        layout.addRow(QLabel("Sin fundidos ni solapamientos"))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        def accept():
            try:
                duration = int(seconds.text().strip())
                if not 1 <= duration <= 86400:
                    raise ValueError()
            except ValueError:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                QMessageBox.warning(dialog, "Duración", "Introduzca entre 1 y 86400 segundos.")
                return
            dialog.accept()
        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)
        if dialog.exec() == QDialog.Accepted:
            duration = int(seconds.text().strip())
            entry = f"[SILENCIO: {duration}]"
            self._insert_generated_track(entry, target)
            accessibility.speak_player(f"Silencio de {duration} segundos insertado en {target.deck_title}, sin fundidos", interrupt=True)

    def _menu_insert_time_announcement(self):
        row = self.list_tracks.currentRow()
        if row >= 0:
            self.list_tracks.add_track_path("[LOCUCIÓN HORARIA]", insert_row=row + 1)
            self.list_tracks.setCurrentRow(row + 1)
        else:
            self.list_tracks.add_track_path("[LOCUCIÓN HORARIA]")
            self.list_tracks.setCurrentRow(self.list_tracks.count() - 1)
        self._refresh_playlist_schedule()
        accessibility.speak_player("Locución horaria insertada en la Lista Principal", interrupt=True)

    def _announce_playlist_duration(self):
        widget = QApplication.focusWidget()
        if widget not in (self.list_tracks, self.deck_principal_list, self.deck_sintonias_list, self.deck_auxiliar_list):
            return
        principal = widget in (self.list_tracks, self.deck_principal_list)
        name = "Principal" if principal else "Sintonías" if widget is self.deck_sintonias_list else "Auxiliar"
        marked = [widget.item(i) for i in range(widget.count()) if widget.item(i).data(Qt.UserRole + 1)]
        if not marked:
            accessibility.speak_player("No hay pistas marcadas", interrupt=True)
            return
        total = 0.0
        unknown = 0
        for item in marked:
            path = item.data(Qt.UserRole) or ""
            try:
                duration = self._get_cached_duration(path, sync=True)
            except (ValueError, OSError):
                duration = 0.0
            if duration > 0:
                total += duration
            else:
                unknown += 1
        hours, remainder = divmod(int(round(total)), 3600)
        minutes, seconds = divmod(remainder, 60)
        message = f"Lista {name}, {len(marked)} pistas marcadas. Duración {'conocida' if unknown else 'total'}: {hours} horas, {minutes} minutos y {seconds} segundos"
        if unknown:
            message += f". {unknown} pistas de duración indeterminada"
        accessibility.speak_player(message, interrupt=True)

    def _clear_focused_playlist(self):
        widget = QApplication.focusWidget()
        if widget not in (self.list_tracks, self.deck_principal_list, self.deck_sintonias_list, self.deck_auxiliar_list):
            return
        principal = widget in (self.list_tracks, self.deck_principal_list)
        target = self.list_tracks if principal else widget
        number = 1 if principal else 2 if widget is self.deck_sintonias_list else 3
        name = {1: "Principal", 2: "Sintonías", 3: "Auxiliar"}[number]
        paths = {target.item(i).data(Qt.UserRole) for i in range(target.count())}
        target.clear()
        if principal:
            self.deck_principal_list.set_tracks([])
            self._playing_row = -1
            self._playing_start_dt = None
            self._playing_duration_sec = 0.0
            self._refresh_playlist_schedule()
        else:
            getattr(self, "_secondary_playing_rows", {}).pop(number, None)
        if number in (1, 2):
            other = self.deck_sintonias_list if principal else self.list_tracks
            remaining = {other.item(i).data(Qt.UserRole) for i in range(other.count())}
            queue = getattr(self, "_priority_queue", [])
            queue[:] = [entry for entry in queue if entry[0] != number or entry[1] not in paths]
        accessibility.speak_player(f"Lista {name} vaciada", interrupt=True)

    def _menu_clear_list(self):
        if self.deck_auxiliar_list.hasFocus():
            self.deck_auxiliar_list.clear()
            return
        self.list_tracks.clear()
        self.deck_principal_list.set_tracks([])
        queue = getattr(self, "_priority_queue", [])
        queue[:] = [entry for entry in queue if entry[0] != 1]
        self._playing_row = -1
        self._playing_start_dt = None
        self._playing_duration_sec = 0.0
        accessibility.speak_player("Lista Principal vaciada", interrupt=True)

    def _menu_add_audio_url(self):
        target = self._focused_playlist()
        url, ok = QInputDialog.getText(self, "Abrir URL de audio", "URL del archivo de audio (HTTP, HTTPS, FTP o FTPS):")
        if not ok:
            return
        url = url.strip()
        try:
            parsed = urllib.parse.urlsplit(url)
            valid = parsed.scheme.lower() in ("http", "https", "ftp", "ftps") and bool(parsed.hostname)
            if valid:
                _ = parsed.port
        except ValueError:
            valid = False
        if not valid:
            QMessageBox.warning(self, "URL de audio", "Introduzca una URL válida de un archivo de audio.")
            return
        try:
            url = store_remote_credentials(url)
        except Exception:
            QMessageBox.warning(self, "URL de audio", "No se pudieron guardar las credenciales de forma segura.")
            return
        if target is self.deck_principal_list:
            self.list_tracks.add_track_path(url)
            self._refresh_playlist_schedule()
        else:
            entries = [(target.item(i).data(Qt.UserRole), target.item(i).text()) for i in range(target.count())]
            entries.append((url, self._secondary_track_label(url)))
            target.set_tracks(entries)
        accessibility.speak_player("URL de audio añadida", interrupt=True)

    def _menu_add_files(self):
        target = self._focused_playlist()
        if target is self.deck_sintonias_list:
            self._load_sintonias_file(append=True)
            return
        if target is self.deck_auxiliar_list:
            self._load_auxiliar_files()
            return
        files, _ = QFileDialog.getOpenFileNames(
            self, "Añadir Archivos de Audio a la Lista Principal", "",
            "Archivos de Audio (*.mp3 *.wav *.ogg *.flac *.aac *.m4a *.alac *.aiff *.aif *.wma *.opus *.rot *.m3u);;Todos los archivos (*.*)"
        )
        files = self._expand_m3u_files(files)
        if files:
            for f in files:
                self.list_tracks.add_track_path(f)
            self._refresh_playlist_schedule()
            accessibility.speak_player(f"{len(files)} pistas añadidas a la Lista Principal", interrupt=True)

    def _manage_profiles(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Gestión de perfiles")
        layout = QVBoxLayout(dlg)
        os.makedirs(PROFILES_ROOT, exist_ok=True)
        listing = QListWidget()
        listing.setAccessibleName("Perfiles existentes")
        listing.addItems(sorted(n for n in os.listdir(PROFILES_ROOT) if not n.startswith(".") and os.path.isdir(os.path.join(PROFILES_ROOT, n))))
        layout.addWidget(listing)
        def launch(name):
            args = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
            env = dict(os.environ)
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            try:
                subprocess.Popen(args + ["--profile", name], cwd=os.path.join(PROFILES_ROOT, name), env=env)
                dlg.accept()
            except OSError as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                QMessageBox.warning(dlg, "Perfil", str(exc))
        def create():
            name, ok = QInputDialog.getText(dlg, "Nuevo perfil", "Nombre del perfil:")
            if not ok:
                return
            name = name.strip()
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,47}", name) or name.upper() in {"CON","PRN","AUX","NUL", *("COM"+str(n) for n in range(1,10)), *("LPT"+str(n) for n in range(1,10))}:
                QMessageBox.warning(dlg, "Perfil", "Use letras sin acentos, números, espacios, guiones o guiones bajos.")
                return
            try:
                os.mkdir(os.path.join(PROFILES_ROOT, name))
            except OSError as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                QMessageBox.warning(dlg, "Perfil", str(exc))
                return
            launch(name)
        def open_existing():
            item = listing.currentItem()
            if item:
                launch(item.text())
        def delete_profile():
            item = listing.currentItem()
            if not item:
                return
            name = item.text()
            folder = os.path.join(PROFILES_ROOT, name)
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,47}", name) or os.path.islink(folder) or os.path.realpath(folder) != os.path.join(os.path.realpath(PROFILES_ROOT), name):
                QMessageBox.warning(dlg, "Perfil", "Ruta de perfil no válida.")
                return
            if PROFILE_NAME and name.casefold() == PROFILE_NAME.casefold():
                QMessageBox.warning(dlg, "Perfil en uso", "No puede eliminar el perfil actual.")
                return
            if QMessageBox.question(dlg, "Eliminar perfil", f"¿Eliminar definitivamente el perfil {name}, su configuración y sus archivos internos, incluidas las grabaciones?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            lock = QLockFile(os.path.join(folder, "instance.lock"))
            if not lock.tryLock(0):
                QMessageBox.warning(dlg, "Perfil en uso", "Cierre la instancia del perfil antes de eliminarlo.")
                return
            try:
                # Renombrar bajo bloqueo para que no se abra la carpeta mientras se elimina.
                tomb = os.path.join(PROFILES_ROOT, ".deleted-" + uuid.uuid4().hex)
                os.rename(folder, tomb)
                lock.unlock()
                shutil.rmtree(tomb)
                listing.takeItem(listing.row(item))
                accessibility.speak_player("Perfil eliminado: " + name, interrupt=True)
            except OSError as exc:
                logging.getLogger(__name__).error("Error interno: %s", sys.exc_info()[0].__name__, exc_info=True)
                QMessageBox.warning(dlg, "Eliminar perfil", str(exc))
            finally:
                lock.unlock()
        for label, callback in (("Crear perfil limpio", create), ("Abrir perfil seleccionado", open_existing), ("Eliminar perfil seleccionado", delete_profile), ("Cerrar", dlg.reject)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            layout.addWidget(button)
        dlg.exec()

    def _publicidad_config_data(self):
        path = os.path.join(DATA_DIR, "publicidad-borrador.json")
        try:
            with open(path, "r", encoding="utf-8") as stream:
                loaded = json.load(stream)
            if (isinstance(loaded, dict) and isinstance(loaded.get("spots", []), list)
                    and isinstance(loaded.get("times", []), list) and isinstance(loaded.get("block", {}), dict)
                    and isinstance(loaded.get("block", {}).get("actions", []), list)):
                return loaded
        except (OSError, ValueError):
            pass
        return {"spots": [], "times": [], "block": {"actions": []}, "fillers": [], "general": []}

    def _publicidad_config_saved(self, config):
        path = os.path.join(DATA_DIR, "publicidad-borrador.json")
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as stream:
                json.dump(config, stream, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except (OSError, TypeError, ValueError):
            logging.getLogger("programme").exception("Publicidad: no se guardó la configuración")
        self._publicidad_cache = None

    def _publicidad_set_enabled(self, checked):
        self.audio_engine.system_settings["publicidad_enabled"] = bool(checked)
        self._publicidad_observed_at = None
        ConfigManager.save(self.audio_engine, playlist_items=self._get_playlist_items())
        accessibility.speak_player("Publicidad activada" if checked else "Publicidad desactivada", interrupt=True)
        if not checked:
            self._publicidad_abort()

    def _publicidad_config(self):
        path = os.path.join(DATA_DIR, "publicidad-borrador.json")
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return None
        cached = getattr(self, "_publicidad_cache", None)
        if cached is None or cached[0] != mtime:
            self._publicidad_cache = (mtime, self._publicidad_config_data())
        return self._publicidad_cache[1]

    def _publicidad_runtime_get(self):
        runtime = getattr(self, "_publicidad_runtime", None)
        if runtime is None:
            from publicidad_runtime import AdvertisingRuntime
            runtime = AdvertisingRuntime(self._publicidad_play, self._publicidad_interrupt, time.monotonic,
                                         play_window=self._publicidad_play,
                                         hourly_active=self._protected_hourly_in_progress,
                                         completed=self._presenter_publicidad_complete)
            self._publicidad_runtime = runtime
        return runtime

    def _publicidad_abort(self):
        runtime = getattr(self, "_publicidad_runtime", None)
        if runtime is not None:
            runtime.abort()
        if getattr(self, "_publicidad_manual_relay_break", False):
            self._finish_publicidad_manual_relay_break()
        self._publicidad_timer.stop()

    def _publicidad_tick(self):
        runtime = getattr(self, "_publicidad_runtime", None)
        if runtime is not None and runtime.state and runtime.current is not None:
            deck = getattr(self, "_publicidad_playing_deck", None)
            if (runtime.state.get("presenter_turn") is not None and deck is not None
                    and deck._play_token != runtime.current[0]):
                # An external switch/stop replaced the managed playback. A later
                # timed closure must not introduce a stale return on that programme.
                runtime.state.pop("presenter_turn", None)
        if runtime is None or not runtime.timer(native_clock.now()):
            if getattr(self, "_publicidad_manual_relay_break", False):
                self._finish_publicidad_manual_relay_break()
            self._publicidad_timer.stop()

    def _publicidad_started(self, deck, token, at):
        runtime = getattr(self, "_publicidad_runtime", None)
        if runtime is None or deck is not getattr(self, "_publicidad_playing_deck", None):
            return
        block_state = runtime.state
        first = block_state is not None and block_state.get("actual_start") is None
        runtime.started(token, at)
        if not first or block_state.get("actual_start") is None:
            return
        settings = self.audio_engine.presenter_settings.get("rules", ())
        owner = self._presenter_shift_owner(settings, native_clock.now()) if settings else None
        if owner is not None and presentador.pause_uses_advertising(owner[1]) and not self.relay_live:
            block_state["presenter_turn"] = owner[2]
        from publicidad import closing_seconds
        seconds = closing_seconds(block_state.get("close_at"))
        if seconds is None:
            return
        deadline = block_state["actual_start"] + seconds
        def at_deadline():
            if runtime.state is not block_state or block_state.get("closed"):
                return
            remaining = deadline - runtime.clock()
            if remaining > 0:
                QTimer.singleShot(max(1, math.ceil(remaining * 1000)), at_deadline)
            else:
                # The recurring 250 ms watchdog remains for the rest of the
                # sequence, but it does not quantize the timed closure.
                self._publicidad_tick()
        at_deadline()

    def _presenter_publicidad_complete(self, state, block, now):
        hour = state.get("hour_after_closing")
        if hour is not None and not self.relay_live:
            self._start_automatic_hourly_announcement(hour)
        turn = state.get("presenter_turn")
        if turn is None or not state.get("spot_aired"):
            return
        rules = self.audio_engine.presenter_settings.get("rules", ())
        owner = self._presenter_shift_owner(rules, now)
        log = logging.getLogger("programme")
        if owner is None or owner[2] != turn or not presentador.pause_uses_advertising(owner[1]) or self.relay_live:
            log.warning("Presentador: vuelta de Publicidad omitida, el turno o la salida ya no son los mismos")
            return
        self._pause_return_due = (turn, now, "advertising")
        self._pause_return_waiting = True
        log.warning("Presentador: terminó el bloque %s a las %s; vuelta pendiente antes de la música",
                    block.get("name", ""), now.strftime("%H:%M:%S"))

    def _publicidad_play(self, path, duration_cap=None):
        e = self.audio_engine
        voice = getattr(self, "_presenter_voice_for_advertising", None)
        at_ad_limit = e.player_intro._play_token == getattr(self, "_presenter_ad_notice_token", None)
        if (at_ad_limit and e.player_intro.is_playing) or (voice is not None and voice[1]
                and e.player_intro.is_playing and e.player_intro._play_token == voice[0]):
            # Only this very presenter voice; the Intro deck also carries AutoIntro.
            self._presenter_voice_for_advertising = None
            self._presenter_ad_notice_token = None
            e.player_intro.stop()
            if at_ad_limit:
                e.master_bus.clear_source(e.player_intro.source_id)
        deck = e.player_principal
        self._publicidad_playing_deck = deck
        generated_tone = (os.path.normcase(os.path.dirname(path)) == os.path.normcase(os.path.join(DATA_DIR, 'tonos_dtmf'))
                          and os.path.basename(path).startswith('publicidad_'))
        fades = {} if generated_tone else e.playback_fade_options(path)
        if fades:
            # This change is for the envelope, not a new trim or overlap policy.
            fades['trim_silence'] = False
        deck.play_track(path, -2, audio_config.principal_volume, engine=e,
                        use_dsp=audio_config.emision_use_dsp, send_to_broadcast=True, config=audio_config,
                        duration_cap=duration_cap, cut_fade=not generated_tone,
                        on_first_pcm=lambda token, at, deck=deck: self.publicidad_first_pcm.emit(deck, token, at),
                        **fades)
        self._mark_hidden_event()
        if "principal" in getattr(self, "_event_recording_owners", {}):
            self._event_recording_owners["principal"] = self._hidden_event_playback
        return deck._play_token

    def _publicidad_interrupt(self, token):
        deck = getattr(self, "_publicidad_playing_deck", None)
        if deck is not None and deck._play_token == token and deck.is_playing:
            deck.stop()

    def _publicidad_tone_wav(self, action):
        """WAV del tono de una acción DTMF o MF, por todas las salidas como la inserción del Planificador."""
        kind = str(action.get("kind", "DTMF")).upper()
        value = str(action.get("value", "")).strip().upper()
        folder = os.path.join(DATA_DIR, "tonos_dtmf")
        os.makedirs(folder, exist_ok=True)
        if kind == "MF":
            import numpy as np
            try:
                frequencies = [float(v.strip().replace(",", ".")) for v in value.split(";") if v.strip()]
                if not frequencies or len(frequencies) > 16 or any(not 5 <= f <= 100 for f in frequencies):
                    raise ValueError()
            except ValueError:
                raise ValueError("Secuencia MF inválida")
            path = os.path.join(folder, "publicidad_mf_" + uuid.uuid5(uuid.NAMESPACE_OID, value).hex + ".wav")
            if not os.path.isfile(path):
                rate = 44100
                t = np.arange(rate * 3) / rate
                parts = []
                for f in frequencies:
                    if parts:
                        parts.append(np.zeros(rate, dtype=np.float32))
                    parts.append(np.sin(2 * np.pi * f * t).astype(np.float32))
                pcm = (np.clip(np.concatenate(parts), -1, 1) * 32767).astype("<i2").tobytes()
                with wave.open(path, "wb") as wav:
                    wav.setnchannels(1)
                    wav.setsampwidth(2)
                    wav.setframerate(rate)
                    wav.writeframes(pcm)
            return path
        gen = DTMFGenerator()
        if not value or len(value) > 128 or any(c not in gen.key_mapping for c in value):
            raise ValueError("Secuencia DTMF inválida")
        path = os.path.join(folder, "publicidad_" + uuid.uuid5(uuid.NAMESPACE_OID, value).hex + ".wav")
        if not os.path.isfile(path):
            with wave.open(path, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(gen.sample_rate)
                wav.writeframes(gen.sequence_pcm(value))
        return path

    def _publicidad_build_block(self, config, schedule, now):
        """Secuencia viva del bloque: jingles, apertura, cuñas, tonos, rellenos y cierre."""
        import publicidad
        block_cfg = config.get("block", {})
        rotation = getattr(self, "_publicidad_rotation", None)
        if rotation is None:
            rotation = self._publicidad_rotation = {}
        spots = publicidad.expand_spots(config.get("spots", ()), now, rotation=rotation,
                                         scheduled_at=schedule.get("_publicidad_scheduled_at"))
        if not spots:
            return None
        entries = list(block_cfg.get("jingles", ()))
        actions = list(block_cfg.get("actions", ()))
        sequence = []

        def jingle_path(entry):
            try:
                return publicidad.choose_jingle(entry)
            except Exception:
                logging.getLogger(__name__).exception("Publicidad: no se pudo elegir jingle %s", entry.get("name"))
                return None

        def add_jingles(anchor, target="__cualquiera__", *, legacy_second=False):
            for entry in entries:
                if legacy_second and not entry.get("includes_legacy_second"):
                    continue
                if entry.get("anchor") == anchor and (target == "__cualquiera__" or entry.get("target") == target):
                    path = jingle_path(entry)
                    if path:
                        sequence.append(("jingle", path))

        def tone_path(action):
            try:
                return self._publicidad_tone_wav(action)
            except ValueError as exc:
                accessibility.speak_player(f"Publicidad: acción descartada: {exc}", interrupt=False)
                return None

        add_jingles("opening")
        first = publicidad.legacy_jingle_path(block_cfg, "opening")
        if first:
            sequence.append(("apertura", first))
        position = 0
        if publicidad.legacy_jingle(block_cfg, "opening2"):
            position += 1
            add_jingles("before-position", position)
            second = publicidad.legacy_jingle_path(block_cfg, "opening2")
            if second:
                sequence.append(("apertura", second))
            add_jingles("after-position", position, legacy_second=True)
        for spot in spots:
            position += 1
            add_jingles("before-position", position)
            sequence.append(("cuña", spot["path"]))
            add_jingles("after-position", position)
            for action in actions:
                if action.get("after") == position:
                    add_jingles("before-tone", action.get("value"))
                    path = tone_path(action)
                    if path:
                        sequence.append(("tono", path))
                    add_jingles("after-tone", action.get("value"))
        add_jingles("after-last-spot")
        closing = []
        for action in actions:
            if action.get("after") != "closing":
                continue
            for entry in entries:
                if entry.get("anchor") == "before-tone" and entry.get("target") == action.get("value"):
                    path = jingle_path(entry)
                    if path:
                        closing.append(path)
            path = tone_path(action)
            if path:
                closing.append(path)
            for entry in entries:
                if entry.get("anchor") == "after-tone" and entry.get("target") == action.get("value"):
                    path = jingle_path(entry)
                    if path:
                        closing.append(path)
        close_at = publicidad.block_closing_time(block_cfg)
        return {"name": schedule.get("name"), "sequence": sequence, "close_at": close_at,
                "closing": closing, "fillers": config.get("fillers", ()),
                "general": config.get("general", ()), "exclusions": block_cfg.get("exclusions", {})}

    def _take_explicit_publicidad(self):
        """Only take one eligible advertising block, from either waiting stage."""
        import publicidad
        def say(message):
            accessibility.speak_player(message, interrupt=True)
        if not self.audio_engine.system_settings.get("publicidad_enabled", True):
            say("Publicidad desactivada")
            return None
        runtime = getattr(self, "_publicidad_runtime", None)
        if (runtime is not None and runtime.state is not None) or self._dtmf_active or getattr(self, "_immediate_fade_active", False):
            say("Ya hay una reproducción pendiente en curso")
            return None
        now = native_clock.now()
        config = self._publicidad_config_data()
        exclusions = config.get("block", {}).get("exclusions", {})
        from programme_exclusions import exclusion_reason
        blocked = exclusion_reason(now, exclusions)
        if blocked:
            logging.getLogger("programme").warning("Publicidad: petición excluida por %s", blocked)
            say("Publicidad excluida a esta hora")
            return None
        ready = (runtime.pending_candidate(publicidad.PLAY_ADVERTISING, now, exclusions=exclusions,
                                           expired=self._event_wait_expired) if runtime is not None else None)
        ev = publicidad.first_pending_publicidad(self._pending_scheduled_events, now=now, exclusions=exclusions,
                                                expired=self._event_wait_expired)
        if ready is not None:
            for index, (prepared, block, queued_at) in enumerate(runtime.pending):
                if prepared is ready and (ev is None or prepared.get("_queued_at", queued_at) <= ev.get("_queued_at", float("inf"))):
                    del runtime.pending[index]
                    return dict(prepared, _publicidad_explicit_block=block)
        if ev is None:
            # A tone may arrive before the GUI timer, or after a delayed tick.
            # Search only live slots that this running process could have seen.
            self._publicidad_queue_due(now, config, manual_lookup=True)
            ev = publicidad.first_pending_publicidad(self._pending_scheduled_events, now=now,
                                                     exclusions=exclusions, expired=self._event_wait_expired)
            if ev is None:
                logging.getLogger("programme").warning(
                    "Publicidad: petición sin pase elegible; hora local=%s relay=%s en_cola=%d preparados=%d",
                    now.strftime("%H:%M:%S"), getattr(self, "relay_live", False),
                    sum(bool(item.get("_publicidad")) for item in self._pending_scheduled_events),
                    len(runtime.pending) if runtime is not None else 0)
                say("No hay publicidad pendiente")
                return None
        block = self._publicidad_build_block(config, ev, now)
        if block is None:
            say("La publicidad pendiente no tiene cuñas aptas")
            return None
        self._pending_scheduled_events.remove(ev)
        return dict(ev, _publicidad_explicit_block=block)

    def _finish_publicidad_manual_relay_break(self):
        """Recover the same relay, without giving its break to the general queue."""
        if not getattr(self, "_publicidad_manual_relay_break", False):
            return False
        self._publicidad_manual_relay_break = False
        self._dtmf_active = False
        self.relay.local_break.clear()
        if self.relay_live:
            event = getattr(self, "_relay_metadata_event", {})
            self._set_deck_status(1, event.get("name", "Retransmisión"), "En emisión")
            self._send_event_metadata(event)
            accessibility.speak_player("Retransmisión recuperada", interrupt=False)
        return True

    def _execute_publicidad_event(self, ev):
        import publicidad
        explicit = ev.get("_publicidad_explicit_block")
        if (not self.audio_engine.system_settings.get("publicidad_enabled", True)
                or self._event_wait_expired(ev)):
            if explicit is not None and not self._finish_publicidad_manual_relay_break():
                self._resume_programme_if_idle()
            return
        now = native_clock.now()
        block = explicit if explicit is not None else self._publicidad_build_block(self._publicidad_config_data(), ev, now)
        if block is None:
            accessibility.speak_player(f"Publicidad {ev.get('name', '')}: sin cuñas aptas; no suena el bloque", interrupt=False)
            return
        runtime = self._publicidad_runtime_get()
        if explicit is not None and not self.relay_live:
            self._cancel_remote_event_playback()
        descriptor = {key: value for key, value in ev.items() if key != "_publicidad_explicit_block"}
        runtime.offer(descriptor, block, front=explicit is not None)
        if runtime.trigger(publicidad.PLAY_ADVERTISING, now, hourly_voice=self._protected_hourly_in_progress(),
                           exclusions=block.get("exclusions", {}), expired=self._event_wait_expired):
            logging.getLogger("programme").warning("Publicidad: empieza el bloque %s", ev.get("name"))
            self._publicidad_timer.start()
        elif explicit is not None:
            self._finish_publicidad_manual_relay_break()

    def _publicidad_queue_due(self, now, config, *, manual_lookup=False):
        import publicidad
        from programme_exclusions import excluded
        exclusions = config.get("block", {}).get("exclusions", {})
        if excluded(now, exclusions):
            return
        yesterday = now - datetime.timedelta(days=1)
        dates = (now, yesterday) if manual_lookup else (now,)
        keep_dates = {now.date().isoformat(), yesterday.date().isoformat()}
        self._publicidad_fired = {key for key in self._publicidad_fired if key[1] in keep_dates}
        observed = getattr(self, "_publicidad_observed_at", None)
        queued = []
        for schedule in config.get("times", ()):
            try:
                name = schedule.get("name")
                if not name:
                    continue
                at = datetime.time.fromisoformat(schedule.get("time", ""))
                days = schedule.get("days")
                days = tuple(int(d) - 1 for d in (days.split(",") if isinstance(days, str) else days))
                template = publicidad.hidden_event(schedule, name)
                wait = template["wait_minutes"] * 60 + template["wait_seconds"]
            except (ValueError, TypeError, AttributeError, KeyError):
                continue
            for civil_day in dates:
                scheduled = civil_day.replace(hour=at.hour, minute=at.minute, second=at.second, microsecond=0)
                late = (now - scheduled).total_seconds()
                if civil_day.weekday() not in days or late < 0 or excluded(scheduled, exclusions):
                    continue
                if late >= 60 and not (manual_lookup and observed is not None and observed <= scheduled
                                       and 0 < wait <= 3600 and late < wait):
                    continue
                # On restart, a tone must not revive a pass from before the
                # process started watching. Normal clock behaviour is unchanged.
                if manual_lookup and (observed is None or scheduled < observed):
                    continue
                key = (name, scheduled.date().isoformat(), at.isoformat())
                if key in self._publicidad_fired:
                    continue
                if not manual_lookup:
                    self._publicidad_fired.add(key)
                ev = dict(template, _publicidad=True, _publicidad_scheduled_at=scheduled,
                          _queued_at=time.monotonic() - late, _queued_wall=time.time() - late)
                if self._event_wait_expired(ev):
                    if not manual_lookup:
                        logging.getLogger("programme").warning("Publicidad: horario %s vencido al detectar el pase", name)
                    continue
                queued.append((scheduled, late, key, ev))
        queued.sort(key=lambda row: row[0])
        if manual_lookup:
            # A tone is a request for one break, not a replay of missed slots.
            queued = queued[:1]
        for _, late, key, ev in queued:
            self._publicidad_fired.add(key)
            logging.getLogger("programme").warning("Publicidad: horario %s en cola, retraso desde el pase %.3fs", ev["name"], late)
        if queued:
            self._queue_pending_events(row[3] for row in queued)

    def _presenter_notice_before_publicidad(self, now):
        """Try over a song that is already waiting for this actual ads pass.

        No path in this observer changes the event queue, song or ad deadlines.
        An unready notice is simply never put on the Intro deck.
        """
        rules = self.audio_engine.presenter_settings.get("rules", ())
        if not rules:
            return
        queue_head = self._pending_scheduled_events[0] if self._pending_scheduled_events else None
        prepared = getattr(self, "_presenter_ad_notice_job", None)
        if queue_head is None or not queue_head.get("_publicidad") or queue_head.get("immediate"):
            self._presenter_ad_notice_job = None
            return
        if queue_head.get("_presenter_notice_done"):
            return
        e = self.audio_engine
        deck = e.player_principal
        token = deck._play_token
        owner = self._presenter_shift_owner(rules, now)
        if owner is None or not presentador.pause_uses_advertising(owner[1]) or not e.system_settings.get("publicidad_enabled", True):
            self._presenter_ad_notice_job = None
            return
        config = self._publicidad_config()
        if not config:
            return
        if (self.relay_live or self._event_lock or self._dtmf_active or e.scheduler_paused
                or self._protected_hourly_in_progress() or self._automatic_remote_busy()
                or self._hidden_event_active() or e.player_hora.is_playing or e.player_toks.is_playing
                or getattr(getattr(self, "_publicidad_runtime", None), "state", None) is not None
                or getattr(self, "_immediate_fade_active", False)
                or any(ev.get("immediate") for ev in self._pending_scheduled_events)
                or e.player_sintonias.is_playing or any(other.is_playing for other in e.principal_decks if other is not deck)
                or any(other.is_playing for other in self._overlay_decks) or not deck.is_playing):
            return
        from programme_exclusions import exclusion_reason
        exclusions = config.get("block", {}).get("exclusions", {})
        scheduled = queue_head.get("_publicidad_scheduled_at")
        blocked = exclusion_reason(now, exclusions) or (exclusion_reason(scheduled, exclusions) if scheduled else None)
        log = logging.getLogger("programme")
        if blocked or self._event_wait_expired(queue_head):
            queue_head["_presenter_notice_done"] = True
            log.warning("Presentador: aviso de Publicidad omitido, %s", blocked or "pase vencido")
            return
        current = getattr(deck, "current_track", None)
        if (not self._ordinary_overlap_track(current) or e.track_type(current) != "Música"
                or not presentador.matches_song_music_folders(current, owner[1])
                or list(queue_head.get("_wait_for_tracks", ())) != [(deck.deck_num, token)]):
            return
        first_pcm = getattr(deck, "first_submit_at", None)
        if first_pcm is None:
            return
        remaining = min(deck.duration_seconds - deck.position_seconds,
                        first_pcm + deck.duration_seconds - time.monotonic())
        if not 0 < remaining <= 30:
            return
        if prepared is None or not (prepared[0] is queue_head and prepared[1] is config
                                    and prepared[2] == owner[2] and prepared[3] == token):
            # Do not queue another worker behind slow/network folders on each pulse.
            worker = getattr(self, "_presenter_ad_notice_thread", None)
            if worker is not None and worker.is_alive():
                return
            results = queue.SimpleQueue()
            self._presenter_ad_notice_job = (queue_head, config, owner[2], token, results)
            rule, slot, state = copy.deepcopy((owner[0], owner[1], self._presenter_state))
            from advertising_notice import prepare
            def work():
                try:
                    results.put(prepare(rule, slot, config, now, scheduled, state))
                except (OSError, RuntimeError, ValueError, TypeError, KeyError):
                    log.warning("Presentador: no se pudo preparar el aviso de publicidad", exc_info=True)
                    results.put((None, "falló la preparación"))
            self._presenter_ad_notice_thread = threading.Thread(target=work, daemon=True, name="aviso-publicidad")
            self._presenter_ad_notice_thread.start()
            return
        try:
            result, reason = prepared[4].get_nowait()
        except queue.Empty:
            return
        if result is None:
            queue_head["_presenter_notice_done"] = True
            log.warning("Presentador: aviso de Publicidad omitido, %s", reason)
            return
        clip, seconds, choices = result
        # Account for queued outgoing PCM, one planner pulse and an impending crossfade.
        # The voice must finish in the existing music window, not hold an ad.
        margin = .30 + max(0., deck.fade_parameters[2])
        if remaining < seconds + margin:
            queue_head["_presenter_notice_done"] = True
            log.warning("Presentador: aviso de Publicidad omitido; no cabe %.2f s de voz en %.2f s de música", seconds, remaining)
            return
        if (remaining > seconds + margin + 2.0 or e.player_intro.is_playing or self._presenter_pending is not None
                or self._event_due_soon(seconds + margin) or self._hourly_due_soon(seconds + margin)):
            prepared[4].put((result, None))
            return
        if (self._pending_scheduled_events[0] is not queue_head or not deck.is_playing
                or deck._play_token != token or self._event_wait_expired(queue_head)):
            return
        queue_head["_presenter_notice_done"] = True
        clip.update(owner=(deck, token), turn=owner[2])
        self._presenter_pending = clip
        self._start_presenter_voice()
        if e.player_intro.is_playing:
            for key, changes in choices.items():
                self._presenter_state[key].update(changes)
            log.warning("Presentador: %s a las %s; no se modificó el pase %s",
                        clip["pause_clock_label"], now.strftime("%H:%M:%S"), queue_head.get("name", ""))

    def _publicidad_clock(self):
        try:
            if not self.audio_engine.system_settings.get("publicidad_enabled", True):
                return
            import publicidad
            now = native_clock.now()
            if getattr(self, "_publicidad_observed_at", None) is None:
                self._publicidad_observed_at = now
            config = self._publicidad_config()
            if not config:
                return
            self._publicidad_queue_due(now, config)
            runtime = getattr(self, "_publicidad_runtime", None)
            if runtime is not None and runtime.pending and runtime.state is None:
                runtime.trigger(publicidad.PLAY_ADVERTISING, now,
                                hourly_voice=self._protected_hourly_in_progress(),
                                exclusions=config.get("block", {}).get("exclusions", {}),
                                expired=self._event_wait_expired)
        except Exception:
            logging.getLogger(__name__).exception("Publicidad: error en el reloj de bloques")

    def _enlatados_due(self, stamps, now):
        import enlatados
        config = enlatados.settings(self.audio_engine.system_settings.get('enlatados'))
        result = []
        for at, show, position in enlatados.due(config, stamps, now):
            media, reason = enlatados.media(show, position)
            if media is None:
                logging.getLogger("programme").warning("Programa enlatado %s: pase %s omitido, %s",
                    show['name'], at.strftime('%H:%M:%S'), reason)
                continue
            action, path = media
            try:
                wait = max(0, min(60, int(show.get('wait_minutes', 0))))
            except (ValueError, TypeError):
                continue
            immediate = show.get('immediate') is True
            event = dict(name=show['name'], action=action, param=path, kind='Normal',
                immediate=immediate, wait_minutes=0 if immediate else wait, wait_seconds=0,
                event_metadata=True, _enlatado_show=show, _enlatado_stamp=at)
            if action == enlatados.RSS and show.get('podcast_download') is True:
                event['podcast_download'] = True
            result.append(event)
        return result

    def _enlatado_still_eligible(self, event):
        import enlatados
        from programme_exclusions import excluded
        config = enlatados.settings(self.audio_engine.system_settings.get('enlatados'))
        show = event['_enlatado_show']
        now = native_clock.now()
        still_saved = any(row == show for row in config['programmes'])
        if not still_saved or excluded(now, config['exclusions']) or excluded(event['_enlatado_stamp'], config['exclusions']):
            logging.getLogger("programme").warning("Programa enlatado %s: pase descartado por cambio o exclusión", show['name'])
            return False
        path = event.get('param', '')
        if (event.get('action') == enlatados.AUDIO and not event.get('_podcast_fade_feed')
                and not os.path.isfile(path)):
            logging.getLogger("programme").warning("Programa enlatado %s: el archivo del pase ya no está disponible", show['name'])
            return False
        return True

    def _promos_clock(self):
        import promos
        from programme_exclusions import excluded
        config = promos.config_from(self.audio_engine.system_settings.get('promos'))
        now = native_clock.now()
        if not config['enabled'] or excluded(now, config['exclusions']):
            for queue in (self._pending_scheduled_events, self._dtmf_events):
                if any(ev.get('_promo_quantity') for ev in queue):
                    kept = [ev for ev in queue if not ev.get('_promo_quantity')]
                    queue.clear()
                    queue.extend(kept)
            return
        if self.audio_engine.scheduler_paused:
            return
        self._promos_fired = {key for key in getattr(self, '_promos_fired', set()) if key[0] == now.date()}
        events = promos.offers(config, now, self._promos_fired)
        if not events:
            return
        mono, wall = time.monotonic(), time.time()
        protected = self._protected_hourly_in_progress()
        for ev in events:
            late = max(0., (now - ev['_promo_scheduled_at']).total_seconds())
            ev.update(_queued_at=mono-late, _queued_wall=wall-late, _after_hourly_voice=protected)
        self._queue_pending_events(ev for ev in events if not self._event_wait_expired(ev))

    def _promos_still_eligible(self, ev):
        import promos
        config = promos.config_from(self.audio_engine.system_settings.get('promos'))
        return not self._event_wait_expired(ev) and promos.eligible_event(config, ev, native_clock.now())

    def _promo_source_valid_now(self,source):
        import promos
        config = promos.config_from(self.audio_engine.system_settings.get('promos'))
        key = os.path.normcase(os.path.normpath(source))
        now = native_clock.now()
        return (config['enabled'] and not excluded(now,config['exclusions']) and any(
            isinstance(row.get('path'),str) and os.path.normcase(os.path.normpath(row['path']))==key
            and promos.item_eligible(row,now) for row in config['items']))

    def _prepare_promos_event(self, ev):
        import promos
        if not self._promos_still_eligible(ev):
            return None
        if ev.get('_promo_tracks'):
            sources = ev.get('_promo_sources',{})
            tracks = tuple(track for track in ev['_promo_tracks']
                           if track not in sources or self._promo_source_valid_now(sources[track]))
            return dict(ev,param=tracks[0],_promo_tracks=tracks) if tracks else None
        config = promos.config_from(self.audio_engine.system_settings.get('promos'))
        def next_rotation(path):
            chosen, _, error = self._resolve_playable_path(path)
            return chosen if not error else None
        sources = {}
        selected, cursor = promos.select_tanda(config['items'], ev['_promo_quantity'], getattr(self, '_promos_cursor', None),
                                               rotation_next=next_rotation,now=native_clock.now(),selected_sources=sources)
        if not selected:
            logging.getLogger('programme').warning('%s: descartado, no hay promos accesibles', ev['name'])
            return None
        self._promos_cursor = cursor
        return dict(ev, param=selected[0], _promo_tracks=selected, _promo_sources=sources)

    def _open_settings(self):
        if getattr(self, "_settings_opening", False):
            return
        self._settings_opening = True
        bus = self.audio_engine.master_bus
        before = {name: dict(stats) for name, stats in bus._output_stats.items()}
        started = time.perf_counter()
        try:
            self._show_settings_dialog()
        finally:
            self._settings_opening = False
            after = {name: dict(stats) for name, stats in bus._output_stats.items()}
            changes = {name: {key: max(0, value - before.get(name, {}).get(key, 0))
                              for key, value in stats.items()} for name, stats in after.items()}
            logging.getLogger(__name__).info("Opciones: %.3fs, buffer=%sms, incidencias=%s",
                                           time.perf_counter() - started, audio_config.audio_buffer_ms, changes)
            while bus._audio_diagnostics:
                name, snapshot = bus._audio_diagnostics.popleft()
                logging.getLogger(__name__).info("Audio %s: incidencias acumuladas %s", name, snapshot)

    def _show_settings_dialog(self):
        # Yield the interpreter more frequently while constructing the large Qt dialog.
        previous_switch_interval = sys.getswitchinterval()
        try:
            sys.setswitchinterval(min(previous_switch_interval, 0.001))
            started = time.perf_counter()
            dialog = AudioSettingsDialog(self)
            logging.getLogger(__name__).info("Construcción de opciones: %.3fs", time.perf_counter() - started)
            accepted = dialog.exec() == QDialog.Accepted
        finally:
            sys.setswitchinterval(previous_switch_interval)
        if accepted:
            previous_tones = json.dumps(self.audio_engine.tone_detector_settings, sort_keys=True)
            previous_line_devices = tuple(getattr(audio_config, f"line{i}_device_id", -1) for i in range(1, INPUT_COUNT + 1))
            if not dialog.save_settings(self.audio_engine, playlist_items=self._get_playlist_items()):
                return
            current_line_devices = tuple(getattr(audio_config, f"line{i}_device_id", -1) for i in range(1, INPUT_COUNT + 1))
            if previous_tones != json.dumps(self.audio_engine.tone_detector_settings, sort_keys=True) or previous_line_devices != current_line_devices:
                self._start_tone_detector()
            self._configure_update_timer()
            deck = self.audio_engine.player_principal
            if deck.is_playing and not self._hidden_event_active() and not self.relay_live:
                is_time = getattr(self, "_time_fade_token", None) == (deck, deck._play_token)
                fades = self.audio_engine.time_fades if is_time else self.audio_engine.fades_for(deck.current_track)
                if not is_time and self.audio_engine.folder_rule(deck.current_track) is None:
                    origin = getattr(self, '_current_fade_origin', '')
                    rule = self.audio_engine.folder_rule(origin) if origin else None
                    if rule is not None:
                        fades = {**self.audio_engine.fade_settings, **rule}
                self._current_track_fades = dict(fades)
                deck.fade_curve = fades.get("curve", self.audio_engine.fade_settings.get("curve", "linear"))
                deck.fade_parameters = tuple(float(fades[k]) if fades["enabled"] else 0.0 for k in ("in", "out", "overlap"))

    def _focus_principal_list(self):
        if self.isVisible() and not self.isMinimized():
            self.deck_principal_list.setFocus(Qt.OtherFocusReason)

    def showEvent(self, event):
        super().showEvent(event)
        # Qt puede dejar el foco en otro reproductor al activar la ventana; Principal es el inicial.
        QTimer.singleShot(0, self._focus_principal_list)
        QTimer.singleShot(250, self._focus_principal_list)

    def _setup_window_actions(self, menu):
        for label, shortcut, callback in (
            ("Minimizar a la bandeja del sistema", "Alt+F4", self._minimize_main_window),
            ("Cerrar el programa", "Ctrl+Alt+F4", self._exit_application),
        ):
            action = QAction(label, self, triggered=callback)
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(Qt.WindowShortcut)
            action.setAutoRepeat(False)
            menu.addAction(action)

    def nativeEvent(self, event_type, message):
        if (sys.platform == "win32" and bytes(event_type) == b"windows_generic_MSG"
                and self.isActiveWindow() and QApplication.activeModalWidget() is None):
            matches, repeated = windows_alt_f4(message)
            if matches:
                if not repeated:
                    self._minimize_main_window()
                return True, 0
        return super().nativeEvent(event_type, message)

    def _startup_to_tray(self):
        """Arranque minimizado: va directo a la bandeja del sistema, sin dejar
        ventana entre las demás (Rubén, 16 dic 2026). False si la bandeja no
        está disponible todavía; entonces el llamador usa la barra de tareas."""
        if sys.platform != "win32" or not self._show_minimized_tray_icon():
            return False
        self._tray_restore_maximized = False
        QApplication.instance().setQuitOnLastWindowClosed(False)
        self.hide()
        return True

    def _show_at_startup(self):
        if self.audio_engine.system_settings.get("start_minimized", False):
            self._startup_minimized_done = False
            if self._startup_to_tray():
                logging.getLogger("programme").warning(
                    "Arranque minimizado: ajuste activado; el programa arranca en la bandeja del sistema")
            else:
                self.showMinimized()
                if sys.platform == "win32":
                    # En Windows el lanzador puede imponer la primera llamada a
                    # ShowWindow (STARTUPINFO). Comprueba el HWND real tras mostrar.
                    self._ensure_windows_start_minimized()
                logging.getLogger("programme").warning(
                    "Arranque minimizado: ajuste activado; bandeja no disponible, ventana minimizada en la barra de tareas")
            # Al arrancar con Windows la shell puede no estar lista (sin bandeja o
            # con la ventana normalizada segundos después): reafirma el arranque
            # tres veces. Si él abre la ventana a propósito (_show_from_hide), se desactiva.
            QTimer.singleShot(4000, self._reassert_startup_minimized)
            QTimer.singleShot(12000, self._reassert_startup_minimized)
            QTimer.singleShot(30000, self._reassert_startup_minimized)
            return
        self.show()
        self.activateWindow()
        self.deck_principal_list.setFocus(Qt.OtherFocusReason)

    def _reassert_startup_minimized(self):
        """Reafirma el arranque en la bandeja si la ventana volvió a verse sin
        que él la abriera, o la pasa de la barra de tareas a la bandeja cuando
        esta ya está disponible."""
        if getattr(self, "_startup_minimized_done", True):
            return
        if not self.audio_engine.system_settings.get("start_minimized", False):
            return
        if not self.isVisible():
            return  # ya está en la bandeja
        logging.getLogger("programme").warning(
            "Arranque minimizado: la ventana está visible sin acción suya; se reafirma el arranque")
        if self._startup_to_tray():
            return
        if self.isMinimized():
            return
        self.showMinimized()
        if sys.platform == "win32":
            self._ensure_windows_start_minimized()

    def _ensure_windows_start_minimized(self):
        import ctypes
        from ctypes import wintypes
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.IsIconic.argtypes = [wintypes.HWND]
            user32.IsIconic.restype = wintypes.BOOL
            user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.ShowWindow.restype = wintypes.BOOL
            hwnd = int(self.winId())
            if not user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 7)  # SW_SHOWMINNOACTIVE
        except (OSError, AttributeError):
            logging.getLogger(__name__).exception("No se pudo comprobar la minimización al arrancar")

    def _minimize_main_window(self):
        if not self.isVisible() or self.isMinimized() or not self.isActiveWindow():
            return
        if QApplication.activeModalWidget() is not None:
            return
        if self._show_minimized_tray_icon():
            self._tray_restore_maximized = self.isMaximized()
            QApplication.instance().setQuitOnLastWindowClosed(False)
            self.hide()
            accessibility.speak_player("Broadcaster minimizado en la bandeja del sistema", interrupt=True)
            return
        # Never leave the window unreachable if the notification area is absent.
        self.showMinimized()
        accessibility.speak_player("Broadcaster minimizado en la barra de tareas", interrupt=True)

    def _system_tray_available(self):
        return sys.platform == "win32" and QSystemTrayIcon.isSystemTrayAvailable()

    def _show_minimized_tray_icon(self):
        if not self._system_tray_available():
            return False
        tray = getattr(self, "_minimized_tray_icon", None)
        if tray is None:
            icon = self.windowIcon()
            if icon.isNull():
                icon = self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay)
            if icon.isNull():
                return False
            tray = QSystemTrayIcon(icon, self)
            menu = QMenu(self)
            restore = menu.addAction("Abrir ventana de Broadcaster")
            menu.setDefaultAction(restore)
            restore.triggered.connect(self._show_from_hide)
            tray.setContextMenu(menu)
            tray.activated.connect(self._on_minimized_tray_activated)
            self._minimized_tray_icon = tray
        tray.setToolTip(self.windowTitle())
        tray.show()
        if not tray.isVisible() or not self._system_tray_available():
            tray.hide()
            return False
        return True

    def _on_minimized_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if not self.isVisible():
                self._show_from_hide()

    def _show_from_hide(self):
        self._startup_minimized_done = True  # la abrió él: no reafirmar el minimizado
        if getattr(self, "_tray_restore_maximized", False):
            self.showMaximized()
        else:
            self.showNormal()
        self._tray_restore_maximized = False
        tray = getattr(self, "_minimized_tray_icon", None)
        if tray is not None:
            tray.hide()
        QApplication.instance().setQuitOnLastWindowClosed(True)
        self.raise_()
        self.activateWindow()
        self._focus_principal_list()
        QTimer.singleShot(100, self._focus_principal_list)
        accessibility.speak_player("Broadcaster visible", interrupt=True)

    def _setup_show_server(self):
        """Canal local para que abrir el programa otra vez muestre la copia en
        marcha (recuperación accesible si el atajo global no funciona)."""
        self._show_server = None
        try:
            from PySide6.QtNetwork import QLocalServer
            server = QLocalServer(self)
            name = show_server_name(DATA_DIR)
            QLocalServer.removeServer(name)
            if server.listen(name):
                server.newConnection.connect(self._serve_show_requests)
                self._show_server = server
            else:
                logging.getLogger("programme").warning(
                    "Recuperación de ventana: canal local no disponible (%s)",
                    server.serverError().name)
        except Exception as exc:
            logging.getLogger("programme").warning(
                "Recuperación de ventana: no se pudo abrir el canal (%s)", type(exc).__name__)

    def _serve_show_requests(self):
        while self._show_server is not None and self._show_server.hasPendingConnections():
            sock = self._show_server.nextPendingConnection()
            sock.deleteLater()
            self._show_from_hide()

    def _autoplay_startup_playlist(self):
        if (self.audio_engine.system_settings.get("playlist_autoplay", False)
                and self.list_tracks.count() > 0 and not self.relay_live
                and not (self.relay.thread and self.relay.thread.is_alive())
                and not self.audio_engine.player_principal.is_playing
                and not self._silence_timer.isActive() and not self._hidden_event_active()):
            row = self.deck_principal_list.currentRow()
            self.list_tracks.setCurrentRow(row if 0 <= row < self.list_tracks.count() else 0)
            self._play_deck(1)

    def _exit_application(self):
        self.close()

    def _start_configured_remote_server(self):
        import ssl
        config = self.audio_engine.system_settings.get("remote_server", {})
        self.audio_engine.master_bus.remote_server_use_vst = bool(config.get("use_vst", False))
        self.audio_engine.master_bus.remote_server_use_agc = bool(config.get("use_agc", False))
        self.audio_engine.master_bus.remote_server_use_procesor = _procesor_aplica(config.get("use_vst", False), config.get("use_procesor", False))
        if not config.get("enabled", False):
            return
        try:
            if not all(config.get(key) for key in ("certificate", "private_key", "token")):
                from remote_identity import ensure_identity
                identity = ensure_identity(os.path.join(DATA_DIR, "remote_identity"))
                config = {**config, **identity}
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(config["certificate"], config["private_key"])
            self._remote_server_identity = dict(config)
            self.audio_engine.remote_controller.ensure_server(
                config.get("host", "0.0.0.0"), int(config.get("port", 8765)),
                context, self._remote_users(), int(config.get("bitrate", 128000)))
            self._start_configured_bridge_senders()
        except Exception:
            logging.getLogger(__name__).exception("Error al iniciar servidor de audio remoto")

    def closeEvent(self, event):
        if not self._save_playlist_session(sync=True):
            QMessageBox.warning(self, "Error de guardado", "No se pudo guardar la sesión de los reproductores.")
            event.ignore()
            return
        if not encoder_manager.save():
            QMessageBox.warning(self, "Error de guardado", "No se pudo guardar la configuración de los encoders. No se cerrará el programa.")
            event.ignore()
            return
        self._ddns_timer.stop()
        self._ddns_service.close()
        self._stop_pisador()
        self._tone_timer.stop()
        self.audio_engine.master_bus.remote_monitor_slots.clear()
        self._stop_tone_detector()
        for deck in self._overlay_decks:
            deck.stop()
        self.clock_timer.stop()
        encoder_manager.stop_auto_connect()
        self.relay.shutdown()
        self._duration_stop.set()
        self._duration_queue.put(None)
        if self._duration_thread.is_alive():
            self._duration_thread.join(timeout=0.5)
        ConfigManager.save(self.audio_engine, playlist_items=self._get_playlist_items())
        self.audio_engine.shutdown()
        tray = getattr(self, "_minimized_tray_icon", None)
        if tray is not None:
            tray.hide()
        super().closeEvent(event)
        QApplication.instance().quit()


# -------------------------------------------------------------
# 16. PUNTO DE ENTRADA PRINCIPAL
# -------------------------------------------------------------
def _keep_windows_audio_timing():
    """Keep process timing independent of window visibility on Windows."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    import atexit
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        class PowerState(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG),
                        ("ControlMask", wintypes.ULONG),
                        ("StateMask", wintypes.ULONG)]
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        setter = kernel.SetProcessInformation
        setter.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        setter.restype = wintypes.BOOL
        # Disable execution-speed throttling and ignoring timer resolution.
        for mask in (1, 4):
            state = PowerState(1, mask, 0)
            if not setter(kernel.GetCurrentProcess(), 4, ctypes.byref(state), ctypes.sizeof(state)):
                print("Audio: power timing option unavailable", mask, ctypes.get_last_error())
    except (AttributeError, OSError) as exc:
        print("Audio: power timing API unavailable", exc)
    try:
        winmm = ctypes.WinDLL("winmm")
        if winmm.timeBeginPeriod(1) == 0:
            atexit.register(winmm.timeEndPeriod, 1)
    except (AttributeError, OSError) as exc:
        print("Audio: timer resolution unavailable", exc)


if __name__ == "__main__":
    _keep_windows_audio_timing()
    # Reducir la espera de los hilos Python de audio durante trabajo de interfaz.
    sys.setswitchinterval(0.002)
    app = QApplication(sys.argv)
    profile_lock = QLockFile(os.path.join(DATA_DIR, "instance.lock"))
    if not profile_lock.tryLock(0):
        # Abrir el icono con el programa ya en marcha muestra su ventana
        # (recuperación accesible si el atajo global no funciona) en vez de
        # solo avisar; si el canal no responde, se mantiene el aviso.
        try:
            if request_show_existing(DATA_DIR):
                sys.exit(0)
        except Exception as exc:
            logging.getLogger("programme").warning(
                "Recuperación de ventana: falló la solicitud local (%s)", type(exc).__name__)
        QMessageBox.warning(None, ui_text('Perfil en uso'), ui_text('Este perfil ya está abierto o no se puede bloquear.'))
        sys.exit(1)
    # Marcas de arranque y cierre en el error.log (nivel WARNING): sin ellas no se ve si el programa se reinicio
    import atexit
    logging.getLogger("programme").warning("Arranque del programa: pid=%s", os.getpid())
    atexit.register(lambda: logging.getLogger("programme").warning("Cierre del programa: pid=%s", os.getpid()))
    try:
        accessibility.speak(ui_text('Servicios de Radio Broadcaster iniciando'), interrupt=False)
    except Exception:
        logging.getLogger("programme").exception("Aviso de inicio no disponible")
    accessibility_forms = AccessibleForms(app)
    app.installEventFilter(accessibility_forms)
    if "--selfcheck" in sys.argv:
        # Solo por argumento explicito: una variable de entorno podia llegar
        # heredada de otro proceso (p. ej. el instalador de una actualizacion)
        # y mostrar el diagnostico en un arranque normal.
        # La autocomprobacion corre ANTES de crear la ventana y el motor de
        # audio: trabaja sobre la misma DLL y no debe solaparse con un motor
        # ya en marcha (eso rompia la sesion: los eventos fallaban despues).
        sys.argv.remove("--selfcheck")
        try:
            from native_selfcheck import run as _selfcheck_run
            _sc_ok, _sc_informe = _selfcheck_run()
        except Exception as exc:
            _sc_ok = False
            _sc_informe = f"Autocomprobacion del motor: {type(exc).__name__}: {exc}"
        _sc_ruta = os.path.join(DATA_DIR, "autocomprobacion_motor.txt")
        try:
            with open(_sc_ruta, "w", encoding="utf-8") as fh:
                fh.write(_sc_informe + "\n")
        except Exception:
            _sc_ruta = ""
        _sc_mensaje = ("Autocomprobación del motor correcta." if _sc_ok
                       else "Autocomprobación del motor con fallos.")
        if _sc_ruta:
            _sc_mensaje += f" Informe en {_sc_ruta}"
        accessibility.announce_warning(_sc_mensaje, "voice", interrupt=True)
        QMessageBox.information(None, "Autocomprobación del motor", _sc_informe)
    window = RadioAutomationMainWindow()
    window._show_at_startup()
    QTimer.singleShot(0, window._autoplay_startup_playlist)
    if getattr(window.audio_engine.master_bus, "_native_missing", False):
        accessibility.announce_warning(
            "Error: no se pudo cargar el motor de audio C++. El programa sigue con el respaldo antiguo. Avisa a soporte.",
            "voice", interrupt=True)
        QMessageBox.critical(
            None, "Motor C++",
            "No se pudo cargar el motor de audio C++ (libsrb_audio).\n"
            "El programa seguirá con el respaldo antiguo. Avisa a soporte.")
    integrated_server.start_acme_renewal(window)
    sys.exit(app.exec())
