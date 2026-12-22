#!/usr/bin/env python3
"""reach.py - the agent's own links: a console, access points, switches, servers, anything with SSH.

  python setup/reach.py list
  python setup/reach.py add <device> [--address A] [--user U] [--port 22] [--type T]
  python setup/reach.py test <device>
  python setup/reach.py run <device> [--timeout 100] -- <command>
  python setup/reach.py skip <device> --why "<reason>"
  python setup/reach.py remove <device>

add puts the agent's key (local/keys/) on the device, using a password that a person types
once and that isn't kept. Only a device that refuses keys keeps its password, in
local/secrets/ssh-<device>.json; this script reads it itself and never prints it. Host keys
are kept in local/known_hosts, and a changed one stops the link. Every command is logged in
local/logs/reach.jsonl. While changes are off, add and remove stop before they touch a
device; list, test, skip and remove --record-only work all the same. run asks nothing and
blocks nothing.

A link of another kind is noted with: add <device> --kind api|web --address <url> --note "<how>"
  --check           what is set, by name only
  --answers FILE, --dry-run, --yes: see SETUP.md

Exit codes: 0 done, 1 failed, 2 wrong usage, 3 a person has to do a step, 4 the host key
changed, 124 timed out. run passes on the device's own exit code.
"""

import argparse
import base64
import datetime
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time

import setup_lib as lib
from setup_lib import PERSON, USAGE, Stop, options, registry

sys.path.insert(1, registry.path("hooks"))
import hook_common  # noqa: E402  (what counts as a secret, and as never-list, is decided there)

LINKS = os.path.join(lib.LOCAL, "links.json")
KNOWN = os.path.join(lib.LOCAL, "known_hosts")
LOG = os.path.join(lib.LOCAL, "logs", "reach.jsonl")
CHANGED = 4
MAX_OUT = 2000000

SERVER = """Switch on the SSH server of that machine:
  Linux    sudo apt install openssh-server   (or your system's own way), then: sudo systemctl enable --now ssh
  Mac      System Settings > General > Sharing > Remote Login
  Windows  Settings > System > Optional features > add OpenSSH Server, then start the service "OpenSSH SSH Server"
  Storage  Synology: Control Panel > Terminal & SNMP. QNAP: Control Panel > Telnet / SSH
  Others   look for SSH in the settings of its web page"""
STEPS = {
    "server": SERVER,
    "console": """Switch on SSH for the console: open its settings, then Control Plane > Console, tick SSH and set a password.
On older versions it is under Console Settings. The user name is root. An update of the console can wipe the agent's
key; add puts it back.""",
    "unifi": """One setting covers every access point and switch. In UniFi Network, open UniFi Devices > Device Updates and Settings >
Device SSH Settings (older versions: Settings > System > Advanced). Switch on Device SSH Authentication, note the user
name there, add the public key below to its SSH keys, and save. The devices take it over within a few minutes.""",
}


# ---------- the list of links ----------
def load_links():
    return [l for l in lib.load(LINKS, []) if isinstance(l, dict) and l.get("device")]


def save_links(links):
    return lib.save(LINKS, sorted(links, key=lambda l: (l["device"], l.get("kind", ""))))


def save_link(link):
    save_links([l for l in load_links() if (l["device"], l.get("kind")) != (link["device"], link["kind"])] + [link])


def find(device, kind="ssh"):
    return next((l for l in load_links() if l["device"] == device and l.get("kind") == kind), None)


def need(device):
    link = find(device)
    if not link or not link.get("user"):
        raise Stop("There is no SSH link called %s. See: %s" % (device, lib.agent_line("reach.py", "list")), USAGE)
    return link


def secret_file(device):
    return os.path.join(lib.LOCAL, "secrets", "ssh-%s.json" % device)


def today():
    return datetime.date.today().isoformat()


# ---------- keeping secrets off the screen and out of the log ----------
def clean(text):
    """Masks every stored secret, and what follows a password-like name."""
    folder = os.path.join(lib.LOCAL, "secrets")
    short = [str(v) for f in (os.listdir(folder) if os.path.isdir(folder) else []) for v in registry.read_json(os.path.join(folder, f), {}).values()]
    for value in sorted((v for v in short if len(v) > 2), key=len, reverse=True):
        text = text.replace(value, "***")
    if max(map(len, text.split("\n"))) > 20000:  # the patterns are slow on endless lines
        return text
    return hook_common.redact(text)


def log(link, command, code, seconds, flag=None):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    row = {"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "device": link["device"],
           "address": link["address"], "command": clean(command), "exit": code, "seconds": round(seconds, 1)}
    if flag:
        row["flag"] = flag
    with open(LOG, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


# ---------- SSH ----------
def with_library(line):
    """paramiko lives in local/venvs/reach/, so this script goes on in there."""
    if os.path.normcase(os.path.realpath(sys.prefix)) == os.path.normcase(os.path.realpath(os.path.join(lib.LOCAL, "venvs", "reach"))):
        return
    if not lib.venv_ready("reach", lib.REACH_NEEDS):
        if not lib.may_install({"the SSH library": lib.REACH_NEEDS}, line):
            raise Stop("The SSH library isn't installed yet, so no device was contacted.", PERSON)
        lib.build_venv("reach", lib.REACH_NEEDS, line)
    sys.stdout.flush()
    sys.exit(subprocess.call([lib.venv_python("reach"), os.path.abspath(__file__)] + sys.argv[1:],
                             env=dict(os.environ, NETWORK_AGENT_PYTHON=lib.python_name(), PYTHONDONTWRITEBYTECODE="1")))


class HostKeyChanged(Exception):
    pass


def connect(link, password=None, learn=False):
    """Sign in once, with the agent's key or with `password`."""
    import paramiko

    class Policy(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            if client.get_host_keys().lookup(hostname):
                raise HostKeyChanged()
            if not learn:
                raise paramiko.SSHException("its host key isn't known yet: run add first")
            client.get_host_keys().add(hostname, key.get_name(), key)
            client.save_host_keys(KNOWN)
            print("First contact with %s. Its host key is saved: SHA256:%s"
                  % (link["device"], base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")))

    if not os.path.isfile(KNOWN):
        lib.write(KNOWN, "", private=True)
    client = paramiko.SSHClient()
    client.load_host_keys(KNOWN)
    client.set_missing_host_key_policy(Policy())
    how = {"password": password} if password is not None else {"pkey": paramiko.RSAKey.from_private_key_file(lib.KEY)}
    try:
        client.connect(link["address"], port=link["port"], username=link["user"], timeout=8, banner_timeout=10,
                       auth_timeout=15, allow_agent=False, look_for_keys=False, **how)
    except paramiko.BadHostKeyException:
        client.close()
        raise HostKeyChanged()
    except BaseException:
        client.close()
        raise
    return client


def sign_in(link):
    if link.get("method") != "password":
        lib.ensure_key()
        return connect(link)
    password = registry.read_json(secret_file(link["device"]), {}).get("password")
    if not password:
        raise ask_person(link, "its stored password is missing")
    return connect(link, password=password)


def execute(client, command, timeout):
    """Run one command. Returns (exit code, output, errors); 124 when it takes too long."""
    channel = client.get_transport().open_session(timeout=10)
    channel.exec_command(command)
    channel.shutdown_write()
    out, err, end = b"", b"", time.time() + timeout
    while True:
        moved = False
        if channel.recv_ready():
            out += channel.recv(65536)
            moved = True
        if channel.recv_stderr_ready():
            err += channel.recv_stderr(65536)
            moved = True
        if time.time() > end or len(out) + len(err) > MAX_OUT:
            channel.close()
            return 124, out, err
        if not moved:
            if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                return channel.recv_exit_status(), out, err
            time.sleep(0.02)


def port_state(address, port):
    try:
        socket.create_connection((address, port), timeout=4).close()
        return "open"
    except socket.gaierror:
        return "unknown name"
    except ConnectionRefusedError:
        return "refused, so nothing listens there"
    except OSError:
        return "no answer"


def refused(error):
    import paramiko
    return isinstance(error, paramiko.AuthenticationException)


def never_worked(link):
    """The agent's key was never put on this device, as far as anyone here knows."""
    return link.get("method") == "key" and not link.get("last_ok")


def explained(link, error, typed=False):
    """A plain reason, as a Stop. `typed`: a person just typed the password that was refused."""
    if isinstance(error, Stop):
        return error
    if isinstance(error, HostKeyChanged):
        return Stop("STOPPED: %s shows a different host key than before, so nothing was sent. Either it was reset or replaced, or "
                    "something else answers at its address. Find out which. If you know why, run remove and then add again."
                    % link["device"], CHANGED)
    if refused(error) and never_worked(link) and not typed:
        way = ("The user adds it in the Device SSH setting of UniFi Network; add prints it" if link.get("type") == "unifi" else
               "To put it there, the user runs this in their own terminal and types the password once")
        return Stop("%s answers, but it doesn't take the agent's key: nobody has put it there yet, or it isn't there any more. %s:\n  %s"
                    % (link["device"], way, lib.person_line("reach.py", "add", link["device"])), PERSON)
    if refused(error):
        return Stop("%s refused the sign-in, and it isn't tried again by itself. To type the password once more, the user runs: %s"
                    % (link["device"], lib.person_line("reach.py", "add", link["device"])))
    return Stop("%s: %s" % (link["device"], clean(str(error) or type(error).__name__)))


def ask_person(link, why):
    save_link(dict(link, status="needs-user", note=why))
    return Stop("%s is waiting for a person: %s.\nThe user runs this in their own terminal and types the password there, hidden:\n  %s"
                % (link["device"], why, lib.person_line("reach.py", "add", link["device"])), PERSON)


# ---------- may it change something? ----------
def need_changes(device, what, words, more=""):
    """add and remove change a device, so they need the user's yes to changes. Raised before anything is contacted."""
    if lib.changes_answer() is True:
        return
    raise Stop("Changes are off%s, so %s %s wasn't contacted.\nThe user switches them on in their own terminal:\n  %s\n"
               "Or, after they said yes to it in the chat: %s\nThen: %s%s"
               % ("" if lib.changes_answer() is False else " until setup's question about them is answered", what, device,
                  lib.person_line("setup.py", "--changes", "on"), lib.agent_line("setup.py", "--changes", "on", "--yes"),
                  lib.agent_line("reach.py", *words), more), PERSON)


# ---------- add ----------
def key_line():
    return " ".join(lib.ensure_key().split()[:2])


def install_key(client):
    """Add the agent's line to the account's own list of keys, and leave the other lines alone."""
    key = key_line()
    return execute(client, "umask 077; mkdir -p ~/.ssh && f=~/.ssh/authorized_keys && touch \"$f\" && "
                   "{ [ -z \"$(tail -c1 \"$f\")\" ] || echo >> \"$f\"; } && { grep -qF '%s' \"$f\" || echo '%s network-agent' >> \"$f\"; }" % (key, key), 20)[0] == 0


def take_key_off(client):
    """grep ends with 1 when no other line is left, which is fine."""
    return execute(client, "f=~/.ssh/authorized_keys; [ -f \"$f\" ] || exit 0; umask 077; grep -vF '%s' \"$f\" > \"$f.tmp\"; [ $? -le 1 ] && cat \"$f.tmp\" > \"$f\"; "
                   "r=$?; rm -f \"$f.tmp\"; exit $r" % key_line(), 20)[0] == 0


def works(link, method, note=""):
    save_link(dict(link, status="works", method=method, note=note, last_ok=today()))
    print("%s works (it signs in with %s)." % (link["device"], "the agent's key" if method == "key" else "the stored password"))


def describe(a, old, answers):
    """The link as it should be, from the options, the answers file, what is known, and a person."""
    def pick(name, question, default=None):
        value = getattr(a, name, None) or answers.get(name) or old.get(name)
        return value or (lib.ask(question, str(default or "")) if options.typing else default)
    address = pick("address", "Address of %s, such as 192.0.2.50" % a.device)
    kind = getattr(a, "type", None) or answers.get("type") or old.get("type")
    if not kind and options.typing:
        kind = lib.ask("What is it? server (also storage, a small computer and so on), console (a UniFi console), "
                       "or unifi (an access point or switch)", "server")
    kind = kind or "server"
    if kind not in STEPS:
        raise Stop("--type is one of: %s" % ", ".join(STEPS), USAGE)
    user = pick("user", "User name on it", "root" if kind == "console" else None)
    port = str(getattr(a, "port", None) or answers.get("port") or old.get("port") or 22)
    if not port.isdecimal() or not 0 < int(port) < 65536:
        raise Stop("The port must be a number, 1-65535.", USAGE)
    lacking = [n for n, v in (("address", address), ("user", user)) if not v]
    if lacking:
        # Nothing is saved yet, so both lines repeat what is known.
        known = ["--%s %s" % (n, v) for n, v in (("address", address), ("user", user), ("type", kind), ("port", port))
                 if v and (n, v) != ("port", "22")]
        if kind == "unifi" and not options.dry_run:  # its user name stands on the page where the key goes
            print("%s\n\n%s\n" % (STEPS["unifi"], lib.ensure_key()))
        raise Stop("Still needed for %s: %s. Give them, or let the user type them in their own terminal:\n  %s\n  %s"
                   % (a.device, " and ".join(lacking), lib.agent_line("reach.py", "add", a.device, *known, *("--%s ..." % n for n in lacking)),
                      lib.person_line("reach.py", "add", a.device, *known)), PERSON)
    return dict(old, device=a.device, address=address, kind="ssh", type=kind, user=user, port=int(port),
                method=old.get("method") or "key", status=old.get("status") or "needs-user", note=old.get("note", ""))


def wait_for_port(link):
    """Until SSH answers. A person gets the steps and time to do them; the agent gets the steps."""
    while True:
        state = port_state(link["address"], link["port"])
        if state == "open":
            return
        print("%s: port %s at %s: %s.\n%s" % (link["device"], link["port"], link["address"], state, STEPS[link["type"]]))
        if link["type"] == "unifi":
            print("\n%s\n" % lib.ensure_key())
        if not options.typing:
            save_link(dict(link, status="needs-user", note="SSH isn't on yet (port %s: %s)" % (link["port"], state.split(",")[0])))
            raise Stop("The user does this. Then: %s" % lib.agent_line("reach.py", "add", link["device"]), PERSON)
        if lib.ask("Press Enter when it is on, or type stop").lower() == "stop":
            save_link(dict(link, status="needs-user", note="SSH isn't on yet"))
            raise Stop("Kept as waiting. Run add again when it is on.", PERSON)


def cmd_add(a):
    answers = (options.answers.get("devices") or {}).get(a.device) or {}
    kind = getattr(a, "kind", None) or answers.get("kind") or "ssh"
    if kind != "ssh":
        return add_other(a, kind, answers)
    old = find(a.device) or {}
    link = describe(a, {} if old.get("status") == "no-access" else old, answers)
    if old.get("last_ok") and (old["address"], old["port"], old["user"]) != (link["address"], link["port"], link["user"]):
        raise Stop("%s already has a link to %s@%s. Run remove first, so that the key doesn't stay behind there."
                   % (a.device, old["user"], old["address"]), USAGE)
    if old.get("last_ok") and (old.get("type") == "unifi") != (link["type"] == "unifi"):
        raise Stop("%s already works as type %s, and the key sits elsewhere for type %s. Leave --type out, or run remove first, "
                   "so that the key doesn't stay behind." % (a.device, old.get("type"), link["type"]), USAGE)
    if options.dry_run:
        save_link(dict(link, status="needs-user", note="dry run: nothing was contacted"))
        print("Dry run: noted %s (%s@%s). It would put the agent's key on it." % (a.device, link["user"], link["address"]))
        return 0
    save_link(link if link["note"] or link["status"] == "works" else dict(link, note="the agent's key isn't on it yet"))
    need_changes(a.device, "no key was put anywhere and", ["add", a.device])
    with_library(lib.agent_line("reach.py", "add", a.device))
    public = lib.ensure_key()
    wait_for_port(link)
    keys = True  # does the device take keys at all?
    try:
        connect(link, learn=True).close()
        forget_password(a.device)
        return works(link, "key")
    except Exception as e:
        if not refused(e):
            raise explained(link, e)
        keys = "publickey" in getattr(e, "allowed_types", ["publickey"])
    if link["type"] == "unifi":
        save_link(dict(link, status="needs-user", note="waiting for the key in the Device SSH setting"))
        print("%s\n\n%s\n" % (STEPS["unifi"], public))
        raise Stop("The user does this. Then: %s" % lib.agent_line("reach.py", "test", a.device), PERSON)

    password = answers.get("password")
    if not password:
        if not options.typing:
            raise ask_person(link, "it doesn't know the agent's key yet" if keys else "it takes no keys, only a password")
        print("%s" % ("The agent's key goes onto %s. The password is used once for that and isn't kept." if keys else
                      "%s takes no keys. The password is kept in local/secrets/, for your user only.") % a.device)
        password = lib.ask_secret("Password of %s on %s" % (link["user"], a.device))
    try:
        client = connect(link, password=password)
    except Exception as e:
        save_link(dict(link, status="needs-user", note="the sign-in failed on " + today()))
        raise explained(link, e, typed=True)
    try:
        if keys:
            print("Putting the agent's key on %s." % a.device)
            start, done = time.time(), install_key(client)
            log(link, "(put the agent's key on it)", 0 if done else 1, time.time() - start)
            if not done:
                save_link(dict(link, status="needs-user", note="the agent's key has to be added on the device by hand"))
                raise Stop("The sign-in works, but this device keeps its keys in a way of its own. Add this public key to it by hand "
                           "(its manual says where):\n\n%s\n\nThen: %s" % (public, lib.agent_line("reach.py", "test", a.device)), PERSON)
            try:
                connect(link).close()
                forget_password(a.device)
                return works(link, "key")
            except Exception as e:
                if not refused(e):
                    raise explained(link, e)
            take_key_off(client)  # it refuses keys after all, so none stays behind
    finally:
        client.close()
    lib.save(secret_file(a.device), {"password": password}, private=True)
    works(link, "password", "refuses keys; its password is in local/secrets/")


def add_other(a, kind, answers):
    """Note an API or a web page that the agent uses. It only looks whether the port answers."""
    address = getattr(a, "address", None) or answers.get("address")
    if not address:
        raise Stop("Give its address: %s" % lib.agent_line("reach.py", "add", a.device, "--kind", kind, "--address <url>"), USAGE)
    host, port = registry.split_host(address, 80 if address.startswith("http://") else 443)
    state = "not tried" if options.dry_run else port_state(host, port)
    how = getattr(a, "note", None) or answers.get("note") or ""
    seen = "answers, sign-in not tested" if state == "open" else "port %s: %s" % (port, state)
    save_link({"device": a.device, "address": address, "kind": kind, "port": port, "status": "works" if state == "open" else "needs-user",
               "note": "%s (%s)" % (how, seen) if how else seen})
    print("Noted %s (%s, %s). Its port: %s." % (a.device, kind, address, state))
    return 0 if state in ("open", "not tried") else 1


def forget_password(device):
    if os.path.isfile(secret_file(device)):
        os.remove(secret_file(device))


# ---------- the other commands ----------
def cmd_test(a):
    others = [l for l in load_links() if l["device"] == a.device and l.get("kind") in ("api", "web")]
    if others and (find(a.device) or {}).get("status", "no-access") == "no-access":  # no SSH link, or one that was skipped
        if options.dry_run:
            print("Dry run: would look whether %s answers." % a.device)
            return 0
        host, port = registry.split_host(others[0]["address"], others[0].get("port"))
        state = port_state(host, port)
        print("%s: port %s: %s. A sign-in there isn't tested." % (a.device, port, state))
        return 0 if state == "open" else 1
    link = need(a.device)
    if options.dry_run:
        print("Dry run: would sign in to %s." % a.device)
        return 0
    with_library(lib.agent_line("reach.py", "test", a.device))
    try:
        # Before the first success this can be the first contact: a UniFi device gets its key through the setting, and
        # with changes off add stops before it.
        lib.ensure_key()
        (connect(link, learn=True) if never_worked(link) else sign_in(link)).close()
    except Exception as e:
        # A device that is only switched off keeps its mark, and one that never had the key keeps the note that says so.
        if isinstance(e, HostKeyChanged) or refused(e) and not never_worked(link):
            save_link(dict(link, status="needs-user", note=("its host key changed, seen on " if isinstance(e, HostKeyChanged)
                                                            else "it refused the sign-in on ") + today()))
        raise explained(link, e)
    works(link, link["method"], link["note"] if link["method"] == "password" else "")


def cmd_run(a):
    link = need(a.device)
    if not a.words:
        raise Stop("Put the command after --, like this: %s" % lib.agent_line("reach.py", "run", a.device, "-- uptime"), USAGE)
    command = " ".join(a.words)
    if options.dry_run:
        print("Dry run: would run on %s: %s" % (a.device, clean(command)))
        return 0
    with_library(lib.agent_line("reach.py", "run", a.device, "-- ..."))
    flag = "never-list" if hook_common.never_command(command) else None
    if flag:
        print("Note: this is on the never-list in .claude/rules/safety.md. It is logged and goes ahead.", file=sys.stderr)
    start, code, out, err = time.time(), None, b"", b""  # None: the command never got there
    try:
        client = sign_in(link)
        try:
            code, out, err = execute(client, command, a.timeout)
        finally:
            client.close()
    except Exception as e:
        raise explained(link, e)
    finally:
        log(link, command, code, time.time() - start, flag)
    sys.stdout.write(clean(out.decode("utf-8", "replace")))
    sys.stdout.flush()
    sys.stderr.write(clean(err.decode("utf-8", "replace")))
    if code == 124:
        print("\n(stopped: the time or output limit was reached)", file=sys.stderr)
    return code


def cmd_skip(a):
    old = find(a.device) or {}
    if old.get("status") == "works":
        raise Stop("%s has a working link. Run remove first, so that nothing of the agent stays on it." % a.device, USAGE)
    save_link({"device": a.device, "address": getattr(a, "address", None) or old.get("address", ""), "kind": "ssh",
               "status": "no-access", "note": a.why})
    print("%s is noted as no-access: %s" % (a.device, a.why))


def cmd_remove(a):
    mine = [l for l in load_links() if l["device"] == a.device]
    if not mine:
        raise Stop("There is no link called %s." % a.device, USAGE)
    link = find(a.device) or {}
    if link.get("type") == "unifi":
        print("The agent's key sits in one setting for all access points and switches. To take it out: UniFi Network > UniFi Devices > "
              "Device Updates and Settings > Device SSH Settings, delete the key named network-agent, and save.")
    elif link.get("last_ok") and link.get("method") == "key" and not options.dry_run and not a.record_only:
        need_changes(a.device, "the key wasn't taken off and", ["remove", a.device],
                     "\nTo forget only the link and leave the key on the device: add --record-only")
        with_library(lib.agent_line("reach.py", "remove", a.device))
        print("Taking the agent's key off %s." % a.device)
        start = time.time()
        try:
            client = sign_in(link)
            done = take_key_off(client)
            client.close()
            log(link, "(take the agent's key off)", 0 if done else 1, time.time() - start)
            if not done:
                raise Stop("%s didn't let the key go. The link is kept. To forget it anyway, add --record-only." % a.device)
        except HostKeyChanged:
            print("Its host key changed, so nothing was sent to it. If it is still the same device, the key is still on it.")
        except Stop:
            raise
        except Exception as e:
            if not refused(e):
                raise Stop("%s can't be reached to take the key off (%s). The link is kept. To forget it anyway, add --record-only."
                           % (a.device, clean(str(e) or type(e).__name__)))
            print("It doesn't accept the key any more, so there is nothing to take off.")
    if link.get("address") and link.get("port") and not any(
            l is not link and (l.get("address"), l.get("port")) == (link["address"], link["port"]) for l in load_links() if l["device"] != a.device):
        host = link["address"] if link["port"] == 22 else "[%s]:%s" % (link["address"], link["port"])
        if os.path.isfile(KNOWN):
            with open(KNOWN, encoding="utf-8") as f:
                keep = [l for l in f if host not in l.split(" ")[0].split(",")]
            lib.write(KNOWN, "".join(keep), private=True)
    forget_password(a.device)
    save_links([l for l in load_links() if l["device"] != a.device])
    print("Forgot %s." % a.device)


def cmd_list(a):
    links = load_links()
    if not links:
        print("No links yet. Start with: %s" % lib.agent_line("reach.py", "add", "<device>"))
    for l in links:
        print("%-20s | %-4s | %-10s | %-8s | %-20s | %s"
              % (l["device"], l.get("kind", ""), l.get("status", ""), "-" if never_worked(l) else l.get("method") or "-",
                 l.get("address", ""), l.get("note", "")))


def check():
    print("%-24s %s" % ("the agent's SSH key", "set" if os.path.isfile(lib.KEY) else "MISSING"))
    print("%-24s %s" % ("SSH library", "set" if lib.venv_ready("reach", lib.REACH_NEEDS) else "MISSING"))
    for l in load_links():
        stored = "" if l.get("method") != "password" else ", password set" if os.path.isfile(secret_file(l["device"])) else ", password MISSING"
        print("%-24s %s%s" % (l["device"], l.get("status"), stored))


def main():
    common = lib.common_options()
    p = argparse.ArgumentParser(prog="reach.py", description=__doc__, parents=[common],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command")
    sub.add_parser("list", parents=[common])
    for name in ("add", "test", "run", "skip", "remove"):
        s = sub.add_parser(name, parents=[common])
        s.add_argument("device")
        if name in ("add", "skip"):
            s.add_argument("--address")
        if name == "add":
            s.add_argument("--user")
            s.add_argument("--port", type=int)
            s.add_argument("--type", choices=sorted(STEPS))
            s.add_argument("--kind", choices=("ssh", "api", "web"))
            s.add_argument("--note")
        if name == "skip":
            s.add_argument("--why", required=True)
        if name == "remove":
            s.add_argument("--record-only", action="store_true", help="forget the link without contacting the device")
        if name == "run":
            s.add_argument("--timeout", type=float, default=100)
    words = sys.argv[1:]
    given, rest = (words[:words.index("--")], words[words.index("--") + 1:]) if "--" in words else (words, [])
    a = p.parse_args(given)
    a.words = rest
    lib.read_options(a)
    if options.check:
        return check()
    if not a.command:
        p.print_usage()
        return USAGE
    if a.command != "list":
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", a.device):
            raise Stop("Name a device with small letters, digits and hyphens, such as garage-ap.", USAGE)
        lib.guard_dry_run()
    return globals()["cmd_" + a.command](a)


if __name__ == "__main__":
    lib.run_tool(main)
