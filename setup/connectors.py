#!/usr/bin/env python3
"""connectors.py - switch the connectors on and off.

  python setup/connectors.py list
  python setup/connectors.py activate <name>    switch it on (again: renew it after an update)
  python setup/connectors.py configure <name>   type its address and password, in your own terminal
  python setup/connectors.py test <name>        sign in once and read; the table keeps the day it passed
  python setup/connectors.py archive <name>     switch it off and forget its settings
  python setup/connectors.py renew              after an update: renew every connector that is on; no sign-in

activate copies connectors/archive/<name>/ (or connectors/mine/<name>/, a connector of your
own) to connectors/active/<name>/ and builds its
environment in local/venvs/<name>/. Once every value it needs is there, the connector gets
its block in .mcp.json and its tools go on Claude Code's allow list. Secrets go to
local/secrets/<name>.json, never into .mcp.json. archive undoes all of it.

  --set KEY=VALUE   (activate, configure) a plain setting, such as the address; never a secret
  --check           what is set, by name only
  --answers FILE, --dry-run, --yes: see SETUP.md

Exit codes: 0 done, 1 failed, 2 wrong usage, 3 a person has to do a step.
"""

import argparse
import datetime
import filecmp
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

import setup_lib as lib
from setup_lib import PERSON, USAGE, Stop, manifest, options, registry
from unifi_console import console_kind  # noqa: F401  (setup.py uses it too)

MCP = registry.path(".mcp.json")
LAUNCH = registry.path("connectors", "common", "launch.py")
TESTS = os.path.join(lib.LOCAL, "sign-in-tests.json")


# ---------- one connector's folders and settings ----------
def folder(name, where):
    return str(manifest.connector_dir(name, where))


def is_active(name):
    return os.path.isfile(os.path.join(folder(name, "active"), "connector.json"))


def read_manifest(name, where="active"):
    data = manifest.load(folder(name, where))
    problems = manifest.check(data, folder(name, where))
    if problems:
        raise Stop("connector.json of %s isn't right: %s" % (name, "; ".join(problems)))
    return data


def need_active(name):
    if is_active(name):
        return read_manifest(name)
    if not os.path.isdir(folder(name, "archive")):
        raise Stop("There is no connector called %s. See: %s" % (name, lib.agent_line("connectors.py", "list")), USAGE)
    raise Stop("%s is switched off. Switch it on first: %s" % (name, lib.agent_line("connectors.py", "activate", name)), USAGE)


def noted_file(name):
    """Plain settings given before the secrets are there. They move into .mcp.json with the block."""
    return os.path.join(folder(name, "active"), "settings.json")


def plain_values(name, data):
    """The plain settings as they stand: the block in .mcp.json, else what was noted so far."""
    known = dict(registry.read_json(noted_file(name), {}))
    known.update(registry.mcp_blocks().get(name, {}).get("env") or {})
    return {c["key"]: str(known[c["key"]]) for c in data["config"] if not c["secret"] and registry._set(known.get(c["key"]))}


def missing_keys(name, data):
    """(secrets, plain settings) that are still needed."""
    plain, stored = plain_values(name, data), registry.secrets_of(name)
    needed = [c for c in data["config"] if "default" not in c]
    return ([c["key"] for c in needed if c["secret"] and not registry._set(stored.get(c["key"]))],
            [c["key"] for c in needed if not c["secret"] and c["key"] not in plain])


def check_value(item, value):
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise Stop("%s holds a character that no setting can have." % item["key"], USAGE)
    if value and item["key"].endswith("_PORT") and not (value.isdecimal() and 0 < int(value) < 65536):
        raise Stop("%s must be a port number, 1-65535." % item["key"], USAGE)
    return value


def suggestions(name, data):
    """UniFi apps usually run on one console: offer what unifi-network already uses."""
    core = registry.mcp_blocks().get(manifest.CORE, {}).get("env") or {}
    out = {}
    for c in data["config"]:
        for end in ("_HOST", "_USERNAME", "_PORT"):
            if name.startswith("unifi-") and name != manifest.CORE and not c["secret"] and c["key"].endswith(end):
                out[c["key"]] = core.get("UNIFI_NETWORK" + end, "")
    return out


def store(name, plain, secret):
    """Keep new values. True when one of them is really new."""
    changed = False
    if secret:
        path = os.path.join(lib.LOCAL, "secrets", name + ".json")
        kept = lib.load(path, {})
        changed = lib.save(path, dict(kept, **secret), private=True)
    if plain:
        block = registry.mcp_blocks().get(name)
        if block:
            document = lib.load(MCP, {})
            document["mcpServers"][name]["env"] = dict(block.get("env") or {}, **plain)
            changed = lib.save(MCP, document) or changed
        else:
            changed = lib.save(noted_file(name), dict(registry.read_json(noted_file(name), {}), **plain)) or changed
    if changed:
        note_test(name, None)  # the last test was of the old values
    return changed


def note_test(name, passed):
    """Keep the day of the last sign-in test and whether it passed, nothing else. None forgets it."""
    tests = {k: v for k, v in registry.sign_in_tests().items() if k != name}
    if passed is not None:
        tests[name] = {"date": datetime.date.today().isoformat(), "passed": passed}
    if tests or os.path.isfile(TESTS):
        lib.save(TESTS, tests)


def given_settings(data, pairs):
    """--set KEY=VALUE, for plain settings only."""
    items, out = {c["key"]: c for c in data["config"]}, {}
    for pair in pairs:
        key, equals, value = pair.partition("=")
        if not equals or key not in items:
            raise Stop("--set needs KEY=VALUE, with one of: %s" % ", ".join(k for k, c in items.items() if not c["secret"]), USAGE)
        if items[key]["secret"]:
            raise Stop("%s is a secret, and a secret never goes on a command line. The user types it: %s"
                       % (key, lib.person_line("connectors.py", "configure", data["name"])), USAGE)
        out[key] = check_value(items[key], value.strip())
    return out


def answered_settings(name, data):
    """(plain, secret) values for this connector from the --answers file."""
    answers = (options.answers.get("connectors") or {}).get(name) or {}
    got = {c["key"]: (c, check_value(c, str(answers[c["key"]]))) for c in data["config"] if registry._set(answers.get(c["key"]))}
    return ({k: v for k, (c, v) in got.items() if not c["secret"]}, {k: v for k, (c, v) in got.items() if c["secret"]})


def ask_settings(name, data):
    """Ask a person for the settings, the needed ones first. Enter keeps what is there."""
    now, stored, offer = plain_values(name, data), registry.secrets_of(name), suggestions(name, data)
    plain, secret = {}, {}

    def one(item):
        key = item["key"]
        while True:
            if item["secret"]:
                has, optional = registry._set(stored.get(key)), "default" in item
                value = lib.ask_secret(item["question"] + (". Enter keeps the one you typed before" if has else
                                                           ". Enter leaves it empty" if optional else ""))
                if value:
                    secret[key] = value
                if value or has or optional:
                    return
            else:
                try:
                    value = check_value(item, lib.ask(item["question"], now.get(key) or offer.get(key) or item.get("default", "")))
                except Stop as e:
                    print(e)
                    continue
                if value:
                    plain[key] = value
                if value or "default" in item:
                    return
            print("This one is needed.")

    print("\n%s. %s" % (data["title"], "Its password is stored in local/secrets/%s.json, for your user only." % name))
    for item in data["config"]:
        if "default" not in item:
            one(item)
    rest = [c for c in data["config"] if "default" in c]
    if rest:
        print("\nThese usually stay as they are:")
        for c in rest:
            state = ("set" if registry._set(stored.get(c["key"])) else "not set") if c["secret"] else \
                now.get(c["key"]) or offer.get(c["key"]) or c["default"] or "not set"
            print("  - %s: %s" % (c["question"], state))
        if lib.ask_yes("Change one of these?", False):
            for item in rest:
                one(item)
        else:
            plain.update({k: v for k, v in offer.items() if v and k not in now and k not in plain})
    return plain, secret


# ---------- the block and the allow list ----------
def list_tools(name, data):
    """Start the connector in a throwaway folder, with a made-up address and made-up secrets, and ask
    which tools it has. No device is contacted and no real secret is used."""
    sys.path.insert(1, registry.path("connectors"))
    import smoketest
    values = manifest.made_up_values(data)
    values.update({k: v for k, v in plain_values(name, data).items() if k != (data.get("probe") or {}).get("host_key")})
    secret_keys = {c["key"] for c in data["config"] if c["secret"]}
    with tempfile.TemporaryDirectory(prefix="network-agent-", ignore_cleanup_errors=True) as root:
        os.makedirs(os.path.join(root, "local", "secrets"))
        with open(os.path.join(root, "local", "secrets", name + ".json"), "w", encoding="utf-8") as f:
            json.dump({k: v for k, v in values.items() if k in secret_keys}, f)
        with open(os.path.join(root, ".env"), "w", encoding="utf-8") as f:
            f.write("%s=no\n%s=%s\n" % (lib.CHANGES, lib.TOKEN, "00" * 32))
        env = {k: v for k, v in os.environ.items() if k not in values}
        env.update({k: v for k, v in values.items() if k not in secret_keys}, PYTHONDONTWRITEBYTECODE="1")
        client, names, cursor = smoketest.Client([lib.venv_python(name), LAUNCH, name, "--root", root], env, root), [], None
        try:
            client.request("initialize", {"protocolVersion": smoketest.PROTOCOL, "capabilities": {},
                                          "clientInfo": {"name": "setup", "version": "1"}}, 90)
            client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            while True:
                page = client.request("tools/list", {"cursor": cursor} if cursor else {}, 60)
                names += [t["name"] for t in page.get("tools", [])]
                cursor = page.get("nextCursor")
                if not cursor:
                    return names
        except smoketest.TestError as e:
            raise Stop("%s doesn't start, so it stays switched off: %s\n    %s" % (name, e, "\n    ".join(client.errors[-6:])))
        finally:
            client.close()


def its_rule(name):
    return lambda rule: rule == "mcp__" + name or str(rule).startswith("mcp__%s__" % name)


def switch_on(name, data):
    """Write the block and the allow list."""
    if options.dry_run:
        tools = ["*"]  # nothing is started, so the names aren't known
    else:
        tools = list_tools(name, data)
    env = {c["key"]: c["default"] for c in data["config"] if not c["secret"] and c.get("default")}
    env.update(plain_values(name, data))
    document = lib.load(MCP, {})
    document.setdefault("mcpServers", {})[name] = {"command": lib.venv_python(name), "args": [LAUNCH, name], "env": env}
    lib.save(MCP, document)
    lib.change_allow_list(["mcp__%s__%s" % (name, t) for t in tools], its_rule(name))
    if os.path.isfile(noted_file(name)):
        os.remove(noted_file(name))
    print("%s is on: its block is in .mcp.json, and %s on the allow list."
          % (name, "all its tools are" if options.dry_run else "its %d tools are" % len(tools)))


def switch_off(name):
    document, changed = lib.load(MCP, {}), False
    if name in (document.get("mcpServers") or {}):
        del document["mcpServers"][name]
        if document["mcpServers"] or len(document) > 1:
            lib.save(MCP, document)
        else:
            os.remove(MCP)
        changed = True
    return lib.change_allow_list((), its_rule(name)) or changed


def finish(name, data, changed):
    """Switch the connector on when nothing is missing any more. Returns the exit code."""
    secret, plain = missing_keys(name, data)
    if secret or plain:
        switch_off(name)
        print("%s is not on yet. It needs %s." % (name, ", ".join(secret + plain)))
        if plain and not secret:
            print("The agent can give plain settings: %s --set %s=..." % (lib.agent_line("connectors.py", "configure", name), plain[0]))
        print("The user runs this in their own terminal, and types it there:")
        print("  " + lib.person_line("connectors.py", "configure", name))
        return PERSON
    allow = (registry.read_json(registry.path(".claude", "settings.local.json"), {}).get("permissions") or {}).get("allow") or []
    here = registry.mcp_blocks().get(name, {}).get("command") == lib.venv_python(name)  # not so after the folder was moved
    if not changed and here and any(its_rule(name)(r) for r in allow):
        test = registry.sign_in_tests().get(name) or {}
        if test.get("passed") is not False:
            print("%s is on already; nothing changed." % name)
            return 0
        print("%s is on already; nothing changed. But its last sign-in test failed on %s. To correct the address or the password, "
              "the user runs this in their own terminal:" % (name, test.get("date")))
        print("  " + lib.person_line("connectors.py", "configure", name))
        print("If both are right and the device was only away, test it again: %s" % lib.agent_line("connectors.py", "test", name))
        return 1
    switch_on(name, data)
    code = self_test(name, data, first=True)
    print("Its tools appear in a new session. Approve %s when Claude Code asks." % name)
    switch_on_companion(data)
    return code


def switch_on_companion(data):
    """An outside package gets find_option and refresh_map from a companion connector: it goes on with it."""
    name = data.get("companion")
    if not name:
        return
    companion, changed = activate(name)
    if changed or name not in registry.mcp_blocks():
        switch_on(name, companion)
        print("%s is on too: it gives %s find_option and refresh_map." % (name, data["name"]))


def switch_off_companion(data):
    """Off again with the last package it serves."""
    name = data.get("companion")
    served = [m for m in registry.connectors("active") if m.get("companion") == name and m["name"] != data["name"]]
    if name and not served and (is_active(name) or name in registry.mcp_blocks()):
        cmd_archive(argparse.Namespace(name=name))


# ---------- the self-test ----------
def self_test(name, data, first=False):
    """Run the manifest's self-test. Where wrong sign-ins can lock the device, ask first."""
    if options.dry_run:
        print("  Dry run: no sign-in test.")
        return 0
    if data["lockout"] and not lib.allowed("Sign in to %s once, as a test? Many wrong passwords can lock the account there." % data["title"],
                                           lib.agent_line("connectors.py", "test", name)):
        return 0 if first else PERSON
    print("Signing in once ...", flush=True)
    try:
        done = subprocess.run([lib.venv_python(name), LAUNCH, name, "--selftest"], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=180, stdin=subprocess.DEVNULL, cwd=registry.ROOT,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1"))
    except subprocess.TimeoutExpired:
        raise Stop("The self-test of %s didn't end within 3 minutes and was stopped." % name)
    text = done.stdout + done.stderr
    for value in sorted(registry.secret_values(), key=len, reverse=True):
        text = text.replace(value, "***")
    print("  " + text.strip().replace("\n", "\n  "))
    if done.returncode and re.search(r"\bHTTP (?:Error )?429\b|429 Too Many|too many sign-ins", text, re.I):
        print("The device had too many sign-ins in a row. That says nothing about the password: test again in a few minutes.")
        return 1
    note_test(name, not done.returncode)
    if done.returncode:
        print("The self-test of %s failed. If the password was refused, type it again: %s"
              % (name, lib.person_line("connectors.py", "configure", name)))
    return 1 if done.returncode else 0


def is_locked(name):
    state = registry.read_json(registry.path("network", "health", "lockout_state.json"), {})
    return any(k.split("/")[0] == name and isinstance(v, dict) and v.get("latched") for k, v in state.items()) if isinstance(state, dict) else True


def clear_lock(name):
    """After a new password: forget that the old one was refused."""
    if is_locked(name) and not options.dry_run:
        done = subprocess.run([sys.executable, LAUNCH, name, "--clear-lockout"], capture_output=True, text=True, errors="replace",
                              stdin=subprocess.DEVNULL, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        print((done.stdout + done.stderr).strip())


# ---------- commands ----------
def activate(name, pairs=(), line=None):
    source, target = folder(name, "archive"), folder(name, "active")
    if not os.path.isdir(source):
        raise Stop("There is no connector called %s. See: %s" % (name, lib.agent_line("connectors.py", "list")), USAGE)
    data = read_manifest(name, "archive")
    plain = given_settings(data, pairs)
    files = [os.path.relpath(os.path.join(base, f), source) for base, folders, some in os.walk(source) for f in some
             if "__pycache__" not in base]
    old = [f for f in files if not os.path.isfile(os.path.join(target, f))
           or not filecmp.cmp(os.path.join(source, f), os.path.join(target, f), shallow=False)]
    changed = bool(old)
    if old:
        print("%s connectors/active/%s/." % ("Renewing" if is_active(name) else "Copying it to", name))
        for f in old:
            os.makedirs(os.path.dirname(os.path.join(target, f)), exist_ok=True)
            shutil.copyfile(os.path.join(source, f), os.path.join(target, f))
    if lib.TOKEN in data["start"]["env"]:
        lib.ensure_token_key()
    answers = answered_settings(name, data)
    changed = store(name, dict(answers[0], **plain), answers[1]) or changed
    changed = lib.build_venv(name, data["requires"], line or lib.agent_line("connectors.py", "activate", name)) or changed
    return data, changed


def cmd_activate(a):
    data, changed = activate(a.name, a.set)
    if options.typing and any(missing_keys(a.name, data)):
        data, more = configure(a.name)
        changed = changed or more
    return finish(a.name, data, changed)


def configure(name, pairs=()):
    data = need_active(name)
    plain, secret = answered_settings(name, data)
    plain.update(given_settings(data, pairs))
    if options.typing and not pairs:
        plain, secret = ask_settings(name, data)
    before = registry.secrets_of(name)
    changed = store(name, plain, secret)
    if any(before.get(k) != v for k, v in secret.items()):
        clear_lock(name)
    if not any(missing_keys(name, data)):
        if lib.TOKEN in data["start"]["env"]:
            lib.ensure_token_key()
        changed = lib.build_venv(name, data["requires"], lib.agent_line("connectors.py", "activate", name)) or changed
    return data, changed


def cmd_configure(a):
    data, changed = configure(a.name, a.set)
    return finish(a.name, data, changed)


def cmd_archive(a):
    name = a.name
    old = manifest.load(folder(name, "active")) if is_active(name) else {}
    target, venv = folder(name, "active"), os.path.join(lib.LOCAL, "venvs", name)
    secret = os.path.join(lib.LOCAL, "secrets", name + ".json")
    was_on = switch_off(name)
    note_test(name, None)
    there = [p for p in (secret, venv, target) if os.path.exists(p)]
    if not there and not was_on:
        print("%s is off already; nothing changed." % name)
        return 0

    def writable(remove, path, _):  # Windows won't delete a read-only file
        os.chmod(path, stat.S_IWRITE)
        remove(path)
    for path in there:
        try:
            os.remove(path) if os.path.isfile(path) else shutil.rmtree(path, onexc=writable)
        except OSError:
            raise Stop("%s is off, but %s is still in use. Close the Claude Code session that uses it, then run this again."
                       % (name, os.path.relpath(path, registry.ROOT)))
    for empty in (os.path.dirname(target),):
        if os.path.isdir(empty) and not os.listdir(empty):
            os.rmdir(empty)
    print("%s is off. Its block, its tools on the allow list, its saved settings and secrets, and its environment are gone." % name)
    if old.get("companion"):
        switch_off_companion(old)
    if name == manifest.CORE:
        print("This was the core connector: without it the agent can't read your UniFi network.")


def cmd_test(a):
    data = need_active(a.name)
    if any(missing_keys(a.name, data)):
        return finish(a.name, data, False)
    if a.name not in registry.mcp_blocks() or not (options.dry_run or lib.venv_ready(a.name, data["requires"])):
        raise Stop("%s isn't complete yet. Run: %s" % (a.name, lib.agent_line("connectors.py", "activate", a.name)))
    return self_test(a.name, data)


def cmd_renew(a):
    """Bring every connector that is on up to the files that ship now: copy them, rebuild an environment whose
    packages changed, list its tools again for the allow list, and switch on companions. Settings and secrets
    stay, and nothing signs in."""
    names = [m["name"] for m in registry.connectors("active") if not m.get("error")]
    failed = []
    for name in names:
        try:
            if os.path.isdir(folder(name, "archive")):
                data, _ = activate(name)
            else:
                data = read_manifest(name)
            if name not in registry.mcp_blocks() or any(missing_keys(name, data)):
                print("%s still needs settings or a password; left as it is." % name)
                continue
            switch_on(name, data)
            switch_on_companion(data)
        except Stop as e:
            failed.append(name)
            print("%s: %s" % (name, e))
    if not names:
        print("No connector is switched on.")
    else:
        print("New and changed tools appear in a new session.")
    return 1 if failed else 0


def cmd_list(a):
    active = {m["name"] for m in registry.connectors("active")}
    for m in sorted(registry.connectors("archive") + [m for m in registry.connectors("active")
                    if not os.path.isdir(folder(m["name"], "archive"))], key=lambda m: (m["name"] not in active, m["name"])):
        name = m["name"]
        if name not in active:
            state = "off"
        else:
            needs = [] if m.get("error") else sum(missing_keys(name, m), [])
            state = "needs " + ", ".join(needs) if needs else "on" if name in registry.mcp_blocks() else "needs: activate again"
        print("%-14s | %-26s | %s" % (name, state, m.get("error") or m["title"]))


def check(name=None):
    """What is set, by name only."""
    for m in [need_active(name)] if name else [m for m in registry.connectors("active") if not m.get("error")]:
        plain, stored = plain_values(m["name"], m), registry.secrets_of(m["name"])
        print("%s: %s" % (m["name"], "on" if m["name"] in registry.mcp_blocks() else "not on yet"))
        for c in m["config"]:
            is_set = registry._set(stored.get(c["key"])) if c["secret"] else c["key"] in plain
            print("  %-32s %s%s" % (c["key"], "set" if is_set else "standard" if c.get("default") else "not set, optional"
                                    if "default" in c else "MISSING", ", secret" if c["secret"] else ""))
        print("  %-32s %s" % ("environment", "built" if lib.venv_ready(m["name"], m["requires"]) else "MISSING"))
    if not name and not registry.connectors("active"):
        print("No connector is switched on.")


def main():
    common = lib.common_options()
    p = argparse.ArgumentParser(prog="connectors.py", description=__doc__, parents=[common],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command")
    sub.add_parser("list", parents=[common])
    sub.add_parser("renew", parents=[common])
    for command in ("activate", "archive", "configure", "test"):
        s = sub.add_parser(command, parents=[common])
        s.add_argument("name")
        if command in ("activate", "configure"):
            s.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    a = p.parse_args()
    lib.read_options(a)
    if options.check:
        return check(getattr(a, "name", None))
    if not a.command:
        p.print_usage()
        return USAGE
    if a.command != "list":
        lib.guard_dry_run()
    code = globals()["cmd_" + a.command](a)
    if a.command != "list" and os.path.isfile(os.path.join(lib.LOCAL, "first-run.json")):
        lib.update_first_run()
    return code


if __name__ == "__main__":
    lib.run_tool(main)
