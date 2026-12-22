"""Self-test for UniFi Talk: signs in once, reads, and shows one preview. Every
switch is off, so nothing can be changed.

Run it with the setup tools, or: python selftest.py [--offline]
--offline tests only the parts that need no console.
"""
import logging
import re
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
logging.getLogger("httpx").setLevel(logging.WARNING)  # it would print each request with the address

checks = Checks("unifi-talk")

for path in ("reset", "/reset", "numbers", "number/delete", "billing/plan",
             "users/../reset", "%72eset", "RESET?x=1"):
    checks.check("blocked while changes are off: " + path, server._dangerous(path))
checks.check("unblocking a caller isn't on that list",
             not server._dangerous("number/delete_blocked"))
checks.check("a path can't leave the Talk API",
             all("REFUSED" in server.talk_api_get(p)
                 for p in ("../../network/api/self", "users/%2e%2e/%252e%252e/x")))
if OFFLINE:
    checks.finish()

info = server.talk_info()
if not checks.check("sign in (one try) and read the app's details",
                    server._client is not None and "{" in info, info):
    checks.finish()
version = re.search(r'"version"\s*:\s*"([^"]+)"', info)
built_for = re.search(r"unifi-talk-ui v([0-9.]+)", server._CATALOG).group(1).rstrip(".")
checks.check("the version is known", version, info[:300])
if version and not version.group(1).startswith(built_for):
    checks.note("Talk is %s; the endpoint list was read from %s, so a call may have moved"
                % (version.group(1), built_for))

users = server.talk_list_users(limit=2, offset=0, concise=True)
checks.check("users can be read, in pages", "total=" in users, users)
calls = server.talk_call_log(limit=3, offset=0, concise=True)
checks.check("the call log can be read, in pages",
             "rows=" in calls or "No call-log entries" in calls, calls)

checks.previews_only("block a number", lambda confirm: server.talk_block_numbers(
    '[{"number":"+15555555555","name":"self-test preview"}]', confirm=confirm))

gateways = [g for g in server._rows(server._read_json("third_party_sip/gateway_list"))
            if isinstance(g, dict)]
if not gateways:
    checks.note("no third-party SIP gateway on this console")
else:
    checks.check("SIP gateway ids are whole numbers",
                 all(isinstance(g.get("id"), int) for g in gateways),
                 [type(g.get("id")).__name__ for g in gateways])
checks.finish()
