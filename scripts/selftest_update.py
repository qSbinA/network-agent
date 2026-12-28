#!/usr/bin/env python3
"""selftest_update.py - the updater, from a v1.1 folder to a later release, with a stand-in for GitHub.

The stand-in listens on this computer only. Releases are built with scripts/make_release.py and signed
with a key that is made for this run and thrown away; scripts/update.py is copied with that key and the
stand-in's address in place of the real ones. It needs git, openssl and the tags v1-public and v1.1-public
(in CI: actions/checkout with fetch-depth: 0). Nothing outside a temporary folder is changed.

  python scripts/selftest_update.py            ends with SELFTEST_OK or FAILED
  --source DIR   build the releases from the files in DIR instead of this folder
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.dont_write_bytecode = True
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
sys.path.insert(0, os.path.join(REPO, "connectors"))
import make_release  # noqa: E402
import smoketest  # noqa: E402
import update  # noqa: E402  (the real one: for its address checks and its key)

RESULTS = []
ENV = {k: v for k, v in os.environ.items() if not re.match(r"(?i)(https?|all|no)_proxy$", k)
       and k not in ("HOME_AGENT_REPO", "CLAUDE_PROJECT_DIR", update.QUIET)}
ENV.update(NO_PROXY="127.0.0.1,localhost", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
           GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="test", GIT_AUTHOR_EMAIL="test@example.invalid",
           GIT_COMMITTER_NAME="test", GIT_COMMITTER_EMAIL="test@example.invalid")


def check(label, ok, seen=""):
    RESULTS.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + label + ("" if ok else "\n      " + str(seen)[:2000].replace("\n", "\n      ")), flush=True)


def case(title):
    print("\n== " + title, flush=True)


def show(text):
    for line in text.strip().splitlines():
        print("      | " + line)


def run(command, cwd, data=b"", env=None, timeout=300):
    done = subprocess.run(command, cwd=cwd, input=data, env=env or ENV, capture_output=True, timeout=timeout)
    return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace").replace("\r\n", "\n")


def put(folder, name, content):
    target = os.path.join(folder, *name.split("/"))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "wb") as f:
        f.write(content.encode("utf-8") if isinstance(content, str) else content)


def get(folder, name):
    try:
        with open(os.path.join(folder, *name.split("/")), "rb") as f:
            return f.read()
    except OSError:
        return None


def everything(folder):
    """{path: sha256} of every file, but for the updater's own work and caches."""
    out = {}
    for base, folders, names in os.walk(folder):
        folders[:] = [f for f in folders if f != "__pycache__"]
        for n in names:
            name = os.path.relpath(os.path.join(base, n), folder).replace(os.sep, "/")
            if not name.startswith(("local/update/", "local/release/")) and name != "local/update.json":
                out[name] = hashlib.sha256(get(folder, name)).hexdigest()
    return out


def differences(a, b):
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


# ---------- the stand-in for GitHub ----------
class GitHub:
    def __init__(self):
        self.releases, self.files, self.mode, self.hits = [], {}, "up", []
        stand = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                stand.hits.append(self.path)
                if stand.mode == "silent":  # takes the call and never says a word
                    time.sleep(12)
                    return
                if stand.mode == "down":
                    self.close_connection = True
                    return
                if self.path.startswith("/repos/"):
                    return self.send(json.dumps(stand.releases).encode())
                if self.path.startswith("/download/"):  # GitHub answers a download with a redirect
                    host = "localhost" if stand.mode == "elsewhere" else "127.0.0.1"
                    self.send_response(302)
                    self.send_header("Location", "http://%s:%d/asset/%s" % (host, stand.port, self.path[len("/download/"):]))
                    self.end_headers()
                    return
                body = stand.files.get(self.path[len("/asset/"):])
                if body is None:
                    return self.send(b"", 404)
                self.send(body, short=stand.mode == "cut" and self.path.endswith(".zip"))

            def send(self, body, code=200, short=False):
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[:len(body) // 2] if short else body)
                self.close_connection = True

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, address):
                pass

        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def publish(self, version, package, checksum, signature, **flags):
        tag = "v%s-public" % version
        names = update.asset_names(version)
        for name, content in zip(names, (package, checksum, signature)):
            self.files["%s/%s" % (tag, name)] = content
        entry = {"tag_name": tag, "draft": False, "prerelease": False, "assets": [{"name": n} for n in names]}
        entry.update(flags)
        self.releases = [r for r in self.releases if r["tag_name"] != entry["tag_name"]] + [entry]

    def offer(self, built, **flags):
        self.releases = []
        self.publish(*built, **flags)


# ---------- the test key, the patched updater and the releases ----------
class Factory:
    def __init__(self, work, source, github):
        self.work, self.github = work, github
        self.key = os.path.join(work, "test-key.pem")
        code, text = run([make_release.openssl(), "genrsa", "-out", self.key, "3072"], work)
        assert not code, text
        modulus = run([make_release.openssl(), "rsa", "-in", self.key, "-noout", "-modulus"], work)[1]
        self.modulus = int(modulus.strip().split("=")[-1], 16)
        self.known = self.sign(update.KNOWN_TEXT)
        self.base = os.path.join(work, "source")
        if os.path.lexists(os.path.join(source, ".git")):
            names = subprocess.run(["git", "ls-files", "-z", "-co", "--exclude-standard"], cwd=source,
                                   capture_output=True, check=True).stdout.decode().split("\0")
        else:
            names = [n for n in everything(source)]
        for name in names:
            if name and get(source, name) is not None:
                put(self.base, name, get(source, name))
        put(self.base, "scripts/update.py", self.patch(get(self.base, "scripts/update.py").decode("utf-8")))

    def sign(self, message):
        done = subprocess.run([make_release.openssl(), "dgst", "-sha256", "-sign", self.key], input=message,
                              capture_output=True, check=True)
        return done.stdout

    def patch(self, text):
        """The updater with this run's key and the stand-in's address. Nothing else differs."""
        here = "http://127.0.0.1:%d" % self.github.port
        patch = "\n".join([
            "# patched by the self-test",
            "API = %r" % (here + "/repos/releases"),
            "DOWNLOADS = %r" % (here + "/download/"),
            "SCHEME, HOSTS, PORTS = 'http', ('127.0.0.1',), (%d,)" % self.github.port,
            "MODULUS = %d" % self.modulus,
            "KNOWN_SIGNATURE = bytes.fromhex('%s')" % self.known.hex(), "", ""])
        text = text.replace("# ---------- limits ----------", patch + "# ---------- limits ----------", 1)
        text = text.replace("TIMEOUT, DOWNLOAD_SECONDS, CHECK_SECONDS = 20,", "TIMEOUT, DOWNLOAD_SECONDS, CHECK_SECONDS = 6,", 1)
        # building an environment needs the internet: here a marker stands for it
        start = text.index('REBUILD = """') + len('REBUILD = """')
        end = text.index('"""', start)
        stub = ("import json, os, sys\nif os.path.exists('local/fail-rebuild'): sys.exit(1)\n"
                "folder = os.path.join('local', 'venvs', sys.argv[2])\nos.makedirs(folder)\n"
                "json.dump({'python': sys.argv[3], 'packages': sys.argv[4:]}, open(os.path.join(folder, 'requires.json'), 'w'))\n")
        return text[:start] + stub + text[end:]

    def build(self, version, shipped_from=None, change=None):
        """A release of `version`, made by make_release.py itself. Returns (version, zip, sha256, signature)
        and the folder it was built in."""
        folder = os.path.join(self.work, "build-" + version)
        shutil.copytree(self.base, folder)
        put(folder, "VERSION", "%s public\n" % version)
        put(folder, "update/whatsnew.txt", "New in %s: a made-up line about what is new.\n" % version)
        if shipped_from:
            put(folder, "update/shipped.json", get(shipped_from, "update/shipped.json"))
        for name, content in (change or {}).items():
            put(folder, name, content)
        for words in (["init", "-q"], ["config", "core.autocrlf", "false"], ["add", "-A"], ["commit", "-qm", "build"]):
            code, text = run(["git"] + words, folder)
            assert not code, text
        tool = [sys.executable, "scripts/make_release.py"]
        code, text = run(tool + ["--hashes"], folder)
        assert not code, text
        run(["git", "add", "-A"], folder)
        out = os.path.join(self.work, "release-" + version)
        code, text = run(tool + ["--key", self.key, "--out", out], folder)
        assert not code, text
        show(text)
        names = update.asset_names(version)
        return (version,) + tuple(get(out, n) for n in names), folder

    def signed(self, version, package):
        """A release with this package and a right checksum and signature, whatever is in it."""
        digest = hashlib.sha256(package).hexdigest()
        return version, package, (digest + "\n").encode(), self.sign(update.signed_text(version, digest))


def rezip(package, extra=(), change=None):
    """The package again with entries added (name, content, mode) or replaced."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(package)) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        for entry in old.infolist():
            content = (change or {}).get(entry.filename, old.read(entry))
            new.writestr(entry, content)
        for name, content, mode in extra:
            info = zipfile.ZipInfo(name)
            info.external_attr = mode << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            new.writestr(info, content)
    return out.getvalue()


# ---------- a user's folder ----------
MY_SERVER = '''import json, sys
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    method = request["method"]
    if method == "initialize":
        result = {"protocolVersion": request["params"]["protocolVersion"], "capabilities": {"tools": {}},
                  "serverInfo": {"name": "my-printer", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": [{"name": "read_toner", "inputSchema": {"type": "object"}}]}
    else:
        result = {"content": [{"type": "text", "text": "toner 80 percent (made up)"}]}
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
'''


def old_folder(work, tag, name):
    """A folder as a user of `tag` has it, with made-up settings, map, logs and connectors."""
    folder = os.path.join(work, name)
    archive = subprocess.run(["git", "archive", "--format=zip", tag], cwd=REPO, capture_output=True, check=True).stdout
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        z.extractall(folder)
    for old in list(everything(folder)):  # as a download from the web page has them
        put(folder, old, get(folder, old).replace(b"\r\n", b"\n"))
    ht813 = json.loads(get(folder, "connectors/archive/ht813/connector.json"))
    for file in ("connector.json", "server.py", "README.md", "selftest.py"):
        put(folder, "connectors/active/ht813/" + file, get(folder, "connectors/archive/ht813/" + file))
    mine = {"name": "my-printer", "title": "My printer", "kind": "custom",
            "devices": [{"vendor": "Example", "model": "P1", "ports": [80], "signature": "printer"}],
            "config": [{"key": "PRINTER_HOST", "question": "Address", "secret": False}],
            "requires": {"python": ">=3.12", "packages": []},
            "start": {"command": "python", "args": ["server.py"], "env": ["PRINTER_HOST"]},
            "probe": {"host_key": "PRINTER_HOST", "port": 80}, "selftest": "python selftest.py", "lockout": False,
            "switches": [], "safety_tier": "info", "core": False, "notes": "made by /new-connector"}
    for where in ("archive", "active"):
        put(folder, "connectors/%s/my-printer/connector.json" % where, json.dumps(mine, indent=1))
        put(folder, "connectors/%s/my-printer/server.py" % where, MY_SERVER)
        put(folder, "connectors/%s/my-printer/README.md" % where, "# My printer\n")
        put(folder, "connectors/%s/my-printer/selftest.py" % where, "print('SELFTEST_OK')\n")
    blocks = {n: {"command": sys.executable, "args": [os.path.join(folder, "connectors", "common", "launch.py"), n], "env": env}
              for n, env in (("ht813", {"HT813_HOST": "192.0.2.20"}), ("my-printer", {"PRINTER_HOST": "192.0.2.30"}))}
    put(folder, ".mcp.json", json.dumps({"mcpServers": blocks}, indent=2) + "\n")
    put(folder, ".env", "AGENT_MAY_CHANGE=no\r\nHOME_AGENT_HMAC_KEY=%s\r\n" % ("ab" * 32))
    put(folder, "CLAUDE.local.md", "my own notes\n")
    put(folder, ".claude/settings.local.json", '{"permissions": {"allow": ["mcp__ht813__ht813_get_config"]}}\n')
    put(folder, ".claude/agent-memory/verifier/MEMORY.md", "what a helper remembers\n")
    put(folder, "MEMORY.md", "what the agent remembers\n")
    put(folder, "network/topology.md", "# My made-up map\n")
    put(folder, "network/changelog/2026-01.md", "made-up change\n")
    put(folder, "local/secrets/ht813.json", '{"HT813_PASSWORD": "made-up-password"}\n')
    put(folder, "local/logs/mutations.jsonl", '{"made": "up"}\n')
    put(folder, "local/first-run.json", '{"done": ["setup"]}\n')
    put(folder, "local/venvs/ht813/requires.json", json.dumps(dict(ht813["requires"], folder=folder)))
    put(folder, "README.md", get(folder, "README.md") + b"\nA line I added myself.\n")
    put(folder, "SETUP.md", get(folder, "SETUP.md").replace(b"\n", b"\r\n"))  # only the line endings differ
    return folder


PERSONAL = (".env", ".mcp.json", "CLAUDE.local.md", ".claude/settings.local.json", ".claude/agent-memory/verifier/MEMORY.md",
            "MEMORY.md", "network/topology.md", "network/changelog/2026-01.md", "local/secrets/ht813.json",
            "local/logs/mutations.jsonl", "local/first-run.json", "local/venvs/ht813/requires.json")


# ---------- what a session does ----------
def hook(folder, which, source="startup", session="one"):
    began = time.time()
    code, text = run([sys.executable, "scripts/update.py", "--" + which], folder,
                     json.dumps({"source": source, "session_id": session}).encode())
    assert not code, text
    return text.strip(), time.time() - began


def session(folder, source="startup", name="one"):
    """A session that starts and ends. Returns what the start printed."""
    text, _ = hook(folder, "session-start", source, name)
    hook(folder, "session-end", source, name)
    return text


def state(folder):
    return json.loads(get(folder, "local/update.json") or b"{}")


def set_state(folder, **values):
    data = state(folder)
    data.update(values)
    put(folder, "local/update.json", json.dumps(data))


def looked(folder, github, expect=None, before=None, seconds=60):
    """Wait for the look in the background: until it asked, and its process is done."""
    end = time.time() + seconds
    before = len(github.hits) if before is None else before
    saved = update.ROOT
    update.ROOT = folder
    try:
        while time.time() < end:
            if expect and state(folder).get("ready") == expect:
                break
            if not expect and len(github.hits) > before:
                break
            time.sleep(0.2)
        time.sleep(1.0)
        while time.time() < end:
            with update.lock("look") as free:
                if free:
                    return
            time.sleep(0.2)
    finally:
        update.ROOT = saved


def new_look(folder, github, expect=None):
    """A start that looks, as on a new day."""
    set_state(folder, checked=0)
    before = len(github.hits)
    text = session(folder, "clear")  # looks, and never installs
    end = time.time() + 30
    while len(github.hits) == before and time.time() < end:
        time.sleep(0.1)
    looked(folder, github, expect, before)
    return text


def version_of(folder):
    return (get(folder, "VERSION") or b"").decode().strip()


def copy_of(folder, work, name):
    target = os.path.join(work, name)
    shutil.copytree(folder, target)
    return target


# ---------- the cases ----------
def tests(work, source, github):
    case("the real key and the real addresses")
    check("this computer checks a signature made with the release key (known answer)", update.can_verify())
    good = ("https://api.github.com/repos/x", "https://github.com/a/b", "https://release-assets.githubusercontent.com/a?x=1")
    bad = ("http://github.com/a", "https://example.com/a", "https://github.com.example.com/a", "https://me@github.com/a",
           "https://github.com:8443/a", "file:///etc/passwd", "ftp://github.com/a", "https://example.com\\@github.com/a",
           "https://raw.githubusercontent.com/a")

    def refused(url):
        try:
            update.check_url(url)
            return False
        except update.Refused:
            return True
    check("GitHub's hosts over HTTPS pass", not any(refused(u) for u in good))
    check("every other address is refused (%d tried)" % len(bad), all(refused(u) for u in bad), [u for u in bad if not refused(u)])

    def unpacks(*names):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name in names:
                info = zipfile.ZipInfo("x")
                info.filename = name  # past the clean-up that ZipInfo does
                z.writestr(info, b"x")
        try:
            update.read_package(out.getvalue())
            return True
        except update.Refused:
            return False
    wrong = ("/etc/x", "C:/x", "a/../../x", "./x", "a//b", "x\\y", "aux.txt", "a/x. ", "a:b", "LOCAL~1/x", ".git/config",
             "a/.GIT/x", "local/x", "Network/x", ".env", "a/.env.local", ".mcp.json", "CLAUDE.local.md", "MEMORY.md",
             "connectors/Mine/x", "connectors/active/x", ".claude/settings.local.json", ".claude/agent-memory/x", "caf\u00e9.py")
    got = [n for n in wrong if unpacks(n)]
    check("each of %d unsafe or personal paths is refused" % len(wrong), not got, got)
    check("ordinary project paths are taken", unpacks("CLAUDE.md", "templates/network/topology.md", ".env.example", ".claude/settings.json"))
    check("too many files are refused", not unpacks(*["f%d" % i for i in range(update.MAX_FILES + 1)]))
    check("a file and a folder of one name are refused", not unpacks("a", "A/b"))
    listed = json.loads(get(REPO, "update/shipped.json"))["versions"]
    for number, tag in (("1", "v1-public"), ("1.1", "v1.1-public")):
        saved, make_release.ROOT = make_release.ROOT, REPO
        check("update/shipped.json lists what %s shipped" % tag, listed.get(number) == make_release.hashes_of(make_release.tree(tag)))
        make_release.ROOT = saved

    case("releases, built and signed with a test key")
    factory = Factory(work, source, github)
    r112, f112 = factory.build("1.1.2")
    r113, f113 = factory.build("1.1.3", shipped_from=f112,
                               change={"RECIPES.md": get(factory.base, "RECIPES.md") + b"\nNew in 1.1.3.\n",
                                       "scripts/added.py": "print('new file')\n"})

    case("a v1.1 folder, the one step to 1.1.2")
    github.releases = []
    github.publish(*r112)
    github.publish(*factory.signed("9.0", r112[1]), draft=True)
    github.publish(*factory.signed("8.0", r112[1]), prerelease=True)
    github.releases.append({"tag_name": "main", "draft": False, "prerelease": False, "assets": []})
    user = old_folder(work, "v1.1-public", "user")
    before_all = everything(user)
    pristine = copy_of(user, work, "user-v1.1-kept")
    before = {n: get(user, n) for n in PERSONAL}
    settings_of_ht813 = get(user, ".mcp.json")
    old_readme = get(user, "README.md")
    put(user, "local/upgrade.py", get(f112, "scripts/update.py"))
    code, text = run([sys.executable, "local/upgrade.py"], user)
    show(text)
    check("the one step ends well", code == 0, text)
    check("the folder is at 1.1.2 (not the draft 9.0, the prerelease 8.0 or a branch)", version_of(user) == "1.1.2 public", version_of(user))
    changed = [n for n in PERSONAL if get(user, n) != before[n]]
    check("%d personal files are byte for byte the same" % len(PERSONAL), not changed, changed)
    check("changes were not switched on", b"AGENT_MAY_CHANGE=no" in get(user, ".env"))
    check("the project's files are the release's",
          all(get(user, n) == get(f112, n) for n in ("CLAUDE.md", "README.md", "scripts/startup_check.py", "hooks/session_start.py")))
    saved = [n for n in everything(user) if n.startswith("local/saved/")]
    check("only the changed file was saved (not the one with other line endings)",
          len(saved) == 1 and saved[0].endswith("/README.md") and get(user, saved[0]) == old_readme, saved)
    check("the user's connector moved to connectors/mine/",
          get(user, "connectors/mine/my-printer/server.py") == MY_SERVER.encode() and
          not os.path.exists(os.path.join(user, "connectors", "archive", "my-printer")))
    check("the switched-on ht813 has the new files", get(user, "connectors/active/ht813/server.py") == get(f112, "connectors/archive/ht813/server.py")
          and get(user, "connectors/active/ht813/server.py") != get(pristine, "connectors/active/ht813/server.py"))
    check("its settings are kept", get(user, ".mcp.json") == settings_of_ht813)
    client = smoketest.Client([sys.executable, os.path.join(user, "connectors", "common", "launch.py"), "my-printer"],
                              dict(ENV, PRINTER_HOST="192.0.2.30"), user)
    try:
        client.request("initialize", {"protocolVersion": smoketest.PROTOCOL, "capabilities": {},
                                      "clientInfo": {"name": "test", "version": "1"}}, 30)
        client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        names = [t["name"] for t in client.request("tools/list", {}, 30)["tools"]]
        said = client.request("tools/call", {"name": "read_toner", "arguments": {}}, 30)["content"][0]["text"]
    except smoketest.TestError as error:
        names, said = [], "%s %s" % (error, client.errors[-5:])
    finally:
        client.close()
    check("the built connector works through the new launch.py: %s -> %s" % (names, said), "toner 80" in said, said)
    at112 = copy_of(user, work, "user-1.1.2-kept")

    case("a v1 folder, the same step")
    first = old_folder(work, "v1-public", "user-v1")
    put(first, "local/upgrade.py", get(f112, "scripts/update.py"))
    held = {n: get(first, n) for n in PERSONAL}
    code, text = run([sys.executable, "local/upgrade.py"], first)
    check("v1 reaches 1.1.2 with personal files the same",
          code == 0 and version_of(first) == "1.1.2 public" and all(get(first, n) == held[n] for n in PERSONAL), text)

    case("that copy installs 1.1.3 from the stand-in, at session start")
    github.offer(r113)
    set_state(user, checked=0)
    asked = len(github.hits)
    text, seconds = hook(user, "session-start", "startup", "A")
    check("the first start says nothing and installs nothing (%.1f s)" % seconds, not text and version_of(user) == "1.1.2 public", text)
    looked(user, github, "1.1.3", asked)
    check("the release was fetched in the background", state(user).get("ready") == "1.1.3", state(user))
    for source_name in ("resume", "clear", "compact"):
        hook(user, "session-start", source_name, "A")
    check("resume, clear and compact don't install", version_of(user) == "1.1.2 public")
    hook(user, "session-end", "startup", "A")
    # another session that is still open: a mark with a process that lives
    update.ROOT = user
    other = update.mark_file("B")
    update.ROOT = REPO
    put(user, "local/update/sessions/" + os.path.basename(other), json.dumps({"pid": os.getpid()}))
    text = session(user, "startup", "C")
    check("with another session open there, nothing is installed", version_of(user) == "1.1.2 public", text)
    hook(user, "session-end", "startup", "B")
    before = {n: get(user, n) for n in PERSONAL}
    text = session(user, "startup", "D")
    show(text)
    check("the next real start installs it", version_of(user) == "1.1.3 public", text)
    check("and says in one line what is new, from the package", "a made-up line about what is new" in text and "\n" not in text, text)
    check("personal files are the same, the new file is there",
          all(get(user, n) == before[n] for n in PERSONAL) and get(user, "scripts/added.py") is not None)
    again = session(user, "startup", "E")
    check("the line comes once", not again, again)

    case("--undo")
    code, text = run([sys.executable, "scripts/update.py", "--undo"], user)
    show(text)
    check("one command goes back to 1.1.2, file for file",
          code == 0 and not differences({k: v for k, v in everything(user).items() if not k.startswith("local/")},
                                        {k: v for k, v in everything(at112).items() if not k.startswith("local/")}), text)
    check("and the undone release is skipped", state(user).get("skipped") == ["1.1.3"], state(user))
    new_look(user, github)
    check("it isn't fetched again", not state(user).get("ready"), state(user))
    first_undo = copy_of(pristine, work, "undo-v1.1")
    put(first_undo, "local/upgrade.py", get(f112, "scripts/update.py"))
    github.offer(r112)
    run([sys.executable, "local/upgrade.py"], first_undo)
    code, text = run([sys.executable, "scripts/update.py", "--undo"], first_undo)
    left = differences({k: v for k, v in everything(first_undo).items() if not k.startswith(("local/saved/", "local/upgrade.py"))}, before_all)
    check("from 1.1.2 it goes back to v1.1, the user's connector to its old place", code == 0 and not left, left or text)

    def unchanged(folder, reference, label):
        left = differences(everything(folder), everything(reference))
        check(label, version_of(folder) == "1.1.2 public" and not left, "%s %s" % (version_of(folder), left[:10]))

    def bad_case(title, release, say, at_start=False, mode="up"):
        case(title)
        folder = copy_of(at112, work, "bad-" + re.sub(r"\W+", "-", title)[:30])
        github.offer(release)
        github.mode = mode
        new_look(folder, github, release[0] if at_start else None)
        text = session(folder, "startup")
        github.mode = "up"
        show(text or "(nothing)")
        check("it says: " + say if say else "it says nothing", say in text if say else not text, text + str(state(folder)))
        unchanged(folder, at112, "1.1.2 is still there, every file the same")
        return folder

    bad_case("wrong checksum", (r113[0], r113[1], b"0" * 64 + b"\n", r113[3]), "checksum is wrong")
    bad_case("wrong signature", r113[:3] + (bytes(384),), "signature is wrong")
    bad_case("an older package offered as a newer one", ("1.1.4",) + r112[1:], "signature is wrong")
    for title, entry in (("outside path", ("../outside.txt", b"x", 0o100644)),
                         ("a path into a personal place", ("Local/secrets/x.json", b"x", 0o100644)),
                         ("a backslash path", ("scripts\\..\\..\\x", b"x", 0o100644)),
                         ("a link", ("scripts/link", b"/etc", 0o120777)),
                         ("an absurd size", ("big.bin", bytes(5_000_000), 0o100644)),
                         ("two names that differ in capitals only", ("readme.MD", b"x", 0o100644))):
        folder = bad_case(title, factory.signed("1.1.3", rezip(r113[1], [entry])), "was not installed", at_start=True)
        check("the release is skipped from then on, nothing got outside",
              state(folder).get("skipped") == ["1.1.3"] and not os.path.exists(os.path.join(work, "outside.txt")), state(folder))
    broken = factory.signed("1.1.3", rezip(r113[1], change={"scripts/startup_check.py": b"this is not python (\n"}))
    folder = bad_case("broken release", broken, "failed its checks here", at_start=True)
    check("it is skipped", state(folder).get("skipped") == ["1.1.3"], state(folder))
    bad_case("redirect to a host that isn't allowed", r113, "isn't GitHub over HTTPS", mode="elsewhere")

    case("interruption: the download stops halfway")
    folder = copy_of(at112, work, "cut")
    github.offer(r113)
    github.mode = "cut"
    new_look(folder, github)
    github.mode = "up"
    text = session(folder)
    check("silent, nothing kept, nothing changed", not text and not state(folder).get("ready"), text + str(state(folder)))
    unchanged(folder, at112, "1.1.2 is still there, every file the same")

    case("interruption: the install is killed halfway")
    slow = factory.signed("1.1.3", rezip(r113[1], change={"hooks/session_start.py": b"import time\ntime.sleep(8)\n"}))
    folder = copy_of(at112, work, "killed")
    github.offer(slow)
    new_look(folder, github, "1.1.3")
    process = subprocess.Popen([sys.executable, "scripts/update.py", "--session-start"], cwd=folder, env=ENV,
                               stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    process.stdin.write(b'{"source": "startup", "session_id": "K"}')
    process.stdin.close()
    end = time.time() + 60
    while version_of(folder) != "1.1.3 public" and time.time() < end:
        time.sleep(0.05)
    time.sleep(1)
    process.kill()
    process.wait()
    check("killed with the new files in place", version_of(folder) == "1.1.3 public", version_of(folder))
    hook(folder, "session-end", "startup", "K")
    text = session(folder, "startup", "L")
    show(text)
    check("the next start puts 1.1.2 back and says so", "interrupted" in text, text)
    unchanged(folder, at112, "1.1.2 is there, every file the same")

    case("offline")
    folder = copy_of(at112, work, "offline")
    github.offer(r113)
    github.mode = "down"
    text = new_look(folder, github)
    text += session(folder)
    github.mode = "up"
    check("silent, and another day is tried", not text and state(folder).get("checked", 0) > 0 and not state(folder).get("ready"), text)
    hits = len(github.hits)
    session(folder)
    time.sleep(1.5)
    check("not a second time the same day", len(github.hits) == hits, github.hits[hits:])
    unchanged(folder, at112, "1.1.2 is still there, every file the same")

    case("a silent GitHub")
    folder = copy_of(at112, work, "silent")
    github.mode = "silent"
    set_state(folder, checked=0)
    text, seconds = hook(folder, "session-start")
    hook(folder, "session-end")
    check("the start takes %.2f s (at most 2), and says nothing" % seconds, seconds < 2 and not text, "%s %s" % (seconds, text))
    time.sleep(8)
    github.mode = "up"
    unchanged(folder, at112, "1.1.2 is still there, every file the same")

    case("older versions only")
    folder = copy_of(at112, work, "older")
    github.releases = []
    for release in (r112, factory.signed("1.1", r112[1]), factory.signed("1.1.1", r113[1])):
        github.publish(*release)
    new_look(folder, github)
    text = session(folder)
    check("nothing is fetched or installed", not text and not state(folder).get("ready")
          and not any(h.startswith("/download/") for h in github.hits[-1:]), text + str(state(folder)))
    unchanged(folder, at112, "1.1.2 is still there, every file the same")

    case("switched off")
    folder = copy_of(at112, work, "off")
    github.offer(r113)
    new_look(folder, github, "1.1.3")
    code, text = run([sys.executable, "scripts/update.py", "--off"], folder)
    show(text)
    hits = len(github.hits)
    set_state(folder, checked=0, ready="1.1.3")
    text = session(folder)
    time.sleep(1.5)
    check("no look and no install, though a release was waiting", not text and len(github.hits) == hits, text)
    unchanged(folder, at112, "1.1.2 is still there, every file the same")
    shown = json.loads(run([sys.executable, "scripts/update.py", "--status", "--json"], folder)[1])
    check("--status --json says off", shown["on"] is False and shown["version"] == "1.1.2", shown)
    run([sys.executable, "scripts/update.py", "--on"], folder)
    new_look(folder, github, "1.1.3")
    check("--on brings it back", state(folder).get("ready") == "1.1.3", state(folder))

    case("a git checkout, and a computer that can't check signatures")
    folder = copy_of(at112, work, "git")
    put(folder, ".git/HEAD", "ref: refs/heads/main\n")
    github.offer(r113)
    hits = len(github.hits)
    new_look(folder, github)
    text = session(folder)
    show(text)
    check("a folder with .git is only told", "1.1.3 is out" in text and "git" in text, text)
    check("nothing was downloaded", not any(h.startswith(("/download/", "/asset/")) for h in github.hits[hits:]), github.hits[hits:])
    check("and only once a day", not session(folder))
    folder = copy_of(at112, work, "noverify")
    old = get(folder, "scripts/update.py")
    broken_check = re.sub(rb"KNOWN_TEXT, KNOWN_SIGNATURE\)(\r?\n\s+and)", rb"KNOWN_TEXT, wrong)\1", old, count=1)  # either line ending
    check("the copy's signature check is broken for this case", broken_check != old)
    put(folder, "scripts/update.py", broken_check)
    reference = copy_of(folder, work, "noverify-kept")
    new_look(folder, github)
    text = session(folder)
    show(text)
    check("it is only told", "can't check signatures" in text, text)
    unchanged(folder, reference, "nothing changed")

    case("a connector whose requirements changed")
    for fails in (False, True):
        folder = copy_of(at112, work, "venv-%s" % fails)
        manifest = json.loads(get(folder, "connectors/archive/ht813/connector.json"))
        manifest["requires"]["packages"] = ["mcp==9.9.9"]
        newer = factory.signed("1.1.3", rezip(r113[1], change={
            "connectors/archive/ht813/connector.json": json.dumps(manifest, indent=2).encode()}))
        stamp = get(folder, "local/venvs/ht813/requires.json")
        if fails:
            put(folder, "local/fail-rebuild", "")
        github.offer(newer)
        new_look(folder, github, "1.1.3")
        text = session(folder)
        show(text)
        time.sleep(3)
        now = json.loads(get(folder, "local/venvs/ht813/requires.json"))
        if fails:
            check("a failed rebuild keeps the old environment", get(folder, "local/venvs/ht813/requires.json") == stamp
                  and state(folder).get("rebuild") == ["ht813"], now)
        else:
            check("it is built again in the background", now["packages"] == ["mcp==9.9.9"] and not state(folder).get("rebuild"), now)

    case("a rebuild that was stopped halfway (power cut during pip)")
    for gone in (False, True):
        folder = copy_of(at112, work, "stopped-%s" % gone)
        stamp = get(folder, "local/venvs/ht813/requires.json")
        venvs = os.path.join(folder, "local", "venvs")
        os.rename(os.path.join(venvs, "ht813"), os.path.join(venvs, "ht813.old"))
        if not gone:  # the new one was begun: there, but never finished
            put(folder, "local/venvs/ht813/half", "x")
        put(folder, "local/fail-rebuild", "")  # and offline, so it can't be built either
        run([sys.executable, "scripts/update.py", "--renew"], folder)
        check("the working environment is back (%s)" % ("nothing new yet" if gone else "a half-built one beside it"),
              get(folder, "local/venvs/ht813/requires.json") == stamp and not os.path.exists(os.path.join(venvs, "ht813.old"))
              and get(folder, "local/venvs/ht813/half") is None, os.listdir(venvs))

    case("a file that another program holds while the old version is put back")
    held = os.path.join(work, "held")
    for name in ("a.txt", "b.txt", "c.txt"):
        put(held, "local/update/backup/1/" + name, "old")
        put(held, name, "old" if name == "c.txt" else "new")
    put(held, "added.txt", "new")
    journal = {"backup": "1", "added": ["added.txt"], "moves": [], "replaced": {n: 0o644 for n in ("a.txt", "b.txt", "c.txt")}}
    written, saved = [], (update.ROOT, update.write_bytes)

    def busy(file, data, mode=None):
        if file.endswith("a.txt"):
            raise PermissionError("in use")
        written.append(os.path.basename(file))
        saved[1](file, data, mode)
    try:
        update.ROOT, update.write_bytes = held, busy
        update.restore(journal)
        raised = False
    except PermissionError:
        raised = True
    finally:
        update.ROOT, update.write_bytes = saved
    check("every other file is still put back, then it says that it failed",
          raised and get(held, "b.txt") == b"old" and get(held, "added.txt") is None, written)
    check("an unchanged file isn't written at all", "c.txt" not in written, written)

    case("the v1.1 step, killed right after its first two files")
    folder = old_folder(work, "v1.1-public", "killed-v11")
    kept = copy_of(folder, work, "killed-v11-kept")
    put(folder, "local/upgrade.py", get(f112, "scripts/update.py"))
    put(folder, "local/kill.py", "import os, sys\nimport upgrade as u\nreal, done = u.write_bytes, []\n\n"
        "def write(file, data, mode=None):\n    real(file, data, mode)\n"
        "    if not os.path.relpath(file, u.ROOT).replace(os.sep, '/').startswith('local/'):\n        done.append(file)\n"
        "    if len(done) == 2:\n        os._exit(9)\n\nu.write_bytes = write\nsys.exit(u.main([]))\n")
    code, text = run([sys.executable, "local/kill.py"], folder)
    check("it was stopped there", code == 9 and get(folder, "hooks/session_start.py") == get(f112, "hooks/session_start.py")
          and version_of(folder) == "1.1 public", "%s %s" % (code, text))
    code, text = run([sys.executable, "hooks/session_start.py"], folder, b'{"source": "startup", "session_id": "V"}')
    left = [n for n in differences(everything(folder), everything(kept)) if not n.startswith("local/")]
    check("the next session start puts v1.1 back, file for file", "interrupted" in text and not left, "%s %s" % (left[:10], text[:600]))

    case("names that differ only in capitals")
    check("a release with one is refused by the maker's tool",
          make_release.case_clash({"docs/NOTES.md": 1}, {"1.0": {"docs/Notes.md": "x"}}) == ("docs/Notes.md", "docs/NOTES.md")
          and make_release.case_clash({"docs/Notes.md": 1}, {"1.0": {"docs/Notes.md": "x"}}) is None)

    case("the maker's tool")
    for words, say in ((["--tag", "v1.1.4-public"], "so the tag is"),):
        code, text = run([sys.executable, "scripts/make_release.py", "--key", factory.key] + words, f113)
        check("a tag that isn't VERSION is refused", code != 0 and say in text, text)
    put(f113, "VERSION", "1.0 public\n")
    run(["git", "add", "-A"], f113)
    code, text = run([sys.executable, "scripts/make_release.py", "--key", factory.key], f113)
    check("an older version is refused", code != 0 and "isn't newer" in text, text)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", default=REPO)
    p.add_argument("--keep", action="store_true", help="leave the temporary folder")
    a = p.parse_args()
    tags = subprocess.run(["git", "tag", "--list"], cwd=REPO, capture_output=True, text=True).stdout.split()
    if not {"v1-public", "v1.1-public"} <= set(tags):
        print("FAILED: the tags v1-public and v1.1-public are needed (git fetch --tags; in CI: fetch-depth: 0)")
        return 1
    github = GitHub()
    work = os.path.realpath(tempfile.mkdtemp(prefix="selftest-update-"))
    try:
        tests(work, os.path.abspath(a.source), github)
    except Exception as error:
        import traceback
        traceback.print_exc()
        check("the test ran to its end", False, error)
    finally:
        github.server.shutdown()
        if a.keep:
            print("kept: " + work)
        else:
            with contextlib.suppress(Exception):
                time.sleep(2)  # a background process may still be closing
                update.remove_tree(work)
    failed = RESULTS.count(False)
    print("\n%d checks, %d failed: %s" % (len(RESULTS), failed, "FAILED" if failed or not RESULTS else "SELFTEST_OK"))
    return 1 if failed or not RESULTS else 0


if __name__ == "__main__":
    sys.exit(main())
