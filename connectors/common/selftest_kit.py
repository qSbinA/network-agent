"""Small helpers for the connectors' self-tests. Standard library only.

A self-test only reads from the device. It signs in once and never repeats a
rejected password. The last line is "SELFTEST_OK <name> checks=<n>/<n>" with
exit code 0, or "SELFTEST_FAILED ..." with exit code 1.
"""
import json
import ssl
import sys
import urllib.error
import urllib.request

import home_mcp_common as hmc
from unifi_console import console_kind

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass


class Checks:
    def __init__(self, name):
        self.name, self.passed, self.total = name, 0, 0

    def check(self, label, ok, detail=""):
        """Record one check. A failed one shows its detail, masked and short."""
        self.total += 1
        self.passed += bool(ok)
        print(("PASS  " if ok else "FAIL  ") + label)
        if detail and not ok:
            print("      " + hmc.redact(str(detail))[:500].replace("\n", "\n      "))
        return bool(ok)

    def note(self, text):
        print("note  " + text)

    def finish(self):
        good = self.total > 0 and self.passed == self.total
        print("%s %s checks=%d/%d" % ("SELFTEST_OK" if good else "SELFTEST_FAILED",
                                      self.name, self.passed, self.total))
        sys.exit(0 if good else 1)

    def previews_only(self, label, call):
        """`call(confirm=...)` runs a tool that changes something. With the
        switches off it may show a preview, and never apply or give a token."""
        out = call(confirm="")
        self.check(label + ": preview only, no token",
                   "PREVIEW" in out and "switched off" in out
                   and "confirm='" not in out and "APPLIED" not in out, out)
        out = call(confirm="true")
        self.check(label + ": confirm=true is refused", out.startswith("REFUSED"), out)


class ConsoleSession:
    """One sign-in to a console, for the three upstream connectors: a UniFi OS console, or for
    UniFi Network also a server that the user runs. `network` is where its Network pages start."""

    def __init__(self, name, host, port, user, password, verify):
        self.base = "https://%s:%s" % (host, port)
        self.context = ssl.create_default_context()
        if not verify:  # consoles ship with a self-signed certificate
            self.context.check_hostname = False
            self.context.verify_mode = ssl.CERT_NONE
        latch = hmc.FailClosedLatch(name)
        latch.check()
        own_server = console_kind(host, int(port)) == "self-hosted"
        if own_server and name != "unifi-network":
            raise hmc.GateError("%s:%s is a UniFi Network server, and %s needs a UniFi OS console. "
                                "No password was sent" % (host, port, name))
        self.network = "" if own_server else "/proxy/network"
        body = json.dumps({"username": user, "password": password}).encode()
        request = urllib.request.Request(
            self.base + ("/api/login" if own_server else "/api/auth/login"), data=body, method="POST",
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, context=self.context, timeout=20) as r:
                cookies = r.headers.get_all("Set-Cookie") or []
        except urllib.error.HTTPError as e:
            if e.code < 500:  # 401 and 403, but also 429 (too many tries) and 499 (second factor)
                latch.record_rejection("HTTP %d from the console" % e.code)
                raise hmc.GateError("the console refused the sign-in (HTTP %d); not trying "
                                    "again. Correct it:  %s  Then clear the lock:  %s"
                                    % (e.code, hmc.configure_line(name), hmc.unlock_line(name)))
            raise
        self.cookie = next((c.split(";", 1)[0] for c in cookies
                            if c.startswith(("TOKEN=", "UOS_TOKEN=", "unifises="))), "")
        if not self.cookie:
            raise hmc.GateError("the console gave no session (is multi-factor sign-in on? "
                                "use a local account without it)")

    def get(self, path):
        """(status, parsed JSON or None)"""
        request = urllib.request.Request(self.base + path, headers={"Cookie": self.cookie})
        try:
            with urllib.request.urlopen(request, context=self.context, timeout=20) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, None
        try:
            return status, json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return status, None


def open_console(checks, name, prefix, environ):
    """Sign in with the connector's settings; ends the test when that fails."""
    try:
        session = ConsoleSession(
            name, environ[prefix + "HOST"], environ.get(prefix + "PORT", "443"),
            environ[prefix + "USERNAME"], environ[prefix + "PASSWORD"],
            environ.get(prefix + "VERIFY_SSL", "false").lower() == "true")
    except (hmc.GateError, OSError) as e:
        checks.check("sign in to the console (one try)", False, e)
        checks.finish()
    checks.check("sign in to the console (one try)", True)
    return session
