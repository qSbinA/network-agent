#!/usr/bin/env python3
"""setup.py - the first run of Network Agent.

  python setup/setup.py                    asks what it needs, in your own terminal
  python setup/setup.py --changes on|off   may the agent change things? counts from the next session, for its SSH keys at once
  python setup/setup.py --check            what is set, by name only

It checks this computer, makes the agent's keys and its empty knowledge base (network/), finds
your UniFi console, switches on the first connector and shows the connection table. Run it
again at any time: what is set stays as it is. Everything it writes is inside this folder.

  --answers FILE, --dry-run, --yes: see SETUP.md

Exit codes: 0 done, 1 failed, 2 wrong usage, 3 a person has to do a step.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys

import setup_lib as lib
import connectors
from setup_lib import PERSON, Stop, manifest, options, registry

CORE = manifest.CORE
CLAUDE_WANTED = (2, 1, 299)  # the control screen needs this version

ACCOUNT = {
    "UniFi OS": """
The agent needs its own account on your console. Your ui.com account doesn't work here, and neither
does an account with two-step sign-in. This part only you can do:

  1. Open https://{address} in your browser and sign in. A warning about the certificate is normal.
  2. Open the console's settings, then Admins & Users, and add a new admin.
  3. Choose "Restrict to Local Access Only" (the words differ a little between versions).
  4. Give it a user name, such as network-agent, and a long password that you use nowhere else.
  5. Role: full management if the agent may change things. "View Only" is enough if it should only read.
  6. Leave two-step sign-in off for this account, and save.
""",
    "self-hosted": """
The agent needs its own account on your UniFi Network server. Your ui.com account doesn't work here,
and neither does an account with two-step sign-in. This part only you can do:

  1. Open https://{address} in your browser and sign in. A warning about the certificate is normal.
  2. Open Settings, then the page with the admins, and add a new admin.
  3. Set the password yourself instead of sending an invitation, so that the account is a local one.
  4. Give it a user name, such as network-agent, and a long password that you use nowhere else.
  5. Role: full management if the agent may change things. A read-only role is enough if it should only read.
"""}

QUESTION = """
May the agent change things on your network without asking you each time?

  yes  When you ask for something in a session, the agent does it: Wi-Fi, firewall, restarts and so on,
       through every connector you switch on and on every device it can reach. It thinks ahead and keeps
       a log, but nothing stops a wrong move.
  no   The agent only reads, explains and plans.

You can change this at any time: {line}
"""


def update_off_line():
    return '%s "%s" --off' % (lib.python_name(), registry.path("scripts", "update.py"))


def head(text):
    print("\n== %s" % text)


# ---------- this computer ----------
def answers_to(command):
    try:
        done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=20, stdin=subprocess.DEVNULL)
        return done.stdout.strip() if done.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def check_computer():
    print("ok       Python %d.%d.%d" % sys.version_info[:3])
    # The hooks are started by name: python, python3 or py.
    good = [n for n in ("python", "python3", "py") if shutil.which(n) and answers_to(
        [shutil.which(n), "-c", "import sys; print(sys.version_info >= (3, 12))"]) == "True"]
    if good:
        print("ok       the hooks find it as: %s" % ", ".join(good))
    else:
        print("MISSING  neither python, python3 nor py starts Python 3.12 or newer, so the hooks (the startup table and the")
        print("         log) won't run. Install Python again and let it add itself to PATH.")
    claude = shutil.which("claude")
    text = answers_to([claude, "--version"]) if claude else ""
    number = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
    if not number:
        print("note     the claude command isn't here. That is fine with the desktop app; else see https://code.claude.com/docs")
    elif tuple(map(int, number.groups())) < CLAUDE_WANTED:
        print("note     Claude Code %s works, but the control screen (/control) needs %d.%d.%d or newer. Update it with: claude update" % ((number.group(0),) + CLAUDE_WANTED))
    else:
        print("ok       Claude Code %s" % number.group(0))
    print("ok       uv" if lib.find_uv() else "missing  uv, which builds the connectors' environments")
    print("ok       SSH library" if lib.venv_ready("reach", lib.REACH_NEEDS) else "missing  the SSH library (paramiko), for the agent's links to devices")


def install_helpers():
    """The SSH library, after the one question that also covers the first connector. True when it is there."""
    if options.dry_run:
        print("Dry run: nothing is installed.")
        return True
    core = (registry.connector(CORE) or {}).get("requires")
    needed = {"the SSH library": lib.REACH_NEEDS} if not lib.venv_ready("reach", lib.REACH_NEEDS) else {}
    if core and not lib.venv_ready(CORE, core):
        needed["the connector " + CORE] = core
    if needed and not lib.may_install(needed, lib.agent_line("setup.py")):
        return lib.venv_ready("reach", lib.REACH_NEEDS)
    lib.build_venv("reach", lib.REACH_NEEDS, lib.agent_line("setup.py"))
    return True


def copy_templates():
    source, target, new = registry.path("templates", "network"), registry.path("network"), 0
    for base, _, files in os.walk(source):
        for f in files:
            to = os.path.join(target, os.path.relpath(os.path.join(base, f), source))
            if not os.path.exists(to):
                os.makedirs(os.path.dirname(to), exist_ok=True)
                shutil.copyfile(os.path.join(base, f), to)
                new += 1
    print("The knowledge base is in network/ (%s)." % ("%d new files" % new if new else "nothing new"))


# ---------- the console ----------
def gateway():
    """The router this computer uses: often the console itself."""
    if os.name == "nt":
        text, pattern = answers_to(["route", "print", "-4", "0.0.0.0"]), r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)"
    elif sys.platform == "darwin":
        text, pattern = answers_to(["route", "-n", "get", "default"]), r"gateway:\s*(\S+)"
    else:
        text, pattern = answers_to(["ip", "route", "show", "default"]), r"^default via (\S+)"
    found = re.search(pattern, text, re.M)
    return found.group(1) if found else ""


def find_console(typed):
    """(address, port, kind) for what the person typed. A console answers on 443, a self-hosted server on
    8443, and the newer self-hosted UniFi OS Server on 11443."""
    match = re.match(r"(?:\w+://)?(\[[^\]]+\]|[^/:\s]+)(?::(\d+))?", typed)
    host = match.group(1).strip("[]") if match else typed
    for port in [int(match.group(2))] if match and match.group(2) else [443, 8443, 11443]:
        kind = connectors.console_kind(host, port)
        if kind:
            return host, port, kind
    return host, int(match.group(2)) if match and match.group(2) else 443, None


def ask_console(known=""):
    """Asks for the console's address, keeps it, and waits for the account. False when the person skips it."""
    here = gateway()
    here = known or (here if here and connectors.console_kind(here, 443) else "")
    while True:
        typed = lib.ask("Address of your UniFi console, such as 192.0.2.1"
                        + (" (the one from before)" if known else " (one answers here)" if here else "")
                        + "; type skip to do this later", here)
        if not typed or typed.lower() == "skip":
            return False
        host, port, kind = find_console(typed)
        if kind:
            print("Found: %s at %s, port %d." % ("a UniFi OS console" if kind == "UniFi OS" else "a self-hosted UniFi Network server", host, port))
            break
        print("No UniFi console showed itself at %s. Is the address right, and is this computer on that network?" % typed)
        if lib.ask_yes("Use it anyway?", False):
            kind = "UniFi OS" if port != 8443 else "self-hosted"
            break
    # Kept before the wait: someone who stops here to make the account finds it again.
    connectors.store(CORE, {"UNIFI_NETWORK_HOST": host, "UNIFI_NETWORK_PORT": str(port)}, {})
    print(ACCOUNT[kind].format(address=host if port == 443 else "%s:%d" % (host, port)))
    input("Press Enter when the account is there. ")
    return True


def core_connector():
    """Switch on unifi-network. Returns an exit code."""
    data, changed = connectors.activate(CORE, line=lib.agent_line("setup.py"))
    if options.typing and any(connectors.missing_keys(CORE, data)):
        now = connectors.plain_values(CORE, data)
        known, port = now.get("UNIFI_NETWORK_HOST", ""), now.get("UNIFI_NETWORK_PORT", "443")
        if not ask_console(known if port == "443" or not known else "%s:%s" % (known, port)):
            print("Skipped. Run this again when you have the address.")
            return PERSON
        changed = True
        connectors.store(CORE, *ask_sign_in(data))
    elif options.answers and not options.dry_run:
        plain = connectors.plain_values(CORE, data)
        if plain.get("UNIFI_NETWORK_HOST") and "UNIFI_NETWORK_PORT" not in plain:
            host, port, kind = find_console(plain["UNIFI_NETWORK_HOST"])
            connectors.store(CORE, {"UNIFI_NETWORK_HOST": host, "UNIFI_NETWORK_PORT": str(port)}, {})
            print("%s at port %d." % (kind or "No console answered; assuming UniFi OS", port))
    missing = sum(connectors.missing_keys(CORE, data), [])
    if missing:
        print("%s waits for the user: %s." % (CORE, ", ".join(missing)))
        return PERSON
    code = connectors.finish(CORE, data, changed)
    while code == 1 and options.typing and lib.ask_yes("Type the user name and password again?", True):
        connectors.store(CORE, *ask_sign_in(data))
        connectors.clear_lock(CORE)
        code = connectors.self_test(CORE, data, first=True)
    return code


def ask_sign_in(data):
    items = {c["key"]: c for c in data["config"]}
    now = connectors.plain_values(CORE, data)
    user = password = ""
    while not user:
        user = lib.ask("User name of that account", now.get("UNIFI_NETWORK_USERNAME", ""))
    while not password:
        password = lib.ask_secret(items["UNIFI_NETWORK_PASSWORD"]["question"])
    return {"UNIFI_NETWORK_USERNAME": user}, {"UNIFI_NETWORK_PASSWORD": password}


# ---------- may it change things? ----------
def changes_question():
    """Ask once, unless it is answered. Returns True when there is an answer."""
    line = lib.person_line("setup.py", "--changes", "on") + "   (or off)"
    now = lib.changes_answer()
    given = str(options.answers.get("changes", "")).strip().lower()
    if now is None and given in ("yes", "no"):
        now = given == "yes"
    elif now is None and options.typing:
        print(QUESTION.format(line=line))
        now = lib.ask_yes("May it?", None)
    if now is None:
        print("Not answered yet: may the agent change things? Until then it only reads.")
        return False
    lib.set_changes(now)
    print("Changes are %s. To change that: %s" % ("on" if now else "off", line))
    return True


def switch_changes(to):
    if to == "on" and not options.yes and not options.typing:
        print("Only the user decides this. They run it in their own terminal:")
        print("  " + lib.person_line("setup.py", "--changes", "on"))
        print("Or, after they said yes to it in the chat: %s" % lib.agent_line("setup.py", "--changes", "on", "--yes"))
        return PERSON
    new = lib.set_changes(to == "on")
    print("Changes are %s%s. It counts from the next session; for putting the agent's key on a device or taking it off, at once." % (to, "" if new else " already"))


# ---------- the whole run ----------
def show_check():
    todo = lib.setup_open()
    for key in (lib.TOKEN, lib.CHANGES, "network/", "local/keys/agent_key"):
        print("%-28s %s" % (key, "MISSING" if key in todo else "set"))
    print("%-28s %s" % ("SSH library", "set" if lib.venv_ready("reach", lib.REACH_NEEDS) else "MISSING"))
    connectors.check()
    test = registry.sign_in_tests().get(CORE) or {}
    failed = ", but the last sign-in test of %s failed on %s" % (CORE, test.get("date")) if test.get("passed") is False else ""
    print("Setup is %s." % ("not finished" if todo else "finished" + failed))
    return 1 if todo else 0


def main():
    p = argparse.ArgumentParser(prog="setup.py", description=__doc__, parents=[lib.common_options()],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--changes", choices=("on", "off"))
    a = p.parse_args()
    lib.read_options(a)
    if options.check:
        return show_check()
    lib.guard_dry_run(strict=True)
    if a.changes:
        return switch_changes(a.changes)

    print("Network Agent v%s, setup" % registry.version())
    lib.update_first_run()  # from the start, so that a stop halfway leaves the place
    print("\nNetwork Agent updates itself: new releases from github.com/qSbinA/network-agent, with the packages your")
    print("connectors need, are downloaded and installed by themselves at the start of a session. To stop that:")
    print("  " + update_off_line())
    print("or use the switch on the control screen.")
    head("1. This computer")
    check_computer()
    helpers = install_helpers()
    head("2. The agent's own files")
    lib.ensure_token_key()
    copy_templates()
    try:
        lib.ensure_key()
    except Stop as e:
        print(e)
    head("3. Your UniFi console")
    try:
        code = core_connector()
    except Stop as e:
        print(e)
        code = e.code
    head("4. One question")
    changes_question()
    lib.update_first_run()

    head("5. The connection table")
    sys.stdout.flush()
    subprocess.run([sys.executable, registry.path("scripts", "startup_check.py")], stdin=subprocess.DEVNULL, timeout=90,
                   env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    todo = lib.setup_open()
    if todo or not helpers:
        head("Not finished")
        print("Still needed: %s" % ", ".join(todo + ([] if helpers else ["the SSH library"])))
        print("What is done is kept. To go on, the user runs this in their own terminal:")
        print("  " + lib.person_line("setup.py"))
        return PERSON
    head("Setup is finished" + (", but the sign-in test failed. Correct that first, as said above" if code == 1 else ""))
    print("1. Close this Claude Code session and start a new one in this folder.")
    print("2. Claude Code asks about the connector %s: approve it." % CORE)
    step = str(registry.first_run().get("next") or "").strip().lstrip("/")
    if step:
        print("3. Type /%s" % step)
    return 1 if code == 1 else 0


if __name__ == "__main__":
    lib.run_tool(main)
