#!/usr/bin/env python
"""startup_check.py - a fast, read-only look at every way the agent can reach your network.

Prints one table: path | status | details. The statuses:
  works                         proved just now by a real answer that needed the sign-in
  answers, sign-in passed on    set up, and the port answers; its last sign-in test, on that day, passed
  answers, sign-in failed on    the same, but the password was refused that day, or the test failed
  answers, sign-in not tested   the same, without a test so far
  not enabled                   not set up yet (with the key it still needs, if any)
  not reachable                 set up, but nothing answered
  not available here            this computer has no such thing

Usage:
  python scripts/startup_check.py          quick: ports and files only, a few seconds
  python scripts/startup_check.py --deep   also starts each connector once and counts its tools.
                                           Starting a UniFi Network, Access or Protect connector
                                           signs in to the console. One whose last sign-in failed
                                           isn't started
  python scripts/startup_check.py --login  also runs the sign-in test of each connector that wrong
                                           sign-ins can't lock. All that ship here can lock, so
                                           test those one at a time instead:
                                           python setup/connectors.py test <name>
  python scripts/startup_check.py --json   the same rows for a program

The rows come from connectors/active/, local/links.json and your own settings; no address is
built in. It changes nothing and prints no secret. Every probe runs in the background and
the table prints when time is up, so a name lookup that hangs can't hold it back.
Under the table: a line for each connector that is on and has no map of its options yet
(local/maps/, built by /maps). A sign-in test from before its password was last changed
doesn't count.

ENVIRONMENT.md says what each path is for. Python's standard library only.
"""

import datetime
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import registry  # noqa: E402

TCP_T = 2.0
HTTP_T = 3.0
DEADLINE = 7.0        # quick run; the session-start hook waits 12 s
LONG_DEADLINE = 60.0  # --deep and --login
WORKS, ANSWERS, OFF, DOWN, NONE = ("works", "answers, sign-in not tested", "not enabled", "not reachable",
                                   "not available here")
PASSED, FAILED = "answers, sign-in passed on %s", "answers, sign-in failed on %s"
LATE = (None, "no answer in time (is DNS up?)")
CLAUDE_EXTENSION = "fcoeoabgfenejglbffodgkkbkcdhcgfn"  # the public id of the Claude browser extension
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}


# ---------- background probes ----------
class Probes:
    """Runs each probe in its own daemon thread. get() gives its answer, or LATE."""

    def __init__(self):
        self.answers, self.threads = {}, {}

    def add(self, key, work, *args):
        def run():
            try:
                self.answers[key] = work(*args)
            except Exception as e:
                self.answers[key] = (None, type(e).__name__)
        if key not in self.threads:
            self.threads[key] = threading.Thread(target=run, daemon=True)
            self.threads[key].start()

    def wait(self, seconds):
        end = time.time() + seconds
        for thread in self.threads.values():
            thread.join(max(0.0, end - time.time()))

    def get(self, key):
        return self.answers.get(key, LATE)


def tcp(host, port):
    """(True, "open") or (False, why)."""
    try:
        socket.create_connection((host, int(port)), timeout=TCP_T).close()
        return True, "open"
    except OSError as e:
        return False, reason(e)


def reason(error):
    """A plain word for a failed connection."""
    error = getattr(error, "reason", error)  # urllib wraps the real one
    for kind, words in ((ConnectionRefusedError, "refused"), (socket.timeout, "no answer"),
                        (socket.gaierror, "name not found")):
        if isinstance(error, kind):
            return words
    return type(error).__name__


def http(url, headers=None):
    """(status code, "") or (None, why). A console's own certificate is self-signed, so it isn't checked there."""
    context = ssl.create_default_context()
    if "api.ui.com" not in url:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=HTTP_T,
                                    context=context) as r:
            return r.status, ""
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:
        return None, reason(e)


def output_of(command):
    """(text, "") of a local command, or (None, why)."""
    r = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=5,
                       stdin=subprocess.DEVNULL, **NO_WINDOW)
    return r.stdout, ""


# ---------- connectors ----------
def connector_rows(probes):
    """Starts the probes and returns one function per row, to call once they have had their time."""
    active = registry.connectors("active")
    # The core connector always has a row, so a fresh download shows what setup switches on.
    waiting = [m for m in registry.connectors("archive")
               if m.get("core") is True and m["name"] not in {a["name"] for a in active}]
    rows = []
    for m in waiting:
        rows.append(lambda m=m: (title(m), OFF, "not switched on yet"))
    for m in active:
        rows.append(connector_row(m, probes))
    if not rows:
        rows.append(lambda: ("Connectors", OFF, "none switched on yet"))
    return rows


def title(m):
    return "%s: %s" % (m["name"], m["title"]) if m.get("title") else m["name"]


def connector_row(m, probes):
    name, path = m["name"], title(m)
    if m.get("error"):
        return lambda: (path, OFF, m["error"])
    values, missing = registry.settings(m)
    if missing:
        return lambda: (path, OFF + ": needs " + ", ".join(missing),
                        "python setup/connectors.py configure %s" % name)
    block = registry.mcp_blocks().get(name)
    if not block:
        return lambda: (path, OFF, "no block in .mcp.json: python setup/connectors.py configure %s" % name)
    command = expand(block.get("command", ""))
    if not (os.path.isfile(command) or shutil.which(command)):
        return lambda: (path, OFF, "its environment is missing: python setup/connectors.py activate %s" % name)
    probe = m.get("probe") or {}
    if not values.get(probe.get("host_key")):
        return lambda: (path, ANSWERS, "set up; it names no address to check")
    host, port = registry.split_host(values[probe["host_key"]], registry.port_of(probe, dict(values, **(block.get("env") or {}))))
    probes.add(("tcp", host, port), tcp, host, port)

    def row():
        ok, why = probes.get(("tcp", host, port))
        if not ok:
            return path, DOWN, "%s:%s %s" % (host, port, why)
        status, more = last_sign_in(m)
        return path, status, "%s:%s open%s" % (host, port, more)
    return row


def last_sign_in(m):
    """(status, more details) of a connector whose port answers, from the lock file and the last sign-in test."""
    name = m["name"]
    lock, test = registry.lock_of(name), registry.sign_in_tests().get(name) or {}
    if lock:
        return FAILED % str(lock.get("iso", "an earlier day"))[:10], "; LOCKOUT LATCH: its password was refused, so nothing " \
            "signs in until it is corrected: python setup/connectors.py configure %s" % name
    if test.get("passed") is False:
        return FAILED % test.get("date"), "; SELF-TEST FAILED: python setup/connectors.py test %s" % name
    more = "; wrong sign-ins can lock it, so --login skips it" if m.get("lockout") is True else ""
    if test.get("passed") and changed_since(name, test.get("date")):
        return ANSWERS, "; its password was changed after the last test" + more
    return (PASSED % test["date"] if test.get("passed") and test.get("date") else ANSWERS), more


def changed_since(name, date):
    """True when the connector's secrets file was written on a later day than its last sign-in test."""
    try:
        written = os.path.getmtime(registry.path("local", "secrets", name + ".json"))
    except OSError:
        return False
    return bool(date) and datetime.date.fromtimestamp(written).isoformat() > str(date)


def map_lines(active):
    """One line for each connector that is on and has no option map yet. A companion has none of its own."""
    companions = {m.get("companion") for m in active}
    missing = [m["name"] for m in active if not m.get("error") and m["name"] not in companions
               and m["name"] in registry.mcp_blocks()
               and not os.path.isfile(registry.path("local", "maps", m["name"] + ".json"))]
    return ["No option map yet for %s. /maps builds it, so the agent looks a setting up and doesn't guess."
            % ", ".join(missing)] if missing else []


def expand(text):
    """${VAR} and ${VAR:-default}, as Claude Code expands them in .mcp.json."""
    known = dict(os.environ, CLAUDE_PROJECT_DIR=registry.ROOT)
    return re.sub(r"\$\{(\w+)(?::-([^}]*))?\}", lambda m: known.get(m.group(1)) or m.group(2) or "", str(text))


# ---------- the agent's own links ----------
def link_rows(probes, console):
    links = registry.read_json(registry.path("local", "links.json"), [])
    links = [l for l in links if isinstance(l, dict) and l.get("device")] if isinstance(links, list) else []
    default_port = {"ssh": 22, "api": 443, "web": 443}
    for l in links:
        if l.get("status") == "works" and l.get("address"):
            l["_at"] = registry.split_host(l["address"], l.get("port") or default_port.get(l.get("kind"), 443))
            probes.add(("tcp",) + l["_at"], tcp, *l["_at"])
    if console:
        probes.add(("tcp", console, 22), tcp, console, 22)

    def is_console(l):
        return l.get("kind") == "ssh" and (l.get("type") == "console" or l["device"] == "console"
                                           or (console and l.get("address") == console))

    def group(path, some):
        ready = [l for l in some if "_at" in l]
        silent = [l["device"] for l in ready if not probes.get(("tcp",) + l["_at"])[0]]
        needs = [l["device"] for l in some if l.get("status") == "needs-user"]
        note = "%d of %d answer" % (len(ready) - len(silent), len(some))
        note += "; no answer: " + ", ".join(silent) if silent else ""
        note += "; needs you: " + ", ".join(needs) if needs else ""
        if len(ready) > len(silent):
            return path, ANSWERS, note
        return path, DOWN if silent else OFF, note

    def console_ssh():
        mine = [l for l in links if is_console(l) and l.get("status") != "no-access"]
        if mine:
            return group("Console SSH", mine)
        if not console:
            return "Console SSH", OFF, "no console address yet"
        ok, why = probes.get(("tcp", console, 22))
        return "Console SSH", OFF, "port 22 is open; /reach makes the link" if ok else "port 22: %s; SSH is off until " \
            "you switch it on (ENVIRONMENT.md)" % why

    def ssh():
        mine = [l for l in links if l.get("kind") == "ssh" and l.get("status") != "no-access" and not is_console(l)]
        return group("SSH links", mine) if mine else ("SSH links", OFF, "none yet; /reach makes them")

    def others():
        return group("Other links (API, web)", rest)

    rest = [l for l in links if l.get("kind") in ("api", "web") and l.get("status") != "no-access"]
    return [console_ssh, ssh] + ([others] if rest else [])


# ---------- paths that aren't connectors ----------
def console_row(probes, host, port):
    path = "UniFi console (web)"
    if not host:
        return lambda: (path, OFF, "no console address yet")
    base = "https://%s:%s" % (host, port)
    probes.add("console", http, base + "/api/system")

    def row():
        code, why = probes.get("console")
        if code is None:
            return path, DOWN, "%s: %s" % (base, why)
        return path, ANSWERS, "%s answers%s" % (base, " (UniFi OS)" if code == 200 else "")
    return row


def browser_row(probes):
    path = "Browser (Claude in Chrome)"
    home, local = os.path.expanduser("~"), os.environ.get("LOCALAPPDATA", "")
    if os.name == "nt":
        places = [(os.path.join(local, "Google", "Chrome", "User Data"), "chrome.exe"),
                  (os.path.join(local, "Microsoft", "Edge", "User Data"), "msedge.exe")]
    elif sys.platform == "darwin":
        support = os.path.join(home, "Library", "Application Support")
        places = [(os.path.join(support, "Google", "Chrome"), "Google Chrome"),
                  (os.path.join(support, "Microsoft Edge"), "Microsoft Edge")]
    else:
        places = [(os.path.join(home, ".config", "google-chrome"), "chrome"),
                  (os.path.join(home, ".config", "microsoft-edge"), "msedge")]
    present = [(folder, program) for folder, program in places if os.path.isdir(folder)]
    if not present:
        return lambda: (path, NONE, "optional")
    try:
        having = [program for folder, program in present
                  if any(os.path.isdir(os.path.join(folder, profile, "Extensions", CLAUDE_EXTENSION))
                         for profile in os.listdir(folder))]
    except OSError:
        return lambda: (path, OFF, "your browser's folder can't be read, so the extension wasn't looked for")
    if not having:
        return lambda: (path, OFF, "the Claude extension isn't in your browser (optional)")
    probes.add("browser", output_of, ["tasklist", "/NH"] if os.name == "nt" else ["ps", "-A", "-o", "comm="])

    def row():
        text, _ = probes.get("browser")
        if text is not None and not any(program.lower() in text.lower() for program in having):
            return path, DOWN, "the extension is there, but the browser isn't running"
        return path, ANSWERS, "the extension is there; confirm with list_connected_browsers"
    return row


def cloud_row(probes):
    path, key = "UniFi cloud (Site Manager API)", registry.dotenv().get("UNIFI_API_KEY", "")
    if not key or key.startswith("<"):
        return lambda: (path, OFF, "optional, for when you're away: python setup/connectors.py activate unifi-cloud")
    probes.add("cloud", http, "https://api.ui.com/v1/hosts", {"X-API-KEY": key})

    def row():
        code, why = probes.get("cloud")
        if code is None:
            return path, DOWN, "api.ui.com: %s" % why
        if code == 200:
            return path, WORKS, "the key is accepted"
        if code in (401, 403):
            return path, OFF, "the key was refused (HTTP %s)" % code
        return path, ANSWERS, "api.ui.com is reachable but answered HTTP %s; that says nothing about the key" % code
    return row


def vpn_row(probes):
    path = "Remote VPN (WireGuard)"
    if os.name == "nt":
        probes.add("vpn", output_of, ["sc", "query", "type=", "service", "state=", "all"])
    elif sys.platform == "darwin":
        probes.add("vpn", output_of, ["scutil", "--nc", "list"])
    else:
        probes.add("vpn", lambda: ("\n".join(n for n in os.listdir("/sys/class/net") if n.startswith("wg")), ""))

    def row():
        text = probes.get("vpn")[0] or ""
        if os.name == "nt":
            blocks = re.findall(r"SERVICE_NAME: WireGuardTunnel.*?(?=SERVICE_NAME:|\Z)", text, re.S)
            total, up = len(blocks), sum("RUNNING" in b for b in blocks)
        elif sys.platform == "darwin":
            lines = [l for l in text.splitlines() if "wireguard" in l.lower()]
            total, up = len(lines), sum("(Connected)" in l for l in lines)
        else:
            total = up = len(text.split())
        if not total:
            return path, NONE, "optional, for when you're away"
        if up:
            return path, WORKS, "%d of %d tunnels up" % (up, total)
        return path, OFF, "%d installed, none up (fine at home)" % total
    return row


# ---------- --deep and --login ----------
def handshake(block):
    """Starts one connector, once, asks for its tools and stops it. (count, "") or (None, why)."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=registry.ROOT)
    env.update({k: expand(v) for k, v in (block.get("env") or {}).items()})
    errors = tempfile.TemporaryFile()
    p = subprocess.Popen([expand(block["command"])] + [expand(a) for a in block.get("args") or []], env=env,
                         cwd=registry.ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, **NO_WINDOW)
    late = threading.Event()
    timer = threading.Timer(LONG_DEADLINE - 10, lambda: (late.set(), p.kill()))
    timer.daemon = True
    timer.start()

    def send(**message):
        p.stdin.write((json.dumps(dict(message, jsonrpc="2.0")) + "\n").encode())
        p.stdin.flush()
    try:
        send(id=1, method="initialize", params={"protocolVersion": "2024-11-05", "capabilities": {},
                                                "clientInfo": {"name": "startup-check", "version": "1"}})
        for raw in p.stdout:
            try:
                reply = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(reply, dict) and reply.get("id") == 1:
                send(method="notifications/initialized")
                send(id=2, method="tools/list")
            elif isinstance(reply, dict) and reply.get("id") == 2:
                tools = (reply.get("result") or {}).get("tools")
                return (len(tools), "") if tools is not None else (None, "it can't list its tools")
        return None, "it was still starting after %d s" % (LONG_DEADLINE - 10) if late.is_set() else why_it_stopped(p, errors)
    except OSError:  # it was gone before it could be asked
        return None, why_it_stopped(p, errors)
    finally:
        timer.cancel()
        p.kill()
        errors.close()


def why_it_stopped(p, errors):
    """The exit code, and the reason launch.py gave. What a server itself says isn't shown: it can name anything."""
    try:
        code = p.wait(5)
    except subprocess.TimeoutExpired:
        code = "?"
    errors.seek(0)
    said = [l[8:].strip() for l in errors.read().decode("utf-8", "replace").splitlines() if l.startswith("launch: ")]
    text = " ".join(said)[:240]
    for value in registry.secret_values():
        text = text.replace(value, "***")
    return "it stopped with exit code %s%s" % (code, ": " + text if text else "")


def self_test(name):
    """(True or False, "") from the connector's own self-test. Its output isn't shown."""
    r = subprocess.run([sys.executable, registry.path("setup", "connectors.py"), "test", name], capture_output=True,
                       timeout=LONG_DEADLINE - 10, cwd=registry.ROOT, stdin=subprocess.DEVNULL, **NO_WINDOW)
    return r.returncode == 0, ""


def extend(row, name, probes, deep, login):
    """Adds what --deep and --login found to one connector's row."""
    path, status, note = row
    signs_in = (registry.connector(name) or {}).get("kind") == "upstream"  # the UniFi servers do, as soon as they start
    if deep and ("deep", name) in probes.threads:
        count, why = probes.get(("deep", name))
        if count is None:
            status = DOWN
            note += "; no answer this time from the connector itself: %s. It isn't started again by itself" % why
        else:
            note += "; starts, %d tools%s" % (count, " (starting it signs in)" if signs_in else "")
    elif deep and refused_before(name):
        note += "; not started, because its last sign-in failed"
    if login and ("login", name) in probes.threads and status != DOWN:
        good = probes.get(("login", name))[0]
        status = WORKS if good else status
        note += "; sign-in works" if good else "" if "SELF-TEST FAILED" in note else \
            "; SELF-TEST FAILED: python setup/connectors.py test %s" % name
    return path, status, note


def refused_before(name):
    return bool(registry.lock_of(name)) or (registry.sign_in_tests().get(name) or {}).get("passed") is False


# ---------- main ----------
def main():
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__.strip())
        return
    deep, login = "--deep" in sys.argv, "--login" in sys.argv
    start, probes = time.time(), Probes()
    host, port = registry.console_host()
    makers = connector_rows(probes)
    makers.append(console_row(probes, host, port))
    makers += link_rows(probes, host)
    # With the connector unifi-cloud on, its own row says it all
    cloud = [] if any(m["name"] == "unifi-cloud" for m in registry.connectors("active")) else [cloud_row(probes)]
    makers += [browser_row(probes)] + cloud + [vpn_row(probes)]

    ready = [m for m in registry.connectors("active") if not m.get("error") and not registry.settings(m)[1]
             and m["name"] in registry.mcp_blocks()]
    for m in ready:
        if deep and not refused_before(m["name"]):
            probes.add(("deep", m["name"]), handshake, registry.mcp_blocks()[m["name"]])
        if login and m.get("lockout") is not True:
            probes.add(("login", m["name"]), self_test, m["name"])
    probes.wait(LONG_DEADLINE if deep or login else DEADLINE)

    rows = [make() for make in makers]
    by_title = {title(m): m["name"] for m in ready}
    rows = [extend(r, by_title[r[0]], probes, deep, login) if r[0] in by_title else r for r in rows]
    changes = {True: "on (the agent may change your network)", False: "off (the agent only reads)",
               None: "off until you answer that question in /setup"}[registry.may_change()]
    elapsed = time.time() - start
    if "--json" in sys.argv:
        print(json.dumps({"version": registry.version(), "elapsed_s": round(elapsed, 2), "changes": changes,
                          "set_up": registry.is_set_up(),
                          "rows": [dict(path=a, status=b, details=c) for a, b, c in rows]}, indent=1))
        return
    mode = "+".join(m for m, on in (("deep", deep), ("login", login)) if on) or "quick"
    print("Network Agent v%s - STARTUP CHECK (%s, %.1fs, read-only)" % (registry.version(), mode, elapsed))
    print("Changes: " + changes)
    w1, w2 = max(len(r[0]) for r in rows), max(len(r[1]) for r in rows)
    print("%-*s | %-*s | %s" % (w1, "path", w2, "status", "details"))
    print("%s-+-%s-+-%s" % ("-" * w1, "-" * w2, "-" * 30))
    for a, b, c in rows:
        print("%-*s | %-*s | %s" % (w1, a, w2, b, c))
    print("%d work, %d answer, %d not enabled, %d not reachable. What each path is for: ENVIRONMENT.md"
          % tuple(sum(r[1].startswith(k) for r in rows) for k in (WORKS, "answers", OFF, DOWN)))
    for line in map_lines(registry.connectors("active")):
        print(line)
    if login:
        skipped = [m["name"] for m in ready if m.get("lockout") is True]
        tested = len(ready) - len(skipped)
        print("--login %s." % ("ran %d sign-in test%s" % (tested, "" if tested == 1 else "s") if tested else "tested no sign-in"))
        if skipped:
            print("It leaves out %s: wrong sign-ins can lock those. Test one at a time instead, once: python "
                  "setup/connectors.py test <name>. The table then shows the day it passed." % ", ".join(skipped))
    if not registry.is_set_up():
        print("Not set up yet: type /setup in Claude Code.")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        main()
    except Exception as e:  # never break a session start
        print("STARTUP CHECK failed: %s. Run it by hand: python scripts/startup_check.py" % type(e).__name__)
    # A name lookup can hang for longer than anyone waits, and Python would wait for it on
    # the way out. Leave without it.
    sys.stdout.flush()
    os._exit(0)
