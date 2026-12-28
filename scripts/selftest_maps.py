#!/usr/bin/env python3
"""selftest_maps.py - every connector's map, built from its stand-in device and asked.

For each connector with a standin.py it starts the stand-in on this computer, starts the connector through
connectors/common/launch.py in a temporary folder, builds the map with refresh_map and asks find_option: for a deep
option, for a made-up one (it has to say unknown) and, where the stand-in has one, for an option that appears after a
step. Reaches no device. Run: python scripts/selftest_maps.py [<name> ...]     Ends with SELFTEST_OK or FAILED.

The interpreter is --python, else this one. It needs the packages the connectors need (mcp, httpx).

standin.py has:
  start()   -> (plain settings, secrets, stop, state)
  prepare(root, plain, secrets), patch(project, plain), extra_checks(call, root, state)   all optional
  CHECKS    = {"deep": (words, part of the id), "made_up": words, "appears_after": (words, part of the id) or None,
               "systems": [(connector-argument for find_option, words, id), ...]  only for a companion}
"""
import argparse
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "connectors"))
sys.path.insert(0, str(REPO / "connectors" / "common"))
import manifest  # noqa: E402
import smoketest  # noqa: E402

RESULTS = []


def check(label, ok, seen=""):
    RESULTS.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + label + ("" if ok else "\n      " + str(seen)[:1500].replace("\n", "\n      ")))


def load_standin(folder):
    spec = importlib.util.spec_from_file_location("standin_" + folder.name.replace("-", "_"), folder / "standin.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def call(client, tool, **arguments):
    result = client.request("tools/call", {"name": tool, "arguments": arguments}, 120)
    return "\n".join(c.get("text", "") for c in result.get("content", []))


def first_entry(text):
    """The first match of a find_option answer."""
    return text.split("\n2. ")[0]


def run(name, python):
    folder = manifest.connector_dir(name, "archive")
    data = manifest.load(folder)
    standin = load_standin(folder)
    plain, secrets, stop, state = standin.start()
    with tempfile.TemporaryDirectory(prefix="maps-", ignore_cleanup_errors=True) as temp:
        root = Path(temp)
        (root / "local" / "secrets").mkdir(parents=True)
        (root / "local" / "secrets" / (name + ".json")).write_text(json.dumps(secrets), encoding="utf-8")
        (root / ".env").write_text("AGENT_MAY_CHANGE=no\n%s=%s\n" % (manifest.TOKEN_KEY, os.urandom(32).hex()), encoding="utf-8")
        if hasattr(standin, "prepare"):  # a companion reads the settings of the connectors it serves
            standin.prepare(root, plain, secrets)
        project = REPO
        if hasattr(standin, "patch"):  # an address that no setting can change is patched in a throwaway copy
            project = root / "project"
            shutil.copytree(REPO / "connectors", project / "connectors", ignore=shutil.ignore_patterns("__pycache__", "active", "mine"))
            standin.patch(project, plain)
        keys = {c["key"] for c in data["config"]}
        env = {k: v for k, v in os.environ.items() if k not in keys}
        env.update(plain, PYTHONDONTWRITEBYTECODE="1")
        client = smoketest.Client([python, str(project / "connectors" / "common" / "launch.py"), name, "--from", "archive",
                                   "--root", str(root)], env, str(root))
        try:
            client.request("initialize", {"protocolVersion": smoketest.PROTOCOL, "capabilities": {},
                                          "clientInfo": {"name": "selftest_maps", "version": "1"}}, 90)
            client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            tools = [t["name"] for t in client.request("tools/list", {}, 60).get("tools", [])]
            check("%s: it has both tools" % name, {"find_option", "refresh_map"} <= set(tools), tools)
            checks = standin.CHECKS
            for system, words, wanted in checks.get("systems", [(None, *checks["deep"])]):
                extra = {"system": system} if system else {}
                built = call(client, "refresh_map", **extra)
                made = root / "local" / "maps" / ((system or name) + ".json")
                check("%s: refresh_map builds the map from the device" % (system or name), made.is_file(), built)
                out = call(client, "find_option", words=words, **extra)
                check("%s: find_option finds \"%s\"" % (system or name, words),
                      "id " + wanted in out and "[unknown]" not in first_entry(out), out)
                out = call(client, "find_option", words=checks["made_up"], **extra)
                check("%s: a made-up option is unknown, with where to look" % (system or name),
                      "STATE: unknown" in out and "Where to look next" in out and "[absent]" not in out, out)
            if checks.get("appears_after"):
                words, wanted = checks["appears_after"]
                out = call(client, "find_option", words=words)
                check("%s: \"%s\" appears after a step" % (name, words), "[appears_after:" in first_entry(out) and "id " + wanted in out, out)
            for extra_check in getattr(standin, "extra_checks", lambda *a: [])(lambda t, **a: call(client, t, **a), root, state):
                check("%s: %s" % (name, extra_check[0]), extra_check[1], extra_check[2] if len(extra_check) > 2 else "")
        except smoketest.TestError as e:
            check("%s: it starts and answers" % name, False, "\n".join([str(e)] + client.errors))
        finally:
            client.close()
            stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("names", nargs="*")
    parser.add_argument("--python", default=sys.executable)
    a = parser.parse_args()
    archive = REPO / "connectors" / "archive"
    names = a.names or sorted(p.name for p in archive.iterdir() if (p / "standin.py").is_file())
    for name in names:
        run(name, a.python)
    good = RESULTS and all(RESULTS)
    print("SELFTEST_OK maps checks=%d/%d" % (sum(RESULTS), len(RESULTS)) if good else "FAILED maps checks=%d/%d" % (sum(RESULTS), len(RESULTS)))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
