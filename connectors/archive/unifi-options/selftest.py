"""Self-test of the companion: reads the settings of the UniFi recipes that are switched on and signs in to each console
once. It changes nothing. --offline checks only what needs no console.

Run it with the setup tools, or: python selftest.py [--offline]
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
import server  # noqa: E402
import upstream  # noqa: E402

checks = Checks("unifi-options")
checks.check("it serves both tools for all three recipes",
             set(server.MAPS) == {"unifi-network", "unifi-access", "unifi-protect"} and callable(server.find_option) and callable(server.refresh_map))
checks.check("a made-up system is refused", server.find_option("x", "nothing").startswith("ERROR"))
for system, a_map in server.MAPS.items():
    source = a_map.source
    checks.check("the map source of %s loads and says where to look next" % system,
                 callable(source.collect) and {"tools", "api", "web", "docs"} <= set(source.LOOK_NEXT))
if OFFLINE:
    out = server.find_option("anything", "unifi-access")
    checks.check("a recipe that is off is unknown, never absent", "STATE: unknown" in out and "[absent]" not in out, out)
    checks.finish()

on = upstream.switched_on()
checks.check("at least one UniFi recipe is switched on", on)
for system in on:
    try:
        upstream.console(system).get("/api/apps" if upstream.console(system).kind() != "self-hosted" else "/status")
        checks.check("%s: signed in and read" % system, True)
    except Exception as e:
        checks.check("%s: signed in and read" % system, False, e)
checks.finish()
