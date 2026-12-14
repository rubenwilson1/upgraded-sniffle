"""Hosted Windows test using the candidate editor to save a disposable profile."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from PySide6.QtWidgets import QApplication, QPushButton
import presentador as p
from presentador_ui import PresenterRuleDialog, _SlotProfileDialog

profile = Path(sys.argv[1])
with profile.open(encoding="utf-8-sig") as f:
    data = json.load(f)
rule = data["presenters"]["rules"][0]
old = rule["content_defaults"]["sections"]["songs"]["own_folders"]
app = QApplication([])
dlg = PresenterRuleDialog(None, rule)
assert not any("habitual" in b.text().lower() for b in dlg.findChildren(QPushButton))
contents = _SlotProfileDialog(dlg, dlg.rule, dlg.schedules[0])
assert contents._fallback["songs"]["own_folders"].folders == old
assert contents._pages["songs"]["no_background"].isChecked()
assert dlg.tabs.count() == 1
assert contents.pause_call_minute.value() == 30
assert contents._controls["interactive"]["every"].value() == 7
assert contents._controls["interactive"]["level"].value() == 24
contents.pause_call_minute.setValue(15)
contents._controls["interactive"]["every"].setValue(9)
dlg.schedules[0]["profile"] = contents.value()
new = dlg.value()
assert new["content_defaults"]["sections"]["songs"]["own_folders"] == old
assert p.migrate_content_per_shift(new) == p.normalize_rule(new)
assert new["pause_call"]["minute"] == 30
assert new["interactive"]["every"] == 7
assert new["schedules"][0]["profile"]["pause_call_minute"] == 15
assert p.effective_section(new, "interactive", new["schedules"][0])["every"] == 9
data["presenters"]["rules"][0] = new
profile.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
print("GUI edit/save preserved both per-shift precedence and 487-readable original folders")
