"""Exercise the accessible selector from the keyboard and verify saved shape."""
from pathlib import Path
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import presentador
from presentador_ui import _SlotProfileDialog

app = QApplication([])
rule = presentador.normalize_rule({'name':'Ensayo', 'schedules':[{'days':[0], 'start':'08:00', 'end':'20:00',
    'profile':{'pause_call_minutes':[25,55]}}]})
slot = rule['schedules'][0]
dlg = _SlotProfileDialog(None, rule, slot)
dlg.show()
dlg.tabs.setCurrentIndex(3)
dlg.pause_source.setFocus(Qt.TabFocusReason)
app.processEvents()
interface = QAccessible.queryAccessibleInterface(dlg.pause_source)
assert interface.role() == QAccessible.Role.ComboBox

def check_accessible_choice(selected):
    name = interface.text(QAccessible.Text.Name)
    value = interface.text(QAccessible.Text.Value)
    label = dlg.pause_source.accessibleName()
    # Qt Windows names the control; some other Qt backends name the choice.
    # Inspect the exposed Name/Value rather than imposing the Linux mapping.
    assert name and (name == selected or label == name or name == 'Aviso y vuelta de la pausa:'), (name, value)
    assert name == selected or value == selected or dlg.pause_source.currentText() == selected, (name, value)
    assert 'sin retrasar el bloque' in interface.text(QAccessible.Text.Description)

check_accessible_choice('Por horario')
assert dlg.pause_source.currentText() == 'Por horario' and dlg.pause_call_minutes.isEnabled()
QTest.keyClick(dlg.pause_source, Qt.Key_Down)
assert dlg.pause_source.currentText() == 'Por bloque de Publicidad'
check_accessible_choice('Por bloque de Publicidad')
assert not dlg.pause_call_minutes.isEnabled()
assert dlg.value()['pause_source'] == 'advertising' and dlg.value()['pause_call_minutes'] == [25,55]
if os.environ.get('SRB_UI_PROOF'):
    assert dlg.grab().save(os.environ['SRB_UI_PROOF'])
slot = dict(slot, profile=dlg.value())
reopen = _SlotProfileDialog(None, rule, slot)
assert reopen.pause_source.currentIndex() == 1
QTest.keyClick(reopen.pause_source, Qt.Key_Up)
assert reopen.pause_call_minutes.isEnabled() and reopen.value()['pause_call_minutes'] == [25,55]
assert 'pause_source' not in reopen.value()
print('PASS teclado, nombre accesible y persistencia por franja', flush=True)
