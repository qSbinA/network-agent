"""A Mac over SSH: macOS settings, Docker, Homebrew, launchd.

Start it through connectors/common/launch.py, which fills in the environment:
  MAC_HOST, MAC_PORT, MAC_USERNAME, MAC_PASSWORD
  MAC_ALLOW_WRITE, MAC_ALLOW_DANGEROUS   the change switches, from AGENT_MAY_CHANGE

Turn on Remote Login on the Mac (System Settings > General > Sharing).

  * No PTY, and Homebrew's folders are added to PATH: a command over SSH doesn't load the login profile.
  * sudo gets the password on its standard input, never on the command line, where `ps` would show it.
  * A refused password sets a lock and is never tried again.
"""
import os
import re
import shlex
import socket
import sys
import threading
from pathlib import Path
from typing import Optional

import paramiko
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import home_mcp_common as hmc  # noqa: E402
import option_map  # noqa: E402

HOST = os.environ.get("MAC_HOST", "").strip()
PORT = int(os.environ.get("MAC_PORT", "").strip() or 22)
USER = os.environ.get("MAC_USERNAME", "").strip()
PASSWORD = os.environ.get("MAC_PASSWORD", "")
TIMEOUT = 25.0
WRITE_SWITCH = "MAC_ALLOW_WRITE"
ALLOW_DANGEROUS = hmc.switch_on("MAC_ALLOW_DANGEROUS")
BREW_PATH = "/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/local/sbin"

INSTRUCTIONS = """A Mac over SSH: macOS settings, Docker, Homebrew services, launchd jobs.
Not sure where a setting is: find_option first; refresh_map reads the Mac again.
Reads are free: mac_status, mac_services, mac_logs, mac_read_file (no key or password files).
mac_run: a few commands that only read run at once; everything else gives a preview and a one-time token: check that the
preview is what was asked for, then the same call with confirm='<token>'. confirm=true is always refused. While changes are
switched off, you get the preview only. Don't break Remote Login or Screen Sharing: they are the way in."""

mcp = FastMCP("mac", instructions=INSTRUCTIONS)
_lock = threading.Lock()
_client: Optional[paramiko.SSHClient] = None
_LATCH = hmc.FailClosedLatch("mac")
_SUDO_LATCH = hmc.FailClosedLatch("mac/sudo")  # sudo can refuse what SSH accepts
_SUDO_STARTED = "mac-sudo-started"


class MacError(Exception):
    """A message that the user can act on."""


class SudoRefused(MacError):
    """sudo didn't start the command."""


# ---------- SSH ----------
class _RecordNewKey(paramiko.MissingHostKeyPolicy):
    """First connection: append the key to local/known_hosts and go on."""

    def __init__(self, path: Path):
        self.path = path

    def missing_host_key(self, client, hostname, key):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = "%s %s %s\n" % (hostname, key.get_name(), key.get_base64())
        with open(self.path, "a+", encoding="utf-8", newline="\n") as f:
            f.seek(0)
            text = f.read()
            f.write(("\n" if text and not text.endswith("\n") else "") + line)
        client.get_host_keys().add(hostname, key.get_name(), key)


def _ssh() -> paramiko.SSHClient:
    """Return a connected client, reconnecting if the old one died. Never
    signs in while the sign-in lock is set, and sets it the moment the server
    rejects the password, or breaks off after it was sent. A server that can't
    be reached rejects nothing."""
    global _client
    if not (HOST and USER and PASSWORD):
        raise MacError("NOT CONFIGURED: run setup/connectors.py configure "
                          "mac, then restart Claude Code.")
    if _client is not None:
        t = _client.get_transport()
        if t is not None and t.is_active():
            return _client
        try:
            _client.close()
        except Exception:
            pass
        _client = None
    try:
        _LATCH.check()
    except hmc.GateError as e:
        raise MacError(e.user_message) from e
    known = hmc.data_root() / "local" / "known_hosts"
    c = paramiko.SSHClient()
    try:
        if known.exists():
            c.load_host_keys(str(known))
        c.set_missing_host_key_policy(_RecordNewKey(known))
        c.connect(HOST, port=PORT, username=USER, password=PASSWORD,
                  timeout=10, look_for_keys=False, allow_agent=False)
    except paramiko.BadHostKeyException as e:
        raise MacError(
            f"STOPPED: the host key of {HOST} isn't the one in "
            "local/known_hosts, so no password was sent. After a reinstall "
            "that is expected; otherwise another machine may be answering. If "
            "the user confirms the change, remove the old line for this host "
            "from local/known_hosts and try again.") from e
    except paramiko.AuthenticationException as e:
        c.close()
        _LATCH.record_rejection("SSH sign-in refused")
        raise MacError(
            f"SSH sign-in REJECTED for {USER}@{HOST}. This server won't try "
            f"again until the password is corrected ({hmc.configure_line('mac')}) "
            f"and the lock is cleared ({hmc.unlock_line('mac')}).") from e
    except (paramiko.SSHException, OSError, EOFError) as e:
        transport = c.get_transport()
        sent = transport is not None and transport.auth_handler is not None
        c.close()
        if sent:  # some computers refuse a password by dropping the connection
            _LATCH.record_rejection("the server broke off after the password was sent")
            raise MacError(
                f"SSH sign-in to {USER}@{HOST} UNCLEAR: the server broke off after "
                "the password was sent, which can be a refusal. This server won't "
                "try again until the user has checked the password "
                f"({hmc.configure_line('mac')}) and cleared the lock "
                f"({hmc.unlock_line('mac')}).") from e
        raise MacError(f"Cannot reach {HOST}:{PORT} over SSH ({e}). Is the "
                          "Mac on and in the network, with Remote Login switched on?") from e
    _client = c
    return c


YAML_SECRET = re.compile(r"(?im)^(\s*(?:- )?[\w.-]*(?:password|passwd|secret|token|api_?key|psk|credential|private_?key)[\w.-]*\s*:\s*)(?![\[{|>]?\s*$)(\S.*)$")
HASHES = re.compile(r"\$2[aby]\$\S+|\bsk-[\w-]{16,}|\bgh[pousr]_\w{20,}|(?i:bearer) [\w.~+/-]{16,}")


def _redact(text):
    if PASSWORD:
        text = text.replace(PASSWORD, "********")
    return HASHES.sub("***", YAML_SECRET.sub(r"\1***", hmc.redact(text)))


def _run(cmd: str, timeout: Optional[float] = None, sudo: bool = False) -> tuple[int, str]:
    """Run one command; returns (exit code, merged masked output)."""
    global _client
    cmd = 'export PATH="$PATH:%s" HOMEBREW_NO_AUTO_UPDATE=1; %s' % (BREW_PATH, cmd)
    if sudo:
        try:
            _SUDO_LATCH.check()
        except hmc.GateError as e:
            raise SudoRefused(e.user_message) from e
        # The password goes to sudo's standard input only; the command itself
        # gets an empty one, so it can't read the password. The word on stderr
        # shows that sudo let the command start, in any language.
        full = "sudo -S -p '' /bin/zsh -c " + shlex.quote(
            f"echo {_SUDO_STARTED} >&2\nexec </dev/null\n" + cmd)
    else:
        full = cmd
    limit = timeout or TIMEOUT
    with _lock:
        client = _ssh()
        try:
            stdin, stdout, stderr = client.exec_command(full, timeout=limit)
            if sudo:
                stdin.write(PASSWORD + "\n")
                stdin.flush()
            stdin.channel.shutdown_write()
            out = stdout.read().decode("utf-8", "replace")
            err = stderr.read().decode("utf-8", "replace")
            code = stdout.channel.recv_exit_status()
        except socket.timeout as e:
            raise MacError(f"Command timed out after {limit:.0f}s. "
                              "For a long job, raise the timeout.") from e
        except (paramiko.SSHException, OSError) as e:
            _client = None  # reconnect on the next call
            raise MacError(f"SSH error while running a command: {e}") from e
    if sudo and _SUDO_STARTED in err:
        err = err.replace(_SUDO_STARTED + "\n", "", 1)
    elif sudo:
        answer = _redact(err.strip())[:300] or f"exit code {code}, no message"
        if code != 127:  # 127: there is no sudo, so nothing read the password
            _SUDO_LATCH.record_rejection("sudo said: " + answer)
        raise SudoRefused(
            f"sudo didn't run the command: {answer}. Nothing was changed. sudo isn't tried "
            f"again until the user has corrected this and cleared the lock ({hmc.unlock_line('mac')}); "
            "everything without sudo goes on working.")
    merged = out + (("\n[stderr] " + err.strip()) if err.strip() else "")
    return code, _redact(merged).strip()


def _guard(read, size=9000):
    try:
        return hmc.cap_output(read() or "(no output)", size)
    except MacError as e:
        return str(e)


# ---------- reads ----------
@mcp.tool()
def mac_status() -> str:
    """The Mac at a glance: macOS version, uptime and load, memory, disk, sleep settings, containers that don't run,
    Homebrew services."""
    return _guard(lambda: _run(
        "sw_vers -productName; sw_vers -productVersion; uptime; memory_pressure -Q | tail -1; df -h /System/Volumes/Data | tail -1; "
        "pmset -g | grep -E '^ (sleep|autorestart|displaysleep) '; "
        "if command -v docker >/dev/null; then echo '-- Docker'; docker ps -a --format '{{.Names}}: {{.Status}}'; fi; "
        "if command -v brew >/dev/null; then echo '-- Homebrew services'; brew services list; fi")[1])


SERVICES = {
    "docker": "docker ps -a --format '{{.Names}} | {{.Image}} | {{.Status}} | {{.Ports}}'; echo; docker compose ls -a",
    "brew": "brew services list; echo; brew list --versions",
    "launchd": "launchctl list | grep -v 'com\\.apple\\.'; echo; ls ~/Library/LaunchAgents /Library/LaunchAgents /Library/LaunchDaemons",
    "ports": "lsof -nP -iTCP -sTCP:LISTEN | awk 'NR>1{print $9, $1}' | sort -u",
    "sharing": "launchctl print-disabled system | grep -E 'sshd|screensharing|smbd|AEServer|ftpd'",
}


@mcp.tool()
def mac_services(what: str = "docker") -> str:
    """What runs there. `what`: docker (containers and compose projects), brew, launchd (jobs that aren't Apple's), ports (who
    listens where) or sharing (macOS sharing services: enabled or disabled)."""
    if what not in SERVICES:
        return "ERROR: what must be one of: " + ", ".join(SERVICES)
    return _guard(lambda: _run(SERVICES[what])[1])


@mcp.tool()
def mac_logs(name: str, lines: int = 80) -> str:
    """The last lines of a log. `name`: a container, a launchd label (homebrew.mxcl.nginx), or "system" for
    macOS errors of the last ten minutes."""
    if not re.fullmatch(r"[\w.-]{1,100}", name):
        return "ERROR: name must be a container, a launchd label or system."
    lines = max(1, min(int(lines), 400))

    def read():
        if name == "system":
            return _run("log show --last 10m --style compact --predicate 'messageType == error' | tail -%d" % lines, 60)[1]
        code, _ = _run("docker inspect -f x " + name)
        if code == 0:
            return _run("docker logs --tail %d %s" % (lines, name))[1]
        code, out = _run("for d in ~/Library/LaunchAgents /Library/LaunchAgents /Library/LaunchDaemons; do p=$d/%s.plist; [ -f $p ] || continue; "
                         "for k in StandardOutPath StandardErrorPath; do f=$(plutil -extract $k raw $p) && echo \"== $f\" && tail -%d \"$f\"; done; exit 0; done; exit 3" % (name, lines))
        return out if code != 3 else "ERROR: %s not found: no container and no launchd job has that name. See mac_services." % name
    return _guard(read)


# Files that hold keys, passwords or sign-ins. Checked on the path as given and again on what it really points to.
SECRET_PATH = re.compile(
    r"(?:^|/)(?:\.env[^/]*|[^/]*\.(?:key|pem|p12|pfx|ppk|kdbx?|keychain[^/]*|env)|id_(?:rsa|dsa|ecdsa|ed25519)[^/]*|auth\.json|\.netrc|\.pgpass|\.npmrc"
    r"|\.git-credentials|known_hosts|authorized_keys|master\.passwd|kcpassword|RustDesk[^/]*\.toml|[^/]*(?:secret|passw|pwfile|pskfile|credential|token|cookie)[^/]*)(?:/|$)"
    r"|/(?:\.ssh|\.gnupg|\.aws|\.docker/config\.json|Keychains|pwdb|keys|ssh|pairing|vnc)(?:/|$)", re.I)


@mcp.tool()
def mac_read_file(path: str, max_kb: int = 32) -> str:
    """Read a text file: compose files, config files, launchd plists, mosquitto.conf. Files with keys or passwords are refused,
    and secrets inside other files are masked."""
    def read():
        if SECRET_PATH.search(path) or "\n" in path:
            return "REFUSED: that is a file with keys or passwords."
        want = "~/" + shlex.quote(path[2:]) if path.startswith("~/") else shlex.quote(path)
        code, real = _run("realpath %s" % want)
        if code or not real.startswith("/"):
            return "ERROR: %s not found." % path
        if SECRET_PATH.search(real):
            return "REFUSED: that is a file with keys or passwords."
        quoted = shlex.quote(real)
        return _run("case $(file -b %s) in *'binary property list'*) plutil -convert xml1 -o - %s;; *) head -c %d %s;; esac" % (
            quoted, quoted, max(1, min(int(max_kb), 128)) * 1024, quoted))[1]
    return _guard(read, 128 * 1024)


# ---------- commands ----------
# These only read, with these arguments and no others. No character that a shell treats specially can get in.
FREE = [re.compile(p) for p in (
    r"sw_vers", r"uptime", r"hostname", r"df -h", r"vm_stat", r"fdesetup status", r"csrutil status", r"spctl --status",
    r"pmset -g(?: (?:custom|cap|sched|assertions|live|therm|ps))?",
    r"brew (?:list|leaves|outdated)(?: --(?:versions|cask|formula))?", r"brew services list", r"brew info [\w@.+-]+",
    r"docker (?:ps|images|version|info)(?: -a)?", r"docker (?:network|volume) ls", r"docker compose ls(?: -a)?", r"docker stats --no-stream", r"docker system df",
    r"launchctl list", r"launchctl print-disabled system", r"softwareupdate --(?:history|schedule)",
    r"networksetup -(?:listallnetworkservices|listallhardwareports|listnetworkserviceorder|getcomputername)",
    r"networksetup -(?:getinfo|getdnsservers|getsearchdomains) [\w-]+", r"tmutil destinationinfo",
    r"/usr/libexec/ApplicationFirewall/socketfilterfw --get(?:globalstate|stealthmode|blockall|allowsigned)",
    r"ls(?: -[lahtR]+)?(?: [\w./@~+-]+)?")]

DENY = [
    r"\brm\s+(?:-\w*\s+)*-\w*r\w*\s+[\"']?(?:/|~|\$HOME|/Users(?:/\w+)?|/System\S*|/Applications)/?\*?[\"']?(?:\s|$|;)",
    r"\b(?:shutdown|halt|reboot)\b", r"\bdiskutil\b.*\b(?:erase\w*|partition\w*|delete\w*|zero\w*|secureErase|reformat)\b", r"\bdd\s+[^|]*of=/dev/",
    r"\bnewfs\w*\b", r"\bnvram\b", r"\bbless\b", r"\bcsrutil\s+(?:disable|enable|clear)", r"\bspctl\s+--(?:master|global)-disable",
    r"\bfdesetup\s+(?!status)", r"\bsysadminctl\b", r"\bdscl\b.*-(?:create|delete|passwd|append|change)", r"\bpasswd\b",
    r"\bsecurity\s+(?:dump-keychain|find-\w+-password|export|delete-keychain)", r"systemsetup\s+.*-setremotelogin\s+(?:-f\s+)?off",
    r"launchctl\s+(?:bootout|disable|unload|remove|kill)\b.*(?:sshd|ssh\.plist|screensharing|RustDesk|rvncserver|tailscaled)",
    r"\b(?:killall|pkill)\b.*(?:sshd|launchd|WindowServer|RustDesk)", r"\btmutil\s+(?:delete|removedestination)", r"softwareupdate\b.*(?:\s-\w*R|--restart|-i\b|--install)",
    r":\(\)\s*{\s*:\|:&\s*};:", r">\s*/dev/r?disk"]


def _denied(command):
    plain = hmc._canonicalize_for_denylist(command)
    return next((p for p in DENY if re.search(p, command, re.I) or re.search(p, plain, re.I)), None)


def _names_secret(command):
    """True when a word of the command is a path to a file with keys or passwords."""
    return any(SECRET_PATH.search(w) for w in re.split(r"[\s\"'=;|&<>()]+", command) if "/" in w or w.startswith("."))


_applied = []


@mcp.tool()
def mac_run(command: str, sudo: bool = False, timeout: int = 60, confirm: str = "") -> str:
    """Run a command on the Mac. A few that only read (sw_vers, pmset -g, brew list, docker ps, launchctl list, ls ...) run
    at once. For all others: call without confirm for a preview and a one-time token, check that the preview is what was
    asked for, then the same call with that token. While changes are switched off, you get the preview only."""
    if not isinstance(command, str) or not command.strip():
        return "ERROR: no command."
    command, sudo, timeout = command.strip(), bool(sudo), max(5, min(int(timeout), 570))
    hit = _denied(command)
    if hit and not ALLOW_DANGEROUS:
        return "REFUSED: this could end the machine, its accounts or the way in (pattern %s). It needs MAC_ALLOW_DANGEROUS, or do it at the Mac." % hit
    if _names_secret(command):
        return "REFUSED: the command names a file with keys or passwords."
    if not sudo and any(p.fullmatch(command) for p in FREE):
        return _guard(lambda: _run(command, timeout)[1])

    def apply():
        _applied.append(1)
        code, out = _run(command, timeout, sudo)
        return hmc.cap_output("APPLIED. [exit %d]\n%s" % (code, out), 9000)

    def before():
        code, name = _run("sw_vers -buildVersion")
        if code:
            raise MacError("no answer")
        return "%s, change %d of this server" % (name.strip(), len(_applied))  # so that a token works once
    try:
        return hmc.gated_mutation("mac_run", {"command": command, "sudo": sudo, "timeout": timeout, "confirm": confirm}, before,
                                  lambda b: "%sOn the Mac (macOS build %s)%s, at most %d s without output:\n%s" % (
                                      "WARNING: this can end the machine, its accounts or the way in.\n" if hit else "",
                                      b, ", as administrator (sudo)" if sudo else "", timeout, command), apply, switch=WRITE_SWITCH)
    except MacError as e:
        return str(e)


option_map.attach(mcp, "mac", title="the Mac: macOS settings, Docker, Homebrew, launchd")

if __name__ == "__main__":
    mcp.run()
