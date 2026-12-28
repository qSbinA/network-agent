"""Self-test for the UniFi cloud: reads the console list once with the API key. It can change nothing.

Run it with the setup tools, or: python selftest.py [--offline]
--offline tests only the parts that need no network.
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
logging.getLogger("httpx").setLevel(logging.WARNING)

checks = Checks("unifi-cloud")
checks.check("the key can only go to api.ui.com", server.API == "https://api.ui.com/")
checks.check("only addresses below v1/ and ea/ are read",
             all(server.cloud_read(p).startswith("REFUSED") for p in ("v2/x", "v1/../secret", "https://example.com/x", "v1/%2e%2e/x", "@example.com/v1/x")))
checks.check("names and mail addresses are left out",
             server.private({"email": "a", "fullName": "b", "name": "site"}) == {"name": "site"})
if OFFLINE:
    checks.finish()

status = server.cloud_status()
checks.check("the key is accepted and the account can be read", not status.startswith(("ERROR", "REFUSED", "STOPPED")), status)
checks.finish()
