"""Self-test for UniFi Access: signs in to the console once and reads the list
of devices or doors. It asks the console directly, without the MCP server, and
never touches a door.

Run it with the setup tools, or: python selftest.py [--offline]
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "common"))
import launch  # noqa: E402
from selftest_kit import Checks, open_console  # noqa: E402

# The paths differ per Access version; the first one that answers will do.
PATHS = ("/proxy/access/api/v2/devices", "/proxy/access/api/v2/doors",
         "/proxy/access/api/v2/door_groups", "/proxy/access/api/v1/doors")

OFFLINE = "--offline" in sys.argv  # only what needs no console
launch.prepare_selftest(HERE, offline=OFFLINE)
checks = Checks("unifi-access")
checks.check("changes are off during the test", os.environ.get("UNIFI_ACCESS_READ_ONLY") == "true")
if OFFLINE:
    checks.finish()
console = open_console(checks, "unifi-access", "UNIFI_ACCESS_", os.environ)

answer, tried = None, []
for path in PATHS:
    status, answer = console.get(path)
    tried.append("%s: HTTP %s" % (path, status))
    if status == 200 and answer is not None:
        break
    answer = None
checks.check("Access answers", answer is not None,
             "is Access installed, and may the account see it?\n" + "\n".join(tried))
rows = answer.get("data") if isinstance(answer, dict) else answer
good = isinstance(rows, list) or (isinstance(answer, dict)
                                  and str(answer.get("code")).upper() == "SUCCESS")
checks.check("the answer is a list of devices or doors", good)
if isinstance(rows, list):
    checks.note("%d record(s)" % len(rows))
checks.finish()
