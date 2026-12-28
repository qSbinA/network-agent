"""How the option map of this computer's VPN is read: the connections, adapters and services that the system lists, and
where the system keeps its VPN settings. Names only; no address and no key goes into the map.
"""
import platform
import re

import option_map
import server

WHERE = {
    "win32": ["Settings", "Network & internet", "VPN"],
    "darwin": ["System Settings", "VPN"],
}.get(server.PLATFORM, ["System settings", "Network", "VPN"])
LOOK_NEXT = {
    "tools": "vpn_status and vpn_routes",
    "api": "the VPN program's own command, if it has one (wg, tailscale, openvpn, scutil, nmcli)",
    "web": "the VPN program on this computer, or %s; a router's VPN server is set on the router's own page" % " > ".join(WHERE),
    "docs": "the documentation of the VPN program or service",
}


def version():
    return platform.platform()


def _id(text):
    return re.sub(r"[^\w.-]+", "-", text).strip("-") or "unnamed"


def collect():
    f = option_map.Found()

    def read(source, rows):
        if rows is None:
            raise RuntimeError("the system didn't answer")
        return rows

    def profiles():
        for r in read("profiles", server.profiles()):
            f.add("profiles", "profile." + _id(r["name"]), "VPN connection %s: connect, disconnect, edit, remove" % r["name"], ["vpn", "connect", r["kind"]],
                  WHERE + [r["name"]], "the user, in %s; this connector doesn't connect" % " > ".join(WHERE), tool="vpn_status", how="the system lists it")

    def adapters():
        for r in read("adapters", server.adapters()):
            f.add("adapters", "adapter." + _id(r["name"]), "VPN adapter %s: is it up, what goes through it" % r["name"], ["vpn", "tunnel", "route"] + r["kind"].split(),
                  ["Network adapters", r["name"]], "vpn_status and vpn_routes read it; it is changed in the VPN program", tool="vpn_routes", how="the system lists it")

    def services():
        for r in read("services", server.services()):
            f.add("services", "service." + _id(r["name"]), "VPN program's service %s: running or stopped" % r["name"], ["vpn", "service", "autostart"],
                  ["Services", r["name"]], "vpn_status reads it; start or stop it in the VPN program", tool="vpn_status", how="the system lists it")

    def system():
        for key, name, words in (("add", "Add a VPN connection to the system", "new create set up profile"), ("list", "The system's VPN connections", "connect disconnect profile")):
            f.add("system", "system." + key, name, words.split() + ["vpn"], WHERE, "the user, in %s" % " > ".join(WHERE),
                  how="the settings page of this kind of system; it was not opened")

    for name, source in (("profiles", profiles), ("adapters", adapters), ("services", services), ("system", system)):
        f.source(name, source)
    return f
