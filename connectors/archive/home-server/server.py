"""Home server connector: a Linux machine over SSH, with its containers,
services and files. Optional parts cover a DNS server, the server's own notes,
and an Asterisk phone system in a container.

Start it through connectors/common/launch.py, which fills in the environment:
  HOME_SERVER_HOST, HOME_SERVER_PORT, HOME_SERVER_USERNAME, HOME_SERVER_PASSWORD
  HOME_SERVER_SERVICES            web pages to check: "Name=url, Name=url"
  HOME_SERVER_DNS                 "yes" when the server answers DNS
  HOME_SERVER_CONTAINER_IMPACT    "container=what stops; container=what stops"
  HOME_SERVER_DOCS_DIR            folder with notes about the server
  HOME_SERVER_ASTERISK_CONTAINER  switches the phone tools on
  HOME_SERVER_PHONE_TRUNKS        PJSIP endpoints; test calls use the first
  HOME_SERVER_PHONE_TONE_HZ       call-progress tone(s) of the country
  HOME_SERVER_EMERGENCY_NUMBERS   emergency numbers of the country, never called
  HOME_SERVER_SHORT_NUMBERS       short inside numbers that may be called
  HOME_SERVER_ALLOW_WRITE, HOME_SERVER_ALLOW_DANGEROUS
                                  the change switches, from AGENT_MAY_CHANGE

How it works:
  * Commands run without a terminal (PTY), because a PTY mangles output.
  * sudo gets the password on its standard input, never on a command line,
    where other users of the server could see it.
  * The server's host key is kept in local/known_hosts. The first connection
    records it; a key that changed later stops the connection.
"""
import difflib
import math
import os
import re
import shlex
import socket
import struct
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Literal, Optional

import paramiko
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import home_mcp_common as hmc  # noqa: E402
import option_map  # noqa: E402

# ------------------------------------------------------------- configuration


def _env(name: str, default: str = "") -> str:
    return os.environ.get("HOME_SERVER_" + name, "").strip() or default


def _pairs(text: str, separator: str) -> dict:
    """'a=1; b=2' -> {'a': '1', 'b': '2'}; the value may hold more '='."""
    out = {}
    for part in text.split(separator):
        key, sep, value = part.partition("=")
        if sep and key.strip() and value.strip():
            out[key.strip()] = value.strip()
    return out


def _numbers(text: str) -> set:
    return {re.sub(r"[^\d*#]", "", n) for n in re.split(r"[,;\s]+", text)} - {""}


def _tones(text: str) -> tuple:
    found = tuple(float(n) for n in re.findall(r"\d+(?:\.\d+)?", text))
    return found or (425.0,)


HOST = _env("HOST")
PORT = int(_env("PORT", "22"))
USER = _env("USERNAME")
PASSWORD = os.environ.get("HOME_SERVER_PASSWORD", "")
SERVICES = _pairs(_env("SERVICES"), ",")
ANSWERS_DNS = _env("DNS").lower() in ("yes", "true", "1", "on")
IMPACT = _pairs(_env("CONTAINER_IMPACT"), ";")
DOCS_DIR = _env("DOCS_DIR")
ASTERISK = _env("ASTERISK_CONTAINER")
TRUNKS = [t.strip() for t in _env("PHONE_TRUNKS").split(",") if t.strip()]
PHONE_TONES = _tones(_env("PHONE_TONE_HZ"))
EMERGENCY = {"112", "911", "999", "000"} | _numbers(_env("EMERGENCY_NUMBERS"))
SHORT_NUMBERS = _numbers(_env("SHORT_NUMBERS")) - EMERGENCY
TIMEOUT = 20.0
WRITE_SWITCH = "HOME_SERVER_ALLOW_WRITE"
ALLOW_DANGEROUS = hmc.switch_on("HOME_SERVER_ALLOW_DANGEROUS")

INSTRUCTIONS = """Linux home server over SSH. Other devices may depend on it (DNS, phones, smart home), so know what stops before you change it.

Not sure where a setting is: find_option first; refresh_map reads the server again.
Read tools: server_status, server_containers, server_container_logs, server_journal, server_service_health, server_read_file, server_compose, server_top. Some setups also have server_docs, phone_chain_status and server_asterisk (commands such as "core show ..." and "pjsip list ..." only read).

Tools that change something: server_run, server_write_file, server_container_action, server_reboot, server_asterisk with any other command, server_place_test_call. Call one without confirm for a preview and a one-time token, check that the preview is what was asked for, then call it again with the same arguments and confirm='<token>'. confirm=true is always refused. While changes are switched off, you get the preview only.

server_place_test_call and "channel originate" ring a real phone. They refuse emergency numbers and, because those differ per country, every number under seven digits that isn't listed in HOME_SERVER_SHORT_NUMBERS. That check can't know every number: never place a call that could reach an emergency service, by any tool."""

mcp = FastMCP("home-server", instructions=INSTRUCTIONS)

_lock = threading.Lock()
_client: Optional[paramiko.SSHClient] = None
_LATCH = hmc.FailClosedLatch("home-server")
_SUDO_LATCH = hmc.FailClosedLatch("home-server/sudo")  # sudo can refuse what SSH accepts
_SUDO_STARTED = "home-server-sudo-started"


class ServerError(Exception):
    """Raised with a message the user can act on."""


class SudoRefused(ServerError):
    """sudo didn't start the command."""


# Commands that can take the whole machine down or lock everyone out. They are
# checked in the raw text and in a cleaned form (percent-decoded, lower case,
# single spaces). They need HOME_SERVER_ALLOW_DANGEROUS, and the preview warns.
DENY_PATTERNS = [
    r"\brm\s+(-\w*\s+)*-\w*r\w*\s+/(\s|$|\*)",   # rm -rf / or /*
    r"\bmkfs\b", r"\bdd\s+[^|]*of=/dev/",
    r"\b(shutdown|poweroff|halt|reboot)\b", r"\binit\s+[06]\b",
    r"\b(userdel|passwd|chpasswd)\b",
    r"\biptables\s+(-\w+\s+)*-F\b", r"\bufw\s+(disable|reset)\b",
    r"systemctl\s+(stop|disable|mask)\s+(ssh|sshd|docker|NetworkManager)",
    r":\(\)\s*{\s*:\|:&\s*};:",                   # fork bomb
    r">\s*/dev/(sd|nvme|mmcblk)",
]
DENY_SUBSTRINGS = hmc.Denylist(["mkfs", ":(){ :|:&};:", "of=/dev/sd",
                                "of=/dev/nvme", "of=/dev/mmcblk"])


def _deny_match(command: str) -> Optional[str]:
    """Return the pattern the command matches, or None."""
    hit = DENY_SUBSTRINGS.match(command)
    if hit:
        return hit
    canon = hmc._canonicalize_for_denylist(command)
    for pat in DENY_PATTERNS:
        if re.search(pat, command, re.IGNORECASE) or re.search(pat, canon, re.IGNORECASE):
            return pat
    return None


PROTECTED_WRITE_PATHS = ("/boot", "/etc/passwd", "/etc/shadow", "/etc/sudoers",
                         "/etc/fstab", "/etc/systemd")

# Asterisk names a command "<module> <verb> ...". Only these two verbs read. The
# words don't count anywhere else: "confbridge kick list all" is a change.
AST_READ_RE = re.compile(r"[a-z0-9_]+ +(show|list)( [ -~]*)?", re.I)


def _maybe_emergency(number: str) -> bool:
    """True when a number could reach an emergency service. Those numbers differ
    per country and most are short, so every number under seven digits counts
    unless the user listed it. Service codes (*31#...) are taken off first, and
    a longer number counts when it is a known emergency number behind a prefix
    of up to four digits. No such check can be complete."""
    if re.sub(r"[^\d*#]", "", number) in SHORT_NUMBERS:
        return False
    parts = [re.sub(r"\D", "", p) for p in re.split(r"[*#]", number)]
    parts = [p for p in parts if p]
    if not parts:
        return True
    last = parts[-1]
    return len(last) < 7 or any(
        last.endswith(e) and len(last) - len(e) <= 4 for e in EMERGENCY)


def _risky_call(command: str) -> str:
    """The first number in a command that places a call and that could be an
    emergency number, or "". Addresses, waiting times and digits that belong to
    a name are left out."""
    if not re.search(r"originate|\bdial\b", command, re.I):
        return ""
    text = re.sub(r"\b\d{1,3}(\.\d{1,3}){3}(:\d+)?\b", " ", command)
    text = re.sub(r"\bapplication +(wait|echo|playback|milliwatt|musiconhold)\b[^'\";|&\n]*",
                  " ", text, flags=re.I)
    text = re.sub(r"\bdahdi/[gr]?\d+/", "/", text, flags=re.I)
    for number in re.findall(r"(?<![\w.+*#-])w*(\+?[\d*#][\d*#()-]*)(?![\w])", text, re.I):
        if re.search(r"\d", number) and _maybe_emergency(number):
            return number
    return ""


def _call_refusal(number: str) -> str:
    return (f"REFUSED: {number} could be an emergency number, and a test call would tie up "
            "a real emergency line. Every number under seven digits counts, because "
            "emergency numbers differ per country. For an inside number the user can add "
            "it to HOME_SERVER_SHORT_NUMBERS (setup/connectors.py configure home-server).")


# ------------------------------------------------------------------ SSH layer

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
        raise ServerError("NOT CONFIGURED: run setup/connectors.py configure "
                          "home-server, then restart Claude Code.")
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
        raise ServerError(e.user_message) from e
    known = hmc.data_root() / "local" / "known_hosts"
    c = paramiko.SSHClient()
    try:
        if known.exists():
            c.load_host_keys(str(known))
        c.set_missing_host_key_policy(_RecordNewKey(known))
        c.connect(HOST, port=PORT, username=USER, password=PASSWORD,
                  timeout=10, look_for_keys=False, allow_agent=False)
    except paramiko.BadHostKeyException as e:
        raise ServerError(
            f"STOPPED: the host key of {HOST} isn't the one in "
            "local/known_hosts, so no password was sent. After a reinstall "
            "that is expected; otherwise another machine may be answering. If "
            "the user confirms the change, remove the old line for this host "
            "from local/known_hosts and try again.") from e
    except paramiko.AuthenticationException as e:
        c.close()
        _LATCH.record_rejection("SSH sign-in refused")
        raise ServerError(
            f"SSH sign-in REJECTED for {USER}@{HOST}. This server won't try "
            f"again until the password is corrected ({hmc.configure_line('home-server')}) "
            f"and the lock is cleared ({hmc.unlock_line('home-server')}).") from e
    except (paramiko.SSHException, OSError, EOFError) as e:
        transport = c.get_transport()
        sent = transport is not None and transport.auth_handler is not None
        c.close()
        if sent:  # some servers refuse a password by dropping the connection
            _LATCH.record_rejection("the server broke off after the password was sent")
            raise ServerError(
                f"SSH sign-in to {USER}@{HOST} UNCLEAR: the server broke off after "
                "the password was sent, which can be a refusal. This server won't "
                "try again until the user has checked the password "
                f"({hmc.configure_line('home-server')}) and cleared the lock "
                f"({hmc.unlock_line('home-server')}).") from e
        raise ServerError(f"Cannot reach {HOST}:{PORT} over SSH ({e}). Is the "
                          "server on and in the network?") from e
    _client = c
    return c


def _redact(text: str) -> str:
    if PASSWORD:
        text = text.replace(PASSWORD, "********")
    return hmc.redact(text)


def _run(cmd: str, timeout: Optional[float] = None, sudo: bool = False) -> tuple[int, str]:
    """Run one command; returns (exit code, merged masked output)."""
    global _client
    if sudo:
        try:
            _SUDO_LATCH.check()
        except hmc.GateError as e:
            raise SudoRefused(e.user_message) from e
        # The password goes to sudo's standard input only; the command itself
        # gets an empty one, so it can't read the password. The word on stderr
        # shows that sudo let the command start, in any language.
        full = "sudo -S -p '' bash -c " + shlex.quote(
            f"echo {_SUDO_STARTED} >&2\nexec </dev/null\n" + cmd)
    else:
        full = "bash -c " + shlex.quote(cmd)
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
            raise ServerError(f"Command timed out after {limit:.0f}s: {cmd!r}. "
                              "For a long job, raise the timeout.") from e
        except (paramiko.SSHException, OSError) as e:
            _client = None  # reconnect on the next call
            raise ServerError(f"SSH error while running {cmd!r}: {e}") from e
    if sudo and _SUDO_STARTED in err:
        err = err.replace(_SUDO_STARTED + "\n", "", 1)
    elif sudo:
        answer = _redact(err.strip())[:300] or f"exit code {code}, no message"
        if code != 127:  # 127: there is no sudo, so nothing read the password
            _SUDO_LATCH.record_rejection("sudo said: " + answer)
        raise SudoRefused(
            f"sudo didn't run the command: {answer}. Nothing was changed. sudo isn't tried "
            f"again until the user has corrected this and cleared the lock ({hmc.unlock_line('home-server')}); "
            "everything without sudo goes on working.")
    merged = out + (("\n[stderr] " + err.strip()) if err.strip() else "")
    return code, _redact(merged).strip()


def _cap(text: str, max_chars: int = 9000) -> str:
    return hmc.cap_output(text or "", max_chars=max_chars)


def _ast(cli: str, timeout: float = 30) -> tuple[int, str]:
    """Run an Asterisk command inside its container."""
    return _run(f"docker exec {shlex.quote(ASTERISK)} asterisk -rx {shlex.quote(cli)} 2>&1",
                timeout=timeout)


def _container_state(name: str) -> str:
    """'running', 'exited', 'NOT FOUND'...: not the text with the uptime,
    which changes between preview and confirm."""
    code, out = _run(f"docker inspect -f '{{{{.State.Status}}}}' "
                     f"{shlex.quote(name)} 2>&1", timeout=15)
    return "NOT FOUND" if code != 0 else out.strip() or "unknown"


# --------------------------------------------- what a call recording sounds like

def _goertzel_power(frame, sr: int, freq: float) -> float:
    """Squared magnitude of the DFT bin nearest `freq` (Goertzel)."""
    n = len(frame)
    if n == 0:
        return 0.0
    k = int(0.5 + n * freq / sr)
    w = 2.0 * math.pi * k / n
    coeff = 2.0 * math.cos(w)
    s1 = s2 = 0.0
    for x in frame:
        s0 = x + coeff * s1 - s2
        s2 = s1
        s1 = s0
    return s1 * s1 + s2 * s2 - coeff * s1 * s2


def classify_call_audio(path: str) -> dict:
    """Guess how a call ended from its recording (standard library only).

    Busy or congestion is a tone with short bursts and short gaps; ringback is
    a tone with long gaps; an answered call is speech. The tone's frequency
    differs per country, so it is a setting (HOME_SERVER_PHONE_TONE_HZ).
    Returns {"classification": ringback|busy/congestion|continuous-tone|
    speech|silence|unknown, "detail": "..."}.
    """
    try:
        with wave.open(path, "rb") as w:
            sr = w.getframerate()
            nch = w.getnchannels()
            sw = w.getsampwidth()
            raw = w.readframes(w.getnframes())
    except (OSError, wave.Error) as e:
        return {"classification": "unknown", "detail": f"cannot read wav: {e}"}
    if sw == 2:
        samples = struct.unpack("<%dh" % (len(raw) // 2), raw)
    elif sw == 1:
        samples = tuple((b - 128) * 256 for b in raw)
    else:
        return {"classification": "unknown",
                "detail": f"unsupported sample width {sw}"}
    if nch > 1:
        samples = samples[::nch]
    if not samples or not sr:
        return {"classification": "silence", "detail": "empty recording"}
    dur = len(samples) / sr

    fn = max(1, int(sr * 0.05))            # 50 ms frames
    frames = [samples[i:i + fn] for i in range(0, len(samples) - fn + 1, fn)]
    if not frames:
        frames = [samples]
    rms = [math.sqrt(sum(x * x for x in f) / len(f)) for f in frames]
    peak = max(rms)
    if peak < 100:
        return {"classification": "silence",
                "detail": f"duration {dur:.1f}s, no audio above noise floor"}
    thresh = max(200.0, peak * 0.15)
    active = [r > thresh for r in rms]
    active_frac = sum(active) / len(active)

    # tone purity on active frames (1.0 for a pure tone at the set frequencies)
    purities = []
    for f, a in zip(frames, active):
        if not a:
            continue
        energy = sum(x * x for x in f)
        if energy <= 0:
            continue
        p = sum(2.0 * _goertzel_power(f, sr, hz) / (len(f) * energy)
                for hz in PHONE_TONES)
        purities.append(min(p, 1.5))
    tonal_frac = (sum(1 for p in purities if p > 0.5) / len(purities)) if purities else 0.0
    avg_purity = (sum(purities) / len(purities)) if purities else 0.0

    # cadence: run lengths of on/off segments (seconds)
    runs = []          # (is_on, length_frames)
    for a in active:
        if runs and runs[-1][0] == a:
            runs[-1][1] += 1
        else:
            runs.append([a, 1])
    frame_s = fn / sr
    on_runs = [r[1] * frame_s for r in runs if r[0]]
    off_runs = [r[1] * frame_s for r in runs[1:-1] if not r[0]]  # interior gaps
    mean_on = sum(on_runs) / len(on_runs) if on_runs else 0.0
    mean_off = sum(off_runs) / len(off_runs) if off_runs else 0.0

    detail = (f"duration {dur:.1f}s, active {active_frac:.0%}, tone purity "
              f"{avg_purity:.2f} (tonal {tonal_frac:.0%}), cadence on/off "
              f"~{mean_on:.2f}s/{mean_off:.2f}s")
    if tonal_frac > 0.6:
        if not off_runs or active_frac > 0.9:
            cls = "continuous-tone"     # dial tone / howler / intercept carrier
        elif mean_on <= 0.85 and mean_off <= 0.85:
            cls = "busy/congestion"     # short bursts, short gaps
        else:
            cls = "ringback"            # long tone bursts with long gaps
    elif active_frac > 0.10:
        cls = "speech"                  # broadband, non-tonal: call answered
    else:
        cls = "silence"
    return {"classification": cls, "detail": detail}


# ------------------------------------------------------------- read-only tools

_UP_RE = re.compile(r"\bUp (\d+) (day|week|month|year)s?\b")
_UNIT_S = {"day": 86400, "week": 604800, "month": 2592000, "year": 31536000}


def _true_uptime(out: str) -> str:
    """Take out the UPTIME_S line, and correct every container that Docker calls
    up for longer than the server itself. A computer without a battery for its
    clock starts in 1970, and Docker then counts from there ("Up 57 years")."""
    m = re.search(r"^UPTIME_S=(\d+)\n?", out, re.M)
    if not m:
        return re.sub(r"^UPTIME_S=.*\n?", "", out, flags=re.M)
    up = int(m.group(1))
    span = f"{up // 86400} days" if up >= 172800 else f"{up // 3600} hours"

    def fix(c):
        if int(c.group(1)) * _UNIT_S[c.group(2)] <= up + 86400:
            return c.group(0)
        return (f"Up for at most {span}, as long as the server (Docker says '{c.group(0)}': "
                "the server's clock was wrong when it started)")
    return _UP_RE.sub(fix, out[:m.start()] + out[m.end():])


@mcp.tool(annotations={"title": "Server Status", "readOnlyHint": True})
def server_status() -> str:
    """Health at a glance: uptime, load, memory, temperature, disk, failed
    services and the containers. Use this first for "is the server OK?"."""
    _, out = _run(
        "echo UPTIME_S=$(cut -d. -f1 /proc/uptime 2>/dev/null); "
        "hostname; uptime -p; echo LOAD=$(cut -d' ' -f1-3 /proc/loadavg); "
        "free -h 2>/dev/null | head -3; "
        "for z in /sys/class/thermal/thermal_zone*; do "
        "  t=$(cat $z/temp 2>/dev/null) && [ -n \"$t\" ] && "
        "  echo \"TEMP $(cat $z/type 2>/dev/null)=$((t / 1000))C\"; done; "
        "command -v tegrastats >/dev/null && timeout 4 tegrastats --interval 1000 | head -1; "
        "df -h / | tail -1; "
        "echo FAILED_UNITS=$(systemctl --failed --no-legend 2>/dev/null | wc -l); "
        "systemctl --failed --no-legend 2>/dev/null | head -5; "
        "command -v docker >/dev/null && docker ps --format '{{.Names}}: {{.Status}}'; true",
        timeout=25)
    return _cap(_true_uptime(out))


@mcp.tool(annotations={"title": "Containers", "readOnlyHint": True})
def server_containers() -> str:
    """Every Docker container with image, status, ports, restart policy and
    network mode."""
    _, out = _run(
        "echo UPTIME_S=$(cut -d. -f1 /proc/uptime 2>/dev/null); "
        "docker ps -a --format '{{.Names}}|{{.Image}}|{{.Status}}|{{.Ports}}'; echo ---; "
        "for c in $(docker ps -a --format '{{.Names}}'); do "
        "echo \"$c: restart=$(docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' $c) "
        "net=$(docker inspect -f '{{.HostConfig.NetworkMode}}' $c)\"; done",
        timeout=30)
    return _cap(_true_uptime(out))


@mcp.tool(annotations={"title": "Container Logs", "readOnlyHint": True})
def server_container_logs(name: str, lines: int = 80, since: str = "") -> str:
    """The end of a container's log. `since` takes Docker's forms, such as "1h"
    or a date with a time."""
    lines = max(1, min(int(lines), 400))
    since_arg = f"--since {shlex.quote(since)} " if since else ""
    _, out = _run(f"docker logs {since_arg}--tail {lines} {shlex.quote(name)} 2>&1",
                  timeout=30)
    return _cap(out if out else f"(no output: container {name!r} has no recent logs)")


@mcp.tool(annotations={"title": "System Journal", "readOnlyHint": True})
def server_journal(unit: str = "", lines: int = 50, grep: str = "") -> str:
    """The end of the systemd journal, for one unit or filtered by a regular
    expression (upper and lower case are the same)."""
    lines = max(1, min(int(lines), 300))
    cmd = "journalctl --no-pager"
    if unit:
        cmd += f" -u {shlex.quote(unit)}"
    if grep:
        cmd += f" -n 5000 | grep -aiE -- {shlex.quote(grep)} | tail -{lines}"
    else:
        cmd += f" -n {lines}"
    _, out = _run(cmd, timeout=25)
    return _cap(out if out else "(no matching journal lines)")


@mcp.tool(annotations={"title": "Service Health", "readOnlyHint": True})
def server_service_health() -> str:
    """Check the services in the configuration from the server itself: each web
    page's answer, DNS if the server provides it, and the phone system if it
    has one. Without configured services it lists the listening ports."""
    parts = []
    for name, url in SERVICES.items():
        parts.append(
            f"c=$(curl -sk -o /dev/null -w '%{{http_code}}' -m 4 {shlex.quote(url)}); "
            f"echo {shlex.quote(name)}\" -> HTTP $c\"")
    if ANSWERS_DNS:
        parts.append(
            "r=$( (dig +short +time=2 example.com @127.0.0.1 2>/dev/null || "
            "nslookup -timeout=2 example.com 127.0.0.1 2>/dev/null | tail -2) | head -2 ); "
            "echo \"DNS -> ${r:-NO ANSWER (DNS is down, or dig and nslookup are missing)}\"")
    if ASTERISK:
        box = shlex.quote(ASTERISK)
        parts.append(
            f"echo '--- Asterisk ---'; docker exec {box} asterisk -rx 'core show uptime' 2>&1 | head -2; "
            f"docker exec {box} asterisk -rx 'pjsip show contacts' 2>&1 | grep -E 'Contact:|Objects'")
    if not SERVICES:
        parts.append("echo '--- listening ports ---'; ss -tuln 2>/dev/null | head -60")
    _, out = _run("\n".join(parts), timeout=45)
    return _cap(out)


@mcp.tool(annotations={"title": "Read File", "readOnlyHint": True})
def server_read_file(path: str, max_kb: int = 48) -> str:
    """Read a file on the server, such as a configuration or compose file.
    Values under a name such as password, secret or token are masked. A
    password under another name isn't recognized, so don't read files that are
    known to hold one."""
    max_kb = max(1, min(int(max_kb), 256))
    code, out = _run(f"head -c {max_kb * 1024} -- {shlex.quote(path)}", timeout=20)
    if code != 0:
        return f"Error reading {path}: {out}"
    return _cap(out, max_chars=max_kb * 1024)


def server_docs(name: str = "") -> str:
    """Read the notes kept on the server. Without a name it lists them; with
    one, such as "docker", it shows that note."""
    base = DOCS_DIR
    if base == "~" or base.startswith("~/"):
        _, home = _run("printf %s \"$HOME\"")
        base = home.strip() + base[1:]
    if not name:
        _, out = _run(f"ls -la -- {shlex.quote(base)} 2>&1")
        return _cap(out)
    fname = name if name.endswith(".md") else name + ".md"
    if ".." in fname.split("/"):
        return "Error: name a note inside the notes folder."
    code, out = _run(f"cat -- {shlex.quote(base + '/' + fname)}", timeout=15)
    if code != 0:
        return f"No note {fname!r} in {base}. Call without a name to list them."
    return _cap(out, max_chars=16000)


if DOCS_DIR:
    mcp.tool(annotations={"title": "Server Notes", "readOnlyHint": True})(server_docs)


@mcp.tool(annotations={"title": "Compose Projects", "readOnlyHint": True})
def server_compose() -> str:
    """Docker compose projects with their state and configuration files."""
    _, out = _run("docker compose ls -a 2>&1", timeout=20)
    return _cap(out)


@mcp.tool(annotations={"title": "Top Processes", "readOnlyHint": True})
def server_top(n: int = 12) -> str:
    """The busiest processes by CPU and by memory."""
    n = max(3, min(int(n), 40))
    _, out = _run(f"echo '== by CPU =='; ps aux --sort=-%cpu | head -{n + 1}; "
                  f"echo; echo '== by MEM =='; ps aux --sort=-%mem | head -{n + 1}",
                  timeout=20)
    return _cap(out)


def _trunk_contacts(contacts: str) -> dict:
    """{trunk: contact line or ''} from 'pjsip show contacts'."""
    found = {}
    for trunk in TRUNKS:
        found[trunk] = ""
        for line in contacts.splitlines():
            if "Contact" in line and re.search(r"(^|\s)%s/" % re.escape(trunk), line):
                found[trunk] = re.sub(r"\s+", " ", line.strip())
                break
    return found


def phone_chain_status() -> str:
    """Follow the phone chain on this server: the Asterisk container, each
    trunk's registration, and recent errors, with a verdict. It can't see the
    phone company's side."""
    state = _container_state(ASTERISK)
    lines = [f"Asterisk container '{ASTERISK}': {state}"]
    if state != "running":
        return "\n".join(lines + ["VERDICT: broken here: Asterisk isn't running"])
    _, contacts = _ast("pjsip show contacts")
    trunks = _trunk_contacts(contacts)
    for trunk, line in trunks.items():
        lines.append(f"Trunk {trunk}: {line or 'NOT REGISTERED'}")
    _, errors = _run(f"docker logs --tail 300 {shlex.quote(ASTERISK)} 2>&1 | "
                     "grep -aiE 'error|unable|fail' | tail -6")
    lines.append("Recent errors:\n" + errors if errors else
                 "Recent errors: none in the last 300 log lines")
    missing = [t for t, line in trunks.items() if not line]
    if missing:
        verdict = "broken here: no contact for " + ", ".join(missing)
    elif not trunks:
        verdict = "Asterisk runs; no trunks are configured to check (HOME_SERVER_PHONE_TRUNKS)"
    else:
        verdict = "this server's part is OK"
    return _cap("\n".join(lines + ["VERDICT: " + verdict]))


# ------------------------------------------------- tools that change something

def server_asterisk(cli: str, confirm: str = "") -> str:
    """Run an Asterisk command in its container. A command whose second word is
    "show" or "list" only reads and runs at once, such as "pjsip show contacts"
    or "core show channels". Every other command CHANGES the phone system: call without
    confirm for a preview and a token, then again with the same command and
    confirm='<token>'. "channel originate" rings a real phone."""
    cli = cli.strip()
    if AST_READ_RE.fullmatch(cli):
        _, out = _ast(cli)
        return _cap(out if out else "(no output)")
    if re.search(r"[^ -~]", cli):
        return "Error: give one command on one line, in plain characters."
    calls = "originate" in cli.lower()
    number = _risky_call(cli)
    if number:
        return _call_refusal(number)
    impact = ("places a REAL phone call" if calls else
              "changes the running phone system")

    def render(before):
        return (f"Asterisk command: {cli!r}\n"
                f"This command {impact}.\n"
                f"Container {ASTERISK} now: {before}")

    def apply():
        _, out = _ast(cli)
        return _cap(out if out else "(no output)")

    return hmc.gated_mutation(
        "server_asterisk", {"cli": cli, "confirm": confirm},
        read_before_state=lambda: _container_state(ASTERISK),
        preview_render=render, apply=apply, switch=WRITE_SWITCH,
        tier="critical" if calls else "high")


@mcp.tool(annotations={"title": "Container Action", "readOnlyHint": False,
                       "destructiveHint": True})
def server_container_action(name: str,
                            action: Literal["restart", "stop", "start"],
                            confirm: str = "") -> str:
    """Restart, stop or start a Docker container. CHANGES the server: call
    without confirm for a preview (with what depends on the container, when
    that is configured) and a token, then again with confirm='<token>'."""
    def render(before):
        impact = IMPACT.get(name, "not recorded; find out what depends on it first")
        return (f"Would run: docker {action} {name}\n"
                f"Current state: {before}\n"
                f"What stops: {impact}")

    def apply():
        q = shlex.quote(name)
        code, out = _run(f"docker {action} {q} && sleep 3 && "
                         f"docker inspect -f '{{{{.State.Status}}}}, started "
                         f"{{{{.State.StartedAt}}}}' {q}", timeout=90)
        ok = "OK" if code == 0 else f"FAILED (exit {code})"
        return f"{ok}: docker {action} {name}\nState after: {_cap(out, 2000)}"

    return hmc.gated_mutation(
        "server_container_action",
        {"name": name, "action": action, "confirm": confirm},
        read_before_state=lambda: _container_state(name),
        preview_render=render, apply=apply, switch=WRITE_SWITCH,
        tier="critical" if name in IMPACT else "high")


@mcp.tool(annotations={"title": "Run Command", "readOnlyHint": False,
                       "destructiveHint": True})
def server_run(command: str, sudo: bool = False, timeout: int = 60,
               confirm: str = "") -> str:
    """Run any shell command on the server. Counts as a CHANGE whatever the
    command is: call without confirm for a preview and a token, then again with
    the same arguments and confirm='<token>'. The preview warns when a command
    can take the whole server down. Use the read tools for status, logs, the
    journal and files, and server_reboot for a restart."""
    number = _risky_call(command) if "originate" in command.lower() else ""
    if number:
        return _call_refusal(number)
    hit = _deny_match(command)
    if hit and not ALLOW_DANGEROUS:
        return (f"REFUSED: {command!r} can take the whole server down or lock "
                f"it (pattern: {hit}). " + hmc.CHANGES_OFF)
    sudo = bool(sudo)
    timeout = max(5, min(int(timeout), 570))

    def render(before):
        warning = ("WARNING: this command can take the whole server down or "
                   "lock everyone out.\n" if hit else "")
        return (f"{warning}Would run on {before}:\n"
                f"  host: {USER}@{HOST}\n"
                f"  sudo: {sudo}\n"
                f"  timeout: {timeout}s\n"
                f"  command: {command}")

    def apply():
        code, out = _run(command, timeout=timeout, sudo=sudo)
        return _cap(f"[exit {code}]\n{out}")

    def before_state():
        _, host = _run("hostname", timeout=15)
        return host.strip() or f"{USER}@{HOST}"

    return hmc.gated_mutation(
        "server_run",
        {"command": command, "sudo": sudo, "timeout": timeout, "confirm": confirm},
        read_before_state=before_state, preview_render=render, apply=apply,
        tier="high", switch=WRITE_SWITCH)


@mcp.tool(annotations={"title": "Write File", "readOnlyHint": False,
                       "destructiveHint": True})
def server_write_file(path: str, content: str, confirm: str = "") -> str:
    """Write a file on the server. CHANGES the server: call without confirm for
    a diff of the current and the new content and a token, then again with the
    same arguments and confirm='<token>'. If the file changes in between, the
    token is refused. The old file is not kept, so copy it first when it
    matters. The preview warns for system files, and says so when it shows only
    the start of a long diff."""
    protected = next((p for p in PROTECTED_WRITE_PATHS if path.startswith(p)), None)
    if protected and not ALLOW_DANGEROUS:
        return f"REFUSED: {path} is a system file ({protected}). " + hmc.CHANGES_OFF
    if "\x00" in path or not path.startswith(("/", "~/")):
        return "Error: give a full path, starting with / or ~/"
    if path.startswith("~/"):
        _, home = _run("printf %s \"$HOME\"", timeout=10)
        path = home.strip() + path[1:]
    q = shlex.quote(path)

    def before_state():
        _, out = _run(
            f"if [ -e {q} ]; then sha256sum -- {q} | cut -d' ' -f1; "
            f"else echo MISSING; fi; echo '--HEAD--'; head -c 16384 -- {q} 2>/dev/null",
            timeout=20)
        sha, _, start = out.partition("--HEAD--")
        return {"sha256": sha.strip(), "head": start.lstrip("\n")}

    def render(before):
        exists = before["sha256"] != "MISSING"
        diff = "\n".join(difflib.unified_diff(
            before["head"].splitlines(), content.splitlines(),
            fromfile=path + (" (now, first 16 KB)" if exists else " (does not exist)"),
            tofile=path + " (new)", lineterm="", n=3))
        if len(diff) > 12000:
            shown = diff[:12000]
            hidden = diff.count("\n") - shown.count("\n")
            diff = (shown + f"\n[{hidden} more changed lines aren't shown. The "
                    "token applies the complete new content.]")
        warning = "WARNING: this is a system file.\n" if protected else ""
        kind = ("REPLACES the file, sha256 " + before["sha256"][:12]) if exists else "NEW file"
        return (f"{warning}Write {len(content.encode())} bytes to {path} ({kind})\n"
                + (_redact(diff) or "(no difference in the first 16 KB)"))

    def apply():
        with _lock:
            sftp = _ssh().open_sftp()
            try:
                with sftp.open(path, "w") as f:
                    f.write(content)
            except IOError as e:
                return f"Error: writing {path} failed: {e}"
            finally:
                sftp.close()
        _, size = _run(f"stat -c '%s bytes' -- {q}", timeout=15)
        return f"WRITTEN: {path} ({size})."

    return hmc.gated_mutation(
        "server_write_file", {"path": path, "content": content, "confirm": confirm},
        read_before_state=before_state, preview_render=render, apply=apply,
        tier="high", switch=WRITE_SWITCH)


@mcp.tool(annotations={"title": "Restart Server", "readOnlyHint": False,
                       "destructiveHint": True})
def server_reboot(confirm: str = "") -> str:
    """Restart the whole server. Everything on it stops for a few minutes, for
    every device that depends on it. CHANGES a live system: call without
    confirm for a preview and a token, then with confirm='<token>'. Restarting
    one container is usually enough."""
    def render(before):
        stops = [f"  {name}: {what}" for name, what in IMPACT.items()]
        if ANSWERS_DNS:
            stops.insert(0, "  DNS: names stop resolving for the devices that use this server")
        if ASTERISK:
            stops.append("  phones: calls through this server stop")
        return ("RESTART OF THE WHOLE SERVER, down for about 1-3 minutes.\n"
                + ("What stops:\n" + "\n".join(stops) + "\n" if stops else
                   "What depends on it isn't recorded; find out first.\n")
                + "Containers come back only if their restart policy says so "
                "(server_containers shows it).\n"
                + f"Up since: {before}")

    def apply():
        try:
            _run("sleep 1 && reboot", timeout=10, sudo=True)
        except SudoRefused as e:
            return f"NOT RESTARTED. {e}"
        except ServerError:
            pass  # the connection drops as the server goes down
        return ("Restart sent. Check server_status in about 90 seconds; an "
                "uptime that starts again proves it.")

    def before_state():
        _, up = _run("uptime -s", timeout=15)  # start time: the same until a restart
        return up.strip()

    return hmc.gated_mutation(
        "server_reboot", {"confirm": confirm}, read_before_state=before_state,
        preview_render=render, apply=apply, tier="critical", switch=WRITE_SWITCH)


def server_place_test_call(number: str, seconds: int = 20, record: bool = True,
                           transcribe: bool = False, confirm: str = "") -> str:
    """Place ONE test call to a real number through the first trunk, record it
    and say how it ended (ringing, busy, speech). A REAL PHONE RINGS, and the
    call may cost money. Emergency numbers are refused, and so is every number
    under seven digits that isn't in HOME_SERVER_SHORT_NUMBERS. Call without confirm for a preview and a token, then
    again with the same arguments and confirm='<token>'.

    It adds a temporary dialplan context, places the call, waits for the end,
    fetches the recording to network/health/test-calls/ and removes the
    context. transcribe uses faster-whisper on the server if it is installed.
    An "answered" call alone proves nothing: many adapters answer by
    themselves, so go by the recording."""
    number = str(number).strip()
    if not re.fullmatch(r"\+?[0-9*#]{3,16}", number):
        return "ERROR: a number has 3-16 digits, with + * # allowed."
    if _maybe_emergency(number):
        return _call_refusal(number)
    if not TRUNKS:
        return "NOT CONFIGURED: set HOME_SERVER_PHONE_TRUNKS (setup/connectors.py configure home-server)."
    seconds = max(5, min(int(seconds), 60))
    record, transcribe = bool(record), bool(transcribe)
    trunk = TRUNKS[0]
    box = shlex.quote(ASTERISK)
    dest_dir = hmc.data_root() / "network" / "health" / "test-calls"

    def before_state():
        state = _container_state(ASTERISK)
        contacts = _ast("pjsip show contacts")[1] if state == "running" else ""
        return {"asterisk": state,
                "trunks": {t: bool(c) for t, c in _trunk_contacts(contacts).items()}}

    def render(before):
        trunks = ", ".join(f"{t}={'registered' if ok else 'NOT registered'}"
                           for t, ok in before["trunks"].items())
        return ("A REAL PHONE CALL:\n"
                f"  dial: {number} through trunk {trunk}\n"
                "  that phone WILL RING, and a person may answer\n"
                f"  longest: {seconds}s, then it hangs up\n"
                f"  recording: {dest_dir if record else 'off'}\n"
                f"  transcript: {'on the server' if transcribe else 'off'}\n"
                f"  now: asterisk={before['asterisk']}, {trunks}")

    def apply():
        ts = time.strftime("%Y%m%d-%H%M%S")
        ctx = "testcall" + ts[-6:]
        wav = f"/tmp/testcall_{ts}.wav"  # same path in the container and on the server
        report = [f"TEST CALL: {number} through {trunk}, at most {seconds}s"]
        steps = ["Answer,"] + ([f"MixMonitor,{wav}"] if record else []) \
            + [f"Wait,{seconds}", "Hangup,"]
        for prio, step in enumerate(steps, 1):
            command = f"dialplan add extension s,{prio},{step} into {ctx}"
            code, out = _ast(command)
            if code != 0 or "Unable" in out or "invalid" in out.lower():
                _ast(f"dialplan remove context {ctx}")
                return f"STOPPED before dialing: {command!r} failed: {out}"
        _, out = _ast(f"channel originate PJSIP/{number}@{trunk} extension s@{ctx}")
        if "Unable" in out or "failed" in out.lower():
            _ast(f"dialplan remove context {ctx}")
            return f"The call could not be placed: {out}"
        deadline = time.time() + seconds + 30
        time.sleep(4)
        while time.time() < deadline:
            _, channels = _ast("core show channels count", timeout=20)
            if re.search(r"(^|\s)0 active channels", channels):
                break
            time.sleep(3)
        if record:
            report += _fetch_recording(box, wav, dest_dir / f"{ts}.wav", transcribe)
        _ast(f"dialplan remove context {ctx}")
        _run(f"docker exec {box} rm -f {wav} 2>/dev/null; rm -f {wav}", timeout=15)
        report.append("Temporary context and recording removed from the server. "
                      "Go by the recording, not by \"answered\".")
        return _cap("\n".join(report))

    return hmc.gated_mutation(
        "server_place_test_call",
        {"number": number, "seconds": seconds, "record": record,
         "transcribe": transcribe, "confirm": confirm},
        read_before_state=before_state, preview_render=render, apply=apply,
        tier="critical", switch=WRITE_SWITCH)


def _fetch_recording(box: str, wav: str, local: Path, transcribe: bool) -> list:
    """Copy the recording here, classify it, and transcribe it if asked."""
    code, out = _run(f"docker cp {box}:{wav} {wav} && stat -c '%s' {wav}", timeout=30)
    if code != 0:
        return [f"The recording could not be fetched: {out}"]
    report = []
    try:
        local.parent.mkdir(parents=True, exist_ok=True)
        with _lock:
            sftp = _ssh().open_sftp()
            try:
                sftp.get(wav, str(local))
            finally:
                sftp.close()
        result = classify_call_audio(str(local))
        report.append(f"Recording: {local} ({local.stat().st_size} bytes)")
        report.append(f"Sounds like: {result['classification']} ({result['detail']})")
    except Exception as e:
        report.append(f"The recording could not be read: {type(e).__name__}: {e}")
    if transcribe:
        script = ("import sys\n"
                  "try:\n"
                  "    from faster_whisper import WhisperModel\n"
                  "except Exception:\n"
                  "    print('(faster-whisper is not installed on the server)'); sys.exit(0)\n"
                  "m = WhisperModel('small', device='cpu', compute_type='int8')\n"
                  "segments, _ = m.transcribe(%r)\n"
                  "print(' '.join(s.text.strip() for s in segments))\n" % wav)
        try:
            _, text = _run("python3 -c " + shlex.quote(script), timeout=300)
        except ServerError as e:
            text = f"(no transcript: {e})"
        report.append("Transcript: " + (text.strip()[:400] or "(empty)"))
    return report


if ASTERISK:
    mcp.tool(annotations={"title": "Phone Chain Status", "readOnlyHint": True})(phone_chain_status)
    mcp.tool(annotations={"title": "Asterisk Command", "readOnlyHint": False})(server_asterisk)
    mcp.tool(annotations={"title": "Place Test Call (rings a real phone)",
                          "readOnlyHint": False, "destructiveHint": True})(server_place_test_call)


option_map.attach(mcp, "home-server", title="home server")

if __name__ == "__main__":
    mcp.run()
