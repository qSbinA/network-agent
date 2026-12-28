"""A small client for a UniFi console, for the connectors that read it themselves: unifi-console and unifi-options.

It signs in once per process, when first needed, and keeps the session in memory only, because a console limits how
often one may sign in. A refused sign-in sets the latch and is never tried again, by any process; so is one whose answer
never came. Also here: masking of the console's secret fields, and the field names of an answer without their values.
"""
import json
import re
import threading
import time

import httpx

import home_mcp_common as hmc
from unifi_console import console_kind

TIMEOUT = 30.0
SESSION_SECONDS = 600  # a session younger than this that is refused has no right to that page: signing in again won't help


class UniFiError(Exception):
    """A message that the person can act on. `status` is the HTTP status, 0 when there was no answer."""

    def __init__(self, text, status=0):
        super().__init__(text)
        self.status = status


class Console:
    def __init__(self, host, port, user, password, verify=False, names=("unifi-console",)):
        """`names`: the connectors that send this password. Each name has its own latch; all of them are asked before a
        sign-in and all are set when the console refuses it."""
        self.host, self.port, self.user, self.password, self.verify = host, str(port or "443"), user, password, verify
        self.base = "https://%s:%s" % (host, self.port)
        self.latches = [hmc.FailClosedLatch(n) for n in names]
        self.names = list(names)
        self._lock = threading.RLock()
        self._client, self._csrf, self._since, self._kind = None, "", 0.0, ""

    # -- sign-in ------------------------------------------------------------
    def kind(self):
        """'UniFi OS' or 'self-hosted' (a Network server that the user runs), asked without signing in."""
        if not self._kind:
            self._kind = console_kind(self.host, int(self.port)) or ""
            if not self._kind:
                raise UniFiError("ERROR: %s:%s does not answer like a UniFi console." % (self.host, self.port))
        return self._kind

    def network(self):
        """Where the pages of UniFi Network start."""
        return "" if self.kind() == "self-hosted" else "/proxy/network"

    def _reject(self, detail):
        for latch in self.latches:
            latch.record_rejection(detail)
        raise UniFiError("ERROR: the sign-in failed (%s) and is not tried again, because more wrong tries can lock the account. "
                         "The user corrects it:  %s  Then:  %s" % (detail, hmc.configure_line(self.names[0]), hmc.unlock_line(self.names[0])))

    def _sign_in(self):
        if not (self.host and self.user and self.password):
            raise UniFiError("ERROR: the address, user name or password of the console is missing:  %s" % hmc.configure_line(self.names[0]))
        try:
            for latch in self.latches:
                latch.check()
        except hmc.GateError as e:
            raise UniFiError(e.user_message)
        login = "/api/login" if self.kind() == "self-hosted" else "/api/auth/login"
        if self._client:
            self._client.close()
        self._client = None
        client = httpx.Client(base_url=self.base, verify=self.verify, timeout=TIMEOUT)
        try:
            r = client.post(login, json={"username": self.user, "password": self.password})
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            client.close()
            raise UniFiError("ERROR: the console did not answer (%s). No password was sent." % type(e).__name__)
        except httpx.HTTPError as e:
            client.close()
            self._reject("the password was sent and no answer came: %s" % type(e).__name__)
        if not r.is_success:
            client.close()
            if r.status_code < 500:  # 401 and 403, but also 429 (too many tries) and 499 (second factor)
                self._reject("HTTP %d from the console" % r.status_code)
            raise UniFiError("ERROR: HTTP %d when signing in; the console may still be starting." % r.status_code, r.status_code)
        self._client, self._since = client, time.time()
        self._csrf = r.headers.get("x-updated-csrf-token") or r.headers.get("x-csrf-token") or ""

    # -- calls --------------------------------------------------------------
    def fetch(self, path, method="GET", body=None, params=None):
        """One call, the answer as it comes (any status)."""
        with self._lock:
            if self._client is None:
                self._sign_in()
        for last in (False, True):
            headers = {"x-csrf-token": self._csrf} if method != "GET" and self._csrf else {}
            try:
                r = self._client.request(method, path, json=body, params=params, headers=headers)
            except httpx.HTTPError as e:
                raise UniFiError("ERROR: the console did not answer for %s (%s)." % (path, type(e).__name__))
            self._csrf = r.headers.get("x-updated-csrf-token") or self._csrf
            if r.status_code == 401 and not last and time.time() - self._since > SESSION_SECONDS:
                with self._lock:
                    self._sign_in()
                continue
            return r

    def request(self, method, path, body=None, params=None):
        r = self.fetch(path, method, body, params)
        if r.status_code >= 300:
            raise UniFiError("ERROR: HTTP %d for %s: %s" % (r.status_code, path, hmc.redact(r.text[:200])), r.status_code)
        return r

    def get(self, path, **params):
        """A GET, as JSON. A web page instead of JSON is an error: a console answers unknown addresses with its start page."""
        r = self.request("GET", path, params=params or None)
        if "json" not in r.headers.get("content-type", ""):
            raise UniFiError("ERROR: %s is not found as an API: the answer is %s." % (path, r.headers.get("content-type") or "empty"), 404)
        return r.json()

    def rows(self, path):
        answer = self.get(path)
        return answer["data"] if isinstance(answer, dict) and isinstance(answer.get("data"), list) else answer


# ---------- answers without secrets ----------
SECRET = re.compile(r"^x_|(private|shared|server|certificate|auth|ca|dh|access|encryption|setup|activation|recovery)_?(key|code)s?$|passw|secret|token|psk|passphrase|^pin(_?codes?)?$|share_?link|^rtsps?_?(alias|url)|community|credential|syslog_?key|webhook", re.I)


def is_secret(name, value):
    if value in (None, "", [], {}) or isinstance(value, bool):
        return False
    if name == "key":  # the apps also call the plain name of a setting "key"
        return not re.fullmatch(r"[A-Za-z_-]{1,40}", str(value))
    return bool(SECRET.search(re.sub(r"(?<=[a-z])(?=[A-Z])", "_", str(name))))


def clean(value):
    """The answer with every secret field masked. By field name, so also numbers, lists and several lines of text."""
    if isinstance(value, dict):
        return {k: "***" if is_secret(k, v) else clean(v) for k, v in value.items()}
    return [clean(v) for v in value] if isinstance(value, list) else value


def text(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def guard(call, limit=14000):
    """Run a read for a tool: its answer or its error, without secrets and not too long."""
    try:
        return hmc.cap_output(hmc.redact(text(clean(call()))), limit)
    except UniFiError as e:
        return hmc.redact(str(e))


def shape(value, path="", depth=6):
    """Every field of an answer as (dotted name, kind), never its value. Lists count as their first object."""
    out = []
    if isinstance(value, list):
        value = next((v for v in value if isinstance(v, dict)), None)
    if isinstance(value, dict) and depth:
        for k, v in value.items():
            name = path + "." + k if path else k
            inner = shape(v, name, depth - 1)
            out += inner or [(name, type(v).__name__)]
    return out


SKIP = re.compile(r"(?:^|\.)(?:_id|x_\w+|attr_\w+|site_id|key|external_id|origin_id)(?:\.|$)|[0-9a-f]{12}|:|\.\d+(?:\.|$)")


def fields(value):
    """Field names of an API answer that are safe and useful: no ids, no secrets, no keys that are themselves data."""
    seen = {}
    for part in value if isinstance(value, list) else [value]:
        for name, _ in shape(part):
            if not SKIP.search(name):
                seen.setdefault(name)
    return list(seen)


def pick(value, dotted):
    for k in dotted.split("."):
        value = value.get(k) if isinstance(value, dict) else None
    return value
