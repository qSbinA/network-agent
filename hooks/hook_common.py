"""hook_common.py - what the hooks share.

The hooks only watch: they add context, log changes and warn. None of them asks, blocks or
returns a decision, and one that fails or can't start stops nothing.

How they start (.claude/settings.json): one command that works in every shell Claude Code
uses for hooks. In sh and Git Bash the second line runs; in PowerShell, which Claude Code
uses on Windows without Git Bash, that line is a comment and the third one runs. Each tries
python, python3 and py in turn. So nothing but Python has to be installed.

Which tools change things, and which changes are on the never-list, is decided here, by
name and arguments. It is a good guess for a log, not a guarantee.

Python's standard library only.
"""

import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

ROOT = os.environ.get("HOME_AGENT_REPO") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import registry  # noqa: E402

LOGS = os.path.join(ROOT, "local", "logs")
MUTATIONS = os.path.join(LOGS, "mutations.jsonl")
HOOK_WARNINGS = os.path.join(LOGS, "hook_warnings.log")


# ---------- in and out ----------
def read_event():
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
        return event if isinstance(event, dict) else {}
    except ValueError:
        return {}


def ascii_safe(text):
    """Plain ASCII, so no console code page can garble or refuse it."""
    for bad, good in {"\u2014": "-", "\u2013": "-", "\u2192": "->", "\u2018": "'", "\u2019": "'", "\u201c": '"',
                      "\u201d": '"', "\u2026": "...", "\u00b7": "*", "\u2022": "*", "\u00a0": " "}.items():
        text = str(text).replace(bad, good)
    return text.encode("ascii", "replace").decode("ascii")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log_change(row):
    os.makedirs(LOGS, exist_ok=True)
    with open(MUTATIONS, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(row, separators=(",", ":"), default=str) + "\n")


def log_warning(line):
    try:
        os.makedirs(LOGS, exist_ok=True)
        with open(HOOK_WARNINGS, "a", encoding="utf-8", newline="\n") as f:
            f.write("%s %s\n" % (now(), ascii_safe(line)))
    except OSError:
        pass


def warn_agent(event_name, warnings):
    """Hands the agent a warning next to the tool's result. It carries no decision: the call goes on."""
    text = "NEVER-LIST WARNING (nothing was stopped): " + " ".join(warnings) + \
           " Weigh it against .claude/rules/safety.md, section 4, and tell the user what you did."
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": text}}))


# ---------- what was called ----------
def split_tool(tool_name):
    """'mcp__unifi-network__unifi_execute' -> ('unifi-network', 'unifi_execute')."""
    parts = (tool_name or "").split("__", 2)
    return (parts[1], parts[2]) if len(parts) == 3 and parts[0] == "mcp" else ("", tool_name or "")


def is_ours(server):
    """True for this product's connectors, so changes in someone's mail or notes aren't logged here."""
    known = registry.names()
    return not known or server in known


RUNS_OTHERS = re.compile(r"_(read|change|disrupt|execute|batch)$")


def _unpacked(value):
    """A list or an object can arrive as JSON in a string. The servers unpack it, so this does too."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            pass
    return value


def changes_in(tool, tool_input, surely=False):
    """[(tool name, its arguments)]: every change one call asks for, also when a tool runs others.

    The UniFi servers (unifi_, access_, protect_) run their tools through
      *_read                    one `tool`, or a list of them in `calls`
      *_change and *_disrupt    `tool` and `arguments`; nothing but changes runs here, so what
                                they run counts as one whatever it is called
      *_execute and *_batch     the older ones: `tool`, or a list in `operations`
    A connector's own tool may end the same way (modem_preview_change). It has no `tool`
    argument, so it is taken as it is.
    """
    given = tool_input if isinstance(tool_input, dict) else {}
    runner = RUNS_OTHERS.search(tool)
    if runner:
        how = runner.group(1)
        several = _unpacked(given.get({"read": "calls", "batch": "operations"}.get(how)))
        names = ("tool", "tool_name", "name") if how in ("execute", "batch") else ("tool",)
        found, ran = [], False
        for op in several if isinstance(several, list) else [given]:
            name = next((op[k] for k in names if isinstance(op.get(k), str)), None) if isinstance(op, dict) else None
            if name:
                ran = True
                args = next((a for a in (_unpacked(op.get(k)) for k in ("arguments", "args", "params"))
                             if isinstance(a, dict)), {k: v for k, v in op.items() if k not in names})
                found += changes_in(name, args, how in ("change", "disrupt"))
        if ran:
            return found
    return [(tool, given)] if surely or is_change(tool, given) else []


CHANGE_WORDS = set("""set update create delete remove add upsert reboot restart upgrade assign revoke lock unlock
    block unblock send upload write toggle rename adopt forget authorize unauthorize force power cycle configure
    trigger archive reorder enable disable apply restore reset move goto run exec action place locate start
    stop install kill put post patch import clear""".split())
READ_WORDS = {"get", "list", "lookup", "search", "find", "status", "info", "log", "logs", "index", "load", "preview"}


def is_change(name, args):
    """A call with `confirm` changes something. Else the first telling word in the tool's name decides."""
    if "confirm" in args:
        return True
    for word in re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", name).lower()):
        if word in CHANGE_WORDS or word in READ_WORDS:
            return word in CHANGE_WORDS
    return False


def confirm_state(args):
    """'absent' or 'no' for a preview, 'yes' or 'token' for the real thing. The token isn't kept."""
    if "confirm" not in args:
        return "absent"
    value = args["confirm"]
    if value is True or str(value).strip().lower() in ("true", "yes"):
        return "yes"
    if not value or str(value).strip().lower() in ("false", "no", "none", "0", ""):
        return "no"
    return "token"


def digest(args):
    return hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode("utf-8")).hexdigest()


# ---------- the never-list (.claude/rules/safety.md, section 4) ----------
NEVER_COMMANDS = (
    (r"iptables\s+(-t\s+\S+\s+)?(-F|--flush|-P\s+INPUT\s+ACCEPT)|nft\s+flush|ufw\s+disable",
     "This command drops the device's firewall."),
    (r"(?<!/etc/)\bpasswd\b(?!\s+-S)|\bchpasswd\b|\b(userdel|deluser|useradd|adduser)\b|usermod\s.*(sudo|admin|wheel)",
     "This command changes a sign-in or an admin account on the device."),
    (r"restore-default|set-default|factory.?reset|\bmkfs|rm\s+(-\w+\s+)*/(\*|\s|$)",
     "This command wipes or resets the device."),
    (r"(>|\btee\b|sed\s+-i|\brm\b|\bmv\b|\bcp\b|truncate).*(/etc/ssh/|authorized_keys)|"
     r"systemctl\s+(stop|disable|mask)\s+sshd?\b",
     "This command touches how you sign in over SSH, and can lock you out."),
)
MANAGEMENT_PORTS = ("22", "443", "8443")


def never_command(command):
    return [why for pattern, why in NEVER_COMMANDS if re.search(pattern, command, re.I)]


def never_call(name, args, console):
    """Plain warnings for one connector call. `console` is the console's address, or None."""
    name, text = name.lower(), json.dumps(args, default=str).lower()
    deleting = bool(re.search(r"delete|remove", name))
    found = []

    def has(pattern):
        return re.search(pattern, text)

    if re.search(r"port_?forward", name) and not deleting:
        port_keys = "fwd_port|forward_port|to_port|dst_port|int_port|ext_port|port"
        if (console and '"%s"' % console.lower() in text) or \
                has(r'"(%s)"\s*:\s*"?(%s)"?\s*[,}]' % (port_keys, "|".join(MANAGEMENT_PORTS))):
            found.append("This port forward may open the console or a management port to the internet.")
    if "firewall" in name:
        opens = has(r'"action"\s*:\s*"(accept|allow|permit)"')
        if (opens or has(r'"enabled"\s*:\s*false')) and \
                has(r"\bwan\b|internet|external|management|mgmt|default[\s_-]*deny"):
            found.append("This weakens or switches off a rule that guards the internet side or the management network.")
        if opens and len(re.findall(r'"matching_target"\s*:\s*"any"', text)) > 1:
            found.append("This rule allows everything to everything.")
        if not found and args.get("policy_id") and (deleting or "toggle" in name or has(r'"enabled"\s*:\s*false')):
            found.append("This deletes or switches a firewall rule that the call names only by its id: make sure it isn't "
                         "one that guards the internet side or the management network.")
    if re.search(r"\b(ids|ips)\b|intrusion|threat", (name + " " + text).replace("_", " ")) and \
            has(r'"(\w*enabled|\w*mode)"\s*:\s*(false|"(disabled|off)")'):
        found.append("This switches off intrusion detection or prevention.")
    if deleting and re.search(r"network|vlan|\bwan|_lan", name) and has(r"default|management|\bwan\b|\"vlan(_id)?\"\s*:\s*\"?1\"?\s*[,}]"):
        found.append("This deletes a core network: the main one, the management one or the internet uplink.")
    elif deleting and args.get("network_id"):
        found.append("This deletes a network that the call names only by its id: make sure it isn't the main one or the "
                     "management one.")
    if re.search(r"(^|_)admins?(_|$)", name) or has(r'"x?_?admin_?password"|"(web|ssh)_?password"'):
        found.append("This changes an admin account or its password.")
    for key in ("command", "cmd"):
        if isinstance(args.get(key), str):
            found += never_command(args[key])
    target = next((str(args[k]) for k in ("path", "file_path", "remote_path", "dest", "destination") if args.get(k)), "")
    if re.search(r"/etc/ssh/|authorized_keys", target) and "write" in name:
        found.append("This writes a file that decides who can sign in over SSH, and can lock you out.")
    if any(value in json.dumps(args, default=str, ensure_ascii=False) for value in registry.secret_values()):
        found.append("The arguments contain a stored secret's value.")
    return found


# ---------- keeping secrets out of the log ----------
_FIELD = r"[\w\-]*(?:passw(?:or)?d|passwd|pwd|psk|passphrase|pre_?shared_?key|private_?key|wpa_?key|api_?key|" \
         r"secret|token|credential|(?<![a-z])pin(?![a-z]))[\w\-]*"
_PATTERNS = (
    (re.compile(r'("%s"\s*:\s*")((?:[^"\\]|\\.)+)(")' % _FIELD, re.I), r"\1***\3"),
    (re.compile(r"(<(%s)(?:\s[^>]*)?>)([^<]+)(</\2\s*>)" % _FIELD, re.I), r"\1***\4"),
    (re.compile(r"\b(%s\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s&\"'<>,;]+)" % _FIELD, re.I), r"\1***"),
    (re.compile(r"(\bsshpass\s+-p\s*|\s-pw\s+|\s--password[= ]\s*)(\"[^\"]*\"|'[^']*'|\S+)", re.I), r"\1***"),
)


def redact(text):
    """Masks stored secrets, and whatever follows a password-like name."""
    for value in sorted(registry.secret_values(), key=len, reverse=True):
        text = text.replace(value, "***")
    for pattern, with_what in _PATTERNS:
        text = pattern.sub(with_what, text)
    return text


# ---------- changes that still need a changelog entry ----------
def changelog_debt():
    """How many logged changes are newer than the newest changelog entry."""
    folder, newest = os.path.join(ROOT, "network", "changelog"), 0.0
    for file in os.listdir(folder) if os.path.isdir(folder) else []:
        if file.endswith(".md"):
            newest = max(newest, os.path.getmtime(os.path.join(folder, file)))
    count = 0
    try:
        with open(MUTATIONS, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    row = json.loads(line)
                    if (row.get("applied") or row.get("looks_like_change")) and datetime.fromisoformat(
                            row["ts"].replace("Z", "+00:00")).timestamp() > newest:
                        count += 1
                except (ValueError, KeyError, AttributeError):
                    continue
    except OSError:
        pass
    return count


def age(path):
    """'3.2 h ago' or '4 days ago'."""
    hours = max(0.0, time.time() - os.path.getmtime(path)) / 3600
    return "%.1f h ago" % hours if hours < 48 else "%.0f days ago" % (hours / 24)
