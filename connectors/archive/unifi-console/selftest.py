"""Self-test for the console's own settings: signs in once, reads, and shows one preview. Every switch is off, so
nothing can be changed.

Run it with the setup tools, or: python selftest.py [--offline]
--offline tests only the parts that need no console.
"""
import logging
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "common"))
import launch  # noqa: E402
from selftest_kit import Checks  # noqa: E402

OFFLINE = "--offline" in sys.argv
launch.prepare_selftest(HERE, offline=OFFLINE)
sys.path.insert(0, str(HERE))
import server  # noqa: E402
logging.getLogger("httpx").setLevel(logging.WARNING)  # it would print each request with the address

checks = Checks("unifi-console")
checks.check("only the console's own settings can be written",
             all(server.console_change(p, '{"a":1}').startswith("REFUSED") for p in
                 ("api/users", "api/system/reboot", "api/system/../users", "proxy/network/api/s/default/rest/setting", "api/system%2Fpoweroff")))
checks.check("admins, SSH, power, reset and passwords are never changed",
             all(server.console_change("api/system", d).startswith("REFUSED") for d in
                 ('{"ssh":true}', '{"owner":"x"}', '{"password":"x"}', '{"reset":true}', '{"location":{"lat":1}}')))
checks.check("downloads, sign-ins and paths that leave the API aren't read",
             all(server.console_read(p).startswith("REFUSED") for p in
                 ("/api/auth/login", "/api/backup/download/x", "/api/support/file", "/api/../etc", "/status")))
if OFFLINE:
    checks.finish()

status = server.console_status()
if not checks.check("sign in (one try) and read the console", "UniFi OS" in status, status):
    checks.finish()
checks.previews_only("change the console's name", lambda confirm: server.console_change("api/system", '{"name":"self-test preview"}', confirm=confirm))
checks.finish()
