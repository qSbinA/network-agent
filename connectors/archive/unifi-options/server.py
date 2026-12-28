#!/usr/bin/env python3
"""unifi-options: find_option and refresh_map for the three UniFi servers that are not ours (unifi-network,
unifi-access, unifi-protect). Their packages stay as they are; the maps lie beside them in local/maps/.

It changes nothing on the console. It reads the settings and passwords of the connectors that are switched on, signs in
once per console when a map is read, and never tries a refused password again.
"""
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))
import home_mcp_common as hmc  # noqa: E402
import option_map  # noqa: E402
import upstream  # noqa: E402

INSTRUCTIONS = """Where every option of UniFi Network (wifi, networks, firewall, ports, VPN), UniFi Access (doors) and UniFi Protect
(cameras) is, and the fastest way to it. Use find_option before unifi_tool_index, access_tool_index or
protect_tool_index, and before saying that something can't be done. The route it gives runs through the MCPs
unifi-network, unifi-access and unifi-protect (their read, change and disrupt tools). When such a call fails because the
tool or the option isn't there any more, call refresh_map with that system."""
TITLE = "UniFi Network, Access and Protect"
MAPS = {s: option_map.Map(s, HERE / ("map_%s.py" % s.replace("-", "_"))) for s in upstream.SYSTEMS}

mcp = FastMCP("unifi-options", instructions=INSTRUCTIONS)


def wrong():
    return "ERROR: system must be one of: " + ", ".join(MAPS)


def off(system):
    return ("%s is not switched on, so it can't be read. STATE: unknown. That is NOT proof that an option doesn't exist. "
            "Switch it on: python setup/connectors.py activate %s" % (system, system))


@mcp.tool(description=option_map.FIND_DOC % TITLE + " `system`: unifi-network, unifi-access or unifi-protect; empty searches every one that is switched on.")
def find_option(words: str, system: str = "", limit: int = 5) -> str:
    if system and system not in MAPS:
        return wrong()
    on = upstream.switched_on()
    if system and system not in on:
        return off(system)
    if not on:
        return "No UniFi connector is switched on, so there is nothing to map. STATE: unknown, not absent. Switch one on first: python setup/connectors.py activate unifi-network"
    out = []
    for s in [system] if system else on:
        out.append("\n".join(x for x in (MAPS[s].find(words, limit), upstream.renew_hint(s)) if x))
    out.sort(key=lambda t: "STATE: unknown. The map has no match" in t)  # the one that knows it comes first
    return "\n\n".join(out)


@mcp.tool(description=option_map.REFRESH_DOC % TITLE + " `system`: unifi-network, unifi-access or unifi-protect.")
def refresh_map(system: str, why: str = "", found: str = "") -> str:
    if system not in MAPS:
        return wrong()
    if system not in upstream.switched_on():
        return off(system)
    try:
        if found.strip():
            return MAPS[system].add_found(found)
        text = MAPS[system].refresh(why)[0]
    except hmc.GateError as e:
        return e.user_message
    except Exception as e:
        return "refresh_map %s failed, the map is unchanged: %s" % (system, hmc.redact("%s: %s" % (type(e).__name__, e))[:300])
    return "\n".join(x for x in (hmc.redact(text), upstream.renew_hint(system)) if x)


if __name__ == "__main__":
    mcp.run()
