"""The VPN status of this computer. It only reads.

It asks the operating system: the VPN connections that it knows, the network adapters and services that VPN programs
make, and the routes. It works on Windows, macOS and Linux and is tied to no VPN program.

It can't see: a VPN inside a browser or one that makes no adapter, what a VPN program holds in its own settings or
log, whether the far end really answers, or the VPN server on a router. Connecting and disconnecting stay with the
user, in the VPN program: there is no tool for it.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import home_mcp_common as hmc  # noqa: E402
import option_map  # noqa: E402

PLATFORM = sys.platform
# Names by which VPN programs show in adapters and services
VPN_WORDS = re.compile(r"vpn|wireguard|wintun|tap-windows|tap adapter|tailscale|zerotier|wan miniport \(ikev2\)|fortinet|forticlient|fortissl"
                       r"|pangp|globalprotect|anyconnect|cisco secure|warp|wifiman|teleport|hamachi|softether|netbird|twingate", re.I)
UNIX_TUNNEL = re.compile(r"^(utun|tun|tap|wg|ppp|tailscale|zt|ipsec|nordlynx|proton)", re.I)

INSTRUCTIONS = """The VPN status of this computer. Reads only: connecting and disconnecting stay with the user, in the VPN program.
vpn_status: the VPN connections, adapters and services, and whether one is up. vpn_routes: which network goes through which
adapter. Not sure where an option is: find_option first.
It can't see a VPN inside a browser, a VPN program's own settings or log, whether the far end answers, or a router's VPN
server. So don't say there is no VPN only because this shows none."""

mcp = FastMCP("vpn", instructions=INSTRUCTIONS)


def run(*argv, timeout=30):
    """A command's output, or None when it can't be run or fails: that is "can't see", not "none"."""
    try:
        done = subprocess.run(list(argv), capture_output=True, text=True, errors="replace", timeout=timeout,
                              stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def powershell(script):
    """Rows of a PowerShell command, or None when it can't be run."""
    out = run("powershell", "-NoProfile", "-NonInteractive", "-Command",
              "[Console]::OutputEncoding=[Text.Encoding]::UTF8; %s | ConvertTo-Json -Compress" % script)
    if out is None:
        return None
    try:
        data = json.loads(out.strip() or "[]")
    except ValueError:
        return None
    return data if isinstance(data, list) else [data]


# ---------- what the system says ----------
def profiles():
    """[{name, kind, state}] of the VPN connections that the system itself knows, or None."""
    if PLATFORM == "win32":
        rows = powershell("@(Get-VpnConnection -ErrorAction SilentlyContinue) + @(Get-VpnConnection -AllUserConnection "
                          "-ErrorAction SilentlyContinue) | Select-Object Name,TunnelType,@{n='State';e={\"$($_.ConnectionStatus)\"}}")
        return None if rows is None else [{"name": r.get("Name", "?"), "kind": str(r.get("TunnelType", "")), "state": r.get("State", "")}
                                          for r in rows]
    if PLATFORM == "darwin":
        out = run("scutil", "--nc", "list")
        return None if out is None else [{"name": m[3], "kind": m[2].strip(), "state": m[1]}
                                         for m in re.finditer(r'\((\w[\w ]*)\)\s+[0-9A-F-]{36}\s+([^"]*)"([^"]*)"', out)]
    out = run("nmcli", "-t", "-f", "NAME,TYPE,DEVICE", "connection", "show")
    if out is None:
        return None
    rows = [re.split(r"(?<!\\):", line) for line in out.splitlines()]
    return [{"name": r[0].replace("\\:", ":"), "kind": r[1], "state": "Connected" if r[2] not in ("", "--") else "Disconnected"}
            for r in rows if len(r) == 3 and r[1] in ("vpn", "wireguard", "tun")]


def adapters():
    """[{name, kind, up}] of the adapters that look like a VPN's, or None."""
    if PLATFORM == "win32":
        rows = powershell("Get-NetAdapter -IncludeHidden | Select-Object Name,InterfaceDescription,@{n='State';e={\"$($_.Status)\"}}")
        if rows is None:
            return None
        return [{"name": r.get("Name", "?"), "kind": r.get("InterfaceDescription", ""), "up": r.get("State") == "Up"} for r in rows
                if VPN_WORDS.search("%s %s" % (r.get("Name"), r.get("InterfaceDescription"))) and "miniport" not in str(r.get("InterfaceDescription")).lower()]
    if PLATFORM == "darwin":
        out = run("ifconfig")
        if out is None:
            return None
        blocks = re.findall(r"^([\w.]+): flags=\d+<([^>]*)>(.*?)(?=^\S|\Z)", out, re.M | re.S)
        # macOS makes utun adapters for its own services too; only one with an IPv4 address is counted
        return [{"name": n, "kind": "tunnel", "up": "UP" in flags} for n, flags, rest in blocks
                if UNIX_TUNNEL.match(n) and re.search(r"^\s+inet \d", rest, re.M)]
    out = run("ip", "-o", "link", "show")
    if out is None:
        return None
    return [{"name": n, "kind": "tunnel", "up": "UP" in flags.split(",")} for n, flags in re.findall(r"^\d+:\s+([\w.-]+)[^:]*:\s+<([^>]*)>", out, re.M)
            if UNIX_TUNNEL.match(n)]


def services():
    """[{name, running}] of the services of VPN programs, or None. A running service isn't a connection."""
    if PLATFORM == "win32":
        out = run("sc", "query", "type=", "service", "state=", "all")
        if out is None:
            return None
        rows, name = [], ""
        for line in out.splitlines():
            if line.startswith("SERVICE_NAME"):
                name = line.split(":", 1)[1].strip()
            elif re.match(r"\s+\S+\s+:\s+\d\s+[A-Z_]+", line) and name and VPN_WORDS.search(name) and not re.match(r"(Rasman|SstpSvc)", name, re.I):
                rows.append({"name": name, "running": "RUNNING" in line})
                name = ""
        return rows
    if PLATFORM == "darwin":
        return []  # macOS lists its VPN connections; its services aren't asked
    out = run("systemctl", "list-units", "--all", "--type=service", "--plain", "--no-legend", "--no-pager")
    if out is None:
        return None
    return [{"name": p[0], "running": p[3] == "running"} for p in (line.split() for line in out.splitlines())
            if len(p) > 3 and re.search(r"openvpn|wg-quick|tailscale|zerotier|strongswan|netbird|warp", p[0])]


def routes():
    if PLATFORM == "win32":
        return run("route", "print", "-4")
    if PLATFORM == "darwin":
        return run("netstat", "-rn", "-f", "inet")
    return run("ip", "-4", "route", "show", "table", "all")


def _rows(title, rows, line):
    if rows is None:
        return "%s: can't be read on this computer (unknown, not none)" % title
    return "%s: %s" % (title, "none seen" if not rows else "".join("\n  " + line(r) for r in rows))


@mcp.tool()
def vpn_status() -> str:
    """The VPN connections the system knows, the adapters and services of VPN programs, and whether one is up."""
    known, links, running = profiles(), adapters(), services()
    up = [r["name"] for r in known or [] if r["state"] == "Connected"] + [r["name"] for r in links or [] if r["up"]]
    head = "A VPN looks up: %s" % ", ".join(dict.fromkeys(up)) if up else "No VPN is seen to be up" + (
        " (parts of this can't be read, so that isn't certain)" if None in (known, links) else "")
    return hmc.cap_output(hmc.redact("\n".join([
        head,
        _rows("Connections of the system", known, lambda r: "%s (%s): %s" % (r["name"], r["kind"], r["state"])),
        _rows("Adapters of VPN programs", links, lambda r: "%s (%s): %s" % (r["name"], r["kind"], "up" if r["up"] else "down")),
        _rows("Services of VPN programs", running, lambda r: "%s: %s" % (r["name"], "running (not a connection by itself)" if r["running"] else "stopped")),
        "Not seen from here: a VPN inside a browser, a VPN program's own settings and log, whether the far end answers."])), 9000)


@mcp.tool()
def vpn_routes() -> str:
    """The routing table of this computer: which network goes through which adapter. A default route through a VPN
    adapter means that all traffic goes through the VPN."""
    out = routes()
    return "The routes can't be read on this computer." if out is None else hmc.cap_output(out.strip(), 9000)


option_map.attach(mcp, "vpn", title="the VPN of this computer")

if __name__ == "__main__":
    mcp.run()
