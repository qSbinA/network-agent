"""Grandstream HT813 connector: an analog telephone adapter with one phone port
(FXS) and one telephone-line port (FXO). It has no official API, so this server
uses its web pages.

Start it through connectors/common/launch.py, which fills in the environment:
  HT813_HOST, HT813_USERNAME, HT813_PASSWORD, HT813_PORT
  HT813_ALLOW_WRITE   the change switch, from AGENT_MAY_CHANGE

How the device behaves (seen on firmware 1.0.13):
  * It answers with two status lines ("HTTP/1.0 200 OK", then "HTTP/1.1 200
    OK"), which normal HTTP clients refuse. This server speaks plain HTTP/1.0
    over a socket and reads leniently.
  * Sign-in: GET /cgi-bin/login for a session_token, then POST
    /cgi-bin/dologin with P2=base64(password); a session_id cookie means it
    worked. For some minutes after a restart the token is empty, and the
    device accepts the empty token.
  * Settings are "P-values" on four pages. Saving posts the whole form back,
    as the web page does. Password fields come back empty, and the device
    ignores an empty password, so an untouched form is safe to send. Because
    the whole form is sent, every value is compared again after a change.
  * Restart: POST /cgi-bin/rs with the page's session_token.

Factory reset, configuration upload and the web passwords (P2, P196, P28113)
are left out on purpose.
"""
import base64
import html as htmllib
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Literal, Optional, Union

from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import home_mcp_common as hmc  # noqa: E402
import option_map  # noqa: E402

HOST = os.environ.get("HT813_HOST", "").strip()
PORT = int(os.environ.get("HT813_PORT") or 80)
USER = os.environ.get("HT813_USERNAME", "admin").strip()
PASSWORD = os.environ.get("HT813_PASSWORD", "")
TIMEOUT = 10.0
WRITE_SWITCH = "HT813_ALLOW_WRITE"
SNAPSHOTS = "ht813"

LOGIN_PATH = "/cgi-bin/login"
DOLOGIN_PATH = "/cgi-bin/dologin"
STATUS_PATH = "/cgi-bin/index"
UPDATE_PATH = "/cgi-bin/update"
REBOOT_PATH = "/cgi-bin/rs"

PAGES = {
    "basic": "/cgi-bin/config2",     # BASIC SETTINGS: web access, IP, time zone
    "advanced": "/cgi-bin/config",   # ADVANCED SETTINGS: firmware, provisioning, tones
    "fxs": "/cgi-bin/config_a1",     # FXS PORT: SIP account for the analog phone port
    "fxo": "/cgi-bin/config_a2",     # FXO PORT: SIP account + PSTN line settings
}

# Web admin/viewer login passwords - this server never changes these
# (use the web page). P2=admin pwd (advanced page), P196=admin pwd
# (basic page), P28113=viewer pwd.
# NOTE: exact-name set check (not a bare substring denylist) because "P2" is a
# prefix of hundreds of benign P-values; the kit Denylist below backstops it
# with delimiter-anchored patterns over the canonicalized args blob.
BLOCKED_PVALUES = {"P2", "P196", "P28113"}
_BLOCKED_DENYLIST = hmc.Denylist(['"p2":', '"p196":', '"p28113":'])

_INSTRUCTIONS = """Grandstream HT813 telephone adapter, through its web pages.

Find a setting by its label with ht813_find_setting (never guess a P number), read a page with ht813_get_config, check health with ht813_device_status, save the settings with ht813_backup_config.

ht813_set_config and ht813_reboot change the device. Call them without confirm for a preview and a one-time token, check that the preview is what was asked for, then call again with the same arguments and confirm='<token>'. confirm=true is always refused. While changes are switched off, you get the preview only.

ht813_set_config saves all settings first, then compares every value on the page after the change, because the device takes the whole form at once.

ht813_reboot drops a call in progress and takes the phone line down for about a minute. For some minutes afterwards the login page hands out an empty session token: that is normal, so don't restart it again.

Not sure where a setting is: find_option first. Its answer says unknown where the map has no match, never that there is none.

Not possible here: the web passwords (P2, P196, P28113), factory reset, configuration upload."""

mcp = FastMCP("ht813", instructions=_INSTRUCTIONS)

_lock = threading.Lock()
_cookie: Optional[str] = None
_latch = hmc.FailClosedLatch("ht813")


# True once a page has opened with the current sign-in. Until then a page that
# asks for a sign-in means that the adapter refused the password.
_proven = False


class HTError(Exception):
    """Raised with a user-actionable message."""


class HTNoAnswer(HTError):
    """The request went out, and the connection broke before an answer came."""


# ---------------------------------------------------------------- HTTP layer

def _raw_request(method: str, path: str, body: Optional[str] = None,
                 cookie: Optional[str] = None) -> tuple[int, str, str]:
    """Raw HTTP/1.0 exchange tolerant of the HT813's double status line."""
    if not HOST:
        raise HTError("NOT CONFIGURED: run setup/connectors.py configure ht813, "
                      "then restart Claude Code.")
    lines = [f"{method} {path} HTTP/1.0", f"Host: {HOST}",
             "User-Agent: Mozilla/5.0 (ht813-mcp)", "Accept: */*"]
    if cookie:
        lines.append(f"Cookie: {cookie}")
    payload = (body or "").encode()
    if body is not None:
        lines.append("Content-Type: application/x-www-form-urlencoded")
        lines.append(f"Content-Length: {len(payload)}")
    lines.append("Connection: close")
    req = ("\r\n".join(lines) + "\r\n\r\n").encode() + payload
    sent = False
    try:
        with socket.create_connection((HOST, PORT), timeout=TIMEOUT) as s:
            sent = True
            s.sendall(req)
            chunks = []
            while True:
                try:
                    c = s.recv(65536)
                except socket.timeout:
                    break
                if not c:
                    break
                chunks.append(c)
    except OSError as e:
        if sent:
            raise HTNoAnswer(f"The connection to {HOST}:{PORT} broke: {e}") from e
        if not isinstance(e, (ConnectionRefusedError, TimeoutError)):
            raise HTError(f"Network error talking to {HOST}:{PORT}: {e}") from e
        raise HTError(f"Cannot reach HT813 at {HOST}:{PORT} ({type(e).__name__}). "
                      "Check the device is powered on and the IP is correct.") from e
    raw = b"".join(chunks).decode("utf-8", "replace")
    sep = raw.find("\r\n\r\n")
    if sep >= 0:
        head, bod = raw[:sep], raw[sep + 4:]
    else:
        sep = raw.find("\n\n")
        head, bod = (raw, "") if sep < 0 else (raw[:sep], raw[sep + 2:])
    m = re.search(r"HTTP/\d\.\d\s+(\d{3})", head)
    return (int(m.group(1)) if m else 0), head, bod


def _search(pattern: str, text: str) -> Optional[str]:
    m = re.search(pattern, text)
    return m.group(1) if m else None


def _refused(why: str) -> HTError:
    """Set the lock, and the error to raise."""
    global _cookie
    _cookie = None
    _latch.record_rejection(why)
    return HTError(
        f"Sign-in REJECTED: {why}. This server won't try again until the "
        f"password is corrected ({hmc.configure_line('ht813')}) and the "
        f"lock is cleared ({hmc.unlock_line('ht813')}).")


def _login() -> None:
    """One sign-in. The lock is checked before it, and set by every answer that
    isn't a session cookie, also when no answer comes after the password was
    sent. A server error (5xx) or an adapter that can't be reached sets no
    lock. The empty session token after a restart is no refusal: dologin
    accepts it."""
    global _cookie, _proven
    try:
        _latch.check()
    except hmc.GateError as e:
        raise HTError(e.user_message) from None
    _, _, body = _raw_request("GET", LOGIN_PATH)
    token = _search(r'name="session_token"[^>]*value="([0-9a-f]*)"', body)
    gnkey = _search(r'name=["\']?gnkey["\']?[^>]*value=["\']?([0-9a-fA-F]+)', body) or "0b82"
    if token is None:
        raise HTError("Login page has no session_token field - unexpected firmware "
                      f"behaviour. Open http://{HOST}/ in a browser to check the device.")
    form = urllib.parse.urlencode({
        "session_token": token, "username": USER,
        "P2": base64.b64encode(PASSWORD.encode()).decode(),
        "Login": "Login", "gnkey": gnkey,
    })
    _cookie, _proven = None, False
    try:
        status, head, _ = _raw_request("POST", DOLOGIN_PATH, body=form)
    except HTNoAnswer:
        raise _refused("no answer came after the password was sent, so the "
                       "result is unknown") from None
    if status >= 500:
        raise HTError(f"The adapter answered the sign-in with HTTP {status}, a fault of "
                      "its own and no refusal. Try again in a minute.")
    cookies = re.findall(r"Set-Cookie:\s*([^=;\s]+=[^;\r\n]*)", head, re.I)
    if status not in (200, 302, 303) or not any(
            re.match(r"session[-_]?id[^=]*=.", c, re.I) for c in cookies):
        raise _refused(f"HTTP {status or 'without a status'} and no session cookie")
    _cookie = "; ".join(cookies)


def _fetch(path: str) -> str:
    """GET a page, with one new sign-in when the session has expired. A session
    can only expire after a page has opened with it, so a password that never
    opened one isn't sent again."""
    global _proven
    if _cookie is None:
        _login()
    status, _, body = _raw_request("GET", path, cookie=_cookie)
    if _proven and (status != 200 or "dologin" in body):
        _login()
        status, _, body = _raw_request("GET", path, cookie=_cookie)
    if "dologin" in body:
        raise _refused("the adapter asks for a sign-in again right after it")
    if status != 200:
        raise HTError(f"HT813 returned HTTP {status} for {path} after a "
                      "sign-in - try again, or check the device web UI.")
    _proven = True
    return body


# ------------------------------------------------------------- HTML parsing

def _clean_text(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment)
    text = htmllib.unescape(text).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _attr(tag: str, name: str) -> Optional[str]:
    m = (re.search(rf'{name}\s*=\s*"([^"]*)"', tag, re.I)
         or re.search(rf"{name}\s*=\s*'([^']*)'", tag, re.I)
         or re.search(rf'{name}\s*=\s*([^\s>"\']+)', tag, re.I))
    return m.group(1) if m else None


_FIELD_RE = re.compile(
    r"(<input[^>]*>)|(<select[^>]*>.*?</select>)|(<textarea[^>]*>.*?</textarea>)",
    re.S | re.I)


def _parse_config_page(body: str) -> dict:
    """Parse a settings page into an ordered field list + form tokens."""
    i = body.find('action="update"')
    if i < 0:
        i = body.find("action=update")
    if i < 0:
        raise HTError("Could not find the settings form on the page - the firmware "
                      "layout may differ from 1.0.13.x.")
    form = body[body.rfind("<form", 0, i):body.find("</form>", i)]
    # A browser sends nothing that is commented out. Read as fields, those would be posted back too, and a commented
    # second copy of a setting (the advanced page has one of P28115, the WAN blacklist) would replace the real one.
    form = re.sub(r"<!--.*?-->", "", form, flags=re.S)
    token = _search(r'name="session_token"[^>]*value="([0-9a-f]*)"', form)
    gnkey = _search(r'name=["\']?gnkey["\']?[^>]*value=["\']?([0-9a-fA-F]+)', form) or "0b82"
    fields: list[dict] = []
    byname: dict[str, dict] = {}

    for frag in form.split("<tr>"):
        # setting labels come as <b>Label:</b> (top-level) or <i>Label:</i> (sub-setting)
        lm = re.search(r"<([bi])>(.*?)</\1>", frag, re.S)
        label = _clean_text(lm.group(2)).rstrip(":").strip() if lm else None
        for m in _FIELD_RE.finditer(frag):
            tag = m.group(0)
            low = tag.lower()
            if low.startswith("<input"):
                itype = (_attr(tag, "type") or "text").lower()
                name = _attr(tag, "name")
                if not name or itype in ("submit", "button", "reset", "image"):
                    continue
                if name in ("session_token", "gnkey"):
                    continue
                value = _attr(tag, "value")
                if itype in ("radio", "checkbox"):
                    opt_label = _clean_text(frag[m.end():m.end() + 80].split("<")[0])
                    opt_label = opt_label.split("(")[0].strip()[:32]
                    f = byname.get(name)
                    if f is None:
                        f = {"pvalue": name, "label": label, "type": itype,
                             "value": "", "options": []}
                        fields.append(f)
                        byname[name] = f
                    f["options"].append({"value": value if value is not None else "on",
                                         "label": opt_label})
                    if re.search(r"\bchecked\b", tag, re.I):
                        f["value"] = value if value is not None else "on"
                    continue
                f = {"pvalue": name, "label": label, "type": itype,
                     "value": value or "", "options": None}
                fields.append(f)
                byname[name] = f
            elif low.startswith("<select"):
                open_tag = tag.split(">", 1)[0]
                name = _attr(open_tag, "name")
                if not name:
                    continue
                options, selected = [], None
                for om in re.finditer(r"<option([^>]*)>([^<]*)", tag, re.I):
                    attrs, text = om.group(1), _clean_text(om.group(2))
                    v = _attr("<option" + attrs + ">", "value")
                    v = v if v is not None else text
                    options.append({"value": v, "label": text})
                    if re.search(r"\bselected\b", attrs, re.I):
                        selected = v
                if selected is None and options:
                    selected = options[0]["value"]
                f = {"pvalue": name, "label": label, "type": "select",
                     "value": selected or "", "options": options}
                fields.append(f)
                byname[name] = f
            else:  # textarea
                name = _attr(tag.split(">", 1)[0], "name")
                if not name:
                    continue
                content = re.sub(r"^<textarea[^>]*>", "", tag, flags=re.S | re.I)
                content = re.sub(r"</textarea>$", "", content, flags=re.S | re.I)
                f = {"pvalue": name, "label": label, "type": "textarea",
                     "value": htmllib.unescape(content).strip(), "options": None}
                fields.append(f)
                byname[name] = f
    return {"fields": fields, "byname": byname,
            "session_token": token, "gnkey": gnkey}


def _serialize_form(parsed: dict, overrides: dict[str, str]) -> str:
    """Re-serialize the whole form the way a browser's Apply click would."""
    pairs: list[tuple[str, str]] = []
    for f in parsed["fields"]:
        name = f["pvalue"]
        value = overrides.get(name, f["value"])
        if f["type"] == "checkbox":
            if name in overrides:
                if str(value).strip().lower() in ("", "0", "off", "no", "false", "unchecked"):
                    continue
                pairs.append((name, f["options"][0]["value"] if f["options"] else "on"))
            elif f["value"]:
                pairs.append((name, f["value"]))
            continue
        pairs.append((name, value))
    pairs.append(("session_token", parsed["session_token"] or ""))
    pairs.append(("gnkey", parsed["gnkey"]))
    pairs.append(("apply", "Apply"))
    return urllib.parse.urlencode(pairs)


def _display_value(f: dict, value: Optional[str] = None) -> str:
    v = f["value"] if value is None else value
    if f["type"] == "password":
        return "(write-only)" if not v else "(hidden)"
    if f["options"] is not None:
        for o in f["options"]:
            if o["value"] == v and o["label"]:
                return f'{v} ({o["label"]})'
    if f["type"] == "textarea" and len(v) > 60:
        return f'"{v[:60]}..." ({len(v)} chars)'
    return f'"{v}"'


def _format_field(f: dict) -> str:
    line = f'{f["pvalue"]:<8}[{f["type"]}] {f["label"] or "(no label)"} = {_display_value(f)}'
    if f["options"]:
        opts = ", ".join(f'{o["value"]}={o["label"] or "?"}' for o in f["options"][:12])
        line += f"  [options: {opts}]"
    return line


def _resolve_option(f: dict, requested: str) -> str:
    """Accept either an option value or its label (case-insensitive)."""
    if f["options"] is None:
        return requested
    values = [o["value"] for o in f["options"]]
    if requested in values:
        return requested
    for o in f["options"]:
        if o["label"] and o["label"].lower() == requested.strip().lower():
            return o["value"]
    valid = ", ".join(f'{o["value"]}={o["label"] or "?"}' for o in f["options"])
    raise HTError(f'{f["pvalue"]} ({f["label"]}) only accepts [{valid}] - got "{requested}".')


def _resolve_changes(parsed: dict, page: str,
                     changes: dict) -> tuple[dict, list, list]:
    """Validate + resolve a changes map against a parsed page.

    Returns (resolved {pvalue: new_value}, preview_lines, unchanged_notes).
    Raises HTError for unknown P-values or invalid option values."""
    resolved: dict[str, str] = {}
    preview, unchanged = [], []
    for name, raw_value in changes.items():
        f = parsed["byname"].get(name)
        if f is None:
            raise HTError(f'{name} is not on the "{page}" page. Locate it '
                          "first with ht813_find_setting - settings must be "
                          "changed on the page they belong to.")
        new = _resolve_option(f, str(raw_value))
        if new == f["value"] and f["type"] != "password":
            unchanged.append(f'{name} ({f["label"]}) already = {_display_value(f)}')
            continue
        resolved[name] = new
        preview.append(f'  {name}  {f["label"] or "(no label)"}: '
                       f'{_display_value(f)} -> {_display_value(f, new)}')
    return resolved, preview, unchanged


def _page_state(parsed: dict) -> dict:
    """The before-state hashed into the confirm token: every P-value the form
    would repost (session_token/gnkey are already excluded by the parser;
    password fields render empty, so no secret enters the hash)."""
    return {f["pvalue"]: f["value"] for f in parsed["fields"]}


# --------------------------------------------------------- status + backups

def _status_header(body: str) -> dict:
    """Extract the device identity header from the status page HTML."""
    def td_after(lbl: str) -> str:
        m = re.search(rf"{re.escape(lbl)}.*?</td>\s*<td[^>]*>(.*?)</td>",
                      body, re.S | re.I)
        return _clean_text(m.group(1)) if m else "?"
    return {lbl: td_after(lbl)
            for lbl in ("Product Model", "Software Version", "Hardware Version",
                        "MAC Address", "WAN IPv4 Address", "System Up Time")}


def _coarse_uptime(uptime: str) -> str:
    """Coarsen an uptime string to day+hour granularity so the reboot
    before-state stays stable between preview and confirm (minutes/seconds
    tick), while a reboot in between still shows as state drift.

    Firmware 1.0.13 answers in the style of uptime(1): "12:00:00 up 3:45" (leading wall
    clock, then "up [D days,] H:MM" - anchor on "up" to skip the clock)."""
    dm = re.search(r"(\d+)\s*day", uptime, re.I)
    hm = re.search(r"(\d+)\s*hour", uptime, re.I)
    hours = hm.group(1) if hm else None
    if hours is None:
        m = re.search(r"\bup\s+(?:\d+\s*days?,?\s*)?(\d+):\d{2}", uptime, re.I)
        if m:
            hours = m.group(1)
    return f"days={dm.group(1) if dm else 0} hours={hours or 0}"


def _build_backup(header: dict, parsed_pages: dict) -> dict:
    """Pure function: parsed config pages -> snapshot document.

    Password-type fields render empty in the firmware's HTML, so no secret
    values ever enter the snapshot. Separated from I/O so the selftest can
    exercise it offline (dry parse path)."""
    pages: dict = {}
    for page, parsed in parsed_pages.items():
        entries: dict = {}
        for f in parsed["fields"]:
            entries[f["pvalue"]] = {"label": f["label"], "value": f["value"],
                                    "type": f["type"]}
        pages[page] = entries
    return {"device": header, "pages": pages}


def _do_backup() -> str:
    """Read-only full-config snapshot to disk. Raises HTError on any failure
    (so a pre-apply snapshot failure ABORTS the apply in gated_mutation).
    Returns the human summary on success."""
    with _lock:
        header = _status_header(_fetch(STATUS_PATH))
        parsed_pages = {page: _parse_config_page(_fetch(PAGES[page]))
                        for page in PAGES}
    snap = _build_backup(header, parsed_pages)
    ts = time.strftime("%Y%m%d-%H%M%S")
    snap["taken_at"] = ts
    snap["host"] = HOST
    path = hmc.snapshot_dir(SNAPSHOTS) / ts / "config.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(snap, indent=2, ensure_ascii=True),
                        encoding="utf-8")
        hmc.mark_snapshot(SNAPSHOTS)
    except OSError as e:
        raise HTError(f"config was read from the device but the snapshot could "
                      f"not be written to {path.parent}: {e}")
    counts = {p: len(v) for p, v in snap["pages"].items()}
    total = sum(counts.values())
    per_page = ", ".join(f"{p}={n}" for p, n in counts.items())
    return "\n".join([
        f"Snapshot saved: {path}",
        f"Device: {header.get('Product Model', '?')} "
        f"fw {header.get('Software Version', '?')} @ {HOST}",
        f"P-values captured: {total} ({per_page})",
        "Read-only: nothing was changed on the device.",
    ])


# ------------------------------------------------------------------- tools

@mcp.tool(name="ht813_device_status",
          annotations={"title": "HT813 Device Status", "readOnlyHint": True,
                       "destructiveHint": False, "idempotentHint": True,
                       "openWorldHint": False})
def ht813_device_status() -> str:
    """Get the HT813 status page: model, firmware, MAC, WAN IP, uptime, and the
    FXS/FXO port table (hook state, SIP user ID, registration). Read-only;
    also confirms connectivity + login work.

    Returns a plain-text report. Registration shows whether each port's SIP
    account is registered with its SIP server.
    """
    with _lock:
        try:
            body = _fetch(STATUS_PATH)
        except HTError as e:
            return f"Error: {e}"

    def td_after(lbl: str) -> str:
        m = re.search(rf"{re.escape(lbl)}.*?</td>\s*<td[^>]*>(.*?)</td>", body, re.S | re.I)
        return _clean_text(m.group(1)) if m else "?"

    lines = [f"HT813 @ {HOST}"]
    for lbl in ("MAC Address", "WAN IPv4 Address", "Product Model", "Serial Number",
                "Hardware Version", "Software Version", "System Up Time",
                "PPPoE Link Up", "NAT"):
        lines.append(f"{lbl}: {td_after(lbl)}")
    m = re.search(r"Port Status.*?<table[^>]*>(.*?)</table>", body, re.S | re.I)
    if m:
        lines.append("Port Status:")
        for rm in re.finditer(r"<tr>(.*?)</tr>", m.group(1), re.S):
            cells = [_clean_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", rm.group(1), re.S)]
            if cells and cells[0] in ("FXS", "FXO"):
                lines.append(f'  {cells[0]}: hook={cells[1] or "?"}, '
                             f'user_id={cells[2] or "(none)"}, {cells[3] or "?"}')
    return hmc.redact("\n".join(lines))


@mcp.tool(name="ht813_get_config",
          annotations={"title": "HT813 Read Config Page", "readOnlyHint": True,
                       "destructiveHint": False, "idempotentHint": True,
                       "openWorldHint": False})
def ht813_get_config(page: Literal["basic", "advanced", "fxs", "fxo"],
                     search: Optional[str] = None) -> str:
    """List the settings on one HT813 config page with their current values.

    Args:
        page: which page - "basic" (web/IP/timezone), "advanced" (firmware,
            provisioning, tones), "fxs" (analog phone port SIP account),
            "fxo" (PSTN line port SIP account + line settings).
        search: optional case-insensitive filter matched against the setting
            label, P-value name, and current value (e.g. "sip server", "P747",
            "codec", "caller id").

    Returns one line per setting:
        P747  [text] Primary SIP Server = "sip.example.com"
        P401  [radio] Account Active = 1 (Yes)  [options: 0=No, 1=Yes]
    Use the P-value names with ht813_set_config. Password fields are write-only
    (the device never renders them back).
    """
    with _lock:
        try:
            parsed = _parse_config_page(_fetch(PAGES[page]))
        except HTError as e:
            return f"Error: {e}"
    fields = [f for f in parsed["fields"] if f["type"] != "hidden"]
    if search:
        s = search.lower()
        fields = [f for f in fields
                  if s in (f["label"] or "").lower() or s in f["pvalue"].lower()
                  or s in str(f["value"]).lower()]
    if not fields:
        return (f'No settings matching "{search}" on the {page} page. '
                "Try ht813_find_setting to search all pages.")
    header = f"{page.upper()} page ({PAGES[page]}) - {len(fields)} setting(s):"
    # Mask first, then cap: a secret cut in half by the cap would slip through.
    return hmc.cap_output(hmc.redact(
        "\n".join([header] + [_format_field(f) for f in fields])))


@mcp.tool(name="ht813_find_setting",
          annotations={"title": "HT813 Find Setting", "readOnlyHint": True,
                       "destructiveHint": False, "idempotentHint": True,
                       "openWorldHint": False})
def ht813_find_setting(query: str) -> str:
    """Search ALL four HT813 config pages for settings whose label, P-value name
    or current value matches the query (case-insensitive). Use this first when
    you don't know which page or P-value a setting lives on.

    Args:
        query: e.g. "sip server", "dtmf", "caller id", "dial plan", "codec".

    Returns matches grouped by page (page key is what ht813_set_config needs).
    """
    out, total = [], 0
    for page in PAGES:
        with _lock:
            try:
                parsed = _parse_config_page(_fetch(PAGES[page]))
            except HTError as e:
                return f"Error: {e}"
        s = query.lower()
        hits = [f for f in parsed["fields"] if f["type"] != "hidden"
                and (s in (f["label"] or "").lower() or s in f["pvalue"].lower()
                     or s in str(f["value"]).lower())]
        if hits:
            out.append(f"--- page: {page} ---")
            out.extend(_format_field(f) for f in hits[:40])
            if len(hits) > 40:
                out.append(f"  ...and {len(hits) - 40} more (use ht813_get_config)")
            total += len(hits)
    if not total:
        return (f'No setting matches "{query}". Try a shorter word, or browse a '
                "whole page with ht813_get_config.")
    return hmc.cap_output(hmc.redact(
        "\n".join([f'{total} match(es) for "{query}":'] + out)))


@mcp.tool(name="ht813_backup_config",
          annotations={"title": "HT813 Backup Config (snapshot to disk)",
                       "readOnlyHint": True, "destructiveHint": False,
                       "idempotentHint": True, "openWorldHint": False})
def ht813_backup_config() -> str:
    """Save all settings of the HT813 to disk, as a reference for undoing a
    change. Reads only.

    Writes network/snapshots/ht813/<time>/config.json with every P-value per
    page (label, value, type) and the device's model, firmware and uptime. The
    device never shows its passwords, so none are saved. ht813_set_config does
    this by itself before every change.
    """
    try:
        return hmc.redact(_do_backup())
    except HTError as e:
        return f"Error: {e}"


@mcp.tool(name="ht813_set_config",
          annotations={"title": "HT813 Change Settings (token-confirm)",
                       "readOnlyHint": False, "destructiveHint": False,
                       "idempotentHint": True, "openWorldHint": False})
def ht813_set_config(page: Literal["basic", "advanced", "fxs", "fxo"],
                     changes: dict[str, Union[str, int, float]],
                     confirm: str = "") -> str:
    """Change settings on one HT813 config page. CHANGES the device, in two calls:

    1. Without confirm: nothing is sent. You get a before -> after preview and
       a one-time token bound to these arguments and the form as it is now.
    2. When the preview is what was asked for, call again with the same
       arguments and confirm='<token>'.

    On the second call all settings are saved to disk first, then the whole
    form is posted (as the web page does), then the page is read again and
    every value is compared. Anything that didn't change as asked, or that
    changed without being asked, is reported.

    Args:
        page: the page that holds the settings (see ht813_find_setting).
        changes: P-value name -> new value, such as
            {"P747": "sip.example.com", "P401": "1"}. For a choice you may
            give its label ("Yes"). All settings must be on the same page.
        confirm: empty for the preview, the token to apply.

    The web passwords (P2, P196, P28113) are refused. Other password fields
    are set but can't be read back. Some settings need ht813_reboot; the
    device says so.
    """
    if not changes:
        return "Error: 'changes' is empty - pass at least one P-value -> value."
    blocked = sorted(set(changes) & BLOCKED_PVALUES)
    if not blocked:
        hit = _BLOCKED_DENYLIST.match_args({"changes": changes})
        if hit:
            blocked = [hit]
    if blocked:
        return (f"BLOCKED: {', '.join(str(b) for b in blocked)} is the "
                "device web admin/viewer password. Change it directly in the web "
                f"UI at http://{HOST}/ - this tool never changes a web password.")

    # Pre-flight: validate the changes against the live page ONCE so unknown
    # P-values / bad option values / no-op changes come back as clean errors
    # without minting a confirm token.
    with _lock:
        try:
            pre = _parse_config_page(_fetch(PAGES[page]))
        except HTError as e:
            return f"Error: {e}"
    try:
        pre_resolved, _, pre_unchanged = _resolve_changes(pre, page, changes)
    except HTError as e:
        return f"Error: {e}"
    if not pre_resolved:
        return "Nothing to change:\n" + "\n".join(pre_unchanged)

    ctx: dict = {}  # latest parsed page, shared between the gate callables

    def read_before_state():
        with _lock:
            parsed = _parse_config_page(_fetch(PAGES[page]))
        ctx["parsed"] = parsed
        return _page_state(parsed)

    def preview_render(before) -> str:
        parsed = ctx["parsed"]
        resolved, preview, unchanged = _resolve_changes(parsed, page, changes)
        if not resolved:
            raise HTError("nothing left to change - every value already matches")
        out = [f"Page: {page} ({PAGES[page]}) - {len(resolved)} setting(s) will change:"]
        out += preview
        if unchanged:
            out += ["Skipped (already set):"] + [f"  {u}" for u in unchanged]
        out.append("A full config snapshot is saved automatically before apply; "
                   "after apply the whole form is re-read and diffed.")
        return "\n".join(out)

    def apply() -> str:
        parsed = ctx["parsed"]
        resolved, _, _ = _resolve_changes(parsed, page, changes)
        before_vals = _page_state(parsed)
        types = {f["pvalue"]: f["type"] for f in parsed["fields"]}
        with _lock:
            body = _serialize_form(parsed, resolved)
            status, _, resp = _raw_request("POST", UPDATE_PATH, body=body,
                                           cookie=_cookie)
            if status != 200:
                return (f"Error: device answered HTTP {status} to the update POST. "
                        "No verification done - re-read the page with "
                        "ht813_get_config.")
            snippet = _clean_text(
                re.sub(r"<script.*?</script>", "", resp, flags=re.S))[:300]
            try:
                after = _parse_config_page(_fetch(PAGES[page]))
            except HTError as e:
                return (f"Applied (device said: {snippet!r}) but read-back "
                        f"failed: {e}")
        after_vals = _page_state(after)

        falsy = ("", "0", "off", "no", "false", "unchecked")

        def landed(name: str, expected: str) -> bool:
            got = after_vals.get(name)
            if got == expected:
                return True
            # checkbox "unchecked" round-trips as empty value
            if types.get(name) == "checkbox" and (got or "") == "" \
                    and str(expected).strip().lower() in falsy:
                return True
            return False

        results = []
        for name, new in resolved.items():
            f = after["byname"].get(name)
            if f is None:
                results.append(f"  {name}: applied, but field missing on re-read (?)")
            elif f["type"] == "password":
                results.append(f"  {name}: applied (write-only, cannot read back)")
            elif landed(name, new):
                results.append(f"  {name}: VERIFIED = {_display_value(f)}")
            else:
                results.append(f"  {name}: DID NOT LAND - device now shows "
                               f"{_display_value(f)}, expected {_display_value(f, new)}")

        # Full-form diff: anything NOT requested that moved, appeared or
        # vanished is collateral damage from the whole-form repost.
        unexpected = []
        for name, old in before_vals.items():
            if name in resolved or types.get(name) == "password":
                continue
            if name not in after_vals:
                unexpected.append(f"  {name}: field VANISHED from the form "
                                  f"(was {old!r})")
            elif after_vals[name] != old:
                bf = parsed["byname"].get(name) or {}
                unexpected.append(f'  {name}  {bf.get("label") or "(no label)"}: '
                                  f"{old!r} -> {after_vals[name]!r} (NOT requested)")
        for name in after_vals:
            if name not in before_vals:
                unexpected.append(f"  {name}: NEW field appeared = "
                                  f"{after_vals[name]!r}")

        checked = len(before_vals) - len(resolved)
        out = [f"APPLIED on {page} page. Device response: {snippet!r}",
               "Requested changes:", *results]
        if unexpected:
            out.append(f"UNEXPECTED changes (whole-form repost side effects) - "
                       f"{len(unexpected)} P-value(s):")
            out += unexpected
            out.append("Review these against the pre-apply snapshot in "
                       f"network/snapshots/{SNAPSHOTS}/ and put back what is wrong.")
        else:
            out.append(f"Full-form diff: clean - all {checked} other P-values "
                       "unchanged.")
        if "reboot" in snippet.lower():
            out.append("NOTE: the device says a reboot is needed (ht813_reboot).")
        return hmc.redact("\n".join(out))

    return hmc.gated_mutation(
        "ht813_set_config",
        {"page": page, "changes": changes, "confirm": confirm},
        read_before_state, preview_render, apply,
        tier="high",
        snapshot=_do_backup, switch=WRITE_SWITCH)


@mcp.tool(name="ht813_reboot",
          annotations={"title": "HT813 Reboot (token-confirm)",
                       "readOnlyHint": False, "destructiveHint": True,
                       "idempotentHint": False, "openWorldHint": False})
def ht813_reboot(confirm: str = "") -> str:
    """Restart the HT813. CHANGES a live system, in two calls: without confirm
    for a preview and a token, then with confirm='<token>'.

    A call in progress is dropped, and the phone and the telephone line are
    out for about a minute. Settings are kept. The tool waits up to 3.5
    minutes and reports when the web page answers again.
    """
    ctx: dict = {}

    def read_before_state():
        with _lock:
            header = _status_header(_fetch(STATUS_PATH))
        ctx["header"] = header
        state = dict(header)
        # minutes/seconds tick between preview and confirm; day+hour is
        # stable AND still flips if the device reboots in between.
        state["System Up Time"] = _coarse_uptime(state.get("System Up Time", "?"))
        return state

    def preview_render(before) -> str:
        h = ctx.get("header", {})
        return "\n".join([
            f"Reboot HT813 @ {HOST} ({h.get('Product Model', '?')} "
            f"fw {h.get('Software Version', '?')}).",
            f"Current uptime: {h.get('System Up Time', '?')}.",
            "Impact: drops any active FXS/FXO call; phone line offline "
            "~30-70s; settings are kept.",
            "After apply the tool waits for the web UI to answer again and "
            "reports the downtime. (The post-reboot EMPTY login token for a "
            "few minutes is normal.)",
        ])

    def apply() -> str:
        global _cookie
        with _lock:
            parsed = _parse_config_page(_fetch(PAGES["basic"]))
            body = urllib.parse.urlencode(
                {"session_token": parsed["session_token"] or ""})
            status, _, resp = _raw_request("POST", REBOOT_PATH, body=body,
                                           cookie=_cookie)
        snippet = _clean_text(
            re.sub(r"<script.*?</script>", "", resp, flags=re.S))[:200]
        if status != 200:
            return f"Error: reboot POST answered HTTP {status} ({snippet!r})."
        _cookie = None  # session dies with the reboot
        t0 = time.time()
        back = hmc.wait_for_reboot(HOST, PORT, initial_wait_s=30, timeout_s=180)
        elapsed = int(time.time() - t0)
        if back:
            return (f"Reboot accepted (device said: {snippet!r}). Web UI is "
                    f"answering again after ~{elapsed}s. Remember: the login "
                    "page may serve an EMPTY session token for a few more "
                    "minutes (tolerated automatically). Verify with "
                    "ht813_device_status.")
        return (f"Reboot accepted (device said: {snippet!r}) but the web UI "
                f"did NOT answer within {elapsed}s. Check power/cabling, or "
                "wait and retry ht813_device_status - SIP may already be up "
                "even while the web UI lags.")

    return hmc.gated_mutation(
        "ht813_reboot",
        {"confirm": confirm},
        read_before_state, preview_render, apply,
        tier="high", switch=WRITE_SWITCH)


option_map.attach(mcp, "ht813")

if __name__ == "__main__":
    mcp.run()
