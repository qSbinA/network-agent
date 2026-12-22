"""setup_lib.py - what setup.py, connectors.py and reach.py share.

Python's standard library only. Where a secret can go: from the keyboard, typed hidden, or
from the file given with --answers, into local/secrets/ (the token key into .env). Never
onto the screen, into a log or into .mcp.json.

Exit codes of the three tools: 0 done, 1 failed, 2 wrong usage, 3 a person has to do a step.
"""

import argparse
import getpass
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import urllib.request

if sys.version_info < (3, 12):
    sys.exit("Network Agent needs Python 3.12 or newer, and this is %d.%d. Get a newer one from "
             "https://www.python.org/downloads/ and run this again with it." % sys.version_info[:2])

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["HOME_AGENT_REPO"] = ROOT  # registry.py and the hooks must mean this folder too
for part in ("scripts", os.path.join("connectors", "common")):
    sys.path.insert(1, os.path.join(ROOT, part))
import manifest  # noqa: E402
import registry  # noqa: E402

LOCAL = os.path.join(ROOT, "local")
KEY = os.path.join(LOCAL, "keys", "agent_key")
DRY_MARK = os.path.join(LOCAL, "dry-run.txt")
CHANGES, TOKEN = "AGENT_MAY_CHANGE", manifest.TOKEN_KEY
UV_VERSION = "0.11.26"
REACH_NEEDS = {"python": "3.13", "packages": ["paramiko==5.1.0"]}  # the same Python as the first connector, so setup gets one
FAILED, USAGE, PERSON = 1, 2, 3
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}


class Stop(Exception):
    """A plain reason to end, and the exit code."""

    def __init__(self, text, code=FAILED):
        super().__init__(text)
        self.code = code


# ---------- options, the same for all three ----------
class options:  # filled in by read_options()
    answers, dry_run, check, yes, typing = {}, False, False, False, False
    install = None  # the answer to the one question about installing, once it was asked


def common_options():
    p = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    p.add_argument("--answers", metavar="FILE", help="take the answers from this JSON file (setup/example-answers.json shows the form)")
    p.add_argument("--dry-run", action="store_true", help="for tests, in a copy of the folder: write the files, install nothing, sign in nowhere")
    p.add_argument("--check", action="store_true", help="only show what is set, by name")
    p.add_argument("--yes", action="store_true", help="the person agreed to installing software and to a sign-in test")
    return p


def read_options(given):
    options.dry_run, options.check, options.yes = (getattr(given, k, False) for k in ("dry_run", "check", "yes"))
    file = getattr(given, "answers", None)
    if file:
        options.answers = registry.read_json(file)
        if not isinstance(options.answers, dict):
            raise Stop("The answers file can't be read as JSON: %s" % file, USAGE)
    options.typing = keyboard() and not file


def guard_dry_run(strict=False):
    """A dry run writes made-up settings, so it stays out of a folder that holds real ones."""
    marked = os.path.isfile(DRY_MARK)
    if options.dry_run and not marked:
        if any(os.path.exists(registry.path(p)) for p in (".env", ".mcp.json", "local/links.json", "local/keys")):
            raise Stop("A dry run writes made-up settings, and this folder holds real ones. Use a copy of the folder.", USAGE)
        write(DRY_MARK, "This folder was filled by a dry run. Its settings are made up.\n")
    if marked and not options.dry_run:
        text = "This folder holds made-up settings from a dry run."
        if strict:
            raise Stop(text + " Use a fresh copy of Network Agent for the real thing.", USAGE)
        print("Note: " + text)


# ---------- talking to the person ----------
def keyboard():
    """True only when a person can type here. A program that runs this has no terminal to give."""
    if not sys.stdin or not sys.stdin.isatty():
        return False
    if os.name == "nt":  # NUL also claims to be a terminal
        import ctypes
        kernel, mode = ctypes.windll.kernel32, ctypes.c_uint32()
        kernel.GetStdHandle.restype = ctypes.c_void_p
        return bool(kernel.GetConsoleMode(ctypes.c_void_p(kernel.GetStdHandle(-10)), ctypes.byref(mode)))
    return True


def ask(question, default=""):
    answer = input("%s%s: " % (question, " [%s]" % default if default else "")).strip()
    return answer or default


def ask_secret(question):
    while True:
        value = getpass.getpass("%s (hidden: nothing shows while you type): " % question)
        if not re.search(r"[\x00-\x1f\x7f]", value):
            return value
        print("That held a character no password has. To paste, use a right click instead of Ctrl+V.")


def ask_yes(question, default=None):
    hint = {True: "Y/n", False: "y/N", None: "yes/no"}[default]
    while True:
        answer = input("%s [%s]: " % (question, hint)).strip().lower()
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        if not answer and default is not None:
            return default
        print("Please type yes or no.")


def allowed(what, line):
    """For the two steps that ask first: installing software, and a sign-in test on a device that
    can lock. A person is asked here. The agent gets `line`, to use after the person's yes."""
    if options.yes:
        return True
    if options.typing:
        return ask_yes(what, True)
    print("This asks first: %s" % what)
    print("  Ask the user in the chat. After a yes: %s --yes" % line)
    return False


def python_name():
    """What to type for this Python: python, python3 or py."""
    kept = os.environ.get("NETWORK_AGENT_PYTHON")
    if kept:
        return kept
    me = os.path.normcase(os.path.realpath(sys.executable))
    own = re.sub(r"\.exe$", "", os.path.basename(sys.executable), flags=re.I)
    found = [(n, shutil.which(n)) for n in dict.fromkeys((own, "python3", "python", "py"))]
    for name, path in found:
        if path and os.path.normcase(os.path.realpath(path)) == me:
            return name
    for name, path in found:  # on Windows a python in WindowsApps can be only a link to the Store
        if path and (name == "py" or "windowsapps" not in path.lower()):
            return name
    return '"%s"' % sys.executable


def agent_line(script, *words):
    return " ".join([python_name(), "setup/" + script] + list(words))


def person_line(script, *words):
    """One line that works from any folder, so nobody has to find the right one first."""
    path = os.path.join(ROOT, "setup", script).replace("\\", "/")  # every shell on Windows takes these
    return " ".join([python_name(), '"%s"' % path if re.search(r"[^\w/:.-]", path) else path] + list(words))


# ---------- files ----------
def _text(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return f.read()
    except FileNotFoundError:
        return None


def write(path, text, private=False):
    """Write a file in one step, and only when it changes. A private one is readable by this user alone."""
    if _text(path) == text:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o644), "w",
                   encoding="utf-8", newline="\n") as f:
        if private:
            lock_down(temporary)  # before anything is in it
        f.write(text)
    try:
        os.replace(temporary, path)
    except OSError:
        os.remove(temporary)
        raise
    return True


def lock_down(path):
    if os.name != "nt":
        os.chmod(path, 0o600)
        return
    who = "%s\\%s" % (os.environ.get("USERDOMAIN", "."), os.environ.get("USERNAME", ""))
    # Reset first: rights copied from the folder can count as the file's own, and /inheritance:r keeps those.
    subprocess.run(["icacls", path, "/reset"], capture_output=True, **NO_WINDOW)
    done = subprocess.run(["icacls", path, "/inheritance:r", "/grant:r", who + ":F"], capture_output=True, **NO_WINDOW)
    if done.returncode:
        print("Warning: could not limit %s to your user." % os.path.relpath(path, ROOT))


def load(path, empty):
    """The JSON in a file that belongs to the user. One that can't be read stops the tool, so nothing in it is lost."""
    if not os.path.exists(path):
        return empty
    data = registry.read_json(path)
    if not isinstance(data, type(empty)):
        raise Stop("%s can't be read as JSON. Fix it or move it away, then run this again." % os.path.relpath(path, ROOT))
    return data


def save(path, data, private=False):
    return write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", private)


def set_env(key, value):
    """Set one line of .env and keep every other line."""
    path = registry.path(".env")
    lines = (_text(path) or "").splitlines()
    at = [i for i, line in enumerate(lines) if line.partition("=")[0].strip() == key]
    if at:
        lines[at[0]] = "%s=%s" % (key, value)
        lines = [line for i, line in enumerate(lines) if i not in at[1:]]
    else:
        lines.append("%s=%s" % (key, value))
    return write(path, "\n".join(lines) + "\n", private=True)


def token_key_good():
    return bool(re.fullmatch(r"(?:[0-9a-fA-F]{2}){16,}", registry.dotenv().get(TOKEN, "")))


def ensure_token_key():
    """The key that signs the connectors' confirm tokens. Made here; nobody has to see it."""
    if not token_key_good():
        set_env(TOKEN, secrets.token_hex(32))
        print("Made the token key in .env.")


# ---------- the allow list ----------
def reach_rules():
    """Every form in which the agent can call reach.py, so Claude Code doesn't prompt for each command."""
    shells = ("Bash", "PowerShell") if os.name == "nt" else ("Bash",)
    pythons = ("python", "python3", "py") if os.name == "nt" else ("python", "python3")
    return ["%s(%s setup/reach.py %s *)" % (shell, python, command)
            for shell in shells for python in pythons for command in ("run", "add", "test", "skip", "remove")] + [
            "%s(%s setup/reach.py list)" % (shell, python) for shell in shells for python in pythons]


def change_allow_list(add=(), drop=lambda rule: False):
    path = registry.path(".claude", "settings.local.json")
    data = load(path, {})
    rules = data.setdefault("permissions", {}).setdefault("allow", [])
    new = [r for r in rules if r in add or not drop(r)]
    new += [r for r in add if r not in new]
    if new == rules:
        return False
    data["permissions"]["allow"] = new
    if not new:
        del data["permissions"]["allow"]
    if not data["permissions"]:
        del data["permissions"]
    if data:
        return save(path, data)
    os.remove(path)
    return True


def changes_answer():
    """True, False, or None while the question isn't answered (a <placeholder> is no answer)."""
    return None if registry.dotenv().get(CHANGES, "").startswith("<") else registry.may_change()


def set_changes(on):
    """Save the one answer. The connectors' switches follow it at their next start (launch.py)."""
    changed = set_env(CHANGES, "yes" if on else "no")
    mine = reach_rules()
    return change_allow_list(mine if on else (), lambda rule: rule in mine) or changed


# ---------- environments ----------
def find_uv():
    exe = "uv.exe" if os.name == "nt" else "uv"
    home = os.path.expanduser("~")
    return shutil.which("uv") or next((p for p in (os.path.join(d, exe) for d in (
        os.path.join(LOCAL, "uv"), os.path.join(home, ".local", "bin"), os.path.join(home, ".cargo", "bin")))
        if os.path.isfile(p)), None)


def install_uv():
    """uv's own installer, in a fixed version, into local/uv/. It leaves PATH and the rest of the computer alone."""
    name = "install.ps1" if os.name == "nt" else "install.sh"
    url = "https://astral.sh/uv/%s/%s" % (UV_VERSION, name)
    print("Installing uv %s into local/uv/ ..." % UV_VERSION)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        script = os.path.join(temp, name)
        try:
            if shutil.which("curl"):  # Python on a Mac may lack the certificates that curl has
                subprocess.run(["curl", "-LsSf", url, "-o", script], check=True, timeout=120, capture_output=True)
            else:
                with urllib.request.urlopen(url, timeout=60) as r, open(script, "wb") as f:
                    f.write(r.read())
            command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script] if os.name == "nt" else ["sh", script]
            done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=600, stdin=subprocess.DEVNULL,
                                  env=dict(os.environ, UV_UNMANAGED_INSTALL=os.path.join(LOCAL, "uv"), TEMP=temp, TMP=temp, TMPDIR=temp))
            problem = done.stderr.strip()[-400:] if done.returncode else ""
        except (OSError, subprocess.SubprocessError) as e:
            problem = type(e).__name__
    if problem or not find_uv():
        raise Stop("uv could not be installed (%s). Install it yourself, https://docs.astral.sh/uv/ says how, and run this again."
                   % (problem or "its program isn't there"))


def venv_python(name):
    return os.path.join(LOCAL, "venvs", name, *(("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")))


def built_from(requires):
    """What an environment was built from. The folder counts too: an environment stops working when it is moved."""
    return dict(requires, folder=ROOT)


def venv_ready(name, requires):
    stamp = os.path.join(LOCAL, "venvs", name, "requires.json")
    return registry.read_json(stamp) == built_from(requires) and os.path.isfile(venv_python(name))


def may_install(needed, line):
    """Ask once before anything is downloaded, and name all of it. `needed`: {what it is for: its `requires`}."""
    if options.install is None:
        print("This has to be installed. What isn't on this computer yet comes from the internet, and all of it goes into local/ in this folder:")
        if not find_uv():
            print("  - uv %s, the program that builds the environments" % UV_VERSION)
        print("  - Python %s for them, separate from the computer's own" % " and ".join(sorted({r["python"] for r in needed.values()})))
        for what, requires in needed.items():
            print("  - %s: %s, and the packages these need" % (what, ", ".join(requires["packages"])))
        options.install = allowed("Install what is missing?", line)
    return options.install


def build_venv(name, requires, line):
    """Build local/venvs/<name>/ from a manifest's `requires`. True when something was built. A connector that the
    user asked for brings its packages without a question; uv is asked about, and setup.py asks before all of it."""
    if options.dry_run:
        print("  Dry run: local/venvs/%s/ is not built." % name)
        return False
    if venv_ready(name, requires):
        return False
    if (options.install is False or not find_uv()) and not may_install({"the connector " + name: requires}, line):
        raise Stop("Nothing was installed, so %s can't be used yet." % name, PERSON)
    if not find_uv():
        install_uv()
    folder, uv = os.path.join(LOCAL, "venvs", name), find_uv()
    os.makedirs(LOCAL, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME")}
    # uv brings a Python of its own, so an update of the computer's Python can't break a connector. What it
    # downloads stays in this folder too, unless the user's own settings say otherwise.
    for key, value in (("UV_PYTHON_INSTALL_DIR", os.path.join(LOCAL, "uv", "python")), ("UV_CACHE_DIR", os.path.join(LOCAL, "uv", "cache")),
                       ("UV_PYTHON_PREFERENCE", "only-managed"), ("UV_PYTHON_INSTALL_BIN", "0"), ("UV_PYTHON_INSTALL_REGISTRY", "0")):
        env.setdefault(key, value)
    print("Building local/venvs/%s/ (Python %s; %s). This can take a few minutes ..."
          % (name, requires["python"], ", ".join(requires["packages"])), flush=True)
    for command in ([uv, "venv", "--clear", "--python", requires["python"], folder],
                    [uv, "pip", "install", "--python", venv_python(name)] + requires["packages"]):
        try:
            done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                                  timeout=1200, stdin=subprocess.DEVNULL, cwd=LOCAL)
        except subprocess.TimeoutExpired:
            raise Stop("uv took longer than 20 minutes and was stopped. Is the internet connection up? Run this again.")
        if done.returncode:
            raise Stop("uv could not build it: %s" % done.stderr.strip()[-800:])
    save(os.path.join(folder, "requires.json"), built_from(requires))
    return True


# ---------- the agent's SSH key ----------
def ensure_key():
    """The agent's own key pair. RSA, because older network gear knows it too. Returns the public line."""
    public = KEY + ".pub"
    if not os.path.isfile(KEY):
        os.makedirs(os.path.dirname(KEY), exist_ok=True)
        maker, library = shutil.which("ssh-keygen"), venv_python("reach")
        ways = [[maker, "-q", "-t", "rsa", "-b", "3072", "-m", "PEM", "-N", "", "-C", "network-agent", "-f", KEY]] if maker else []
        if os.path.isfile(library):
            ways.append([library, "-c", "import sys, paramiko; k = paramiko.RSAKey.generate(3072); k.write_private_key_file(sys.argv[1]); "
                         "open(sys.argv[1] + '.pub', 'w').write('%s %s network-agent\\n' % (k.get_name(), k.get_base64()))", KEY])
        for command in ways:
            subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
            if os.path.isfile(KEY):
                break
        else:
            raise Stop("The agent's SSH key can't be made yet: ssh-keygen %s, and the SSH library isn't installed."
                       % ("didn't work" if maker else "isn't on this computer"), PERSON)
        lock_down(KEY)
        print("Made the agent's own SSH key in local/keys/.")
    if not os.path.isfile(public):
        raise Stop("local/keys/agent_key.pub is missing. Put it back, or delete local/keys/ to get a new key (then add each device again).")
    return _text(public).strip()


# ---------- where the first run stands ----------
def setup_open():
    """What setup still needs, by name. Empty when it is finished."""
    core = registry.connector(manifest.CORE) or {"name": manifest.CORE}
    todo = [TOKEN] if not token_key_good() else []
    todo += [CHANGES] if changes_answer() is None else []
    todo += ["network/"] if not os.path.isfile(registry.path("network", "INDEX.md")) else []
    todo += ["local/keys/agent_key"] if not os.path.isfile(KEY) else []
    if manifest.CORE not in registry.mcp_blocks():
        todo += registry.settings(core)[1] or [manifest.CORE + " in .mcp.json"]
    return todo


def update_first_run():
    """Setup's own part of local/first-run.json. The steps after it are the agent's to write."""
    path = os.path.join(LOCAL, "first-run.json")
    state = load(path, {})
    done = state.setdefault("done", [])
    if "setup" not in done:
        finished = not setup_open()
        done += ["setup"] if finished else []
        state["next"] = "/first-scan" if finished else "/setup"
    state.setdefault("next", "")
    state.setdefault("optimize_offered", False)
    save(path, state)


def run_tool(main):
    """Start one of the tools: plain messages in place of tracebacks, and an exit code."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        code = main() or 0
    except (Stop, manifest.ManifestError) as e:
        print(e)
        code = getattr(e, "code", FAILED)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. What was finished is kept; run it again to go on.")
        code = FAILED
    except OSError as e:
        print("Stopped: %s (%s)" % (e.strerror or type(e).__name__, os.path.basename(str(e.filename or ""))))
        code = FAILED
    sys.stdout.flush()
    sys.exit(code)
