#!/usr/bin/env python3
"""UniFi console MCP server: the console's own settings (UniFi OS), not those of the apps on it.

console_status sums it up, console_read reads any address of the console (the apps' included), console_change changes
one of the console's own settings and goes through hmc.gated_mutation: a preview with a one-time token first, the change
only with that token, and only while changes are switched on. Admins, sign-ins, SSH, remote access, restart, power,
reset and firmware are never touched. find_option and refresh_map: how the map is read is in map_source.py.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import home_mcp_common as hmc  # noqa: E402
import option_map  # noqa: E402
import unifi_api  # noqa: E402

INSTRUCTIONS = """The UniFi console's own settings (UniFi OS): name, time zone, screen and light, backups, updates, email,
certificates, notifications of the console, system logging. Not sure where an option is: find_option first.
console_status sums it up; console_read reads any address of the console, also below /proxy/network, /proxy/protect,
/proxy/access, /proxy/talk and /proxy/users. console_change changes one of the console's own settings: call without
confirm for a preview and a one-time token, then, when the preview is what was asked for, the same call with
confirm='<token>'. confirm=true is always refused."""
SWITCH = "UNIFI_CONSOLE_ALLOW_WRITE"
SNAPSHOTS = "unifi-console"
# Reading these hands out a backup, a support file or a session, or starts something
CLOSED = re.compile(r"/api/(auth|ws|sso|setup|support/(file|generate)|backup/(download|now)|cloud/createEncryptionKey|homeKit/setupData|userCertificates/challenge)|/backups?/.*download|/(download|export)\b|/files/|wss?/", re.I)
ALLOWED = re.compile(r"api/(system|notifications/settings|firmware/schedule|system/syslog/settings)")
# "ssh" and the like are matched anywhere in the path and the data
DENIED = hmc.Denylist(["ssh", "password", "admin", "owner", "users", "remote", "cloud", "directConnect", "reset", "reboot",
                       "poweroff", "isSetup", "firmwareDownload", "debugEnabled", "token", "secret", "wakeOnLan"])

mcp = FastMCP("unifi-console", instructions=INSTRUCTIONS)
_console = None


def console():
    """The one session of this process. It signs in at the first call."""
    global _console
    if _console is None:
        env = os.environ.get
        c = unifi_api.Console(env("UNIFI_CONSOLE_HOST", "").strip(), env("UNIFI_CONSOLE_PORT", "443").strip(),
                              env("UNIFI_CONSOLE_USERNAME", "").strip(), env("UNIFI_CONSOLE_PASSWORD", ""),
                              verify=env("UNIFI_CONSOLE_VERIFY_SSL", "false").strip().lower() in ("1", "true", "yes", "on"))
        if c.host and c.kind() == "self-hosted":
            raise unifi_api.UniFiError("ERROR: this is a UniFi Network server of your own, not a UniFi OS console. "
                                       "No password was sent.")
        _console = c
    return _console


@mcp.tool()
def console_status() -> str:
    """The console: model, versions of UniFi OS and its apps, what has an update, backups, storage drive, SSH and email."""
    def read():
        c = console()
        s, apps = c.get("/api/system"), c.get("/api/apps")
        w = s.get("hardware") or {}
        out = ["%s, UniFi OS %s, up %d days, time zone %s" % (w.get("name") or w.get("shortname"), w.get("firmwareVersion"), (s.get("uptime") or 0) / 86400, s.get("timezone"))]
        for a in apps.get("controllers") or []:
            if a.get("isInstalled"):
                out.append("  %s %s: %s, channel %s%s" % (a.get("name"), a.get("version"), "running" if a.get("isRunning") else "NOT RUNNING", a.get("releaseChannel"),
                                                         ", update to %s" % a["updateAvailable"] if a.get("updateAvailable") else ""))
        b = c.get("/api/backup/local/list")
        newest = max((x.get("time") or 0 for x in b), default=0)
        out.append("Backups: automatic %s, %d on the console, newest %s" % ("on" if s.get("autoBackupEnabled") else "off", len(b),
                   time.strftime("%Y-%m-%d %H:%M", time.localtime(newest / 1000 if newest > 1e11 else newest)) if newest else "none"))
        disks = (s.get("ustorage") or {}).get("disks") or []
        out.append("Drives: %s" % (", ".join("bay %s %s" % (d.get("slot"), "empty" if d.get("state") == "nodisk" else d.get("healthy")) for d in disks) or "no drive bay reported"))
        out.append("SSH %s, email %s, internet %s" % ("on" if s.get("ssh") else "off", s.get("emailServiceProvider"), "yes" if s.get("hasInternet") else "NO"))
        return "\n".join(out)
    return unifi_api.guard(read)


@mcp.tool()
def console_read(path: str, field: str = "", search: str = "") -> str:
    """Read any address of the console: /api/system, /api/notifications/settings,
    /proxy/network/api/s/default/rest/setting, /proxy/users/api/v2/info. `field` keeps one part (backupSchedule,
    data.name); `search` keeps list entries with that text. Reads only; secrets come back masked."""
    def read():
        p = "/" + path.strip().lstrip("/")
        if not re.match(r"/(api|proxy/[a-z-]+/(api|integration|v2/api))/", p) or hmc.climbs(p) or "%" in p or CLOSED.search(p):
            return "REFUSED: this tool only reads addresses below /api/ and /proxy/<app>/api/, and no downloads, sign-ins or support files."
        value = console().get(p)
        for k in [k for k in field.split(".") if k]:
            if isinstance(value, dict) and k not in value:
                return "ERROR: no field %s there. Fields: %s" % (k, ", ".join(value)[:1500])
            # masked before a field is cut out of its parent, else its name would be gone
            value = [unifi_api.clean(v).get(k) if isinstance(v, dict) else None for v in value] if isinstance(value, list) else unifi_api.clean(value)[k] if isinstance(value, dict) else value
        if search:
            rows = value.get("data", value) if isinstance(value, dict) else value
            rows = rows if isinstance(rows, list) else [{k: v} for k, v in rows.items()] if isinstance(rows, dict) else [rows]
            value = [r for r in unifi_api.clean(rows) if search.lower() in unifi_api.text(r).lower()]
        return value
    return unifi_api.guard(read)


def _leaves(value, path=""):
    if isinstance(value, dict) and value:
        return [x for k, v in value.items() for x in _leaves(v, path + "." + k if path else k)]
    return [(path, value)]


@mcp.tool()
def console_change(path: str, data: str, method: str = "PATCH", confirm: str = "") -> str:
    """Change one of the console's own settings: path api/system, api/notifications/settings, api/firmware/schedule or
    api/system/syslog/settings; `data`: JSON with only the fields to change, such as {"lcmSettings": {"brightness": 40}}.
    Preview first, then the same call with the token."""
    method, short = method.upper().strip(), path.strip().lstrip("/")
    if method not in ("PUT", "PATCH", "POST"):
        return "REFUSED: only PUT, PATCH and POST. Deleting is done by the user in the web page."
    if hmc.climbs(short) or "%" in short or not ALLOWED.fullmatch(short):
        return "REFUSED: %s can't be changed with this tool. find_option names the route, else use the web page." % short
    try:
        body = json.loads(data or "{}")
    except ValueError:
        return "ERROR: data is no JSON."
    if not isinstance(body, dict) or not body:
        return "ERROR: data has to be a JSON object with the fields to change."
    hit = DENIED.match_args({"path": short, "data": body})  # the parsed data, so that no escape can hide a word
    if not hit and any("location" in k.lower().split(".") for k, _ in _leaves(body)):
        hit = "location"  # the place of the console; a field such as serverLocationId is another thing
    if hit:
        return "REFUSED: \"%s\" is on the list of what this server never does. The user does that in the web page." % hit
    url = "/" + short

    def read():
        try:
            return console().get(url)
        except unifi_api.UniFiError as e:
            if e.status in (404, 405):
                return None
            raise

    def before():  # only the fields in question: the others move by themselves and would spoil the token
        now = read()
        return {k: unifi_api.pick(now, k) for k, _ in _leaves(body)} if isinstance(now, dict) else "this address can't be read"

    def show(b):
        lines = ["%s %s" % (method, url)]
        for k, v in _leaves(body):
            secret = unifi_api.is_secret(k.split(".")[-1], v)
            lines.append("  %s: %s -> %s" % (k, "***" if secret else unifi_api.text(b[k]) if isinstance(b, dict) else "not readable", "***" if secret else unifi_api.text(v)))
        if isinstance(b, dict):
            lines += ["  WARNING: %s is not in the present settings; check the name." % k for k, v in b.items() if v is None]
        return hmc.redact("\n".join(lines))

    def snapshot():
        folder = hmc.snapshot_dir(SNAPSHOTS)
        name = "%s-%s.json" % (short.replace("/", "_"), time.strftime("%Y%m%d-%H%M%S"))
        (folder / name).write_text(hmc.redact(json.dumps(unifi_api.clean(read()), indent=1)), encoding="utf-8")
        hmc.mark_snapshot(SNAPSHOTS)

    def apply():
        console().request(method, url, body)
        now = read()
        if not isinstance(now, dict):
            return "Sent, but this address can't be read, so check it another way before calling it done."
        missed = [k for k, v in _leaves(body) if unifi_api.pick(now, k) != v]
        return ("NOT PROVEN: after the write these still differ: %s" % ", ".join(missed) if missed else
                "Applied, and read back: %s. Put it into network/changelog/." % ", ".join(k for k, _ in _leaves(body)))
    try:
        return hmc.gated_mutation("console_change", {"method": method, "path": short, "data": data, "confirm": confirm},
                                  before, show, apply, snapshot=snapshot, switch=SWITCH)
    except unifi_api.UniFiError as e:
        return hmc.redact(str(e))


option_map.attach(mcp, "unifi-console", title="the UniFi console's own settings")

if __name__ == "__main__":
    mcp.run()
