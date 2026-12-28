"""Self-test for Home Assistant: signs in once with the token, reads, and shows one preview. Every switch is off, so
nothing is changed.

Run it with the setup tools, or: python selftest.py [--offline]
--offline tests only the parts that need no Home Assistant.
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
import server  # noqa: E402  (reads its settings when it loads)
logging.getLogger("httpx").setLevel(logging.WARNING)  # it would print each request with the address
checks = Checks("home-assistant")

# --- without Home Assistant ------------------------------------------------------
checks.check("only commands that read pass as reads",
             all(server.READ_WS.search(c) for c in ("config/area_registry/list", "backup/info", "get_services", "network"))
             and not any(server.READ_WS.search(c) for c in ("config/core/update", "config/area_registry/delete", "backup/generate", "call_service")))
checks.check("a command that changes is refused as a read", server.ha_read("config/core/update").startswith("REFUSED"))
checks.check("a path can't climb", server.ha_read("/api/../auth/token").startswith("REFUSED"))
checks.check("users, tokens and restores are refused", all(
    server.ha_change(c).startswith("REFUSED") for c in ("config/auth/delete", "auth/long_lived_access_token", "backup/restore",
                                                          "POST /api/hassio/host/reboot")))
checks.check("data can't swap the command for another", server.ha_change("config/core/update", '{"type": "config/auth/delete"}').startswith("ERROR"))
checks.check("an address that lets anyone in is masked", "abc123" not in server._mask('{"webhook_id": "abc123def456"}'))
checks.check("fields inside folded sections are found",
             server.fields([{"name": "a"}, {"name": "s", "type": "expandable", "schema": [{"name": "b"}]}]) == ["a", "b"])
checks.previews_only("change a setting", lambda confirm: server.ha_change("config/core/update", '{"time_zone": "Etc/UTC"}', confirm=confirm))
if OFFLINE:
    checks.finish()

# --- with Home Assistant ---------------------------------------------------------
status = server.ha_status()
if not checks.check("sign in (one try) and read the state", status.startswith("Home Assistant "), status):
    checks.finish()
areas = server.ha_list("areas")
checks.check("the areas are listed", areas.split("\n")[0].endswith("areas"), areas)
config = server.ha_read("/api/config")
checks.check("the configuration can be read", '"version"' in config, config)
checks.finish()
