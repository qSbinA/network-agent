#!/usr/bin/env python3
"""Start a connector with made-up settings and list its tools. Reaches no device.

  python connectors/smoketest.py <name> [<name> ...]

The connector runs through common/launch.py, as it does in real use, with a
made-up address (192.0.2.10), made-up secrets and changes switched off, all in
a temporary folder. The interpreter is, in this order: --python, the
connector's own environment in local/venvs/<name>/, or a throwaway one that
uv builds from the manifest's `requires`.

Options:
  --python PATH      interpreter that has the connector's packages
  --set KEY=VALUE    one more plain setting, for example to switch a part on
  --active           test connectors/active/ instead of connectors/archive/
  --timeout SECONDS  longest wait for an answer (default 90)
"""
import argparse
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "common"))
import manifest  # noqa: E402

PROTOCOL = "2025-06-18"
UV = "uv.exe" if os.name == "nt" else "uv"


class TestError(Exception):
    pass


class Client:
    """JSON lines over a child's stdin and stdout, as MCP's stdio transport."""

    def __init__(self, command, env, cwd):
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, env=env, cwd=cwd)
        self.lines, self.errors, self.last_id = queue.Queue(), [], 0
        self.threads = [threading.Thread(target=t, daemon=True)
                        for t in (self._read_out, self._read_err)]
        for t in self.threads:
            t.start()

    def _read_out(self):
        for raw in self.process.stdout:
            self.lines.put(raw.decode("utf-8", "replace"))
        self.lines.put(None)

    def _read_err(self):
        for raw in self.process.stderr:
            self.errors.append(raw.decode("utf-8", "replace").rstrip())
            del self.errors[:-15]

    def send(self, message):
        try:
            self.process.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
            self.process.stdin.flush()
        except OSError:
            pass  # the server ended; request() reports it

    def request(self, method, params, timeout):
        self.last_id += 1
        self.send({"jsonrpc": "2.0", "id": self.last_id, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        while True:
            try:
                line = self.lines.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                raise TestError("no answer to %s within %d s" % (method, timeout))
            if line is None:
                self.process.wait(timeout=10)
                self.threads[1].join(timeout=2)
                raise TestError("the server stopped (exit code %s) before it answered %s"
                                % (self.process.returncode, method))
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict) and message.get("id") == self.last_id:
                if "error" in message:
                    raise TestError("%s: %s" % (method, message["error"].get("message")))
                return message.get("result") or {}

    def close(self):
        try:
            self.process.stdin.close()
            self.process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()
            self.process.wait(timeout=10)


def venv_python(folder):
    return folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def build_environment(data, folder):
    env, local = dict(os.environ), HERE.parent / "local" / "uv"
    uv = shutil.which("uv")
    if not uv and (local / UV).is_file():  # setup's own; what it downloads stays in there too
        uv = str(local / UV)
        env.setdefault("UV_CACHE_DIR", str(local / "cache"))
        env.setdefault("UV_PYTHON_INSTALL_DIR", str(local / "python"))
    if not uv:
        raise TestError("no environment for this connector, and uv isn't installed to build "
                        "one: give --python, or activate the connector first")
    requires = data["requires"]
    print("  building a throwaway environment (Python %s; %s)"
          % (requires["python"], ", ".join(requires["packages"])))
    python = venv_python(folder)
    for command in ([uv, "venv", "--quiet", "--python", requires["python"], str(folder)],
                    [uv, "pip", "install", "--quiet", "--python", str(python)]
                    + requires["packages"]):
        done = subprocess.run(command, capture_output=True, text=True, timeout=600, env=env)
        if done.returncode:
            raise TestError("uv failed: " + done.stderr.strip()[-600:])
    return python


def test(name, options):
    where = "active" if options.active else "archive"
    folder = manifest.connector_dir(name, where)
    data = manifest.load(folder)
    problems = manifest.check(data, folder)
    if problems:
        raise TestError("the manifest isn't right: " + "; ".join(problems))
    own = venv_python(HERE.parent / "local" / "venvs" / name)
    with tempfile.TemporaryDirectory(prefix="smoketest-", ignore_cleanup_errors=True) as temp:
        root = Path(temp) / "root"
        (root / "local" / "secrets").mkdir(parents=True)
        python = Path(options.python).absolute() if options.python else own
        if not python.is_file():
            if options.python:
                raise TestError("no interpreter at %s" % python)
            python = build_environment(data, Path(temp) / "venv")
        values = manifest.made_up_values(data)
        secrets = {c["key"] for c in data["config"] if c["secret"]}
        (root / "local" / "secrets" / (name + ".json")).write_text(
            json.dumps({k: v for k, v in values.items() if k in secrets}), encoding="utf-8")
        (root / ".env").write_text("AGENT_MAY_CHANGE=no\n%s=%s\n"
                                   % (manifest.TOKEN_KEY, os.urandom(32).hex()), encoding="utf-8")
        config_keys = {c["key"] for c in data["config"]}
        env = {k: v for k, v in os.environ.items() if k not in config_keys}
        env.update({k: v for k, v in values.items() if k not in secrets})
        env.update(pair.split("=", 1) for pair in options.set)
        env["NETWORK_AGENT_BARE"] = "1"  # nothing is added for it
        client = Client([str(python), str(HERE / "common" / "launch.py"), name,
                         "--from", where, "--root", str(root)], env, str(root))
        try:
            started = client.request("initialize", {
                "protocolVersion": PROTOCOL, "capabilities": {},
                "clientInfo": {"name": "smoketest", "version": "1"}}, options.timeout)
            client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            tools, cursor = [], None
            while True:
                page = client.request("tools/list", {"cursor": cursor} if cursor else {},
                                      options.timeout)
                tools += [t["name"] for t in page.get("tools", [])]
                cursor = page.get("nextCursor")
                if not cursor:
                    break
        except TestError as e:
            raise TestError("\n    ".join([str(e)] + client.errors))
        finally:
            client.close()
    if not tools:
        raise TestError("it started, but listed no tools")
    missing = {"find_option", "refresh_map"} - set(tools)
    if missing and data["kind"] == "custom":
        raise TestError("it has no %s: add option_map.attach(mcp, \"%s\") before mcp.run()" % (" and no ".join(sorted(missing)), name))
    print("ok    %s: started (%s), %d tools: %s"
          % (name, started.get("serverInfo", {}).get("name", "?"), len(tools), ", ".join(tools)))


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("names", nargs="+", metavar="name")
    parser.add_argument("--python")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--active", action="store_true")
    parser.add_argument("--timeout", type=int, default=90)
    options = parser.parse_args()
    if any("=" not in pair for pair in options.set):
        parser.error("--set needs KEY=VALUE")
    failed = 0
    for name in options.names:
        try:
            test(name, options)
        except (TestError, manifest.ManifestError, OSError, subprocess.TimeoutExpired) as e:
            failed += 1
            print("FAIL  %s: %s" % (name, e))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
