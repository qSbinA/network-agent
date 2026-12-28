"""Huawei fibre modem (GPON ONT) connector, through its web pages.

Written against an OptiXstar HG8240N with firmware V5R022. Other Huawei ONTs
with the same web interface (HG8240, HG8245, EG8240 and similar) may work, but
weren't tried.

Start it through connectors/common/launch.py, which fills in the environment:
  MODEM_HOST, MODEM_USERNAME, MODEM_PASSWORD, MODEM_PORT
  MODEM_ALLOW_WRITE   the change switch, from AGENT_MAY_CHANGE

How the device behaves:
  * HTTP only. Sign-in: POST /asp/GetRandCount.asp for a token, set the cookie
    "Cookie=body:Language:english:id=-1", then POST /login.cgi with UserName,
    PassWord=base64(password), Language and x.X_HW_Token.
  * The account LOCKS after 3 wrong sign-ins, so a rejected password is never
    tried again.
  * The whole running configuration downloads as XML (hw_ctree.xml) through
    /cfgfiledown.cgi. Every read of a setting comes from that file, and so
    does the list of options: nothing about any one modem ships with this
    connector.
  * Changes go to /set.cgi with a token that belongs to one page. A change
    sent with another page's token isn't applied. So this server can show a
    change, but settings are changed on the modem's own web page. The restart
    does work.

A fixed list of names refuses the internet connection, the fibre settings,
remote management, the web accounts, the configuration key and factory reset,
even with changes switched on. It knows the names of the HG8240N and of common
relatives; another model can have other names. Restoring a configuration isn't
offered.
"""
import base64
import os
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, Union
import xml.etree.ElementTree as ET

import httpx
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import home_mcp_common as hmc  # noqa: E402
import option_map  # noqa: E402

HOST = os.environ.get("MODEM_HOST", "").strip()
PORT = int(os.environ.get("MODEM_PORT") or 80)
USER = os.environ.get("MODEM_USERNAME", "").strip()
PASSWORD = os.environ.get("MODEM_PASSWORD", "")
TIMEOUT = 15.0
WRITE_SWITCH = "MODEM_ALLOW_WRITE"
SNAPSHOTS = "huawei-ont"

BASE = f"http://{HOST}:{PORT}"
PRE_LOGIN_COOKIE = "body:Language:english:id=-1"

# --- config-file endpoints ---
CFG_PAGE = "/html/ssmp/cfgfile/cfgfileroot.asp"
CFG_STARTLOAD = "/html/ssmp/common/StartFileLoad.asp"
CFG_DOWNLOAD = "/cfgfiledown.cgi"

# --- safety: writes touching any of these IGD path fragments are refused ---
BLOCKED_PATH_FRAGMENTS = (
    "WANDevice", "WANIPConnection", "WANPPPConnection", "WANConnectionDevice",  # WAN internet - can kill the link
    "WANCommonInterface", "Layer3Forwarding", "DefaultGateway",  # the uplink and its default route
    "gpon", "X_HW_PonInterface", "PonQualityMonitor", "OpticalInterface",  # GPON/optical uplink (ci match)
    "XgponDeviceInfo", "Optical", "OmciInfo",
    "ManagementServer", "X_HW_AppRemoteManage", "Capwap",  # TR-069 / remote mgmt
    "RemoteManage", "RemoteAccess", "AclServices", "Telnet", "CLISSH", "SSHAccess",  # who may open its pages or shell
    "UserInterface", "WebUserInfo", "X_HW_UserInfo", "accoutcfg", "ontauth",  # web accounts / passwords
    "DeviceConfig", "ConfigEncryptionKey", "ConfigFile",   # config file / crypto key
    "ResetBoard", "PSIXmlReset", "restoredefault", "FactoryReset",  # reset / factory
)
_BLOCKED_PATHS = hmc.Denylist(BLOCKED_PATH_FRAGMENTS)
# The same areas by the name of a single setting, such as HTTPWanEnable.
_BLOCKED_ATTR_RE = re.compile(r"(wan|telnet|ssh|remote|tr069|cwmp|defaultgateway)", re.I)
# Secret-ish attribute names - matched case-insensitively as substrings so CamelCase
# Huawei fields (WPAKey, PreSharedKey, ConfigEncryptionKey, DDNSPassword) are caught.
# Kept as a regex (not hmc.Denylist) because it is shared with the read-path
# value masking in modem_get_config.
SECRET_ATTR_RE = re.compile(r"(pass|pwd|psk|presharedkey|secret|authpass|md5|hashvalue|key|credential|salt|token)", re.I)
_HEX_RE = re.compile(r"\\x([0-9A-Fa-f]{2})")
_QUOTED_RE = re.compile(r'"([^"]*)"|\'([^\']*)\'')

INSTRUCTIONS = """Huawei fibre modem (ONT). It is usually the only way to the internet, so treat it as critical.

Not sure where a setting is: find_option first (it never signs in); refresh_map reads the modem again.
Read tools: modem_status (model, optical levels, WAN), modem_list_options and modem_find_setting (every option, read from the modem itself), modem_get_config (current values), modem_backup_config (saves the full configuration file; do this before any change).

modem_preview_change shows the exact request a change would send. On the firmware this was written for, the modem doesn't apply such a request: change settings on its web page instead. modem_reboot works, and cuts the internet, and any phone line through the modem, for about 1-3 minutes.

Both are called without confirm for a preview and a one-time token, then again with the same arguments and confirm='<token>' when the preview is what was asked for. confirm=true is always refused. While changes are switched off, you get the preview only.

The account locks after 3 wrong sign-ins. A rejected password is never tried again: the user corrects it, then the lock is cleared. Refused by name even with changes on: WAN, GPON/optical, TR-069 and other remote access, web accounts, the configuration key, factory reset."""

mcp = FastMCP("huawei-ont", instructions=INSTRUCTIONS)
_lock = threading.Lock()
_client: Optional[httpx.Client] = None
# Kept on disk, so that the next process does not walk into the 3-try lock.
_latch = hmc.FailClosedLatch("huawei-ont")
# True once a page has opened with the current sign-in. Until then a page that
# asks for a sign-in means that the modem refused the password.
_proven = False


class ONTError(Exception):
    """Raised with a user-actionable message."""


class ONTLoginRejected(ONTError):
    """The password was actually rejected by the device - do NOT retry (the ONT
    locks the account after 3 failed logins). Latched persistently so it is
    never retried, in this process or the next."""


# ------------------------------------------------------------- HTTP / auth

def _http(fn, *args, **kwargs) -> httpx.Response:
    """Call an httpx method, turning any transport error into an actionable ONTError
    (so a mid-session drop never crashes a tool with a raw exception)."""
    try:
        return fn(*args, **kwargs)
    except httpx.HTTPError as e:
        raise ONTError(f"Modem request failed ({type(e).__name__}) - {HOST} may be "
                       "unreachable or the web session dropped. Try again in a moment.") from e


def _new_client() -> httpx.Client:
    return httpx.Client(base_url=BASE, timeout=TIMEOUT, follow_redirects=True,
                        headers={"User-Agent": "huawei-ont-mcp"})


def _latch_check() -> None:
    """FailClosedLatch.check() before ANY sign-in, as an ONTLoginRejected so
    that every tool reports it the same way."""
    try:
        _latch.check()
    except hmc.GateError as e:
        raise ONTLoginRejected(e.user_message)


def _asks_for_sign_in(r: httpx.Response) -> bool:
    """The sign-in form, or a page that only sends the browser to it. Looks for
    the form itself, because good pages can hold the word "login" too."""
    return ("txt_Password" in r.text or "login.cgi" in r.text[:2000]
            or "/login.asp" in r.text[:300])


def _refused(why: str) -> ONTLoginRejected:
    """Set the lock, and the error to raise."""
    _latch.record_rejection(why)
    return ONTLoginRejected(
        f"Sign-in REJECTED for user '{USER}': {why}. NOT trying again, because "
        "the modem locks the account after 3 wrong tries. Correct the password "
        f"({hmc.configure_line('huawei-ont')}), then clear the lock "
        f"({hmc.unlock_line('huawei-ont')}) and restart Claude Code.")


def _login(c: httpx.Client) -> None:
    """ONE sign-in. It counts as good only when a page shows it. A refusal sets
    the lock, and so does an answer that stays unknown after the password was
    sent; a modem that can't be reached before that doesn't."""
    global _proven
    _latch_check()
    r = _http(c.post, "/asp/GetRandCount.asp")
    token = r.text.strip().lstrip("\ufeff").strip()
    if not re.fullmatch(r"[0-9a-fA-F]{16,}", token):
        # a non-hex/short body means an error page, not a token - transient, don't latch
        raise ONTError("Login token endpoint did not return a valid token - the modem "
                       "web UI may be unreachable or busy. (Not a credential problem.)")
    c.cookies.set("Cookie", PRE_LOGIN_COOKIE, domain=HOST, path="/")
    data = {"UserName": USER, "PassWord": base64.b64encode(PASSWORD.encode()).decode(),
            "Language": "english", "x.X_HW_Token": token}
    _proven = False
    try:
        c.post("/login.cgi", data=data)
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        raise ONTError(f"Modem request failed ({type(e).__name__}) before the "
                       "password was sent. Try again in a moment.") from e
    except httpx.HTTPError:
        pass  # sent; the pages below say whether it was accepted
    answer = "no page opened after the password was sent, so the result is unknown"
    for attempt in range(3):  # reads only; the password isn't sent again
        if attempt:
            time.sleep(1)
        try:
            page = c.get("/index.asp")
            if page.status_code == 200 and not _asks_for_sign_in(page):
                return
            if page.status_code >= 500:
                continue
            # Some start pages name the sign-in page in a script: a settings
            # page with a token proves the sign-in just as well.
            page = c.get(CFG_PAGE)
            if page.status_code == 200 and not _asks_for_sign_in(page) \
                    and 'name="onttoken' in page.text:
                return
            answer = "the modem still asks for a sign-in after it"
            break
        except httpx.HTTPError:
            continue
    raise _refused(answer)


def _client_get() -> httpx.Client:
    """Return a signed-in client. Published only after a good sign-in."""
    global _client
    if not (HOST and USER and PASSWORD):
        raise ONTError("NOT CONFIGURED: run setup/connectors.py configure "
                       "huawei-ont, then restart Claude Code.")
    if _client is None:
        c = _new_client()
        try:
            _login(c)
        except BaseException:
            c.close()
            raise
        _client = c
    return _client


def _drop_client() -> None:
    global _client
    if _client is not None:
        _client.close()
    _client = None


def _get(path: str) -> httpx.Response:
    """GET with one new sign-in when the session has expired. A session can only
    expire after a page has opened with it, so a password that never opened one
    isn't sent again."""
    global _proven
    r = _http(_client_get().get, path)
    if r.status_code in (401, 403) or _asks_for_sign_in(r):
        if not _proven:
            if r.status_code in (401, 403):
                return r  # this page is closed to the account, or all are: no new try
            _drop_client()
            raise _refused("the modem asks for a sign-in again right after it")
        try:
            _login(_client_get())
        except ONTError:
            _drop_client()
            raise
        r = _http(_client_get().get, path)
    if r.status_code == 200 and not _asks_for_sign_in(r):
        _proven = True
    return r


def _page_token(page_path: str, field: str = "onttoken") -> tuple[str, httpx.Client]:
    """Fetch a config page and pull its per-load CSRF token (onttoken/onttokenBackup)."""
    r = _get(page_path)
    c = _client_get()
    m = re.search(rf'name="{field}"[^>]*value="([0-9a-fA-F]+)"', r.text)
    if not m:
        raise ONTError(f"Could not read the {field} from {page_path} (firmware layout "
                       "may differ). Aborting rather than sending a tokenless request.")
    return m.group(1), c


# --------------------------------------------------------- hw_ctree.xml I/O

def _download_ctree() -> bytes:
    """Download the running config as hw_ctree.xml (plaintext XML)."""
    tok, c = _page_token(CFG_PAGE, "onttokenBackup")
    _http(c.get, CFG_STARTLOAD)  # tell the device to prepare the file (what the UI does)
    r = _http(c.post, f"{CFG_DOWNLOAD}?&RequestFile=html/ssmp/cfgfile/cfgfileroot.asp",
              data={"x.X_HW_Token": tok})
    if r.status_code != 200 or not r.content.lstrip(b"\xef\xbb\xbf").strip().startswith(b"<"):
        raise ONTError(f"Config-file download failed (HTTP {r.status_code}, "
                       f"{len(r.content)} bytes, not XML).")
    return r.content


_ctree_cache: dict = {"xml": None, "root": None, "ts": 0.0}


def _ctree_root(max_age: float = 20.0) -> ET.Element:
    """Return a parsed hw_ctree root, cached briefly to avoid re-downloading."""
    now = time.time()
    if _ctree_cache["root"] is not None and (now - _ctree_cache["ts"]) < max_age:
        return _ctree_cache["root"]
    xml = _download_ctree()
    try:
        root = ET.fromstring(xml.decode("utf-8", "replace"))
    except ET.ParseError as e:
        raise ONTError(f"The modem's config file did not parse as XML ({e}) - it may "
                       "have returned an error page instead of hw_ctree.xml.")
    _ctree_cache.update(root=root, ts=now)
    return root


def _save_ctree_snapshot(xml: bytes) -> str:
    """Save a downloaded hw_ctree.xml; returns the path."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = hmc.snapshot_dir(SNAPSHOTS) / f"hw_ctree_{stamp}.xml"
    path.write_bytes(xml)
    try:
        path.chmod(0o600)  # it holds the modem's accounts
    except OSError:
        pass
    hmc.mark_snapshot(SNAPSHOTS)
    return str(path)


def _hexdecode(s: str) -> str:
    return _HEX_RE.sub(lambda m: chr(int(m.group(1), 16)), s or "")


def _ctor_args(text: str, name: str) -> Optional[list]:
    """Return the decoded quoted-string arguments of the first `new <name>(...)`
    call in a Huawei .asp page (values are \\xNN-escaped)."""
    m = re.search(r"new\s+" + re.escape(name) + r"\s*\((.*?)\)", text, re.S)
    if not m:
        return None
    return [_hexdecode(a or b) for a, b in _QUOTED_RE.findall(m.group(1))]


# ------------------------------------- list of options, from the modem itself

_IPV4_RE = re.compile(r"\d{1,3}(\.\d{1,3}){3}")
_SKIP_ATTRS = ("NumberOfInstances", "InstanceID")


def _value_type(value: str) -> str:
    if value in ("0", "1"):
        return "0/1"
    if re.fullmatch(r"-?\d+", value):
        return "number"
    if _IPV4_RE.fullmatch(value):
        return "address"
    return "text"


def _build_catalog(root: ET.Element) -> dict:
    """{section: [option]} from a configuration tree. An option is a path plus
    an attribute, listed once however many instances exist. It holds no value,
    only the kind of value seen."""
    top = root if root.tag == "InternetGatewayDevice" else root.find(".//InternetGatewayDevice")
    top = root if top is None else top
    sections: dict = {}
    seen: dict = {}

    def walk(el, path, section):
        for attr, value in el.attrib.items():
            if attr in _SKIP_ATTRS:
                continue
            kind = _value_type(value or "")
            option = seen.get((path, attr))
            if option is None:
                why = _is_blocked(path, attr)
                option = {"path": path, "attr": attr, "type": kind,
                          "risk": "blocked: " + why if why else "normal"}
                seen[(path, attr)] = option
                sections.setdefault(section, []).append(option)
            elif option["type"] != kind:
                numeric = {option["type"], kind} <= {"0/1", "number"}
                option["type"] = "number" if numeric else "text"
        for child in el:
            walk(child, f"{path}/{child.tag}", child.tag if el is top else section)

    walk(top, "/" + top.tag, "general")
    return sections


def _is_blocked(path: str, attr: str = "") -> Optional[str]:
    hit = _BLOCKED_PATHS.match(path)
    if hit:
        return hit
    if attr and _BLOCKED_ATTR_RE.search(attr):
        return "internet connection or remote access"
    if attr and SECRET_ATTR_RE.search(attr):
        return "secret field"
    return None


# ------------------------------------------------------------------- tools

@mcp.tool(name="modem_status",
          annotations={"title": "Modem Status", "readOnlyHint": True,
                       "destructiveHint": False, "idempotentHint": True,
                       "openWorldHint": False})
def modem_status() -> str:
    """Get the Huawei ONT status: model, firmware/hardware versions, serial, MAC,
    GPON optical Rx/Tx power + temperature, and WAN link summary. Read-only;
    also confirms connectivity + login work. It shows no uptime.

    Source: the modem's own hw_ctree.xml plus the live optical-info page.
    """
    with _lock:
        lines = [f"Huawei ONT @ {HOST}"]
        # model / versions from the device-info page (stDeviceInfo constructor:
        # domain, SN, HW, SW, Model, Vendor, ReleaseTime, Mac, Description, ...)
        try:
            ditxt = _get("/html/ssmp/deviceinfo/deviceinfo.asp").text
            a = _ctor_args(ditxt, "stDeviceInfo") or _ctor_args(ditxt, "gdgdDeviceInfo")
            if a and len(a) >= 9:
                lines += [f"  Model: {a[4]}", f"  Description: {a[8]}",
                          f"  SoftwareVersion: {a[3]}", f"  HardwareVersion: {a[2]}",
                          f"  SerialNumber: {a[1]}", f"  MAC: {a[7]}",
                          f"  ReleaseTime: {a[6]}"]
        except ONTError as e:
            lines.append(f"  (device-info unavailable: {e})")
        # live optical (stOpticInfo: domain, status, TxPower, RxPower, Voltage(mV),
        # Temperature(C), BiasCurrent(mA), ...)
        try:
            op = _ctor_args(_get("/html/amp/opticinfo/opticinfo.asp").text, "stOpticInfo")
            if op and len(op) >= 7:
                lines += [f"  Optical: status={op[1].strip()}  "
                          f"Tx={op[2].strip()} dBm  Rx={op[3].strip()} dBm  "
                          f"Volt={op[4].strip()} mV  Temp={op[5].strip()} C  "
                          f"Bias={op[6].strip()} mA"]
        except ONTError:
            pass
        # WAN connection summary from the running config
        try:
            root = _ctree_root()
        except ONTError as e:
            lines.append(f"  (WAN summary unavailable: {e})")
            return hmc.redact("\n".join(lines))
        wans = root.findall(".//WANPPPConnectionInstance") + root.findall(".//WANIPConnectionInstance")
        actives = [w for w in wans if (w.get("Enable") in ("1", "true"))]
        lines.append(f"  WAN connections: {len(wans)} defined, {len(actives)} enabled")
        for w in actives[:8]:
            name = w.get("Name", "?"); ip = w.get("ExternalIPAddress", "")
            vlan = w.get("X_HW_VLAN", w.get("VLANIDMark", ""))
            extra = " ".join(x for x in (f"IP={ip}" if ip else "", f"VLAN={vlan}" if vlan else "") if x)
            lines.append(f"    - {name}  {extra}".rstrip())
        return hmc.redact("\n".join(lines))


@mcp.tool(name="modem_list_options",
          annotations={"title": "List Config Options", "readOnlyHint": True,
                       "destructiveHint": False, "idempotentHint": True,
                       "openWorldHint": False})
def modem_list_options(section: Optional[str] = None, search: Optional[str] = None,
                       limit: int = 60) -> str:
    """List the modem's configuration options, read from its own configuration
    file. Shows names and kinds, not values.

    Args:
        section: only this section (a name from the index). Omit both filters
            for the index with counts.
        search: case-insensitive filter over path, attribute and kind.
        limit: most options to print (default 60).

    Each line is  path :: attribute [kind] risk. "blocked" means that this
    server refuses to change it. Read the value with modem_get_config.
    """
    with _lock:
        try:
            sections = _build_catalog(_ctree_root())
        except ONTError as e:
            return f"Error: {e}"
    if not section and not search:
        total = sum(len(o) for o in sections.values())
        out = [f"{total} options in {len(sections)} sections:"]
        for name, options in sorted(sections.items()):
            blocked = sum(1 for o in options if o["risk"] != "normal")
            out.append(f"  {name:32} {len(options):>4}"
                       + (f"  ({blocked} blocked)" if blocked else ""))
        out.append('\nUse section="<name>" or search="<word>" to see them.')
        return hmc.cap_output("\n".join(out))
    rows = []
    for name, options in sorted(sections.items()):
        if section and name.lower() != section.lower():
            continue
        for o in options:
            if search and search.lower() not in f"{o['path']} {o['attr']} {o['type']}".lower():
                continue
            rows.append(o)
    if not rows:
        return f"No options match section={section!r} search={search!r}."
    out = [f"{len(rows)} option(s):"]
    out += [f"  {o['path']} :: {o['attr']}  [{o['type']}] {o['risk']}" for o in rows[:limit]]
    if len(rows) > limit:
        out.append(f"  ...and {len(rows) - limit} more (narrow with search=).")
    return hmc.cap_output("\n".join(out))


@mcp.tool(name="modem_find_setting",
          annotations={"title": "Find Setting", "readOnlyHint": True,
                       "destructiveHint": False, "idempotentHint": True,
                       "openWorldHint": False})
def modem_find_setting(query: str, limit: int = 40) -> str:
    """Search all sections for options whose path or attribute matches
    the query (case-insensitive). Use this first when you don't know which section
    a setting lives in.

    Args:
        query: e.g. "dns", "dhcp range", "ddns", "portmapping", "ntp", "firewall".
        limit: max matches (default 40).

    """
    return modem_list_options(section=None, search=query, limit=limit)


@mcp.tool(name="modem_get_config",
          annotations={"title": "Read Live Config Value", "readOnlyHint": True,
                       "destructiveHint": False, "idempotentHint": True,
                       "openWorldHint": False})
def modem_get_config(path_contains: str, limit: int = 40) -> str:
    """Read LIVE values from the modem's running config (hw_ctree.xml) for every
    element whose path contains the given fragment.

    Args:
        path_contains: an IGD path fragment, e.g. "LANHostConfigManagement",
            "WANPPPConnectionInstance", "X_HW_Security.Firewall", "DDNS", "Time".
        limit: max elements to show.

    Returns each matching element with its attributes and CURRENT values (secret
    values are masked).
    """
    with _lock:
        try:
            root = _ctree_root()
        except ONTError as e:
            return f"Error: {e}"
    frag = path_contains.lower()
    hits = []

    def walk(el, path):
        p = f"{path}/{el.tag}"
        if frag in p.lower() and el.attrib:
            hits.append((p, el.attrib))
        for c in el:
            walk(c, p)

    walk(root, "")
    if not hits:
        return f'No live config element path contains "{path_contains}".'
    out = [f'{len(hits)} element(s) whose path contains "{path_contains}":']
    for p, attrs in hits[:limit]:
        out.append(f"  {p}")
        for k, v in attrs.items():
            if k in ("NumberOfInstances", "InstanceID"):
                continue
            shown = "(secret)" if SECRET_ATTR_RE.search(k) else _hexdecode(v)
            out.append(f"      {k} = {shown}")
    if len(hits) > limit:
        out.append(f"  ...and {len(hits) - limit} more (narrow the fragment).")
    return hmc.cap_output(hmc.redact("\n".join(out)))


@mcp.tool(name="modem_backup_config",
          annotations={"title": "Backup Config File (hw_ctree.xml)", "readOnlyHint": True,
                       "destructiveHint": False, "idempotentHint": True,
                       "openWorldHint": False})
def modem_backup_config(save: bool = True) -> str:
    """Download the modem's full configuration file (hw_ctree.xml) - every setting. Read-only on the device.

    Args:
        save: if true (default), write it to the snapshots dir with a timestamped
            name and return the path; if false, just report size/structure.

    Returns a summary (filename, size, top-level section count). The file
    holds the account settings of the modem, so keep it private; Git ignores it.
    """
    with _lock:
        try:
            xml = _download_ctree()
        except ONTError as e:
            return f"Error: {e}"
    try:
        root = ET.fromstring(xml.decode("utf-8", "replace"))
        nsec = len(list(root))
        nel = sum(1 for _ in root.iter())
    except ET.ParseError:
        nsec = nel = -1
    out = [f"Config file downloaded: hw_ctree.xml ({len(xml):,} bytes, plaintext XML)",
           f"  top-level sections: {nsec}, total elements: {nel}"]
    if save:
        try:
            fn = _save_ctree_snapshot(xml)
        except OSError as e:
            return "\n".join(out + [f"  ERROR saving snapshot: {e}"])
        out.append(f"  saved -> {fn}")
        out.append("  (this is a full restorable backup; restore is intentionally not "
                   "exposed by this server - do it in the web UI if ever needed.)")
    return hmc.redact("\n".join(out))


@mcp.tool(name="modem_preview_change",
          annotations={"title": "Preview a Config Change",
                       "readOnlyHint": False, "destructiveHint": True,
                       "idempotentHint": False, "openWorldHint": False})
def modem_preview_change(object_path: str, changes: dict[str, Union[str, int]],
                         request_page: str = "html/ssmp/cfgfile/cfgfileroot.asp",
                         confirm: Optional[str] = None) -> str:
    """Show the exact set.cgi request that a change to a setting would send.

    On the firmware this was written for, the modem ignores such a request,
    because its token belongs to another page. Make the change on the modem's
    web page, and use this to see precisely what would be set.

    Call without confirm for the preview and a one-time token. With changes
    switched on, the same call with confirm='<token>' sends it; read the value
    back afterwards, because an HTTP 200 proves nothing here.

    Args:
        object_path: the dotted path with numbers that the web page uses, such
            as "InternetGatewayDevice.LANDevice.1.LANHostConfigManagement".
            This isn't the slash path that modem_get_config prints. Letters,
            digits, dots and _ - { } only.
        changes: {attribute: value}. Read the current values first, and
            include sibling fields that the modem may expect together.
        request_page: the page the request names.
        confirm: empty for the preview, the token to send.

    Refused by name: WAN and its default route, GPON/optical, TR-069 and other
    remote access, web accounts, the configuration key, factory reset, and
    every secret field.
    """
    if not changes:
        return "Error: 'changes' is empty - pass at least one {attr: value}."
    if not re.fullmatch(r"[\w.{}-]+", object_path) or not re.fullmatch(r"[\w./-]+", request_page):
        # An & would add a second object to the request, past the list below.
        return "Error: object_path or request_page holds a character that doesn't belong in it."
    blocked = _is_blocked(object_path)
    if not blocked:
        for a in changes:
            b = _is_blocked(object_path, a)
            if b:
                blocked = b
                break
    if blocked:
        return (f"BLOCKED: '{object_path}' (+{list(changes)}) touches a "
                f"protected area ({blocked}). Changing the WAN link, GPON/optical, "
                "remote access, web accounts, or config-file key from here can knock the "
                "whole network offline or lock you out. Do it deliberately in the web UI "
                f"at http://{HOST}/ if you truly intend to.")

    args = {"object_path": object_path, "changes": changes,
            "request_page": request_page, "confirm": confirm}
    body = {f"x.{a}": str(v) for a, v in changes.items()}
    shown = ", ".join(f"x.{a}={'***' if SECRET_ATTR_RE.search(a) else v}"
                      for a, v in changes.items())
    def _before():
        # Fixed on purpose: a preview doesn't touch the modem. The token still
        # binds the exact arguments.
        return {"object": object_path}

    def _render(before):
        return (f"  object : {object_path}\n"
                f"  changes: {shown}\n"
                f"  call   : POST /set.cgi?x={object_path}&RequestFile={request_page}\n"
                f"           body: {shown}, x.X_HW_Token=<onttoken>\n"
                "  NOTE   : the modem is known to ignore this kind of request. "
                "Make the change on its web page.\n"
                "  (read current values first with modem_get_config; snapshot with "
                "modem_backup_config.)")

    def _apply():
        with _lock:
            send_body = dict(body)
            tok, c = _page_token(CFG_PAGE, "onttoken")
            send_body["x.X_HW_Token"] = tok
            r = _http(c.post, f"/set.cgi?x={object_path}&RequestFile={request_page}",
                      data=send_body)
            _ctree_cache["ts"] = 0.0  # force a fresh read next time
        ok = r.status_code == 200
        return (f"{'SENT (HTTP 200)' if ok else f'SEND FAILED (HTTP {r.status_code})'} - "
                "but the modem is known to ignore this kind of request. Read the "
                "value back with modem_get_config before you say that it changed.")

    try:
        return hmc.gated_mutation("modem_preview_change", args, _before, _render,
                                  _apply, tier="critical", switch=WRITE_SWITCH)
    except ONTError as e:
        return f"Error: {e}"


@mcp.tool(name="modem_reboot",
          annotations={"title": "Reboot Modem (token preview-then-confirm)",
                       "readOnlyHint": False, "destructiveHint": True,
                       "idempotentHint": False, "openWorldHint": False})
def modem_reboot(confirm: Optional[str] = None) -> str:
    """Restart the modem. CHANGES a live system: call without confirm for a
    preview and a one-time token, then with confirm='<token>'.

    The internet connection, and any phone line through the modem, are gone
    for about 1-3 minutes. Settings are kept, and the configuration file is
    saved first. Afterwards a new sign-in is needed.
    """
    args = {"confirm": confirm}

    def _before():
        # Stable-by-construction state: optical link status word + WAN table.
        # Deliberately EXCLUDES volatile readings (optical Rx/Tx power, packet
        # counters) so a token minted at preview survives to the confirm call;
        # a real WAN/optical change between the two still voids the token.
        with _lock:
            state = {"optical": "unknown", "wan": []}
            try:
                op = _ctor_args(_get("/html/amp/opticinfo/opticinfo.asp").text,
                                "stOpticInfo")
                if op and len(op) >= 2:
                    state["optical"] = op[1].strip()
            except ONTError:
                pass
            root = _ctree_root()
            wans = (root.findall(".//WANPPPConnectionInstance")
                    + root.findall(".//WANIPConnectionInstance"))
            for w in wans:
                state["wan"].append({"name": w.get("Name", "?"),
                                     "enabled": w.get("Enable", "?"),
                                     "ip": w.get("ExternalIPAddress", "")})
            return state

    def _render(before):
        enabled = [w for w in before["wan"] if w["enabled"] in ("1", "true")]
        wan_txt = ", ".join(w["name"] + (f" (IP {w['ip']})" if w["ip"] else "")
                            for w in enabled) or "(none)"
        return (f"Reboot Huawei ONT @ {HOST} - usually the only way to the internet.\n"
                f"  before: optical={before['optical']}, "
                f"{len(enabled)}/{len(before['wan'])} WAN enabled: {wan_txt}\n"
                "  after : no internet or phone line for ~1-3 min (GPON "
                "re-register), config kept\n"
                "  A config snapshot is saved "
                "automatically before the reboot is sent.")

    def _snapshot():
        with _lock:
            xml = _download_ctree()
        return _save_ctree_snapshot(xml)

    def _apply():
        with _lock:
            tok, c = _page_token(CFG_PAGE, "onttoken")
            r = _http(c.post, "/set.cgi?x=InternetGatewayDevice.X_HW_DEBUG.SMP.DM.ResetBoard"
                      "&RequestFile=html/ssmp/cfgfile/cfgfileroot.asp",
                      data={"x.X_HW_Token": tok})
        return (f"Reboot sent (HTTP {r.status_code}). The internet is out for ~1-3 min "
                "while the ONT re-registers on GPON. Verify with modem_status afterwards "
                "(fresh login - mind the 3-strike lockout).")

    try:
        return hmc.gated_mutation("modem_reboot", args, _before, _render, _apply,
                                  tier="critical",
                                  snapshot=_snapshot, switch=WRITE_SWITCH)
    except ONTError as e:
        return f"Error: {e}"


option_map.attach(mcp, "huawei-ont", title="fibre modem")

if __name__ == "__main__":
    mcp.run()
