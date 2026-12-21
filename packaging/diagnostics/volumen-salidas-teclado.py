"""Real Qt key routing, output settings and native PCM; isolated disposable profile."""
import ctypes
from ctypes import wintypes
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

with tempfile.TemporaryDirectory(prefix='srb-output-volume-', ignore_cleanup_errors=True) as tmp:
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'KeyboardVolumeLab']
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda *_: None):
        import main_app as m
    from native_cycle import NativeCycleDriver, KIND_PHYSICAL
    from stream_encoder import encoder_manager
    sys.excepthook = sys.__excepthook__
    for method in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(m.RadioAutomationMainWindow, method, lambda *_: None)
    m.sd.query_devices = lambda *a, **k: []
    words = []
    m.accessibility.speak_player = lambda text, **k: words.append(text)
    app = QApplication([])
    w = m.RadioAutomationMainWindow()
    e = w.audio_engine
    for name in ('clock_timer', '_presenter_timer', '_tone_timer'):
        getattr(w, name).stop()
    encoder_manager.stop_auto_connect()
    encoder_manager.encoders = []
    names = ('principal', 'monitor', 'master2', 'monitor2', 'preview')
    initial = dict(zip(names, (72, 40, 81, 88, 35)))
    m.audio_config.output_volumes.update(initial)
    drv = None
    try:
        if sys.platform == 'win32':
            api = ctypes.WinDLL('user32', use_last_error=True)
            load = api.LoadKeyboardLayoutW
            load.argtypes, load.restype = (wintypes.LPCWSTR, wintypes.UINT), wintypes.HANDLE
            scan = api.VkKeyScanExW
            scan.argtypes, scan.restype = (wintypes.WCHAR, wintypes.HANDLE), ctypes.c_short
            spanish = load('0000040A', 0)  # Spanish ISO, read mapping without activating it.
            assert spanish, ctypes.get_last_error()
            decoded = {key: scan(key, spanish) for key in ('+', '-')}
            assert all(value not in (-1, 0) and (value >> 8) == 0 for value in decoded.values()), decoded
            print('VOLUME-LAYOUT-PASS Spanish (Spain) has both characters unmodified', flush=True)
        w.show(); w.activateWindow(); QApplication.setActiveWindow(w)
        principal = w.deck_principal_list
        principal.setFocus(Qt.TabFocusReason)
        app.processEvents()
        assert app.activeWindow() is w and app.focusWidget() is principal
        for mods in (Qt.NoModifier, Qt.KeypadModifier):
            QTest.keyClick(principal, Qt.Key_Plus, mods)
            QTest.keyClick(principal, Qt.Key_Minus, mods | Qt.ControlModifier)
        expected = dict(initial, principal=74, monitor=38)
        assert m.audio_config.output_volumes == expected
        assert [x for x in words if 'por ciento' in x] == ['Master 1, 73 por ciento', 'Monitor 1, 39 por ciento',
                                                           'Master 1, 74 por ciento', 'Monitor 1, 38 por ciento']
        other = QLineEdit()
        other.show(); other.activateWindow(); QApplication.setActiveWindow(other); other.setFocus()
        app.processEvents()
        QTest.keyClick(other, Qt.Key_Plus)
        assert m.audio_config.output_volumes == expected
        other.close()
        app.setActiveWindow(w)
        principal.setFocus()
        settings = m.AudioSettingsDialog(w)
        assert set(settings.output_volume_sliders) == {'master2', 'monitor2', 'preview'}
        settings.reject()
        assert m.audio_config.output_volumes == expected
        assert m.ConfigManager.save(e, playlist_items=[])
        live = json.loads(Path(m.CONFIG_JSON_PATH).read_text(encoding='utf-8'))
        assert live['audio']['output_volumes'] == expected
        m.audio_config.output_volumes.update(initial)
        m.ConfigManager.load(e)
        assert m.audio_config.output_volumes == expected

        drv = NativeCycleDriver.open(256, 48000)
        assert drv is not None
        source = 'deck_1_Principal'
        drv.add_source(source)
        for name in ('principal', 'monitor', 'master2', 'monitor2'):
            drv.add_dest(name, KIND_PHYSICAL, volume=1., routes={source: True})
        before = drv._h
        block = np.full((256, 2), .4, dtype=np.float32)
        def peaks():
            for name in names[:4]:
                drv.set_dest_level(name, e.master_bus._physical_programme_gain(name), False)
            drv.submit(source, block)
            out = drv.run()
            return {n: float(np.max(np.abs(out[n]))) for n in names[:4]}
        before_peaks = peaks()
        w.show(); w.activateWindow(); QApplication.setActiveWindow(w); principal.setFocus(); app.processEvents()
        QTest.keyClick(principal, Qt.Key_Minus)
        QTest.keyClick(principal, Qt.Key_Plus, Qt.ControlModifier)
        after_peaks = peaks()
        for got, gain in ((before_peaks, expected), (after_peaks, dict(expected, principal=73, monitor=39))):
            for n, peak in got.items():
                assert abs(peak-.4*gain[n]/100)<1e-6, (n, peak, gain[n])
        assert drv._h == before and before_peaks['master2'] == after_peaks['master2'] and before_peaks['monitor2'] == after_peaks['monitor2']
        print('VOLUME-KEYS-PASS main-only, normal and numeric keys, Master 1 and Monitor 1, three unrelated sliders, profile, PCM without rebuild', flush=True)
    finally:
        if drv is not None:
            drv.close()
        e.shutdown()
        logging.shutdown()
