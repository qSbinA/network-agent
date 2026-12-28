#!/usr/bin/env python3
"""selftest_option_map.py - tests option_map.py and add_tool.py in temporary folders with a made-up system.

Reaches no device and changes nothing in the project. Ends with SELFTEST_OK or FAILED. Run it with a Python that has
the mcp and httpx packages: python scripts/selftest_option_map.py
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "connectors" / "common"))
sys.dont_write_bytecode = True
TMP = Path(tempfile.mkdtemp(prefix="option-map-"))
os.environ.update(OPTION_MAP_DIR=str(TMP / "maps"), OPTION_MAP_NOTES=str(TMP / "notes.json"))
os.environ["MADEUP_PASSWORD"] = "wrong-made-up-secret"
import option_map as om  # noqa: E402

RESULTS = []


def check(name, ok, seen=""):
    RESULTS.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "\n      " + str(seen)[:600]))


def source():
    s = types.SimpleNamespace(LOOK_NEXT={"tools": "tool list", "api": "api", "web": "page", "docs": "maker"}, v="1.0", broken=False, looks=0)
    s.names = {"light": ("Status light", ["led", "lamp"]), "zone": ("Motion zone", ["area"]), "codec": ("Video codec", ["h265"])}
    s.version = lambda: s.v

    def collect():
        s.looks += 1
        f = om.Found()

        def main():
            for k, (name, words) in s.names.items():
                f.add("main", k, name, words, ["Settings", name], "tool x", how="seen")

        def other():
            if s.broken:
                raise OSError("no answer")
            f.add("other", "late", "Secondary stream", [], ["Settings", "Stream"], "page", state="appears_after", after="saving the first stream", how="form")
        f.source("main", main)
        f.source("other", other)
        return f
    s.collect = collect
    s.check = lambda o: s.v != "3.0"
    return s


def main():
    s = source()
    m = om.Map("made-up", s)
    out = m.find("where do I turn off the status led")
    check("an empty map is read first, and the option is found", "[present]" in out and "Status light" in out and s.looks == 1, out)
    out = m.find("secondary stream")
    check("appears_after names its step", "[appears_after: saving the first stream]" in out, out)
    out = m.find("quantum toaster mode")
    check("a made-up option is unknown, never absent, with where to look", "STATE: unknown" in out and "absent" not in out and "1. tool list" in out and "4. maker" in out, out)
    out = m.find("motion toaster")
    check("half a match is no match", "STATE: unknown" in out, out)

    data = om.load("made-up")
    data["options"] = [o for o in data["options"] if o["id"] != "zone"]
    om.save("made-up", data)
    check("an option taken out of the map is unknown", "STATE: unknown" in m.find("motion zone"))
    out = m.refresh()[0]
    check("refresh_map puts it back", "new: 1 (zone)" in out and "[present]" in m.find("motion zone"), out)

    looks, s.v, m._seen = s.looks, "2.0", (0, None)
    out = m.find("video codec")
    check("a new version makes find_option refresh first", s.looks == looks + 1 and "from 1.0 to 2.0" in out and "[present]" in out, out)

    del s.names["codec"]
    m.refresh()
    out = m.find("video codec")
    check("an option that is gone is unknown, not absent", "[unknown]" in out and "not seen any more" in out and "[absent]" not in out, out)
    s.names["codec"] = ("Video codec", [])
    check("and is present when it is back", "found again: 1" in m.refresh()[0])

    s.broken = True
    out = m.refresh()[0]
    check("a source that gives no answer leaves its options alone", "NOT READ" in out and "appears_after" in m.find("secondary stream"), out)
    s.broken = False

    base = {"name": "Hidden menu", "path": ["x"], "route": "none", "state": "absent", "how": "looked"}
    check("absent without proof is refused", "NOT ADDED" in m.add_found(json.dumps(base)))
    out = m.add_found(json.dumps(dict(base, proof={"looked": ["api", "page"], "steps": "none could"})))
    check("absent with proof is taken and served", out.startswith("Added") and "[absent]" in m.find("hidden menu"), out)
    s.v, m._seen = "2.1", (0, None)
    check("absent on another version is unknown again", "[unknown]" in m.find("hidden menu"), m.find("hidden menu"))
    s.v, m._seen = "2.0", (0, None)

    m.add_found(json.dumps({"name": "Secret door", "path": ["x"], "route": "page", "how": "seen", "check": {"a": 1}}))
    s.v, m._seen = "2.2", (0, None)
    check("an added option is checked again by a refresh", "[present]" in m.find("secret door"))
    s.v, m._seen = "3.0", (0, None)
    check("and becomes unknown when its check fails", "[unknown]" in m.find("secret door"))
    s.v, m._seen = "3.1", (0, None)
    check("and present when it passes again", "[present]" in m.find("secret door"))

    o = {"state": "present", "proved": {"date": "2026-01-01", "version": "1"}}
    check("an old proof without a readable version is unknown", om.served(o, None)[0] == "unknown")
    for bad in ({"path": "Settings"}, {"words": [1]}, {"route": ["r"]}, {"proof": "x"}):
        out = m.add_found(json.dumps(dict({"name": "Foo bar", "path": ["A"], "route": "r", "how": "h"}, **bad)))
        check("a badly formed find is refused and the search still works: %s" % bad, "NOT ADDED" in out and "find_option" in m.find("foo bar"), out)
    check("a misspelt name is no moved option", not om.looks_moved("ERROR: Door not found: typo") and not om.looks_moved("ERROR: name x not found"))
    check("a missing tool or address is one", om.looks_moved("ERROR: tool 'x' not found") and om.looks_moved("ERROR: HTTP 404 for /x"))
    fact = {"id": "f", "name": "Camera can: mic", "path": ["A"], "route": 'x_read("cam", "hasMic")'}
    setting = {"id": "s", "name": "Microphone of the camera, on for good", "path": ["A", "B"], "route": 'x_change("cam", ...); read it with x_read("cam")'}
    check("a setting ranks above a fact that can only be read", [h[2]["id"] for h in om.match([fact, setting], "turn off the camera microphone")] == ["s", "f"])
    kept = {"id": "k", "name": "How long are queries stored", "path": ["A"], "route": "r"}
    check("keeps, stored and retention are the same word", all(om.match([kept, setting], q)[0][2]["id"] == "k" for q in ("how long it keeps queries", "query retention")))
    s.names["bad"] = ("wrong-made-up-secret", [])
    try:
        m.refresh()
        kept = False
    except om.hmc.GateError as e:
        kept = "wrong-made-up" not in e.user_message
    check("a map with a secret is not saved", kept and "wrong-made-up" not in (TMP / "maps" / "made-up.json").read_text(encoding="utf-8"))
    del s.names["bad"]

    m.find("status light")
    s2 = om.load("made-up")
    check("no value field gets in", all(set(x) <= {"id", "name", "words", "more", "path", "route", "tool", "needs", "state", "after", "chain", "src", "proved", "proof", "note", "check", "was"} for x in s2["options"]))
    check("the second time, an option without a tool says so", "needed before" in m.find("status light"))

    from mcp.server.fastmcp import FastMCP
    mcp = FastMCP("t")
    
    @mcp.tool()
    def read_it(path: str) -> str:
        return "ERROR: HTTP 404 for " + path if path == "/old" else "fine, 404 words in a long text"
    om.attach(mcp, "made-up", s)
    tools = [t.name for t in asyncio.run(mcp.list_tools())]
    check("a server gets the two tools", {"find_option", "refresh_map"} <= set(tools), tools)
    looks = s.looks
    asyncio.run(mcp.call_tool("read_it", {"path": "/new"}))
    asyncio.run(mcp.call_tool("find_option", {"words": "status light"}))
    first = s.looks - looks
    looks = s.looks
    asyncio.run(mcp.call_tool("read_it", {"path": "/old"}))
    out = str(asyncio.run(mcp.call_tool("find_option", {"words": "status light"})))
    check("a call that fails because something moved makes the next find refresh", first <= 1 and s.looks == looks + 1 and "a call failed" in out, (first, out))

    tokens_work_once()
    both_tools_are_code()
    add_tool()
    shutil.rmtree(TMP, ignore_errors=True)
    print("SELFTEST_OK" if all(RESULTS) else "FAILED")
    return 0 if all(RESULTS) else 1


def both_tools_are_code():
    """The connector check reads the server as code: a comment that names the call doesn't pass."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "connectors"))
    import validate
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp) / "made-up"
        folder.mkdir()
        server = folder / "server.py"
        server.write_text('# TODO: option_map.attach(mcp, "made-up")\nnote = "def find_option def refresh_map"\n', encoding="utf-8")
        missing = validate.both_tools(folder, {})
        server.write_text('import option_map\noption_map.attach(mcp, "made-up")\n', encoding="utf-8")
        check("a connector without both tools is refused, also when a comment names them", missing and not validate.both_tools(folder, {}), missing)


def tokens_work_once():
    """A confirm token applies one change, not the same change a second time."""
    os.environ["HOME_AGENT_HMAC_KEY"] = os.urandom(32).hex()
    applied = []

    def change(confirm=None):
        return om.hmc.gated_mutation("toy_press", {"confirm": confirm}, lambda: {"presses": "unknown"}, lambda before: "press once",
                                     lambda: applied.append(1) or "pressed", switch=True)
    token = change().partition("confirm='")[2].split("'")[0]
    first, second = change(token), change(token)
    check("a confirm token works once", bool(token) and len(applied) == 1, (first, second))


def add_tool():
    """add_tool.py in a copy of the project's connector code, with the HT813 connector as the one that gets tools."""
    repo = TMP / "project"
    skip = shutil.ignore_patterns("__pycache__", "active", "mine")
    shutil.copytree(REPO / "connectors", repo / "connectors", ignore=skip)
    (repo / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "add_tool.py", repo / "scripts")
    added = repo / "connectors" / "mine" / "tools" / "ht813"

    def run(code, test, system="ht813", *more):
        (TMP / "tool.py").write_text(code)
        (TMP / "test.py").write_text(test)
        return subprocess.run([sys.executable, str(repo / "scripts" / "add_tool.py"), system, str(TMP / "tool.py"), str(TMP / "test.py"), *more],
                              capture_output=True, text=True).stdout
    test = "assert server.%s() == 'yes'\nprint('SELFTEST_OK')\n"
    out = run("@mcp.tool()\ndef broken() -> str:\n    return 'no'\n", test % "broken")
    check("a broken new tool is undone by its test", "UNDONE" in out and not added.exists() and not added.parent.exists(), out)
    check("a tool that changes something without the gate is refused", "REFUSED" in run("@mcp.tool()\ndef w() -> str:\n    return c.post('/x')\n", "x"))
    for sends in ("_run('docker restart pihole', sudo=True)", "ws('config/core/update', currency='QAR')", "_run('cat x; reboot')", "_run(command)"):
        check("a tool that sends a changing command without the gate is refused: " + sends, "REFUSED" in run("@mcp.tool()\ndef w() -> str:\n    return %s\n" % sends, "x"))
    check("an unknown connector gets no tool", "REFUSED" in run("@mcp.tool()\ndef w() -> str:\n    return ''\n", "x", "nothing"))
    check("a name the server has already is refused", "exists already" in run("@mcp.tool()\ndef ht813_get_config() -> str:\n    return ''\n", "x"))
    (repo / "local" / "maps").mkdir(parents=True)
    (repo / "local" / "maps" / "ht813.json").write_text('{"system": "ht813", "options": [{"id": "a", "name": "A"}]}')
    out = run("@mcp.tool()\ndef good() -> str:\n    return 'yes'\n", test % "good", "ht813", "--option", "a")
    check("a good one is added where an update leaves it alone, and the map names it",
          "ADDED" in out and (added / "good.py").is_file() and '"tool": "good"' in (repo / "local" / "maps" / "ht813.json").read_text(), out)


if __name__ == "__main__":
    sys.exit(main())
