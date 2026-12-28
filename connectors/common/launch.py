#!/usr/bin/env python3
"""Start a connector: `python connectors/common/launch.py <name>`.

Run it with the connector's own interpreter (local/venvs/<name>/), as its block
in `.mcp.json` does. It

  1. takes the plain values from the environment (the block in `.mcp.json`),
     or the default in the manifest,
  2. loads the secrets from local/secrets/<name>.json,
  3. loads the key that signs confirm tokens from .env,
  4. sets every switch in the manifest from AGENT_MAY_CHANGE in .env:
     on for yes, off for anything else or when it is missing,
  5. starts the server.

It never prints a secret, and refuses to start while a required value is
missing. Messages go to stderr, because stdout belongs to the MCP protocol.

Options:
  --check          show which values are set and how the switches stand, then stop
  --selftest       run the connector's self-test instead of the server
  --clear-lockout  forget a rejected sign-in, after the password is corrected
  --from <where>   "active" (default) or "archive"
  --root <dir>     folder that holds .env, .mcp.json, local/ and network/;
                   without it, the folder that connectors/ is in. The environment
                   can't choose it, because .env there decides about changes.
"""
import argparse
import json
import os
import re
import runpy
import subprocess
import sys
from pathlib import Path

COMMON = Path(__file__).resolve().parent
if str(COMMON) not in sys.path:
    sys.path.insert(0, str(COMMON))
import manifest  # noqa: E402

ROOT_KEY = "NETWORK_AGENT_ROOT"
MAY_CHANGE_KEY = "AGENT_MAY_CHANGE"
YES = ("yes", "true", "on", "1")
PYTHON = "python" if os.name == "nt" else "python3"


class LaunchError(Exception):
    """A plain reason why the connector can't start."""


HOME = COMMON.parent.parent


def read_env_file(root):
    """KEY=VALUE lines of <root>/.env as a dict; {} when there is none."""
    try:
        text = (Path(root) / ".env").read_text(encoding="utf-8-sig")
    except OSError:
        return {}
    except UnicodeError:
        raise LaunchError(".env can't be read: save it as UTF-8 text")
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        else:
            value = re.sub(r"(^|\s+)#.*$", "", value)
        values[key] = value
    return values


def may_change(root):
    """The person's one answer. Only .env counts, and only a clear yes."""
    return read_env_file(root).get(MAY_CHANGE_KEY, "").strip().lower() in YES


def switch_values(data, changes_on):
    return {s["key"]: s["on"] if changes_on else s["off"] for s in data["switches"]}


def read_secrets(name, root):
    path = Path(root) / "local" / "secrets" / (name + ".json")
    try:
        values = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        # Never quote the file: a parse error can carry a piece of a secret.
        raise LaunchError("local/secrets/%s.json can't be read (%s)" % (name, type(e).__name__))
    if not isinstance(values, dict):
        raise LaunchError("local/secrets/%s.json must hold one JSON object" % name)
    return {k: v for k, v in values.items() if isinstance(v, str) and v}


def mcp_block_env(name, root):
    """The plain values in `.mcp.json`, for a self-test run outside Claude Code."""
    try:
        document = json.loads((Path(root) / ".mcp.json").read_text(encoding="utf-8-sig"))
        block = document["mcpServers"][name].get("env") or {}
        return {k: str(v) for k, v in block.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def resolve(name, data, root):
    """Work out the server's settings. Returns (values, missing, changes_on)."""
    block, secrets, env_file = mcp_block_env(name, root), read_secrets(name, root), read_env_file(root)
    values, missing = {}, []
    for item in data["config"]:
        key = item["key"]
        if item["secret"]:
            value = secrets.get(key, "")
        else:
            value = os.environ.get(key) or block.get(key) or item.get("default", "")
        if "\x00" in value:
            raise LaunchError("%s holds a character that no setting can have; run configure "
                              "again" % key)
        if value and key.endswith("_PORT") and not (value.isdecimal() and 0 < int(value) < 65536):
            raise LaunchError("%s must be a port number, 1-65535" % key)
        if value:
            values[key] = value
        elif manifest.is_required(item):
            missing.append(key)
    if manifest.TOKEN_KEY in data["start"]["env"]:
        token_key = env_file.get(manifest.TOKEN_KEY, "")
        if token_key:
            values[manifest.TOKEN_KEY] = token_key
        else:
            missing.append(manifest.TOKEN_KEY)
    changes_on = may_change(root)
    values.update(switch_values(data, changes_on))
    return values, missing, changes_on


def apply_environment(data, values, root):
    """Put the settings in this process's environment. Any other variable that
    shares a prefix with the connector's own is dropped, so that a stray
    setting can't turn on what a switch turned off. CONFIG_PATH goes too: the
    UniFi servers would load that file in place of their own."""
    prefixes = tuple({k.split("_")[0] + "_" for k in data["start"]["env"]
                      if k != manifest.TOKEN_KEY})
    for key in [k for k in os.environ
                if k.upper().startswith(prefixes) or k.upper() in (manifest.TOKEN_KEY, "CONFIG_PATH")]:
        del os.environ[key]
    os.environ.update(values)
    os.environ[ROOT_KEY] = str(Path(root).resolve())


def missing_message(name, missing):
    lines = ["%s can't start: %s missing." % (name, ", ".join(missing))]
    if manifest.TOKEN_KEY in missing:
        lines.append("%s belongs in .env; setup writes it: %s setup/setup.py"
                     % (manifest.TOKEN_KEY, PYTHON))
    if [k for k in missing if k != manifest.TOKEN_KEY]:
        lines.append("Run in your own terminal: %s setup/connectors.py configure %s"
                     % (PYTHON, name))
    return "\n".join(lines)


def extend_server():
    """Just before one of our own servers starts answering: give it find_option and refresh_map if it has none (a
    connector from before 1.1.2), and the tools that the agent added for it (connectors/mine/tools/<name>/)."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        return
    real = FastMCP.run

    def run(mcp, *args, **kwargs):
        name = os.environ.get("NETWORK_AGENT_CONNECTOR", "")
        try:
            own_tools(mcp, name, sys._getframe(1).f_globals)
            # smoketest.py turns this off, so that it sees what the connector brings by itself
            if not os.environ.get("NETWORK_AGENT_BARE") and "find_option" not in {t.name for t in mcp._tool_manager.list_tools()}:
                import option_map
                option_map.attach(mcp, name)
        except Exception as e:  # the connector's own tools matter more
            print("launch: the extra tools of %s are left out (%s: %s)" % (name, type(e).__name__, e), file=sys.stderr)
        return real(mcp, *args, **kwargs)

    FastMCP.run = run


def own_tools(mcp, name, server):
    """Load each tool file that scripts/add_tool.py put there. It sees the server's own names, such as `mcp`."""
    folder = COMMON.parent / "mine" / "tools" / name
    for file in sorted(folder.glob("*.py")) if folder.is_dir() else []:
        if file.name.endswith("_test.py"):
            continue
        try:
            code = compile(file.read_text(encoding="utf-8"), str(file), "exec")
            exec(code, dict(server, mcp=mcp, __file__=str(file)))
        except Exception as e:
            print("launch: the added tool %s is left out (%s: %s)" % (file.name, type(e).__name__, e), file=sys.stderr)


def run_server(folder, data):
    """Run the start command. A Python server runs inside this process, so
    there is no second process to leave behind on any system."""
    command, args = data["start"]["command"], list(data["start"]["args"])
    if command == "python" and args and args[0] == "-m":
        # Installed package: it gets no view of the shared folder.
        sys.path[:] = [p for p in sys.path if p != str(COMMON)]
        sys.argv = args[1:]
        runpy.run_module(args[1], run_name="__main__", alter_sys=True)
        return 0
    if command == "python":
        script = str(folder / args[0])
        sys.path.insert(0, str(folder))
        sys.argv = [script] + args[1:]
        runpy.run_path(script, run_name="__main__")
        return 0
    # Any other command comes from the connector's own environment only.
    bin_dir = Path(sys.executable).parent
    for candidate in (bin_dir / (command + ".exe"), bin_dir / command):
        if candidate.is_file():
            return subprocess.call([str(candidate)] + args)
    raise LaunchError("'%s' is not installed in this connector's environment" % command)


def prepare_selftest(folder, offline=False):
    """For selftest.py: the same settings as the server, but every switch off.
    With offline, made-up settings that reach no device. Returns the manifest."""
    folder = Path(folder).resolve()
    data = manifest.load(folder)
    if offline:
        import tempfile
        root = tempfile.mkdtemp(prefix="connector-offline-")
        values = manifest.made_up_values(data)
        if manifest.TOKEN_KEY in data["start"]["env"]:
            values[manifest.TOKEN_KEY] = os.urandom(32).hex()
    else:
        # launch.py --selftest names the root here. A wrong one can't switch
        # changes on: a self-test keeps every switch off.
        root = Path(os.environ.get(ROOT_KEY) or HOME)
        try:
            values, missing, _ = resolve(folder.name, data, root)
        except LaunchError as e:
            sys.exit("SELFTEST_FAIL: %s" % e)
        if missing:
            sys.exit("SELFTEST_FAIL: " + missing_message(folder.name, missing))
    values.update(switch_values(data, False))
    apply_environment(data, values, root)
    return data


def show(name, data, values, missing, changes_on):
    print("%s (%s)" % (data["title"], name))
    for item in data["config"]:
        key = item["key"]
        state = ("set" if key in values else
                 "MISSING" if key in missing else "not set (optional)")
        print("  %-34s %s%s" % (key, state, ", secret" if item["secret"] else ""))
    if manifest.TOKEN_KEY in data["start"]["env"]:
        print("  %-34s %s" % (manifest.TOKEN_KEY,
                              "MISSING" if manifest.TOKEN_KEY in missing else "set, secret"))
    print("  %s: %s" % (MAY_CHANGE_KEY, "yes" if changes_on else "no"))
    for item in data["switches"]:
        print("  switch %-34s %s" % (item["key"], values[item["key"]]))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="launch.py", description="Start a connector.")
    parser.add_argument("name")
    parser.add_argument("--from", dest="where", choices=("active", "archive", "mine"), default="active")
    parser.add_argument("--root")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--clear-lockout", action="store_true")
    options = parser.parse_args(argv)
    root = Path(options.root).resolve() if options.root else HOME

    try:
        folder = manifest.connector_dir(options.name, options.where)
        if not folder.is_dir():
            raise LaunchError(
                "%s is not switched on. Switch it on with: %s setup/connectors.py activate %s"
                % (options.name, PYTHON, options.name))
        data = manifest.load(folder)
        problems = manifest.check(data)
        if problems:
            raise LaunchError("connector.json of %s is not right: %s"
                              % (options.name, "; ".join(problems)))
        if options.clear_lockout:
            os.environ[ROOT_KEY] = str(root)
            import home_mcp_common
            try:
                intact = home_mcp_common.FailClosedLatch(options.name).clear()
            except (home_mcp_common.GateError, OSError) as e:
                raise LaunchError("the sign-in lock can't be cleared: %s" % e)
            print("%s: the sign-in lock is cleared." % options.name)
            if not intact:
                print("The file with the locks was damaged, so the locks of the other connectors "
                      "are gone too. Correct any other rejected password before you use it.")
            return 0
        values, missing, changes_on = resolve(options.name, data, root)
        if options.check:
            show(options.name, data, values, missing, changes_on)
            return 1 if missing else 0
        if missing:
            raise LaunchError(missing_message(options.name, missing))
        if options.selftest:
            os.environ[ROOT_KEY] = str(root)
            script = folder / data["selftest"].split()[1]
            return subprocess.call([sys.executable, str(script)] + data["selftest"].split()[2:],
                                   cwd=str(folder))
        apply_environment(data, values, root)
        os.environ["NETWORK_AGENT_CONNECTOR"] = options.name
        if data["kind"] == "custom":
            extend_server()
        if data["kind"] == "upstream" and data["lockout"]:
            # The custom servers check this lock themselves; these can't.
            import home_mcp_common
            try:
                home_mcp_common.FailClosedLatch(options.name).check()
            except home_mcp_common.GateError as e:
                raise LaunchError(e.user_message)
        return run_server(folder, data)
    except (LaunchError, manifest.ManifestError) as e:
        print("launch: %s" % e, file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
