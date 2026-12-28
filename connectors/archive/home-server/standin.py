"""A stand-in for a Linux home server, for tests: an SSH server on this computer. The map's scripts are run for real,
against made-up files and programs.

start() -> (plain settings, secrets, stop, state). CHECKS says what scripts/selftest_maps.py asks of the map.
"""
import base64
import json
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import ssh_standin  # noqa: E402

PASSWORD = "made-up-Pass-6615"
CHECKS = {"deep": ("allow root login over ssh", "ubuntu.sshd.PermitRootLogin"),
          "made_up": "quantum toaster brownness level",
          "appears_after": ("how many queries a client may send, dns rate limit count", "pihole.dns.rateLimit.count")}

FILES = {
    "/etc/ssh/sshd_config": "#Port 22\n#PermitRootLogin no\nPasswordAuthentication yes\n",
    "/etc/systemd/journald.conf": "[Journal]\n#SystemMaxUse=\n",
    "/etc/apt/apt.conf.d/20auto-upgrades": 'APT::Periodic::Unattended-Upgrade "1";\n',
}
TOML = """[dns]
  # Where to ask for the names that are not known here
  upstreams = [ "192.0.2.53" ]
  [dns.rateLimit]
[dns.rateLimit]
  # How many queries a client may send
  count = 1000
[webserver]
  # Password of the web page
  password = "made-up-hidden-value"
"""
PAGE = """<? mg.include('header') ?><div class="settings-level-expert"><div data-configkeys="dns.rateLimit.count"><h3>Rate-limiting</h3>
<input data-key="dns.rateLimit.count"></div></div>"""
DOCS = """<docs><configInfo name="res_pjsip"><configFile name="pjsip.conf"><configObject name="aor">
<configOption name="qualify_frequency"><synopsis>Interval at which to check the contact</synopsis></configOption>
</configObject></configFile></configInfo></docs>"""
# What the script in the Homebridge container would send back
PLUGINS = base64.b64encode(json.dumps([{"p": "homebridge-example", "alias": "Example", "ver": "1.0.0", "set": True, "fields": [
    ["motionTimeout", "Motion timeout", "Seconds that motion stays on", [], "return model.motion === true", "", False]]}]).encode()).decode()
PROGRAMS = [
    ("core-en_US.xml", DOCS),
    ("config show help", "res_pjsip\n"),
    ("module show", "res_pjsip.so   PJSIP   0   Running   core\n"),
    ("ls /usr/lib/asterisk/modules", "res_pjsip.so app_queue.so\n"),
    ("ls /etc/asterisk/*.conf", "/etc/asterisk/queues.conf\n"),
    ("cat /etc/asterisk/queues.conf", "[made-up-person]\nstrategy = ringall ; made-up-hidden-value\n"),
    ("core show help", "core show channels [verbose] -- Display information on channels\n"),
    ("{{json .Mounts}}", json.dumps([{"Source": "/opt/pbx/etc", "Destination": "/etc/asterisk"}])),
    ("docker ps -a", "pihole|pihole/pihole:latest|home\nweb|nginx:1|\nasterisk|example/asterisk|home\nhomebridge|homebridge/homebridge|home\n"),
    ("cat /etc/pihole/pihole.toml", TOML),
    ("ls /var/www/html/admin/settings-*.lp", "/var/www/html/admin/settings-dns.lp\n"),
    ("cat /var/www/html/admin/settings-dns.lp", PAGE),
    ("sidebar.lp", ""),
    ("{{json .Config.Env}}", json.dumps(["TZ=x", "FTLCONF_dns_upstreams=192.0.2.53"])),
    ("pihole --help", "  -g, updateGravity     Retrieve blocklists\n"),
    ("list-unit-files", "ssh.service enabled\n"),
    ("show -p Id,Description", "Id=ssh.service\nDescription=OpenBSD Secure Shell server\n"),
    ("compose ls", json.dumps([{"Name": "home", "ConfigFiles": "/opt/home/compose.yml"}])),
    ("config --format json", json.dumps({"services": {"pihole": {"image": "pihole/pihole", "environment": {"WEBPASSWORD": "made-up-hidden-value"}}}})),
]


def start():
    state = {}

    def answer(command):
        if command.startswith("python3 -c "):
            return ssh_standin.run_python(shlex.split(command)[2], FILES, PROGRAMS)
        if " node -e " in command:
            return PLUGINS + "\n"
        if "os-release" in command:
            return "Example Linux 1.0\n6.1.0-example\n"
        return 1, ""

    port, stop = ssh_standin.start(PASSWORD, answer, state)
    return ({"HOME_SERVER_HOST": "127.0.0.1", "HOME_SERVER_PORT": str(port), "HOME_SERVER_USERNAME": "admin", "HOME_SERVER_DNS": "yes",
             "HOME_SERVER_ASTERISK_CONTAINER": "asterisk"},
            {"HOME_SERVER_PASSWORD": PASSWORD}, stop, state)


def extra_checks(call, root, state):
    """The map holds names only, and every command that made it only reads."""
    made = (root / "local" / "maps" / "home-server.json").read_text(encoding="utf-8")
    changing = [c[:200] for c in state["commands"] if not (c.startswith("python3 -c ") or c.startswith(". /etc/os-release") or " node -e " in c)]
    sources = [w for w in ("asterisk.res_pjsip.aor.qualify_frequency", "asterisk.file.queues.a section.strategy", "homebridge.example.motionTimeout") if w not in made]
    return [("Asterisk and Homebridge are in it, without a user's section names", not sources and "made-up-person" not in made, sources),
            ("the map holds no value and no password", "made-up-hidden-value" not in made and "192.0.2.53" not in made and PASSWORD not in made, made[:300]),
            ("the compose project's settings are in it by name", "compose.pihole.environment.WEBPASSWORD" in made, made[:300]),
            ("only scripts that read were run", not changing, changing),
            ("one sign-in, none refused", state["logins"] == 1 and state["refused"] == 0, state)]
