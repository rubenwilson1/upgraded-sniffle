"""Exercise the actual Latin-digit shortcuts and both Qt cart managers."""
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialogButtonBox, QGroupBox, QLineEdit, QListWidget, QListWidgetItem, QPushButton

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
with tempfile.TemporaryDirectory(prefix='srb-cart-ui-') as tmp:
    os.environ.update(LOCALAPPDATA=tmp, APPDATA=tmp, SRB_MAIN_DATA_DIR=tmp)
    sys.argv[:] = [sys.argv[0], '--profile', 'CartTest']
    import accessibility_manager
    with patch.object(accessibility_manager.AccessibilityManager, '_init_speech', lambda _: None):
        import main_app as product
    product.NativeCycleDriver = product.NativeEngine = product.NativeRemoteMix = None
    product.NativeBusQueue.open = classmethod(lambda cls, *args: None)
    for name in ('_startup_services', '_start_configured_remote_server', '_start_remote_services', '_check_updates'):
        setattr(product.RadioAutomationMainWindow, name, lambda *_: None)
    product.sd.query_devices = lambda *_, **__: []
    calls = []
    product.accessibility.speak_player = lambda text, **_: calls.append(('voz', text))
    app = QApplication([])

    class Window(product.RadioAutomationMainWindow):
        def _play_pisador(self, index):
            calls.append(('pisador', index))

        def _announce_playlist_duration(self):
            calls.append(('duración', None))

    window = Window()
    engine = window.audio_engine
    for name in ('clock_timer', '_presenter_timer', '_tone_timer', '_ddns_timer', 'relay_title_timer', '_update_timer', '_duration_refresh_timer'):
        getattr(window, name).stop()
    engine.time_announcement_enabled = False
    engine.toks_settings['enabled'] = False
    failures = []

    def action(dialog, text):
        return next(b for b in dialog.findChildren(QPushButton) if b.text() == text)

    def drive(title, key, mods, callback, screenshot=None):
        window.show()
        app.setActiveWindow(window)
        window.deck_principal_list.setFocus()
        app.processEvents()

        def on_dialog():
            dialog = app.activeModalWidget()
            try:
                assert dialog is not None and dialog.windowTitle() == title
                if screenshot:
                    target = os.environ.get('SRB_CART_SCREENSHOTS')
                    if target:
                        assert dialog.grab().save(str(Path(target) / screenshot))
                callback(dialog, dialog.findChild(QComboBox))
            except Exception as exc:
                failures.append(exc)
                if dialog:
                    dialog.reject()

        QTimer.singleShot(30, on_dialog)
        QTest.keyClick(window.deck_principal_list, key, mods)
        QTest.qWait(50)
        if failures:
            raise failures.pop(0)

    def add_two_and_load(dialog, pages):
        is_sintonia = dialog.windowTitle() == 'Gestor de sintonías'
        groups = {box.title(): box for box in dialog.findChildren(QGroupBox)}
        page_group = groups['Páginas']
        slot_group = groups['Sintonías' if is_sintonia else 'Pisadores']
        slot_name = 'sintonía' if is_sintonia else 'pisador'
        page_actions = [action(page_group, name) for name in ('Cargar página', 'Añadir página', 'Quitar página')]
        slot_actions = [action(slot_group, name) for name in (f'Editar {slot_name}...', f'Probar {slot_name} (en emisión)',
                                                              'Detener sintonías' if is_sintonia else 'Detener pisador',
                                                              'Quitar asignación')]
        buttons = dialog.findChild(QDialogButtonBox)
        ordered = [pages, page_group.findChild(QLineEdit), *page_actions, slot_group.findChild(QListWidget),
                   *slot_group.findChildren(QCheckBox), *slot_actions,
                   buttons.button(QDialogButtonBox.Save), buttons.button(QDialogButtonBox.Cancel)]
        pages.setFocus()
        for first, second in zip(ordered, ordered[1:]):
            assert app.focusWidget() is first, (app.focusWidget(), first)
            QTest.keyClick(first, Qt.Key_Tab)
            assert app.focusWidget() is second, (app.focusWidget(), second)
        for first, second in zip(reversed(ordered), reversed(ordered[:-1])):
            assert app.focusWidget() is first, (app.focusWidget(), first)
            QTest.keyClick(first, Qt.Key_Tab, Qt.ShiftModifier)
            assert app.focusWidget() is second, (app.focusWidget(), second)
        print(f'PASS orden y recorrido del {dialog.windowTitle()}', flush=True)
        for _ in range(2):
            action(dialog, 'Añadir página').click()
        assert pages.count() == 12
        dialog.findChild(QLineEdit).setText('Programa de prueba')
        action(dialog, 'Cargar página').click()

    def browse_and_save(dialog, pages):
        pages.setCurrentIndex(1)
        dialog.findChild(QDialogButtonBox).accepted.emit()

    try:
        window.show()
        app.setActiveWindow(window)
        window.deck_principal_list.setFocus()
        app.processEvents()
        assert window.btn_playlist_export.isVisible() and window.btn_playlist_export.focusPolicy() == Qt.NoFocus
        assert window.deck_sintonias_list.isHidden() and window.deck_sintonias_list.focusPolicy() == Qt.NoFocus
        legacy = QListWidgetItem('Entrada anterior')
        legacy.setData(Qt.UserRole, 'legado.m3u')
        window.deck_sintonias_list.addItem(legacy)
        for start, key, mods, expected in (
            (window.deck_principal_list, Qt.Key_Tab, Qt.NoModifier, window.deck_auxiliar_list),
            (window.deck_auxiliar_list, Qt.Key_Tab, Qt.NoModifier, window.deck_principal_list),
            (window.deck_auxiliar_list, Qt.Key_Tab, Qt.ShiftModifier, window.deck_principal_list),
            (window.deck_principal_list, Qt.Key_Tab, Qt.ShiftModifier, window.deck_auxiliar_list),
        ):
            start.setFocus()
            QTest.keyClick(start, key, mods)
            assert app.focusWidget() is expected, app.focusWidget()
        # Exercise the real playlists, not a window-wide shortcut. Nothing is removed.
        principal = window.deck_principal_list
        auxiliary = window.deck_auxiliar_list
        principal.set_tracks([('a.wav', 'Pista A'), ('b.wav', 'Pista B')])
        auxiliary.set_tracks([('aux.wav', 'Auxiliar')])
        QTest.keyClick(auxiliary, Qt.Key_A, Qt.ControlModifier)
        for listing in (principal, window.list_tracks):
            if listing is window.list_tracks:
                listing.add_track_path('a.wav')
                listing.add_track_path('b.wav')
            listing.setCurrentRow(1)
            original = [listing.item(i).data(Qt.UserRole) for i in range(listing.count())]
            QTest.keyClick(listing, Qt.Key_A, Qt.ControlModifier)
            assert all(listing.item(i).data(Qt.UserRole + 1) is True and
                       listing.item(i).checkState() == Qt.Checked for i in range(listing.count()))
            for _ in range(2):
                QTest.keyClick(listing, Qt.Key_A, Qt.ControlModifier | Qt.ShiftModifier)
                assert calls[-1] == ('voz', 'Ninguna pista seleccionada')
                assert listing.currentRow() == 1 and not listing.selectedItems()
                assert [listing.item(i).data(Qt.UserRole) for i in range(listing.count())] == original
                assert all(listing.item(i).data(Qt.UserRole + 1) is False and
                           listing.item(i).checkState() == Qt.Unchecked for i in range(listing.count()))
            QTest.keyClick(listing, Qt.Key_Space)
            assert listing.item(1).checkState() == Qt.Checked
        assert auxiliary.item(0).checkState() == Qt.Checked
        print('PASS playlist Qt: Ctrl+A, Ctrl+Mayús+A, cursor y listas independientes', flush=True)
        target = os.environ.get('SRB_CART_SCREENSHOTS')
        if target:
            assert window.grab().save(str(Path(target) / 'principal-sin-sintonias.png'))
        drive('Gestor de sintonías', Qt.Key_J, Qt.ControlModifier, add_two_and_load, 'gestor-sintonias.png')
        drive('Gestor de pisadores', Qt.Key_K, Qt.ControlModifier, add_two_and_load, 'gestor-pisadores.png')
        assert window._sintonia_page == window._pisador_page == 11
        for path in (window._sintonia_path, window._pisador_path):
            stored = json.loads(Path(path).read_text(encoding='utf-8'))
            assert stored['active'] == 11 and len(stored['pages']) == 12
        drive('Gestor de sintonías', Qt.Key_J, Qt.ControlModifier, browse_and_save)
        assert window._sintonia_page == 11, 'Browsing before Save changed the page on air'
        sample = Path(tmp) / 'sintonía.wav'
        sample.touch()
        window._sintonia_pages[11]['slots'][9] = {'name': 'Prueba', 'path': str(sample)}
        window._play_sintonias = lambda path, **kwargs: calls.append(('sintonía', dict(path=path, **kwargs))) or True
        def set_slot_flags(dialog, pages):
            assert pages.currentIndex() == 11
            listing = dialog.findChild(QListWidget)
            listing.setCurrentRow(9)
            repeat, duck = dialog.findChildren(QCheckBox)
            QTest.keyClick(repeat, Qt.Key_Space)
            QTest.keyClick(duck, Qt.Key_Space)
            assert repeat.isChecked() and duck.isChecked()
            listing.setCurrentRow(8)
            assert not repeat.isChecked() and not duck.isChecked()
            listing.setCurrentRow(9)
            assert repeat.isChecked() and duck.isChecked()
            dialog.findChild(QDialogButtonBox).accepted.emit()
        drive('Gestor de sintonías', Qt.Key_J, Qt.ControlModifier, set_slot_flags)
        assert window.deck_sintonias_list.item(0).data(Qt.UserRole) == 'legado.m3u'
        window._save_sintonias_cart()
        window._load_sintonias_cart()
        assert len(window._sintonia_pages) == 12 and window._sintonia_page == 11
        app.setActiveWindow(window)
        window.deck_principal_list.setFocus()
        app.processEvents()
        QTest.keyClick(window.deck_principal_list, Qt.Key_0, Qt.ControlModifier)
        QTest.keyClick(window.deck_principal_list, Qt.Key_0)
        QTest.keyClick(window.deck_principal_list, Qt.Key_J, Qt.ShiftModifier)
        assert calls[-3:] == [('sintonía', {'path': str(sample), 'repeat': True, 'follow_duck': True}),
                              ('pisador', 9), ('duración', None)], calls[-8:]
        # Re-press the real keyboard shortcut while that slot is active.
        window._cart_sintonias_switch_pending = True
        QTest.keyClick(window.deck_principal_list, Qt.Key_0, Qt.ControlModifier)
        assert calls[-1] == ('voz', 'Cartuchera de Sintonías detenida')
        assert not window._cart_sintonias_switch_pending and window._cart_sintonias_key is None
        QTest.keyClick(window.deck_principal_list, Qt.Key_0, Qt.ControlModifier)
        assert calls[-1] == ('sintonía', dict(path=str(sample), repeat=True, follow_duck=True))
        QTest.keyClick(window.deck_principal_list, Qt.Key_1, Qt.ControlModifier)
        assert calls[-1][0] == 'voz' and 'sin asignar' in calls[-1][1]
        window._sintonia_pages.pop()
        window._sintonia_page = 10
        window._save_sintonias_cart()
        window._load_sintonias_cart()
        assert len(window._sintonia_pages) == 11 and window._sintonia_page == 10
        print('PASS cartucheras Qt: Tab y Mayús+Tab, Exportar visible, ajustes por casilla, carga de 12 páginas y atajos', flush=True)
    finally:
        window.hide()
        engine.shutdown()
        root_logger = logging.getLogger()
        for handler in tuple(root_logger.handlers):
            filename = getattr(handler, 'baseFilename', None)
            if filename and Path(filename).resolve().is_relative_to(Path(tmp).resolve()):
                root_logger.removeHandler(handler)
                handler.close()
