#!/usr/bin/env python
"""selftest_startup.py - tests startup_check.py and the session-start hook in a temporary folder.

Made-up connectors and settings only; it signs in to nothing and contacts no device.
Run: python scripts/selftest_startup.py        Ends with SELFTEST_OK or FAILED.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Loaded by Python itself at start: every lookup of a name ending in .invalid hangs for a minute.
HANG = '''import socket, time
real = socket.getaddrinfo
def slow(host, *a, **k):
    if str(host).endswith(".invalid"):
        time.sleep(60)
        raise socket.gaierror("made-up hang")
    return real(host, *a, **k)
socket.getaddrinfo = slow
'''


def write(root, name, data):
    path = os.path.join(root, *name.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def manifest(name, core=False, **more):
    key = name.split("-")[-1].upper()
    return dict({"name": name, "title": "Made-up " + name, "kind": "custom", "core": core, "lockout": False,
                 "config": [{"key": key + "_HOST", "question": "Address", "secret": False},
                            {"key": key + "_PASSWORD", "question": "Password", "secret": True}],
                 "probe": {"host_key": key + "_HOST", "port": 9}}, **more)


def run(root, script, stdin="", **env):
    clean = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
    start = time.time()
    r = subprocess.run([sys.executable, os.path.join(root, *script.split("/"))], input=stdin, capture_output=True,
                       text=True, timeout=30, cwd=root, env=dict(clean, HOME_AGENT_REPO=root, **env))
    return r.stdout, time.time() - start


def main():
    root = tempfile.mkdtemp(prefix="startup-test-")
    for part in ("scripts", "hooks", "templates"):
        shutil.copytree(os.path.join(ROOT, part), os.path.join(root, part), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(os.path.join(ROOT, "VERSION"), root)
    write(root, "connectors/archive/example-core/connector.json", manifest("example-core", core=True))
    checks = {}

    fresh, _ = run(root, "scripts/startup_check.py")
    row = next((l for l in fresh.splitlines() if l.startswith("example-core")), "")
    checks["with no settings, the core connector is not enabled"] = "| not enabled " in row
    checks["with no settings, the last line points to /setup"] = "/setup" in fresh.strip().splitlines()[-1]

    door = socket.socket()
    door.bind(("127.0.0.1", 0))
    door.listen(20)
    port = door.getsockname()[1]
    write(root, "connectors/active/example-core/connector.json", manifest("example-core", core=True))
    write(root, "connectors/active/example-slow/connector.json", manifest("example-slow"))
    write(root, "connectors/active/example-new/connector.json", manifest("example-new"))
    block = {"command": sys.executable, "args": []}
    write(root, ".mcp.json", {"mcpServers": {
        "example-core": dict(block, env={"CORE_HOST": "127.0.0.1", "CORE_PORT": str(port)}),
        "example-slow": dict(block, env={"SLOW_HOST": "device.invalid"})}})
    write(root, "local/secrets/example-core.json", {"CORE_PASSWORD": "made-up-one"})
    write(root, "local/secrets/example-slow.json", {"SLOW_PASSWORD": "made-up-two"})
    write(root, "local/links.json", [
        {"device": "box", "address": "localhost", "port": port, "kind": "ssh", "method": "key", "status": "works"}])
    write(root, "local/first-run.json", {"done": ["setup"], "next": "reach", "optimize_offered": False})
    write(root, "lib/sitecustomize.py", HANG)

    text, seconds = run(root, "scripts/startup_check.py", PYTHONPATH=os.path.join(root, "lib"))
    rows = {l.split(":", 1)[0].split(" ", 1)[0]: l for l in text.splitlines()}
    checks["a name lookup that hangs for 60 s doesn't lose the table (%.1f s)" % seconds] = \
        seconds < 12 and "not reachable" in rows.get("example-slow", "") and "UniFi cloud" in text
    checks["an open port is not called working"] = "answers, sign-in not tested" in rows.get("example-core", "")
    checks["a missing secret is named"] = "not enabled: needs NEW_PASSWORD, NEW_HOST " in rows.get("example-new", "")
    checks["SSH links are counted"] = "1 of 1 answer" in text
    hook, seconds = run(root, "hooks/session_start.py", '{"source": "startup"}', PYTHONPATH=os.path.join(root, "lib"))
    checks["the session-start hook carries the table and the first run (%.1f s)" % seconds] = \
        "example-slow" in hook and "First run: next step /reach" in hook
    write(root, "local/sign-in-tests.json", {"example-core": {"date": "2030-01-31", "passed": True}})
    dated, _ = run(root, "scripts/startup_check.py")
    checks["a passed sign-in test is shown with its day"] = "answers, sign-in passed on 2030-01-31" in dated
    checks["no made-up password is printed"] = "made-up-one" not in text + hook and "made-up-two" not in text + hook

    door.close()
    shutil.rmtree(root, ignore_errors=True)
    for name, ok in checks.items():
        print(("PASS  " if ok else "FAIL  ") + name)
    print("SELFTEST_OK" if all(checks.values()) else "FAILED\n" + fresh + text + hook + dated)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
