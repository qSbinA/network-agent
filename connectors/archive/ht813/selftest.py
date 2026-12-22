"""Self-test for the HT813: signs in once, reads, and shows previews. Every
switch is off, so nothing is changed and it doesn't restart.

Run it with the setup tools, or: python selftest.py [--offline]
--offline tests only the parts that need no adapter.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "common"))
import launch  # noqa: E402
from selftest_kit import Checks  # noqa: E402

OFFLINE = "--offline" in sys.argv
launch.prepare_selftest(HERE, offline=OFFLINE)
sys.path.insert(0, str(HERE))
import server  # noqa: E402  (reads its settings when it loads)

checks = Checks("ht813")

PAGE = """<html><body><form name="gs" action="update" method="post">
<tr><td><b>Primary SIP Server:</b></td>
    <td><input type="text" name="P747" value="sip.example.com"></td></tr>
<tr><td><b>Account Active:</b></td>
    <td><input type="radio" name="P401" value="0">No
        <input type="radio" name="P401" value="1" checked>Yes</td></tr>
<input type="hidden" name="session_token" value="deadbeef">
<input type="hidden" name="gnkey" value="0b82"></form></body></html>"""
page = server._parse_config_page(PAGE)
saved = server._build_backup({"Product Model": "example"}, {"fxo": page})["pages"]["fxo"]
checks.check("a settings page is read correctly",
             saved["P747"] == {"label": "Primary SIP Server", "value": "sip.example.com",
                               "type": "text"} and saved["P401"]["value"] == "1", saved)
checks.check("a choice can be given by its label",
             server._resolve_changes(page, "fxo", {"P401": "No"})[0] == {"P401": "0"})
form = server._serialize_form(page, {"P401": "0"})
checks.check("the whole form is sent back, with the change",
             "P747=sip.example.com" in form and "P401=0" in form, form)
checks.check("web passwords are refused",
             server.ht813_set_config("basic", {"P196": "x"}).startswith("BLOCKED"))
if OFFLINE:
    checks.finish()

status = server.ht813_device_status()
if not checks.check("sign in (one try) and read the status",
                    status.startswith("HT813 @"), status):
    checks.finish()
found = server.ht813_find_setting("sip server")
checks.check("settings are found by their label", "match(es)" in found, found)
backup = server.ht813_backup_config()
checks.check("all settings can be saved", backup.startswith("Snapshot saved:"), backup)
checks.previews_only("restart", lambda confirm: server.ht813_reboot(confirm=confirm))
checks.finish()
