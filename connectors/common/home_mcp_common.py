"""Shared code for the custom connectors: the preview-and-confirm gate, the
sign-in lock, the denylist, and the masking and capping of output.

Every tool that changes something goes through `gated_mutation`; no server
sends a change to a device any other way.

  - The switch comes first. While the user's one yes (AGENT_MAY_CHANGE) is
    missing, launch.py keeps the connector's switch off, and a change can only
    be previewed.
  - A change is previewed, then applied. The preview returns a one-time token
    bound to the tool, its exact arguments and the device's current state. The
    agent reads the preview, checks that it is what was asked for, and calls
    again with the token. The token guards against mistakes: a different
    argument, a device that changed in the meantime, or a stale preview is
    refused. It isn't a question to the user.
  - confirm=true never applies anything.

Token format: "<ts>.<sig16>". `ts` is the unix time. The first 8 hex digits
are an HMAC of time, tool and arguments; the last 8 are an HMAC of time and
device state, so that the refusal can say which of the two changed.

Standard library only: this file must load in every connector's environment.
"""

import hashlib
import hmac
import json
import os
import re
import socket
import time
import urllib.parse
from contextlib import contextmanager
from pathlib import Path

__all__ = [
    "GateError",
    "data_root",
    "snapshot_dir",
    "mark_snapshot",
    "switch_on",
    "get_hmac_key",
    "canonical_args",
    "make_confirm_token",
    "verify_confirm_token",
    "gated_mutation",
    "FailClosedLatch",
    "climbs",
    "Denylist",
    "redact",
    "cap_output",
    "wait_for_reboot",
]

# Preview size ceiling. The gate never cuts a preview: a longer one is refused
# instead. A server that shortens its own preview says so in it, as
# server_write_file does for a long file.
PREVIEW_MAX_CHARS = 20000

_ENV_KEY_NAME = "HOME_AGENT_HMAC_KEY"


class GateError(Exception):
    """Raised by the safety kit. `.user_message` is safe and useful to show
    verbatim as a tool result (actionable, never opaque, never secret)."""

    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


# ---------------------------------------------------------------------------
# where data lives, and the change switch
# ---------------------------------------------------------------------------

def data_root() -> Path:
    """The folder that holds .env, local/ and network/. launch.py sets it."""
    return Path(os.environ.get("NETWORK_AGENT_ROOT")
                or Path(__file__).resolve().parents[2])


def snapshot_dir(system: str) -> Path:
    """network/snapshots/<system>/, created on first use. Git ignores it."""
    folder = data_root() / "network" / "snapshots" / system
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def mark_snapshot(system: str) -> None:
    """Touch .fresh, so that the agent's hooks can tell how old a backup is."""
    (snapshot_dir(system) / ".fresh").write_text(
        time.strftime("%Y-%m-%dT%H:%M:%S"), encoding="utf-8")


def switch_on(key: str) -> bool:
    """A change switch from the manifest. Off unless it is clearly on."""
    return os.environ.get(key, "").strip().lower() in ("true", "yes", "on", "1")


_PYTHON = "python" if os.name == "nt" else "python3"


def run_line(script: str, *words: str) -> str:
    """A command for the user's own terminal, in the project folder."""
    return " ".join((_PYTHON, script) + words)


def configure_line(name: str) -> str:
    return run_line("setup/connectors.py", "configure", name)


def unlock_line(name: str) -> str:
    return run_line("connectors/common/launch.py", name, "--clear-lockout")


CHANGES_OFF = (
    "Changes are switched off, so nothing was sent. To let the agent make "
    "changes, run  %s setup/setup.py --changes on  and restart Claude "
    "Code." % _PYTHON)


def get_hmac_key() -> bytes:
    """The preview-token HMAC key from env HOME_AGENT_HMAC_KEY (hex string).
    Raises GateError with a fix-it message if missing or malformed."""
    raw = os.environ.get(_ENV_KEY_NAME, "").strip()
    fix = " Run setup/setup.py to write a new one to .env."
    if not raw:
        raise GateError(_ENV_KEY_NAME + " is not set, so a change can't be "
                        "previewed or confirmed." + fix)
    try:
        key = bytes.fromhex(raw)
    except ValueError:
        raise GateError(_ENV_KEY_NAME + " is not a hex string." + fix)
    if len(key) < 16:
        raise GateError(_ENV_KEY_NAME + " is too short." + fix)
    return key


# ---------------------------------------------------------------------------
# canonicalization + tokens
# ---------------------------------------------------------------------------

def canonical_args(args: dict) -> str:
    """Deterministic JSON for a tool-args dict: sorted keys, compact
    separators, ASCII-safe: no whitespace or ordering variance. The
    top-level `confirm` key is removed so the same call previews and
    confirms to the same canonical body."""
    if not isinstance(args, dict):
        raise GateError("canonical_args expects the tool-args dict.")
    clean = {k: v for k, v in args.items() if k != "confirm"}
    return json.dumps(clean, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, default=str)


def _state_hash(before_state) -> str:
    """sha256 hex of the canonical form of whatever the server read as
    before-state (dict/list -> canonical JSON; str/other -> str)."""
    if isinstance(before_state, (dict, list, tuple)):
        blob = json.dumps(before_state, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True, default=str)
    elif isinstance(before_state, bytes):
        return hashlib.sha256(before_state).hexdigest()
    else:
        blob = str(before_state)
    return hashlib.sha256(blob.encode("utf-8", "replace")).hexdigest()


def _hmac8(key: bytes, msg: str) -> str:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).hexdigest()[:8]


def _token_sig(key: bytes, ts: int, tool: str, args: dict, before_state) -> str:
    a = _hmac8(key, "%d|%s|%s" % (ts, tool, canonical_args(args)))
    s = _hmac8(key, "%d|%s" % (ts, _state_hash(before_state)))
    return a + s


def make_confirm_token(tool: str, args: dict, before_state) -> str:
    """Issue a preview token "<ts>.<sig16>" binding tool name + canonical
    args + sha256(before_state) under HOME_AGENT_HMAC_KEY. Raises GateError
    if the key is missing/malformed."""
    key = get_hmac_key()
    ts = int(time.time())
    return "%d.%s" % (ts, _token_sig(key, ts, tool, args, before_state))


_TOKEN_RE = re.compile(r"^(\d{9,12})\.([0-9a-f]{16})$")


def verify_confirm_token(token, tool: str, args: dict, before_state_now,
                         ttl_s: int = 600):
    """Verify a confirm token against the tool, the args of THIS call, and a
    FRESHLY re-read before-state. Returns (ok, reason). Rejects, with
    actionable reasons: malformed shape, expired/future timestamp, args
    drift (or a token minted for another tool), and before-state drift
    ("state changed since preview - re-previewing"). All signature
    comparisons are constant-time (hmac.compare_digest)."""
    if not isinstance(token, str):
        return False, "malformed confirm token (not a string) - re-previewing"
    m = _TOKEN_RE.match(token.strip())
    if not m:
        return False, ("malformed confirm token (expected '<ts>.<sig16>' "
                       "from a preview call) - re-previewing")
    ts = int(m.group(1))
    sig = m.group(2)
    now = int(time.time())
    if ts > now + 120:
        return False, "confirm token timestamp is in the future - re-previewing"
    if now - ts > ttl_s:
        return False, ("confirm token expired (preview older than %ds) - "
                       "re-previewing" % ttl_s)
    key = get_hmac_key()
    args_ok = hmac.compare_digest(
        sig[:8], _hmac8(key, "%d|%s|%s" % (ts, tool, canonical_args(args))))
    state_ok = hmac.compare_digest(
        sig[8:], _hmac8(key, "%d|%s" % (ts, _state_hash(before_state_now))))
    if args_ok and state_ok:
        return True, ""
    if args_ok:
        return False, "state changed since preview - re-previewing"
    return False, ("confirm token does not match these arguments (args "
                   "changed since preview, or the token belongs to a "
                   "different tool) - re-previewing")


# ---------------------------------------------------------------------------
# THE gate
# ---------------------------------------------------------------------------

_CONFIRM_TRUE_ERROR = (
    "REFUSED: confirm=true applies nothing here. Nothing was changed.\n"
    "  1. Call the tool without confirm: you get a preview and a one-time\n"
    "     token bound to these arguments and the device's current state.\n"
    "  2. Check that the preview is the change you mean to make.\n"
    "  3. Call the same tool with the same arguments and confirm='<token>'.")


_used_tokens: set = set()  # a restart looks the same to the token twice


def gated_mutation(tool_name: str, args: dict, read_before_state,
                   preview_render, apply, *, tier: str = "high",
                   snapshot=None, audit_note: str = "",
                   switch="") -> str:
    """The single mutation gate every mutating tool routes through.

    Parameters:
      tool_name          tool identity bound into the token.
      args               the FULL tool-args dict of this call (including its
                         `confirm` value, which this function interprets).
      read_before_state  () -> state. Called on preview AND re-called on
                         confirm; the fresh read must hash to what was signed
                         or the token is rejected (TOCTOU guard).
      preview_render     (before_state) -> str. Human before->after diff.
                         Raise GateError to refuse without issuing a token.
                         Never cut here: if it exceeds PREVIEW_MAX_CHARS the
                         change is refused as too broad. If the renderer
                         shortens something, the text must say so.
      apply              () -> result. The actual device write. Only reached
                         with a live, verified token (and after snapshot).
      tier               "info"|"low"|"high"|"critical". high/critical +
                         a snapshot callable => snapshot runs BEFORE apply,
                         and a snapshot failure ABORTS the apply.
      snapshot           optional () -> anything; raise (or return False) on
                         failure to abort the apply.
      audit_note         short note echoed into preview and applied output.
      switch             name of the change switch in the environment, or
                         True/False when the server worked it out. While it
                         is off, the preview comes without a token and nothing
                         is ever applied.

    Returns a string (tool result) in every path; never raises GateError to
    the MCP layer: key problems etc. come back as the actionable message.
    """
    if not isinstance(args, dict):
        return "ERROR: gated_mutation needs the tool-args dict."
    confirm = args.get("confirm")
    allowed = switch if isinstance(switch, bool) else (
        switch_on(switch) if switch else False)

    def _preview(prefix: str = "") -> str:
        try:
            before = read_before_state()
        except GateError as e:
            return e.user_message
        except Exception as e:
            return ("ERROR: could not read current device state for the "
                    "preview (%s: %s). Nothing was changed."
                    % (type(e).__name__, e))
        try:
            rendered = str(preview_render(before))
        except GateError as e:
            return e.user_message
        except Exception as e:
            return ("ERROR: preview rendering failed (%s: %s). Nothing was "
                    "changed." % (type(e).__name__, e))
        if len(rendered) > PREVIEW_MAX_CHARS:
            return ("REFUSED: change too broad - narrow it. The preview diff "
                    "is %d chars, too long to check. Split this into "
                    "smaller changes." % len(rendered))
        token = ""
        if allowed:
            try:
                token = make_confirm_token(tool_name, args, before)
            except GateError as e:
                return e.user_message
        lines = []
        if prefix:
            lines.append(prefix)
        lines.append("PREVIEW - nothing changed yet.")
        lines.append("Tool: %s" % tool_name)
        lines.append(rendered)
        if audit_note:
            lines.append("[audit] %s" % audit_note)
        if not allowed:
            lines.append(CHANGES_OFF)
            return "\n".join(lines)
        lines.append("To apply, re-call with confirm='%s' (valid ~10 min; "
                     "same arguments; rejected if the device state changes "
                     "first)." % token)
        return "\n".join(lines)

    # 1) absent / None / False / empty -> preview, never write.
    if confirm is None or confirm is False or \
            (isinstance(confirm, str) and not confirm.strip()):
        return _preview()

    # 2) bare true (bool or the literal string) -> loud error, never apply.
    if confirm is True or (isinstance(confirm, str)
                           and confirm.strip().lower() == "true"):
        return _CONFIRM_TRUE_ERROR

    # 3) switched off -> a token changes nothing.
    if not allowed:
        return "NOT APPLIED. " + CHANGES_OFF

    # 4) anything else is treated as a token.
    token = confirm.strip() if isinstance(confirm, str) else str(confirm)
    try:
        before_now = read_before_state()
    except GateError as e:
        return e.user_message
    except Exception as e:
        return ("ERROR: could not re-read device state to verify the confirm "
                "token (%s: %s). Nothing was changed."
                % (type(e).__name__, e))
    try:
        ok, reason = verify_confirm_token(token, tool_name, args, before_now)
    except GateError as e:
        return e.user_message
    if ok and token in _used_tokens:
        ok, reason = False, "this token was used already."
    if not ok:
        return _preview(prefix="NOT APPLIED: " + reason)

    if tier in ("high", "critical") and snapshot is not None:
        try:
            snap_result = snapshot()
            if snap_result is False:
                raise GateError("snapshot callable returned False")
        except GateError as e:
            return ("APPLY ABORTED: pre-apply snapshot failed (%s). The "
                    "change was NOT applied. Fix the snapshot first, "
                    "then re-preview." % e.user_message)
        except Exception as e:
            return ("APPLY ABORTED: pre-apply snapshot failed (%s: %s). The "
                    "change was NOT applied. Fix the snapshot first, "
                    "then re-preview." % (type(e).__name__, e))

    _used_tokens.add(token)
    try:
        result = apply()
    except GateError as e:
        return e.user_message
    except Exception as e:
        return "ERROR applying %s: %s: %s" % (tool_name, type(e).__name__, e)
    out = result if isinstance(result, str) else str(result)
    if audit_note:
        out += "\n[audit] %s" % audit_note
    return out


# ---------------------------------------------------------------------------
# sign-in lock: never retry a rejected password
# ---------------------------------------------------------------------------

_rejected_here: dict = {}  # lock name -> detail, for the life of this process


def _when_free(action, seconds=3.0):
    """Do something with the lock file. Windows refuses it for the instant that
    another connector reads or replaces it, which happens when several start at
    once, so a refusal counts only when it lasts."""
    deadline = time.time() + seconds
    while True:
        try:
            return action()
        except PermissionError:
            if time.time() > deadline:
                raise
            time.sleep(0.02)


class FailClosedLatch:
    """Never retry a password that a device has rejected.

    Many devices lock the account after a few wrong sign-ins. Once a password
    is rejected, the server stops trying, in this process and the next one.
    State: <root>/network/health/lockout_state.json, one entry per lock. A
    connector that sends a password to more than one place gives each its own
    lock, named "<connector>/<place>", so that one refusal doesn't stop the
    rest.

    latch.check() before a sign-in, latch.record_rejection(detail) when the
    device rejects one, latch.clear() once the password is corrected
    (launch.py <name> --clear-lockout). Nothing clears it by itself.

    When in doubt it stays shut: a lock is also kept in memory, and no sign-in
    happens while the file can't be read or written.
    """

    def __init__(self, name: str, state_file=None):
        self.name = name
        self._can_store = False
        if state_file:
            self.state_file = Path(state_file)
        else:
            self.state_file = (data_root() / "network" / "health" /
                               "lockout_state.json")

    # -- internals ----------------------------------------------------------
    @contextmanager
    def _locked(self):
        """Crude cross-process mutex via O_CREAT|O_EXCL lock file. Held only
        for the read-modify-write instant; stale locks (>30 s) are broken."""
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        lock_path = str(self.state_file) + ".lock"
        deadline = time.time() + 5.0
        fd = None
        while True:
            try:
                fd = _when_free(lambda: os.open(
                    lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(lock_path) > 30:
                        os.unlink(lock_path)
                        continue
                except OSError:
                    pass
                if time.time() > deadline:
                    raise GateError(
                        "Could not lock %s (stale %s?): remove the .lock "
                        "file if no other server is running."
                        % (self.state_file, lock_path))
                time.sleep(0.05)
        try:
            yield
        finally:
            if fd is not None:
                os.close(fd)
            try:
                _when_free(lambda: os.unlink(lock_path))
            except OSError:
                pass

    def _load(self) -> dict:
        """Every lock. A missing file means none; one that can't be read is an
        error, because it may hold a lock."""
        try:
            data = json.loads(_when_free(
                lambda: self.state_file.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            raise self._unusable("read", e) from None
        if not isinstance(data, dict):
            raise self._unusable("read", TypeError())
        return data

    def _unusable(self, what: str, error: Exception) -> GateError:
        return GateError(
            "STOPPED before signing in: the file with the sign-in locks can't "
            "be %s (%s: %s). Without it a rejected password could be sent "
            "again. If the file is damaged, this starts a new one:  %s "
            "connectors/common/launch.py %s --clear-lockout"
            % (what, self.state_file, type(error).__name__, _PYTHON,
               self.name.split("/")[0]))

    def _write(self, data: dict):
        tmp = "%s.tmp.%d" % (self.state_file, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, sort_keys=True)
        _when_free(lambda: os.replace(tmp, self.state_file))

    # -- public -------------------------------------------------------------
    def check(self):
        """Raise GateError when this lock is set, or when it couldn't be kept.
        Call before every sign-in."""
        entry = self._load().get(self.name)
        if self.name in _rejected_here:
            entry = {"latched": True, "detail": _rejected_here[self.name],
                     "iso": "this session"}
        if entry and entry.get("latched"):
            connector, _, place = self.name.partition("/")
            raise GateError(
                "STOPPED: the sign-in of '%s' was rejected (%s)%s. This server "
                "won't try it again, because more wrong tries can lock the "
                "account. The user corrects the password in their own "
                "terminal:  %s setup/connectors.py configure %s  Then clear "
                "the lock:  %s connectors/common/launch.py %s --clear-lockout  "
                "and restart Claude Code.%s"
                % (self.name, entry.get("iso", "an earlier day"),
                   (": %s" % entry["detail"]) if entry.get("detail") else "",
                   _PYTHON, connector, _PYTHON, connector,
                   " Everything that doesn't need '%s' goes on working." % place
                   if place else ""))
        if not self._can_store:
            try:
                with self._locked():
                    self._write(self._load())
            except OSError as e:
                raise self._unusable("written", e) from None
            self._can_store = True

    def record_rejection(self, detail: str = ""):
        """Set the lock the moment a password is refused, or when it was sent
        and the answer leaves that open. A device that can't be reached refused
        nothing."""
        detail = str(detail)[:500]
        _rejected_here[self.name] = detail
        try:
            with self._locked():
                data = self._load()
                data[self.name] = {
                    "latched": True,
                    "detail": detail,
                    "ts": int(time.time()),
                    "iso": time.strftime("%Y-%m-%dT%H:%M:%S"),
                }
                self._write(data)
        except (OSError, GateError):
            pass  # this process keeps it in memory; the next can't use the file either

    def clear(self) -> bool:
        """Only when the user asks, after the password is corrected. Clears the
        connector's lock and those of its places. Returns False when the file
        was damaged: then a new one is started, without anybody's locks."""
        intact = True
        with self._locked():
            try:
                data = self._load()
            except GateError:
                data, intact = {}, False
            mine = [k for k in data if k.split("/")[0] == self.name]
            for key in mine:
                del data[key]
            if mine or not intact:
                self._write(data)
        for key in [k for k in _rejected_here if k.split("/")[0] == self.name]:
            del _rejected_here[key]
        return intact


# ---------------------------------------------------------------------------
# denylist with unquote-to-fixpoint canonicalization
# ---------------------------------------------------------------------------

def _canonicalize_for_denylist(text: str) -> str:
    """Percent-unquote to fixpoint (max 5 iterations: beats double/triple
    encoding), lowercase, collapse all whitespace runs to single spaces."""
    s = str(text)
    for _ in range(5):
        u = urllib.parse.unquote(s)
        if u == s:
            break
        s = u
    s = s.lower()
    return re.sub(r"\s+", " ", s).strip()


def climbs(path: str) -> bool:
    """True when a request path has a ".." step, also a percent-encoded one:
    HTTP clients and devices resolve it, so it leaves the API it starts in."""
    clean = _canonicalize_for_denylist(path).replace("\\", "/")
    return ".." in re.split(r"[/?#]", clean)


class Denylist:
    """Substring denylist matched on CANONICALIZED text so `%2e%2e`,
    double-encoding, case games and whitespace padding cannot slip past
    Patterns are plain substrings, treated the same way as the text."""

    def __init__(self, patterns):
        self._patterns = [(p, _canonicalize_for_denylist(p))
                          for p in patterns if p and str(p).strip()]

    def match(self, text):
        """Return the ORIGINAL pattern that matched, or None."""
        c = _canonicalize_for_denylist(text)
        for original, canon in self._patterns:
            if canon and canon in c:
                return original
        return None

    def match_args(self, args_dict):
        """Match against the canonical JSON dump of a whole args dict, so a
        denied string can't hide inside a nested field."""
        try:
            blob = json.dumps(args_dict, sort_keys=True, ensure_ascii=True,
                              default=str)
        except (TypeError, ValueError):
            blob = str(args_dict)
        return self.match(blob)


# ---------------------------------------------------------------------------
# masking of secrets in output
# ---------------------------------------------------------------------------

_SECRET_ENV_KEY_RE = re.compile(
    r"(PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|HMAC)", re.I)

# Values too generic to mask even when found in a *_PASSWORD env var -
# masking the word "admin" everywhere would shred normal output.
_COMMON_WORDS = frozenset({
    "admin", "administrator", "password", "passw0rd", "passwd", "user",
    "username", "default", "secret", "token", "guest", "root", "login",
    "true", "false", "none", "null", "empty", "unset", "changeme",
})

# Field names whose VALUES get masked wherever they appear in the text
# itself (JSON, XML, form/env styles). Deliberately does NOT include bare
# "key" (too many benign hits) but does include the compound key names
# devices use (WPAKey, PreSharedKey, ConfigEncryptionKey...).
_PWD_FIELD = (r"[A-Za-z0-9_\-]*(?:password|passwd|pwd|psk|passphrase|"
              r"pre_?shared_?key|wpa_?key|encryption_?key|hmac_?key|"
              r"api_?key|auth_?pass|secret|token|credential)[A-Za-z0-9_\-]*")
_FIELD_JSON_RE = re.compile(
    r'("%s"\s*:\s*")([^"]+)(")' % _PWD_FIELD, re.I)
_FIELD_XML_RE = re.compile(
    r'(<(%s)(?:\s[^>]*)?>)([^<]+)(</\2\s*>)' % _PWD_FIELD, re.I)
_FIELD_ATTR_RE = re.compile(
    r'\b(%s)(\s*=\s*")([^"]+)(")' % _PWD_FIELD, re.I)
_FIELD_FORM_RE = re.compile(
    r'\b(%s)(\s*=\s*)([^&\s"\'<>]+)' % _PWD_FIELD, re.I)
# "password: value" on a line of its own (YAML, Asterisk), or inside {a: b}.
# Empty and yes/no values stay, and so does what is masked already.
_PLAIN = r"""(?!["']?\*\*\*|""|''|[\[{|>]|(?:null|none|true|false)[ \t]*(?:[,}\]]|$))"""
_FIELD_LINE_RE = re.compile(
    r"""^([ \t]*(?:-[ \t]+)*["']?%s["']?[ \t]*:[ \t]+)%s(\S.*)$""" % (_PWD_FIELD, _PLAIN),
    re.I | re.M)
_FIELD_FLOW_RE = re.compile(
    r"""([{,][ \t]*["']?%s["']?[ \t]*:[ \t]*)%s([^\s,}\]][^,}\]\n]*)""" % (_PWD_FIELD, _PLAIN),
    re.I | re.M)
# "requirepass value": a setting and one word, without a sign between them.
_FIELD_SPACE_RE = re.compile(
    r"^([ \t]*(?:requirepass|masterauth|password|passwd|passphrase|psk|secret)[ \t]+)"
    r"([^\s=:]\S*)[ \t]*$", re.I | re.M)
_URL_RE = re.compile(r"(://[^/\s:@]+:)([^@\s/]+)(@)")
_PRIVATE_KEY_RE = re.compile(
    r"(-----BEGIN [A-Z ]*PRIVATE KEY-----).*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)


def _mask(value: str) -> str:
    return "***"


def redact(text: str, extra_secrets=None) -> str:
    """Mask secrets in tool output before it enters model context.

    Two passes:
      1. Known-value pass: every os.environ value whose KEY matches
         PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|HMAC (len>=5,
         not a common word like 'admin'), plus any `extra_secrets`, is
         replaced with '***' wherever it appears.
      2. Field-name pass: values following password-ish field names in the
         text itself: JSON ("Password": "..."), XML (<WPAKey>...</WPAKey>),
         attributes (password="..."), form/env (pwd=...), YAML and Asterisk
         (password: ...), "requirepass ...", passwords in URLs and private
         keys are masked even when the value is not a known env secret.

    It goes by names, so a password under an ordinary name stays visible.
    """
    if not text:
        return text
    out = text
    secrets = set()
    for k, v in os.environ.items():
        if (_SECRET_ENV_KEY_RE.search(k) and isinstance(v, str)
                and len(v) >= 5 and v.lower() not in _COMMON_WORDS):
            secrets.add(v)
    for s in (extra_secrets or []):
        s = str(s)
        if len(s) >= 4 and s.lower() not in _COMMON_WORDS:
            secrets.add(s)
    for s in sorted(secrets, key=len, reverse=True):
        if s in out:
            out = out.replace(s, _mask(s))
    out = _FIELD_JSON_RE.sub(lambda m: m.group(1) + _mask(m.group(2)) +
                             m.group(3), out)
    out = _FIELD_XML_RE.sub(lambda m: m.group(1) + _mask(m.group(3)) +
                            m.group(4), out)
    out = _FIELD_ATTR_RE.sub(lambda m: m.group(1) + m.group(2) +
                             _mask(m.group(3)) + m.group(4), out)
    out = _FIELD_FORM_RE.sub(lambda m: m.group(1) + m.group(2) +
                             _mask(m.group(3)), out)
    for pattern in (_FIELD_LINE_RE, _FIELD_FLOW_RE, _FIELD_SPACE_RE):
        out = pattern.sub(lambda m: m.group(1) + _mask(m.group(2)), out)
    out = _URL_RE.sub(lambda m: m.group(1) + _mask(m.group(2)) + m.group(3), out)
    out = _PRIVATE_KEY_RE.sub(lambda m: m.group(1) + " *** " + m.group(2), out)
    return out


# ---------------------------------------------------------------------------
# output capping
# ---------------------------------------------------------------------------

def cap_output(text: str, max_chars: int = 20000, head: float = 0.7) -> str:
    """Head+tail truncation with an honest marker, so tool results never
    blow up the context. `head` is the fraction of the budget given to the
    start of the text. Not for previews (see gated_mutation)."""
    if text is None:
        return ""
    if len(text) <= max_chars:
        return text
    head = min(max(head, 0.05), 0.95)
    marker_budget = 100
    keep = max(max_chars - marker_budget, 200)
    head_n = int(keep * head)
    tail_n = keep - head_n
    omitted = len(text) - head_n - tail_n
    marker = ("\n[TRUNCATED %d chars HERE: this part of the answer is missing. Ask "
              "for less at a time to see it]\n" % omitted)
    if tail_n <= 0:
        return text[:head_n] + marker.rstrip("\n")
    return text[:head_n] + marker + text[-tail_n:]


# ---------------------------------------------------------------------------
# reboot wait
# ---------------------------------------------------------------------------

def wait_for_reboot(host: str, port: int, *, initial_wait_s: float,
                    timeout_s: float, probe=None) -> bool:
    """After a CONFIRMED reboot, wait for the device to come back.

    Sleeps `initial_wait_s` blind (the device is going down: an early
    connect would hit the dying process), then polls until `timeout_s` more
    seconds have elapsed: `probe()` -> truthy if given, else a plain TCP
    connect to (host, port). Poll interval backs off 2s -> 15s. Returns True
    when the device answers, False on timeout. Never authenticates.

    A telephone adapter is usually back in about a minute; a fibre modem
    needs 1 to 3 minutes, so give it initial_wait_s>=60, timeout_s>=240.
    """
    time.sleep(max(0.0, initial_wait_s))
    deadline = time.time() + max(0.0, timeout_s)
    interval = 2.0
    while True:
        try:
            if probe is not None:
                if probe():
                    return True
            else:
                with socket.create_connection((host, int(port)), timeout=3):
                    return True
        except OSError:
            pass
        except Exception:
            pass
        if time.time() >= deadline:
            return False
        time.sleep(min(interval, max(0.1, deadline - time.time())))
        interval = min(interval * 1.5, 15.0)
