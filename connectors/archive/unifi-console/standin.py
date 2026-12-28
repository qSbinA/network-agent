"""A made-up console for scripts/selftest_maps.py. Everything listens on this computer; nothing is real."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "common"))
import standin_console  # noqa: E402

CHECKS = {
    "deep": ("how many old backups are kept on the console", "backup.keep"),
    "made_up": "quantum flux capacitor warp",
    "appears_after": ("send emails through my own mail server", "email.custom.host"),
}


def _routes():
    system = {"name": "Console", "timezone": "Etc/UTC", "autoBackupEnabled": True, "emailServiceProvider": "ubnt",
              "backupSchedule": {"frequency": "daily", "hour": 1, "localRetention": 3}, "ssh": False, "hasInternet": True,
              "hardware": {"shortname": "made-up", "firmwareVersion": "4.4.4"}, "lcmSettings": {"enabled": False, "brightness": 50},
              "features": {"customSmtpServer": True}, "ustorage": {"disks": [{"slot": 1, "state": "nodisk"}]}, "uptime": 90000,
              "syslog_key": "made-up-syslog-secret"}
    index = ('var x=[{id:"control-plane.console.ntp",kind:"setting",path:"/settings/general",title:"NTP server",body:"Time server of the console"}];')
    return {
        "/api/system": system,
        "/api/apps": {"controllers": [{"name": "network", "version": "9.9.9", "isInstalled": True, "isRunning": True}]},
        "/api/backup/local/list": [{"time": 1700000000000}],
        "/api/notifications/settings": {"mode": "default", "events": {"applicationUpdateFailed": {"visible": True, "emailEnabled": False, "pushEnabled": True}}},
        "/api/system/syslog/settings": {"senderSettings": {"mode": "off", "serverAddress": ""}},
        "/": ("text/html", '<html><script src="/assets/main.js"></script></html>'),
        "/assets/main.js": ("application/javascript", index),
    }


def start():
    host, port, stop, state = standin_console.start(_routes())
    plain = {"UNIFI_CONSOLE_HOST": host, "UNIFI_CONSOLE_PORT": str(port), "UNIFI_CONSOLE_USERNAME": standin_console.USER}
    return plain, {"UNIFI_CONSOLE_PASSWORD": standin_console.PASSWORD}, stop, state


def extra_checks(call, root, state):
    maps = "".join(p.read_text(encoding="utf-8") for p in (root / "local" / "maps").glob("*.json"))
    status = call("console_status")
    preview = call("console_change", path="api/system", data='{"name": "New"}')
    refused = call("console_change", path="api/system", data='{"ssh": true}')
    return [("one sign-in for everything", state["logins"] == 1, state["logins"]),
            ("no password and no secret value in the map", not any(x in maps for x in (standin_console.PASSWORD, "made-up-syslog-secret")), ""),
            ("status is read", "UniFi OS 4.4.4" in status, status),
            ("with changes off: a preview without a token, nothing written", "PREVIEW" in preview and "confirm='" not in preview
             and not any(m in ("PATCH", "PUT") for m, _ in state["calls"]), preview),
            ("SSH is never changed", refused.startswith("REFUSED"), refused),
            ("secrets come back masked", "made-up-syslog-secret" not in call("console_read", path="/api/system"), "")]
