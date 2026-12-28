"""Self-test for UniFi Network: signs in to the console once and reads the
site's health. It asks the console directly, without the MCP server.

Run it with the setup tools, or: python selftest.py [--offline]
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "common"))
import launch  # noqa: E402
from selftest_kit import Checks, open_console  # noqa: E402

OFFLINE = "--offline" in sys.argv  # only what needs no console
launch.prepare_selftest(HERE, offline=OFFLINE)
checks = Checks("unifi-network")
checks.check("changes are off during the test", os.environ.get("UNIFI_NETWORK_READ_ONLY") == "true")
if OFFLINE:
    checks.finish()
console = open_console(checks, "unifi-network", "UNIFI_NETWORK_", os.environ)

site = os.environ.get("UNIFI_NETWORK_SITE", "default")
status, answer = console.get(console.network + "/api/s/%s/stat/health" % site)
rows = answer.get("data") if isinstance(answer, dict) else None
checks.check("the site's health can be read", status == 200 and rows,
             "HTTP %s; is '%s' the right site name, and may the account see Network?"
             % (status, site))
found = {r.get("subsystem"): r.get("status") for r in rows or [] if isinstance(r, dict)}
checks.check("it reports the local network", "lan" in found or "wlan" in found,
             "parts reported: %s" % ", ".join(map(str, found)))
for part, state in sorted(found.items()):
    checks.note("%s: %s" % (part, state))
checks.finish()
