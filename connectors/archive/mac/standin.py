"""A stand-in for a Mac, for tests: an SSH server on this computer. The map's scripts are run for real, against made-up
files and programs.

start() -> (plain settings, secrets, stop, state). CHECKS says what scripts/selftest_maps.py asks of the map.
"""
import json
import plistlib
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import ssh_standin  # noqa: E402

PASSWORD = "made-up-Pass-2207"
CHECKS = {"deep": ("start up automatically after a power failure", "pmset.autorestart"),
          "made_up": "quantum toaster brownness level",
          "appears_after": ("topic of an mqtt bridge", "mosquitto.bridge.topic")}

PANE = "/System/Library/ExtensionKit/Extensions/PowerPreferences.appex/Contents/"
FILES = {
    PANE + "Info.plist": plistlib.dumps({"CFBundleIdentifier": "com.apple.example.power", "CFBundleDisplayName": "Energy",
                                         "EXAppExtensionAttributes": {"EXExtensionPointIdentifier": "com.apple.Settings.extension.ui"}}),
    PANE + "Resources/en.lproj/Energy.searchTerms": plistlib.dumps(
        {"sleep": {"localizableStrings": [{"title": "Put hard disks to sleep", "index": "disk, sleep, spin"}]}}),
    "/etc/ssh/sshd_config": "#PermitRootLogin no\n",
    "/opt/homebrew/etc/mosquitto/mosquitto.conf": "listener 1883\npassword_file /made-up-hidden-value\n",
    "/opt/homebrew/etc/mosquitto/mosquitto.conf.example": "# =========================\n# Bridges\n# =========================\n# Name of the bridge\n#connection <name>\n# Topics to share\n#topic <pattern> out\n",
    "/Library/LaunchDaemons/com.example.backup.plist": plistlib.dumps(
        {"Label": "com.example.backup", "StartInterval": 60, "EnvironmentVariables": {"API_TOKEN": "made-up-hidden-value"}}),
}
PROGRAMS = [
    ("man pmset", "SETTINGS\n     autorestart - automatic restart on power loss (value = 0/1)\nGETTING\n"),
    ("pmset -g custom", "AC Power:\n autorestart          0\n"),
    ("tmutil destinationinfo", "No destinations configured."),
    ("networksetup -printcommands", "Usage: networksetup -setdnsservers <networkservice> <dns1>\n"),
    ("brew services list --json", json.dumps([{"name": "mosquitto"}])),
    ("compose ls", json.dumps([{"Name": "home", "ConfigFiles": "/Users/example/home/compose.yml"}])),
    ("config --format json", json.dumps({"services": {"web": {"image": "nginx", "environment": {"SECRET_KEY": "made-up-hidden-value"}}}})),
    ("docker ps -a", "web|nginx\n"),
]


def start():
    state = {}

    def answer(command):
        if "python3 -c " in command:
            words = shlex.split(command)
            return ssh_standin.run_python(words[words.index("-c") + 1], FILES, PROGRAMS)
        if "sw_vers -productVersion; sw_vers -buildVersion" in command:
            return "15.0\n24A335\n"
        if command.endswith("sw_vers -buildVersion"):
            return "24A335\n"
        if command.endswith("command -v docker"):
            return "/usr/local/bin/docker\n"
        if "mosquitto.conf.example" in command:
            return "/opt/homebrew/etc/mosquitto/mosquitto.conf.example\n"
        return 1, ""

    port, stop = ssh_standin.start(PASSWORD, answer, state)
    return ({"MAC_HOST": "127.0.0.1", "MAC_PORT": str(port), "MAC_USERNAME": "admin"}, {"MAC_PASSWORD": PASSWORD}, stop, state)


def extra_checks(call, root, state):
    """The map holds names only, a command is only previewed while changes are off, and one sign-in served it all."""
    made = (root / "local" / "maps" / "mac.json").read_text(encoding="utf-8")
    missing = [w for w in ("launchd.com.example.backup.StartInterval", "compose.home.web.environment.SECRET_KEY", "Put hard disks to sleep") if w not in made]
    before = len(state["commands"])
    preview = call("mac_run", command="killall Finder")
    ran = [c for c in state["commands"][before:] if "killall" in c]
    return [("panes, jobs and compose projects are in the map", not missing, missing),
            ("the map holds no value and no password", "made-up-hidden-value" not in made and PASSWORD not in made, made[:300]),
            ("with changes off a command is previewed only", "PREVIEW" in preview and not ran, preview),
            ("one sign-in, none refused", state["logins"] == 1 and state["refused"] == 0, {k: state[k] for k in ("logins", "refused")})]
