#!/usr/bin/env python3
"""add_tool.py - give a connector one new tool, and take it out again when its test fails.

  python scripts/add_tool.py <connector> <tool file> <test file> [--option <id in the map>]

The tool file holds one function with @mcp.tool() in front; it sees the server's own names. The test file sees
`server` (the connector with the tool in it, on made-up settings that reach no device) and prints SELFTEST_OK.

1. Both files go to connectors/mine/tools/<connector>/, which stays with your own files: an update never touches it.
2. The new test, the tests of the tools added before and the connector's self-test (offline) run, and the server is
   started to see that it lists the tool.
3. All passed: the tool is there from the next session on. One failed: both new files are removed again.

A tool that changes something has to go through hmc.gated_mutation (preview, then your yes). An outside package
(unifi-network and the like) gets its added tools through its companion connector. Ends with ADDED or UNDONE.
"""
import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CONNECTORS = REPO / "connectors"
sys.path.insert(0, str(CONNECTORS))
sys.path.insert(0, str(CONNECTORS / "common"))
import manifest  # noqa: E402
import smoketest  # noqa: E402

CHANGES = re.compile(r"\b(?:PUT|PATCH|DELETE)\b|[\"']POST[\"']|\.(?:put|post|patch|delete)\(|_apply|write_file|sftp", re.I)
# Helpers that send any command. Without the gate they may only get a fixed one that reads.
SENDS = {"_run", "run", "ws", "_ws", "_ssh", "ssh", "exec_command", "system", "Popen", "check_output", "call", "check_call",
         "_request", "request", "rest"}
ONLY_READS = re.compile(r"(?:docker (?:ps|inspect|logs|stats --no-stream|images)|systemctl (?:status|show|is-active|is-enabled|list-\w+)|cat|ls|df|free|uptime|"
                        r"uname|sw_vers|head|tail|stat|pmset -g|launchctl list|brew (?:list|info))(?: [\w./:@%=, -]*)?|/(?:api|proxy)/[\w./{}?=&-]*|"
                        r"GET|(?:[\w/]+/)?(?:list|get|info|status|list_\w+|get_\w+|\w+_info)")

# Runs one test of an added tool: the server on made-up settings, the tool loaded into it.
RUNNER = """import runpy, sys
common, folder, tool, test = sys.argv[1:5]
sys.path[:0] = [folder, common]
import launch
launch.prepare_selftest(folder, offline=True)
import server
exec(compile(open(tool, encoding="utf-8").read(), tool, "exec"), server.__dict__)
sys.argv = [test]
runpy.run_path(test, run_name="__main__", init_globals={"server": server})
"""


def needs_gate(code):
    """Why this tool has to go through the gate, or ''."""
    tree = ast.parse(code)
    calls = [(getattr(c.func, "attr", getattr(c.func, "id", "")), c) for c in ast.walk(tree) if isinstance(c, ast.Call)]
    if any(name == "gated_mutation" for name, _ in calls):
        return ""
    if CHANGES.search(code):
        return "it looks as if it changes something"
    for name, c in calls:
        if name in SENDS:
            first = c.args[0] if c.args else None
            fixed = isinstance(first, ast.Constant) and isinstance(first.value, str) and ONLY_READS.fullmatch(first.value)
            if not fixed or any(k.arg == "sudo" and getattr(k.value, "value", True) for k in c.keywords):
                return "%s(...) gets something that isn't a fixed command that only reads" % name
    return ""


def tool_name(code):
    """The one @mcp.tool() function of a tool file, or None."""
    names = [f.name for f in ast.parse(code).body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
             and any("mcp.tool" in ast.unparse(d) for d in f.decorator_list)]
    return names[0] if len(names) == 1 else None


def find_connector(name):
    """(folder, where) of a connector with its own server: the one in use first."""
    for where in ("active", "mine", "archive"):
        folder = CONNECTORS / where / name
        if (folder / "connector.json").is_file():
            return folder, where
    return None, None


def interpreter(name):
    venv = REPO / "local" / "venvs" / name / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(venv) if venv.exists() else sys.executable


def run(cmd):
    try:
        r = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, errors="replace", timeout=240,
                           stdin=subprocess.DEVNULL, env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1"))
    except subprocess.TimeoutExpired:
        return False, "took longer than 240 s"
    good = r.returncode == 0 and "SELFTEST_OK" in r.stdout
    return good, "\n".join((r.stdout + r.stderr).strip().splitlines()[-6:])


def listed_tools(name, where, data, python):
    """Start the server as Claude Code would, on made-up settings, and ask for its tools."""
    with tempfile.TemporaryDirectory(prefix="add-tool-", ignore_cleanup_errors=True) as temp:
        root = Path(temp)
        values = manifest.made_up_values(data)
        secrets = {i["key"]: values[i["key"]] for i in data["config"] if i["secret"] and i["key"] in values}
        (root / "local" / "secrets").mkdir(parents=True)
        (root / "local" / "secrets" / (name + ".json")).write_text(json.dumps(secrets), encoding="utf-8")
        (root / ".env").write_text("AGENT_MAY_CHANGE=no\n%s=%s\n" % (manifest.TOKEN_KEY, os.urandom(32).hex()), encoding="utf-8")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env.update({i["key"]: values[i["key"]] for i in data["config"] if not i["secret"] and i["key"] in values})
        client = smoketest.Client([python, str(CONNECTORS / "common" / "launch.py"), name, "--from", where, "--root", str(root)], env, str(root))
        try:
            client.request("initialize", {"protocolVersion": smoketest.PROTOCOL, "capabilities": {},
                                          "clientInfo": {"name": "add_tool", "version": "1"}}, 90)
            client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            return [t["name"] for t in client.request("tools/list", {}, 60).get("tools", [])], "\n".join(client.errors[-6:])
        except smoketest.TestError as e:
            return [], "\n".join([str(e)] + client.errors[-6:])
        finally:
            client.close()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="add_tool.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("connector")
    ap.add_argument("tool")
    ap.add_argument("test")
    ap.add_argument("--option", default="")
    a = ap.parse_args(argv)
    folder, where = find_connector(a.connector)
    if not folder:
        return "REFUSED: there is no connector named %s." % a.connector
    data = manifest.load(folder)
    name = a.connector
    if data["kind"] != "custom":
        name = data.get("companion", "")
        folder, where = find_connector(name) if name else (None, None)
        if not folder:
            return "REFUSED: %s is an outside package without a companion connector." % a.connector
        data = manifest.load(folder)
    code = Path(a.tool).read_text(encoding="utf-8").strip() + "\n"
    try:
        tool = tool_name(code)
    except SyntaxError as e:
        return "REFUSED: the tool is no valid Python (%s)." % e
    if not tool:
        return "REFUSED: the tool file has to hold exactly one @mcp.tool() function."
    why = needs_gate(code)
    if why:
        return "REFUSED: %s, and it doesn't go through hmc.gated_mutation." % why
    added = CONNECTORS / "mine" / "tools" / name
    target, test = added / (tool + ".py"), added / (tool + "_test.py")
    if target.exists() or test.exists() or re.search(r"^\s*(?:async )?def %s\(" % tool, (folder / "server.py").read_text(encoding="utf-8"), re.M):
        return "REFUSED: %s exists already." % tool
    option_map_file = REPO / "local" / "maps" / (a.connector + ".json")
    map_before = None
    if a.option:
        if not option_map_file.is_file():
            return "REFUSED: there is no map of %s yet. Run refresh_map first." % a.connector
        map_before = option_map_file.read_bytes()
        if not any(o["id"] == a.option for o in json.loads(map_before.decode("utf-8"))["options"]):
            return "REFUSED: the map of %s has no option %s." % (a.connector, a.option)
    made = [p for p in (added, added.parent) if not p.exists()]
    python, failed = interpreter(name), ""
    try:
        added.mkdir(parents=True, exist_ok=True)
        target.write_text(code, encoding="utf-8", newline="\n")
        test.write_text(Path(a.test).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        others = [p for p in sorted(added.glob("*_test.py")) if p != test]
        jobs = [(p.name, [python, "-c", RUNNER, str(CONNECTORS / "common"), str(folder),
                          str(added / (p.name[:-len("_test.py")] + ".py")), str(p)]) for p in [test] + others]
        if (folder / "selftest.py").is_file():
            jobs.append(("the self-test of " + name, [python, str(folder / "selftest.py"), "--offline"]))
        for label, cmd in jobs:
            good, tail = run(cmd)
            print("%s  %s" % ("PASS" if good else "FAIL", label))
            if not good:
                failed = "%s failed:\n%s" % (label, tail)
                break
        if not failed:
            tools, errors = listed_tools(name, where, data, python)
            if tool not in tools:
                failed = "the server doesn't list the tool:\n" + errors
            print("%s  the server lists %s" % ("FAIL" if failed else "PASS", tool))
        if not failed and a.option:
            document = json.loads(map_before.decode("utf-8"))
            for option in document["options"]:
                if option["id"] == a.option:
                    option["tool"] = tool
            option_map_file.write_text(json.dumps(document, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    except Exception as e:
        failed = "%s: %s" % (type(e).__name__, e)
    except BaseException:
        failed = "stopped by hand"
    if failed:
        target.unlink(missing_ok=True)
        test.unlink(missing_ok=True)
        for p in made:
            try:
                p.rmdir()
            except OSError:
                pass
        return "UNDONE: %s\nThe tool was not added." % failed
    return "ADDED %s to %s. It is there from the next session on." % (tool, name)


if __name__ == "__main__":
    said = main()
    print(said)
    sys.exit(0 if said.startswith("ADDED") else 1)
