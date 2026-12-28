#!/usr/bin/env python3
"""selftest_firstrun.py - a whole first run in an empty copy of the project, with stand-in devices.

  python scripts/selftest_firstrun.py [--keep]

It copies the tracked files to a temporary folder, starts a stand-in on this computer for every connector, and then does
what a first run does: setup/setup.py, what /first-scan runs for each connector (setup/connectors.py activate), and, in
"a new session" (each server started exactly as .mcp.json says), what /maps does: renew, refresh_map, find_option.

It installs the connectors' packages (from the package index, into the copy) and reaches no device. It needs the
packages of the stand-ins: mcp, httpx, paramiko, websockets, in the versions the connectors pin. Ends with SELFTEST_OK
or FAILED.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "connectors"))
sys.path.insert(0, str(REPO / "connectors" / "common"))
sys.dont_write_bytecode = True
import manifest  # noqa: E402
import smoketest  # noqa: E402

RESULTS = []
UNIFI = ("unifi-network", "unifi-access", "unifi-protect")


def check(label, ok, seen=""):
    RESULTS.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + label + ("" if ok else "\n      " + str(seen)[-2500:].replace("\n", "\n      ")), flush=True)


def standin_of(project, name):
    spec = importlib.util.spec_from_file_location("standin_" + name.replace("-", "_"), project / "connectors" / "archive" / name / "standin.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def copy_project(target):
    files = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    for name in filter(None, files):
        to = target / name
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, to)


def run(project, *words):
    done = subprocess.run([sys.executable, *words], cwd=project, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          stdin=subprocess.DEVNULL, timeout=900, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1"))
    return done.returncode, done.stdout + done.stderr


class Session:
    """One server of a new session, started as .mcp.json says."""

    def __init__(self, project, name):
        block = json.loads((project / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"][name]
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **block.get("env", {}))
        self.client = smoketest.Client([block["command"], *block["args"]], env, str(project))
        self.client.request("initialize", {"protocolVersion": smoketest.PROTOCOL, "capabilities": {},
                                           "clientInfo": {"name": "selftest_firstrun", "version": "1"}}, 120)
        self.client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.tools = [t["name"] for t in self.client.request("tools/list", {}, 90).get("tools", [])]

    def call(self, tool, **arguments):
        result = self.client.request("tools/call", {"name": tool, "arguments": arguments}, 180)
        return "\n".join(c.get("text", "") for c in result.get("content", []))


def main():
    temp = Path(tempfile.mkdtemp(prefix="firstrun-"))
    project = temp / "Network Agent"
    stops = []
    try:
        copy_project(project)
        names = sorted(p.name for p in (project / "connectors" / "archive").iterdir() if (p / "standin.py").is_file())
        standins, answers, plain_of = {}, {}, {}
        for name in names:
            standin = standins[name] = standin_of(project, name)
            plain, secrets, stop, _state = standin.start()
            stops.append(stop)
            if hasattr(standin, "patch"):
                standin.patch(project, plain)
            # a stand-in may also hand back values of its own, for patch(): only real settings are typed in
            items = {c["key"]: c for c in manifest.load(project / "connectors" / "archive" / name)["config"]}
            plain_of[name] = {k: v for k, v in plain.items() if k in items and not items[k]["secret"]}
            answers[name] = {k: v for k, v in dict(plain, **secrets).items() if k in items}
        # the three outside UniFi packages share the companion's stand-in console
        options = standins["unifi-options"]
        host, port = options._ADDRESS[-1]
        for name in UNIFI:
            prefix = options.SYSTEMS[name][0]
            plain_of[name] = {prefix + "_HOST": host, prefix + "_PORT": str(port)}
            answers[name] = dict(plain_of[name], **{prefix + "_USERNAME": options.standin_console.USER,
                                                    prefix + "_PASSWORD": options.standin_console.PASSWORD})
        answers_file = temp / "answers.json"
        answers_file.write_text(json.dumps({"changes": "no", "connectors": answers}), encoding="utf-8")

        print("== setup")
        code, out = run(project, "setup/setup.py", "--answers", str(answers_file), "--yes")
        check("setup finishes and switches unifi-network on", code in (0, 1) and "Setup is finished" in out, out)

        print("== first scan: switch on the connectors that fit")
        for name in [n for n in names if n != "unifi-options"] + ["unifi-access", "unifi-protect"]:
            if name == manifest.CORE:
                continue
            settings = [x for k, v in plain_of[name].items() for x in ("--set", "%s=%s" % (k, v))]
            code, out = run(project, "setup/connectors.py", "activate", name, *settings, "--answers", str(answers_file), "--yes")
            check("activate %s" % name, code in (0, 1) and "%s is on" % name in out, out)

        print("== /maps")
        code, out = run(project, "setup/connectors.py", "renew")
        check("renew: every connector that is on is up to date", code == 0, out)
        on = json.loads((project / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
        check("every connector has its block", set(names) | set(UNIFI) <= set(on), sorted(on))
        allow = json.loads((project / ".claude" / "settings.local.json").read_text(encoding="utf-8"))["permissions"]["allow"]
        for name in sorted(on):
            try:
                session = Session(project, name)
            except smoketest.TestError as e:
                check("%s: it starts in a new session" % name, False, e)
                continue
            try:
                if name in UNIFI:
                    check("%s: it starts in a new session, %d tools" % (name, len(session.tools)), session.tools)
                    continue
                check("%s: it starts with find_option and refresh_map, both allowed" % name,
                      all(t in session.tools and "mcp__%s__%s" % (name, t) in allow for t in ("find_option", "refresh_map")), session.tools)
                checks = standins[name].CHECKS
                for system, words, wanted in checks.get("systems", [(None, *checks["deep"])]):
                    label, extra = system or name, {"system": system} if system else {}
                    built = session.call("refresh_map", **extra)
                    check("%s: refresh_map builds the map" % label, (project / "local" / "maps" / (label + ".json")).is_file(), built)
                    out = session.call("find_option", words=words, **extra)
                    check("%s: finds \"%s\"" % (label, words), "id " + wanted in out, out)
                    out = session.call("find_option", words=checks["made_up"], **extra)
                    check("%s: a made-up option is unknown" % label, "STATE: unknown" in out and "[absent]" not in out, out)
                if checks.get("appears_after"):
                    words, wanted = checks["appears_after"]
                    out = session.call("find_option", words=words)
                    check("%s: \"%s\" is appears_after" % (name, words), "[appears_after:" in out and "id " + wanted in out, out)
            except smoketest.TestError as e:
                check("%s: it answers" % name, False, "\n".join([str(e)] + session.client.errors[-8:]))
            finally:
                session.client.close()
        code, out = run(project, "scripts/startup_check.py")
        check("the startup table asks for no map any more", "No option map yet" not in out, out)
    finally:
        for stop in stops:
            stop()
        if "--keep" in sys.argv:
            print("kept: %s" % project)
        else:
            shutil.rmtree(temp, ignore_errors=True)
    good = RESULTS and all(RESULTS)
    print("%s first run checks=%d/%d" % ("SELFTEST_OK" if good else "FAILED", sum(RESULTS), len(RESULTS)))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
