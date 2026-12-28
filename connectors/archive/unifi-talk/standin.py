"""A made-up console with UniFi Talk for scripts/selftest_maps.py. Everything listens on this computer; nothing is real."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "common"))
import standin_console  # noqa: E402

CHECKS = {
    "deep": ("how many rings before voicemail answers", "setting.global_voicemail_timeout"),
    "made_up": "quantum flux capacitor warp",
    "appears_after": ("choose the hours of the holiday schedule", "page.settings.call-handling.general.holiday-hours"),
}
API = "/proxy/talk/api/"
JS = "application/javascript"


def _entry(id, title, body, extra=""):
    return '{id:"%s",kind:"setting",path:"%s",%stitle:"%s",body:"%s"},' % (id, id, extra, title, body)


def _routes():
    entries = _entry("talk.settings.call-handling.general.holiday", "Holiday schedule", "Turn on a schedule for days off")
    entries += _entry("talk.settings.call-handling.general.holiday-hours", "Hours of the holiday schedule", "Choose the hours of the holiday schedule",
                      'steps:[{via:"talk.settings.call-handling.general.holiday",action:"select"}],')
    entries += "".join(_entry("talk.settings.system.filler%d" % i, "Filler %d" % i, "Made-up entry number %d" % i) for i in range(70))
    entry = 'var index={numbers:a()=>x};import.e(7);/*%s*/' % ("made-up " * 40)
    return {
        "/api/apps": {"apps": [{"name": "talk", "version": "5.5.5", "ui": {"entrypoint": "main.js"}}]},
        "/app-assets/talk/main.js": (JS, entry),
        "/app-assets/talk/7.js": (JS, "var all=[%s];" % entries),
        API + "info": {"version": "5.5.5"},
        API + "number/list": [],
        API + "setting/config": {"global_voicemail_timeout": 20, "voicemail_enabled": True, "sip_trace": False, "smtp_password": "made-up-smtp-secret"},
        API + "devices": [{"mac": "000000000000", "display_name": "Desk", "user_id": "u1"}],
        API + "users": [],
    }


def start():
    host, port, stop, state = standin_console.start(_routes())
    plain = {"UNIFI_TALK_HOST": host, "UNIFI_TALK_PORT": str(port), "UNIFI_TALK_USERNAME": standin_console.USER}
    return plain, {"UNIFI_TALK_PASSWORD": standin_console.PASSWORD}, stop, state


def extra_checks(call, root, state):
    maps = "".join(p.read_text(encoding="utf-8") for p in (root / "local" / "maps").glob("*.json"))
    return [("one sign-in for the whole map", state["logins"] == 1, state["logins"]),
            ("no password and no secret value in the map", not any(x in maps for x in (standin_console.PASSWORD, "made-up-smtp-secret")), "")]
