"""Self-test for UniFi Protect: signs in to the console once and reads the list
of cameras. It asks the console directly, without the MCP server, and changes
nothing.

So far it ran against one real console with Protect.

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
checks = Checks("unifi-protect")
checks.check("changes are off during the test", os.environ.get("UNIFI_PROTECT_READ_ONLY") == "true")
if OFFLINE:
    checks.finish()
console = open_console(checks, "unifi-protect", "UNIFI_PROTECT_", os.environ)

status, answer = console.get("/proxy/protect/api/bootstrap")
checks.check("Protect answers", status == 200 and isinstance(answer, dict),
             "HTTP %s; is Protect installed, and may the account see it?" % status)
cameras = answer.get("cameras") if isinstance(answer, dict) else None
checks.check("it lists its cameras", isinstance(cameras, list))
online = [c for c in cameras or [] if isinstance(c, dict) and c.get("state") == "CONNECTED"]
checks.note("%d camera(s), %d connected" % (len(cameras or []), len(online)))
checks.finish()
