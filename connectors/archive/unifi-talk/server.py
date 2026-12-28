"""UniFi Talk connector: the phone system on a UniFi OS console.

Talk has no official API. This server uses the same internal API as the Talk
web page, behind the console's proxy:

    https://<console>/proxy/talk/api/<resource>

The list of endpoints was read from the web page of Talk 5.2.5 and is built in
(talk_endpoint_catalog). Another Talk version can differ.

Start it through connectors/common/launch.py, which fills in the environment:
  UNIFI_TALK_HOST, UNIFI_TALK_USERNAME, UNIFI_TALK_PASSWORD
  UNIFI_TALK_PORT, UNIFI_TALK_VERIFY_SSL
  UNIFI_TALK_PERMISSION_MODE   confirm or read_only
  UNIFI_TALK_ALLOW_DANGEROUS   true or false; both are the change switches,
                               set from AGENT_MAY_CHANGE

It signs in with a local account of the console (cookie and CSRF token).
Settings are saved to network/snapshots/unifi-talk/ before a larger change.
Endpoints that wipe Talk, release or buy numbers, or transfer ownership need
UNIFI_TALK_ALLOW_DANGEROUS, and the preview warns about them.
"""
import hashlib
import json
import os
import posixpath
import re
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import httpx
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import home_mcp_common as hmc  # noqa: E402
import option_map  # noqa: E402

HOST = os.environ.get("UNIFI_TALK_HOST", "").strip()
PORT = os.environ.get("UNIFI_TALK_PORT", "443").strip()
USER = os.environ.get("UNIFI_TALK_USERNAME", "").strip()
PASSWORD = os.environ.get("UNIFI_TALK_PASSWORD", "")
VERIFY_SSL = os.environ.get("UNIFI_TALK_VERIFY_SSL", "false").lower() in ("1", "true", "yes", "on")
PERMISSION_MODE = os.environ.get("UNIFI_TALK_PERMISSION_MODE", "read_only").strip().lower()
ALLOW_DANGEROUS = hmc.switch_on("UNIFI_TALK_ALLOW_DANGEROUS")
SNAPSHOTS = "unifi-talk"

BASE = f"https://{HOST}:{PORT}"
API = "/proxy/talk/api"

# Endpoints that can destroy the Talk install, transfer ownership, release
# phone numbers, or move money. They need UNIFI_TALK_ALLOW_DANGEROUS as well.
DANGEROUS = (
    "reset",
    "owner_transfer",
    "number/delete",          # releases a DID permanently
    "numbers",                # purchases numbers (money)
    "number/upgrade",         # plan change (money)
    "number/downgrade",
    "billing",
    "stripe",
    "trial",
    "install/takeover",
)

_INSTRUCTIONS = """UniFi Talk, the phone system on a UniFi console.

Read tools run freely; passwords in their output are masked. Start with talk_endpoint_catalog when it isn't clear which endpoint owns a feature, and read talk_get_settings before you change a setting.

A tool that changes something takes two calls: without confirm for a preview and a one-time token, then, when the preview is what was asked for, again with the same arguments and confirm='<token>'. confirm=true is always refused. While changes are switched off, you get the preview only. The settings are saved to network/snapshots/unifi-talk/ before a larger change.

Critical: a wrong SIP gateway stops all calls, a wrong emergency address sends help to the wrong place, and talk_send_sms writes to a real person. Wiping Talk, releasing or buying numbers, billing and transferring ownership are only possible while changes are switched on, and can't be undone."""

mcp = FastMCP("unifi-talk", instructions=_INSTRUCTIONS)

_lock = threading.Lock()
_client: httpx.Client | None = None
_csrf: str | None = None
_latch = hmc.FailClosedLatch("unifi-talk")


def _config_error():
    missing = [k for k, v in {"UNIFI_TALK_HOST": HOST, "UNIFI_TALK_USERNAME": USER,
                              "UNIFI_TALK_PASSWORD": PASSWORD}.items() if not v]
    if missing:
        return ("NOT CONFIGURED: missing " + ", ".join(missing) +
                ". Run setup/connectors.py configure unifi-talk, then restart Claude Code.")
    return None


def _login_locked():
    """UniFi OS cookie login, wrapped in the fail-closed latch: check() before
    every attempt; record_rejection() the moment the sign-in is refused (any
    answer that is neither a success nor a server error: 401 and 403, but also
    429 for too many tries and 499 for a second factor). Timeouts and a console
    that is still starting (5xx) refuse nothing."""
    global _client, _csrf
    _latch.check()  # raises GateError if a previous rejection latched us
    if _client is not None:
        _client.close()
    _client = httpx.Client(verify=VERIFY_SSL, timeout=30.0)
    try:
        r = _client.post(BASE + "/api/auth/login",
                         json={"username": USER, "password": PASSWORD})
    except httpx.HTTPError:
        # transport problem (timeout, refused, TLS...) is NOT a rejection
        raise
    if not r.is_success and r.status_code < 500:
        _latch.record_rejection("HTTP %d from /api/auth/login" % r.status_code)
        raise hmc.GateError(
            "LOGIN REJECTED (HTTP %d): the console refused UNIFI_TALK_USERNAME/"
            "UNIFI_TALK_PASSWORD (429 means too many tries: wait first; 499 "
            "means the account asks for a second factor). This server won't try again, because more "
            "wrong tries can lock the account. Correct the password "
            "(%s), then clear the lock (%s) and restart Claude Code."
            % (r.status_code, hmc.configure_line("unifi-talk"),
               hmc.unlock_line("unifi-talk")))
    r.raise_for_status()
    _csrf = (r.headers.get("x-updated-csrf-token")
             or r.headers.get("x-csrf-token"))


def _request(method: str, path: str, body=None, params=None, files=None,
             data=None) -> httpx.Response:
    """Authenticated request against the console. Re-logs-in once on 401/403.
    `path` is the full console path (e.g. /proxy/talk/api/users)."""
    with _lock:
        if _client is None:
            _login_locked()
        headers = {}
        if _csrf and method.upper() != "GET":
            headers["x-csrf-token"] = _csrf
        r = _client.request(method, BASE + path, json=body, params=params,
                            files=files, data=data, headers=headers)
        # 401/403 = expired session; some UniFi OS paths answer an expired
        # session with a redirect to login instead. Re-login once on either.
        # (_login_locked latches on a REJECTED credential, so this can never
        # hammer a bad password.)
        if r.status_code in (401, 403) or r.is_redirect:
            _login_locked()
            headers = {}
            if _csrf and method.upper() != "GET":
                headers["x-csrf-token"] = _csrf
            r = _client.request(method, BASE + path, json=body, params=params,
                                files=files, data=data, headers=headers)
        return r


def _pretty(r: httpx.Response, limit: int = 60000) -> str:
    try:
        text = json.dumps(r.json(), indent=1, ensure_ascii=False)
    except Exception:
        text = r.text if r.text else f"(empty body, HTTP {r.status_code})"
    # Redact BEFORE capping: cap_output truncates mid-text, so a secret that
    # straddles the cut would survive a redact applied after the cap. Redacting
    # the full body first (and only then capping) closes that gap and makes this
    # the single choke-point for every _pretty caller, including the APPLIED
    # mutation echo in gated_mutation._apply.
    return hmc.cap_output(hmc.redact(text), limit)


def _err(prefix: str, e: Exception) -> str:
    if isinstance(e, hmc.GateError):
        return e.user_message
    if isinstance(e, httpx.HTTPStatusError):
        return (f"ERROR {prefix}: HTTP {e.response.status_code} on {e.request.url.path} - "
                f"{e.response.text[:500]}")
    return f"ERROR {prefix}: {type(e).__name__}: {e}"


def _full_path(path: str) -> str:
    if hmc.climbs(path):
        raise hmc.GateError("REFUSED: a path with .. leaves the Talk API. Nothing was sent.")
    return API + "/" + path if not path.startswith("/") else API + path


def _save_media(name: str, content: bytes) -> Path:
    folder = hmc.snapshot_dir(SNAPSHOTS) / "media"
    folder.mkdir(exist_ok=True)
    (folder / name).write_bytes(content)
    return folder / name


def _get(path: str, params=None, limit: int = 60000) -> str:
    """GET a Talk API path (relative, may contain a deliberate leading slash)
    and return pretty text (secret-redacted, size-capped). Binary responses
    are saved to disk."""
    err = _config_error()
    if err:
        return err
    try:
        r = _request("GET", _full_path(path), params=params)
        r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        if ctype and not any(t in ctype for t in ("json", "text", "xml")) and r.content:
            ext = ".mp3" if "mp3" in ctype or "mpeg" in ctype else (
                  ".wav" if "wav" in ctype else ".bin")
            safe = re.sub(r"[^A-Za-z0-9._-]", "_", path)[:80]
            out = _save_media(f"{int(time.time())}_{safe}{ext}", r.content)
            return f"BINARY ({ctype}, {len(r.content)} bytes) saved to: {out}"
        return hmc.redact(_pretty(r, limit))
    except Exception as e:
        return _err(f"GET {path}", e)


def _read_json(path: str, params=None):
    """GET a Talk API path and return parsed JSON (raises on failure).
    Used for before-state reads and concise/paginated views."""
    err = _config_error()
    if err:
        raise hmc.GateError(err)
    r = _request("GET", _full_path(path), params=params)
    r.raise_for_status()
    return r.json()


def _rows(obj):
    """Tolerant row extractor: bare list, or the first list value inside a
    dict ({"data": [...]}, {"users": [...]}, ...)."""
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for k in ("data", "items", "results"):
            if isinstance(obj.get(k), list):
                return obj[k]
        for v in obj.values():
            if isinstance(v, list):
                return v
    return []


# Volatile fields are stripped from before-states so live counters cannot
# spuriously trip the gate's state-drift detection between preview + confirm.
_VOLATILE_KEY_RE = re.compile(
    r"(last_?seen|up_?time|heartbeat|updated?_?at|timestamp|_time$|^time$|"
    r"latency|jitter|_stats$|^stats$|^rx_|^tx_|connected_?at)", re.I)


def _stable(obj):
    if isinstance(obj, dict):
        return {k: _stable(v) for k, v in obj.items()
                if not _VOLATILE_KEY_RE.search(str(k))}
    if isinstance(obj, list):
        return [_stable(v) for v in obj]
    return obj


def _match_rows(path: str, key_candidates, value):
    """Before-state helper: the row(s) of a list endpoint whose id-ish field
    equals `value` (string-compared, case-insensitive), volatile fields
    stripped."""
    sval = str(value).lower()
    hit = [r for r in _rows(_read_json(path)) if isinstance(r, dict) and
           any(str(r.get(k)).lower() == sval for k in key_candidates)]
    return _stable(hit)


def _find_in_tree(obj, key: str, value):
    """Recursively collect dict nodes where node[key] == value (str-compared).
    Used for switchboard/IVR tree before-states."""
    hits = []

    def walk(o):
        if isinstance(o, dict):
            if str(o.get(key)) == str(value):
                hits.append(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(obj)
    return _stable(hits)


def _short_json(obj, limit: int = 1500) -> str:
    try:
        s = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        s = str(obj)
    if len(s) > limit:
        s = (s[:limit] + " ...(display shortened, %d chars total; the FULL "
             "state is bound into the confirm token)" % len(s))
    return s


def _snapshot_settings() -> Path:
    """Save the full Talk settings before a larger change. An error here stops
    the change."""
    cfg = _read_json("setting/config")
    path = hmc.snapshot_dir(SNAPSHOTS) / (time.strftime("%Y%m%d-%H%M%S") + ".json")
    path.write_text(json.dumps(cfg, indent=1, ensure_ascii=False, sort_keys=True),
                    encoding="utf-8")
    hmc.mark_snapshot(SNAPSHOTS)
    return path


# --- denylist -----------------------------------------------------------------
#
# The path is resolved the way the request will be (percent-decoded, without
# query, "../" removed), then matched per segment. Plain substrings would also
# block number/delete_blocked, which only unblocks a caller.
_DENY = hmc.Denylist(["|%s|" % d for d in DANGEROUS] +
                     ["|%s/" % d for d in DANGEROUS])


def _canonical_endpoint(path: str) -> str:
    s = str(path)
    for _ in range(5):  # unquote to fixpoint (beats double/triple encoding)
        u = urllib.parse.unquote(s)
        if u == s:
            break
        s = u
    s = s.split("#", 1)[0].split("?", 1)[0]
    return posixpath.normpath(s).lstrip("/").lower()


def _dangerous(path: str) -> bool:
    p = _canonical_endpoint(path)
    return _DENY.match("|%s|" % p) is not None


# --- THE mutation gate: every mutating tool routes through here --------------

def _gated(tool_name: str, args: dict, action_desc: str, method: str,
           path: str, body=None, *, before=None, tier: str = "high",
           preview_extra: str = "", files=None, data=None) -> str:
    """Route one mutation through hmc.gated_mutation.

    `args` is the calling tool's FULL args dict (including `confirm`).
    `before` is a callable returning a targeted read of the object being
    changed (volatile fields stripped); the gate re-reads it on confirm and
    rejects the token if the state drifted. `path` is relative to
    /proxy/talk/api and may deliberately start with '/' (a few Talk endpoints
    require the resulting double slash - preserved)."""
    err = _config_error()
    if err:
        return err
    try:
        full = _full_path(path)
    except hmc.GateError as e:
        return e.user_message
    if _dangerous(path) and not ALLOW_DANGEROUS:
        return (f"REFUSED: '{path}' wipes Talk, releases or buys numbers, or "
                "transfers ownership. " + hmc.CHANGES_OFF)

    read_before = before if before is not None else (
        lambda: {"endpoint": f"{method} {full}",
                 "note": "no targeted before-state read for this endpoint"})

    def _render(before_state) -> str:
        lines = [f"Action: {action_desc}",
                 f"Request: {method} {full}",
                 "Current state (targeted read): " + _short_json(before_state)]
        if body is not None:
            lines.append("New body: " +
                         json.dumps(body, indent=1, ensure_ascii=False,
                                    default=str))
        if data is not None:
            lines.append("Form fields: " + json.dumps(data, default=str))
        if files is not None:
            lines.append("File upload: yes")
        if preview_extra:
            lines.append(preview_extra)
        if _dangerous(path):
            lines.append("WARNING: this wipes Talk, releases or buys numbers, "
                         "moves money or transfers ownership. It can't be undone.")
        return "\n".join(lines)

    def _apply() -> str:
        r = _request(method, full, body=body, files=files, data=data)
        r.raise_for_status()
        return f"APPLIED: {action_desc}\nHTTP {r.status_code}\n" + _pretty(r, 4000)

    def _snap_with_before():
        # The settings alone don't hold SIP gateways, users, groups or the
        # emergency address, so the object being changed is saved next to them.
        path = _snapshot_settings()
        try:
            before_state = read_before()
            path.with_suffix(".before.json").write_text(json.dumps(
                {"tool": tool_name, "action": action_desc,
                 "request": f"{method} {full}", "targeted_before": before_state},
                indent=1, ensure_ascii=False, sort_keys=True, default=str),
                encoding="utf-8")
        except Exception:
            pass
        return path

    snap = _snap_with_before if tier in ("high", "critical") else None
    out = hmc.gated_mutation(tool_name, args, read_before, _render, _apply,
                             tier=tier, snapshot=snap,
                             switch=PERMISSION_MODE == "confirm")
    return hmc.redact(out)


def _parse_json(body_json: str, what: str):
    if not body_json or not body_json.strip():
        return None, None
    try:
        return json.loads(body_json), None
    except json.JSONDecodeError as e:
        return None, f"ERROR: {what} is not valid JSON: {e}"


def _pick(d: dict, *names, default=""):
    for n in names:
        v = d.get(n)
        if v not in (None, ""):
            return v
    return default


# ==========================================================================
# Reference / discovery
# ==========================================================================

_CATALOG = """\
UniFi Talk internal API - endpoint catalog (mined from unifi-talk-ui v5.2.5).
Base: /proxy/talk/api/<path>. UNVERSIONED. Verbs: GET/POST/PUT/DELETE (no PATCH).
Bulk deletes are usually POST to a .../delete path with {uuids|ids|sids|dids}.
Paths shown with a leading / are sent verbatim (server expects the double slash).
{id}-style segments are path parameters. Lines: METHOD path - purpose.

[app/info]
GET info - app/controller info (version, region, features)   | GET info/app_owner
GET user/info - calling user   | GET setup_complete | GET install | GET installs
GET ucore/system_info - UniFi OS info | GET updates | GET applications
POST system_log/list - event log, paged filter body | POST system_log/dismiss_ongoing {ids}
POST diagnostics/web_signal {signal,message}
GET diagnostics/setup_discovered_devices - phones/ATAs discovered on LAN

[users/extensions]  (a "user" carries the extension, devices, VM settings)
GET users - list all | POST user - create (full user obj) | PUT user/{unique_id} - update
DELETE user/{id} | POST ext/get_owner {ext} - who owns an extension
GET user/vm_greeting_info/{id} | GET user/vm_greeting_file/{id} (audio)
POST user/vm_greeting/{id} (multipart audio) | DELETE user/vm_greeting/{id}
GET user/teleport_data/{id} | POST user/teleport_invite {id,site_name} | POST user/revoke_teleport_token {id}
PUT user/{id}/phone_design {phone_design_id}

[devices/phones]
GET devices - list Talk phones/ATAs | POST device - adopt {device:{mac,userId,userIdLine2},currentDeviceInfo}
PUT device - update assignment (same shape) | PUT device/settings {mac,settings:{display_name,contact_list,additional_config}}
DELETE device/{id} | DELETE device/forget/{id} | DELETE softphone/{id}
POST device_instant_adopt {devices} | PUT device/upgrade {mac} | PUT device/upgrade/all [..]
PUT device/restart {mac} | PUT device/third_party[/{id}] - 3rd-party SIP device
GET device/24h_call_quality | GET lock/usage - license usage

[numbers/porting/blocking]
GET number/list - owned numbers | GET numbers/search?q - purchasable (DANGER: POST numbers purchases)
POST number/delete {dids} - RELEASES a number (denylisted) | GET number/blocked
PUT number/blocked [..] - block numbers | POST number/delete_blocked {ids} - unblock
number/upgrade|downgrade|cancel_downgrade - plan changes (denylisted)
number_porting/request|request_twilio|escalate|validate_number_list|list|request_count
DELETE number_porting/delete_request/{id}

[call log/recordings/transcription]
GET call_log?<query> - CDR (filters; limit/offset) | GET call_log/csv?<query> - export
GET call_log/user/{id}?<query> | GET call_log/call/{uuid} | GET call_log/flow/{uuid}
GET call_log/countries | DELETE call_log/{uuid} | POST delete_call_logs {uuids}
GET call_log/recording/{uuid} (audio) | DELETE call_log/recording/{uuid} | POST call_log/recording/delete {uuids}
GET call_log/transcription/{uuid} | POST call_log/transcription {uuid} - request one
GET transcript?<q> | GET transcript/{id} | GET transcript/by_call_uuid?call_uuid=&transcript_source=
GET transcript/search?<q> | DELETE transcript/{id}

[voicemail]
GET voicemail/data/{ext} - messages for extension | POST voicemail/recording {path,call_uuid} (audio)
POST /voicemail/{ext}/delete {ext} | POST /voicemail/delete {uuids}  (leading slash!)
GET voicemail/greeting/{id}

[SMS]
POST sms - send message obj (external action!) | GET sms/conversations | GET sms/conversation/{id}
POST sms/list (filter) | POST sms/enable {did} | POST sms/disable {did}
POST sms/mark_conversation_read {id} | POST sms/delete_conversation {ids} | POST sms/delete_message {sids}

[contacts]
GET contacts | POST contacts {contacts} | PUT contact/{id} | POST contact/delete {ids}
GET/POST contact/avatar/{id} (multipart up) | GET contact_list | POST contact_list
PUT contact_list/{id} | DELETE contact_list/{id} | POST contact_list/batch_assign {contactIds,listIds}

[ring groups]
GET group_list | PUT group - create | PUT group/{id} - update | DELETE group/{id}
DELETE group/member/{gid}/{uid} | POST group/{id}/vm_greeting (multipart) | DELETE group/{id}/vm_greeting

[call queues (call_center)]
GET call_center/queue - list | GET call_center/queue/{id} | POST call_center/queue - create
PUT call_center/queue/{id} | DELETE call_center/queue/{id} | PUT call_center/queue/status {queue_ids,enabled}
PUT call_center/queue/{id}/agent {ulp_ids} | PUT call_center/agent/{id}/status
PUT call_center/queue/{id}/audio (multipart) | GET call_center/audio/{id}
POST/PUT/DELETE call_center/schedule/{id} | PUT call_center/schedule/{id}/audio (multipart)

[auto-attendant / IVR = "switchboard"]
GET switchboard - the whole routing tree | POST switchboard/setup - initialize
PUT switchboard/item {id,parent,data,skip_audio_generation} - create/update node
DELETE switchboard/item/{id} | POST switchboard/item_audio (multipart)
PUT /switchboard/time_column {parent_id,items}  (leading slash!)
PUT switchboard/item/{id}/users|groups|contacts|queues [..] - assign targets
PUT switchboard/item/{id}/sa_transfer|ring_flow_transfer|parking_lot_transfer
DELETE switchboard/item/{id}/user/{t} (same for group/contact/queue/sa_transfer/...)
GET switchboard/audio/{id}

[ring flows]  GET ring_flow | PUT ring_flow - create/update | DELETE ring_flow/{id}
[parking lots] GET parking_lots | PUT parking_lot - create/update | POST parking_lots/delete {uuids}

[settings - the real one is setting/config]
GET setting/config - FULL settings object (system, notifications, recording, VM, music...)
PUT setting/system_settings {settings} | PUT setting/default_area_code {area_code}
PUT setting/dialing_country {dialing_country} | PUT setting/fallback_number {number}
PUT setting/notifier_settings {notifications,voicemail_email_transcriptions_enabled}
PUT setting/call_recording {enabled} | PUT setting/cnam_lookup {enabled}
PUT setting/ai_call_transcriptions {enabled} | PUT setting/ai_call_transcriptions_redaction {enabled}
PUT setting/ai_vm_transcriptions {enabled} | PUT setting/voicemail_global_timeout {sec}
GET setting/voicemail_greeting_file | PUT setting/voicemail_greeting (multipart)
GET setting/hold_music | PUT setting/hold_music {title,type} | POST setting/hold_music/upload (multipart)
DELETE setting/hold_music/{id} | PUT setting/ringback {title,type}
GET setting/ringtones | POST setting/ringtones/upload (multipart) | DELETE setting/ringtones/{id}
POST /setting/generate_tts_file {file_name,text,voice_type,voice_language}  (leading slash!)
GET call_recording_rule - recording rules | POST/PUT call_recording_rule[/{id}] (multipart)

[E911 / emergency addresses - safety-critical, change with care]
PUT setting/emergency_address {address} | GET setting/emergency_status
POST emergency_address/autocomplete {input} | GET emergency_address/place_info/{id}
GET emergency_address/list | POST emergency_address/update - create/update
POST emergency_address/delete {sids} | PUT emergency_address/{sid}/meta {address_type}

[third-party SIP gateways/trunks]
GET third_party_sip/gateway_list | PUT third_party_sip/gateway {id,data} - create/update
PUT third_party_sip/gateway/enabled {id,enabled} | POST third_party_sip/gateway/delete {id}

[analytics/dashboard]
GET dashboard/consolidated_info | GET dashboard/most_active_users
GET dashboard/service_health?presetTime=... | GET stats/calls/series?presetTime=...&tz=...

[cross-app]  GET protect/cameras | GET protect/cameras/{id}/snapshot | GET access/doors
GET peer_consoles | GET peer_consoles/{id}/cameras|doors

[storage/misc]
drive/* - UniFi Drive/NAS recording storage | store/{key} GET/PUT/DELETE - kv store
exports/prepare_audio_data + exports/audio_data_archive
debug/pcap/start {durationSeconds} | debug/pcap/status | POST /debug/pcap/stop | debug/pcap/download
phone_designer* - phone wallpaper/themes

[only with changes switched on; can't be undone]
POST reset {should_delete_contacts,...} - WIPES Talk | owner_transfer/* | POST numbers (purchase)
POST number/delete (release DID) | number/upgrade|downgrade | billing/* stripe/* trial/* install/takeover

[realtime] WebSocket at wss://<console>/proxy/talk/ (root, not /api) - pushes
{event,...} frames for live call/device/queue state. Not exposed as a tool.
"""


@mcp.tool()
def talk_endpoint_catalog(section: str = "") -> str:
    """The complete UniFi Talk internal API reference (268 endpoints, mined from
    the Talk web UI). Call this FIRST when unsure which endpoint controls a
    feature or setting. Optional `section` filters to matching [section] blocks,
    e.g. "settings", "voicemail", "sip", "switchboard"."""
    if not section:
        return _CATALOG
    out, keep = [], False
    for line in _CATALOG.splitlines():
        if line.startswith("["):
            keep = section.lower() in line.lower()
        if keep:
            out.append(line)
    return "\n".join(out) if out else f"No section matching '{section}'. Sections:\n" + \
        "\n".join(l for l in _CATALOG.splitlines() if l.startswith("["))


# ==========================================================================
# Generic escape hatches
# ==========================================================================

@mcp.tool()
def talk_api_get(path: str, params: str = "") -> str:
    """Raw GET against the Talk API for anything not covered by a typed tool.
    `path` is relative to /proxy/talk/api, e.g. "setting/config" or
    "call_log/call/<uuid>". `params` is an optional query string like
    "limit=50&page=0" (repeated keys and %-encoding are preserved). Binary
    (audio) responses are saved to disk and the file path returned. See
    talk_endpoint_catalog for all valid paths."""
    # Fold the query onto the path so httpx passes it through verbatim - a dict
    # would drop repeated filter keys (e.g. status=missed&status=answered) and
    # double-encode already-encoded values.
    if params:
        sep = "&" if "?" in path else "?"
        path = f"{path}{sep}{params}"
    return _get(path)


@mcp.tool()
def talk_api_call(method: str, path: str, body_json: str = "", confirm: str = "") -> str:
    """Raw mutating call (POST/PUT/DELETE) against the Talk API for anything not
    covered by a typed tool. `path` is relative to /proxy/talk/api (a leading
    "/" is preserved verbatim for the endpoints that need it). `body_json` is
    the JSON body as a string. High-risk endpoints (reset, number
    release/purchase, billing, ownership) can't be undone. Preview-then-confirm: call WITHOUT
    `confirm` for a preview plus a one-time token; re-call with
    confirm='<token>' to apply."""
    method = method.upper()
    if method not in ("POST", "PUT", "DELETE"):
        return "ERROR: method must be POST, PUT or DELETE (Talk has no PATCH; use talk_api_get for reads)."
    body, perr = _parse_json(body_json, "body_json")
    if perr:
        return perr
    return _gated("talk_api_call",
                  {"method": method, "path": path, "body_json": body_json,
                   "confirm": confirm},
                  f"raw {method} {path}", method, path, body)


@mcp.tool()
def talk_upload(path: str, file_path: str, extra_fields_json: str = "",
                method: str = "POST", confirm: str = "") -> str:
    """Upload a local audio/image file to a multipart Talk endpoint (voicemail
    greetings, hold music, ringtones, IVR audio, queue audio, avatars,
    wallpapers). `path` is relative to /proxy/talk/api, e.g.
    "setting/hold_music/upload" or "user/vm_greeting/<id>". Preview-then-
    confirm: call WITHOUT `confirm` for a preview + token; re-call with
    confirm='<token>' to apply."""
    if not os.path.isfile(file_path):
        return f"ERROR: file not found: {file_path}"
    fields, perr = _parse_json(extra_fields_json, "extra_fields_json")
    if perr:
        return perr
    method = method.upper()
    if method not in ("POST", "PUT"):
        return "ERROR: method must be POST or PUT."
    with open(file_path, "rb") as f:
        content = f.read()
    files = {"file": (os.path.basename(file_path), content)}
    digest = hashlib.sha256(content).hexdigest()

    def before():
        return {"target": path, "file": os.path.basename(file_path),
                "bytes": len(content), "sha256": digest}

    return _gated("talk_upload",
                  {"path": path, "file_path": file_path,
                   "extra_fields_json": extra_fields_json, "method": method,
                   "confirm": confirm},
                  f"upload {os.path.basename(file_path)} ({len(content)} bytes) to {path}",
                  method, path, None, before=before, files=files, data=fields)


# ==========================================================================
# Status / info / analytics (reads)
# ==========================================================================

@mcp.tool()
def talk_info() -> str:
    """Talk app info: version, region, feature flags (custom gateways, call
    recording availability, switchboard), host device. Confirms connectivity."""
    return _get("info")


@mcp.tool()
def talk_dashboard(preset_time: str = "24h") -> str:
    """Talk dashboard: consolidated info, most active users, service health and
    call-volume series for the given window (e.g. 24h, 7d, 30d)."""
    parts = [
        "== consolidated_info ==", _get("dashboard/consolidated_info", limit=15000),
        "== most_active_users ==", _get("dashboard/most_active_users", limit=8000),
        "== service_health ==", _get(f"dashboard/service_health?presetTime={preset_time}", limit=8000),
    ]
    return "\n".join(parts)


@mcp.tool()
def talk_call_quality_24h() -> str:
    """Per-device call quality stats for the last 24 hours."""
    return _get("device/24h_call_quality")


@mcp.tool()
def talk_system_log(filter_json: str = "{}") -> str:
    """Query the Talk system/event log. `filter_json` is the paging/filter body,
    e.g. '{"page":0,"limit":50}'. Read-only despite being a POST."""
    body, perr = _parse_json(filter_json or "{}", "filter_json")
    if perr:
        return perr
    err = _config_error()
    if err:
        return err
    try:
        r = _request("POST", API + "/system_log/list", body=body or {})
        r.raise_for_status()
        return hmc.redact(_pretty(r))
    except Exception as e:
        return _err("system_log/list", e)


# ==========================================================================
# Users / extensions
# ==========================================================================

@mcp.tool()
def talk_list_users(limit: int = 25, offset: int = 0, concise: bool = True) -> str:
    """List Talk users with their extensions and account state. Paginated:
    `limit` (default 25) + `offset` window the list; `concise` (default True)
    returns one line per user - set concise=False for the full JSON of the
    windowed slice."""
    try:
        rows = _rows(_read_json("users"))
    except Exception as e:
        return _err("users", e)
    total = len(rows)
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    window = rows[offset:offset + limit]
    if not concise:
        return hmc.redact(hmc.cap_output(
            f"users total={total} showing offset={offset} limit={limit}\n" +
            json.dumps(window, indent=1, ensure_ascii=False, default=str)))
    lines = [f"users total={total} showing {len(window)} from offset={offset} "
             "(concise=False for full JSON)"]
    for u in window:
        if not isinstance(u, dict):
            lines.append(f"- {u}")
            continue
        name = (f"{_pick(u, 'first_name')} {_pick(u, 'last_name')}").strip() \
            or str(_pick(u, 'name', 'display_name'))
        lines.append(f"- {name} ext={_pick(u, 'extension', 'ext')} "
                     f"id={_pick(u, 'unique_id', 'id')} "
                     f"email={_pick(u, 'email')} "
                     f"status={_pick(u, 'status', 'account_status')}")
    return hmc.redact(hmc.cap_output("\n".join(lines)))


@mcp.tool()
def talk_create_user(user_json: str, confirm: str = "") -> str:
    """Create a Talk user/extension. `user_json` is the full user object
    (first_name, last_name, extension, email...). Preview-then-confirm: call
    WITHOUT `confirm` for a preview + token; re-call with confirm='<token>'."""
    body, perr = _parse_json(user_json, "user_json")
    if perr or body is None:
        return perr or "ERROR: user_json required."
    ext = str(body.get("extension", "")) if isinstance(body, dict) else ""
    email = str(body.get("email", "")).lower() if isinstance(body, dict) else ""

    def before():  # would-collide entries
        return _stable([u for u in _rows(_read_json("users"))
                        if isinstance(u, dict) and (
                            (ext and str(u.get("extension")) == ext) or
                            (email and str(u.get("email", "")).lower() == email))])

    return _gated("talk_create_user",
                  {"user_json": user_json, "confirm": confirm},
                  "create Talk user", "POST", "user", body, before=before)


@mcp.tool()
def talk_update_user(unique_id: str, user_json: str, confirm: str = "") -> str:
    """Update a Talk user (extension, name, voicemail timeout, assignments...).
    `unique_id` from talk_list_users; `user_json` is the fields to set.
    Preview-then-confirm: call WITHOUT `confirm` for a preview + token;
    re-call with confirm='<token>'."""
    body, perr = _parse_json(user_json, "user_json")
    if perr or body is None:
        return perr or "ERROR: user_json required."
    return _gated("talk_update_user",
                  {"unique_id": unique_id, "user_json": user_json,
                   "confirm": confirm},
                  f"update Talk user {unique_id}", "PUT", f"user/{unique_id}",
                  body,
                  before=lambda: _match_rows("users", ("unique_id", "id"), unique_id))


@mcp.tool()
def talk_delete_user(unique_id: str, confirm: str = "") -> str:
    """Delete a Talk user. Their extension and device assignments are removed.
    Check what the user owns before confirming. Preview-then-confirm: call
    WITHOUT `confirm` for a preview + token; re-call with confirm='<token>'."""
    return _gated("talk_delete_user",
                  {"unique_id": unique_id, "confirm": confirm},
                  f"DELETE Talk user {unique_id}", "DELETE", f"user/{unique_id}",
                  None,
                  before=lambda: _match_rows("users", ("unique_id", "id"), unique_id))


# ==========================================================================
# Devices
# ==========================================================================

@mcp.tool()
def talk_list_devices() -> str:
    """List Talk devices (Touch phones, ATAs, third-party SIP devices) with
    model, IP, firmware, assigned user and connection status. Go by the
    connection status: Talk can leave an old last-seen time on a phone that is
    online, so an old one proves nothing."""
    return _get("devices")


@mcp.tool()
def talk_update_device_settings(mac: str, settings_json: str, confirm: str = "") -> str:
    """Update a Talk device's settings: display_name, contact_list,
    additional_config. Preview-then-confirm: call WITHOUT `confirm` for a
    preview + token; re-call with confirm='<token>'."""
    body, perr = _parse_json(settings_json, "settings_json")
    if perr or body is None:
        return perr or "ERROR: settings_json required."
    return _gated("talk_update_device_settings",
                  {"mac": mac, "settings_json": settings_json, "confirm": confirm},
                  f"update settings of device {mac}", "PUT", "device/settings",
                  {"mac": mac, "settings": body},
                  before=lambda: _match_rows("devices", ("mac",), mac))


@mcp.tool()
def talk_assign_device(device_json: str, confirm: str = "") -> str:
    """Assign/reassign a Talk device to a user. Body shape:
    {"device":{"mac":"...","userId":"...","userIdLine2":null},"currentDeviceInfo":{...}}.
    Preview-then-confirm: call WITHOUT `confirm` for a preview + token;
    re-call with confirm='<token>'."""
    body, perr = _parse_json(device_json, "device_json")
    if perr or body is None:
        return perr or "ERROR: device_json required."
    mac = ""
    if isinstance(body, dict) and isinstance(body.get("device"), dict):
        mac = str(body["device"].get("mac") or "")
    before = (lambda: _match_rows("devices", ("mac",), mac)) if mac else None
    return _gated("talk_assign_device",
                  {"device_json": device_json, "confirm": confirm},
                  "assign Talk device", "PUT", "device", body, before=before)


@mcp.tool()
def talk_restart_device(mac: str, confirm: str = "") -> str:
    """Restart a Talk phone/device (briefly drops any active call on it).
    Preview-then-confirm: call WITHOUT `confirm` for a preview + token;
    re-call with confirm='<token>'."""
    return _gated("talk_restart_device",
                  {"mac": mac, "confirm": confirm},
                  f"restart device {mac}", "PUT", "device/restart",
                  {"mac": mac},
                  before=lambda: _match_rows("devices", ("mac",), mac))


@mcp.tool()
def talk_upgrade_device(mac: str = "", confirm: str = "") -> str:
    """Firmware-upgrade one Talk device (give its MAC) or ALL devices (leave mac
    empty). Devices reboot during upgrade. Preview-then-confirm: call WITHOUT
    `confirm` for a preview + token; re-call with confirm='<token>'."""
    args = {"mac": mac, "confirm": confirm}
    if mac:
        return _gated("talk_upgrade_device", args,
                      f"upgrade device {mac}", "PUT", "device/upgrade",
                      {"mac": mac},
                      before=lambda: _match_rows("devices", ("mac",), mac))
    return _gated("talk_upgrade_device", args,
                  "upgrade ALL Talk devices", "PUT", "device/upgrade/all", [],
                  before=lambda: _stable(_rows(_read_json("devices"))))


# ==========================================================================
# Numbers / blocked numbers
# ==========================================================================

@mcp.tool()
def talk_list_numbers() -> str:
    """List the phone numbers (DIDs) owned by this Talk install and their assignments."""
    return _get("number/list")


@mcp.tool()
def talk_list_blocked_numbers() -> str:
    """List blocked caller numbers."""
    return _get("number/blocked")


@mcp.tool()
def talk_block_numbers(numbers_json: str, confirm: str = "") -> str:
    """Block caller numbers. `numbers_json` is the array the UI sends, e.g.
    '[{"number":"<number with country code>","name":"Spam"}]'. Preview-then-confirm: call
    WITHOUT `confirm` for a preview + token; re-call with confirm='<token>'."""
    body, perr = _parse_json(numbers_json, "numbers_json")
    if perr or body is None:
        return perr or "ERROR: numbers_json required."
    nums = {str(n.get("number")) for n in body if isinstance(n, dict)} \
        if isinstance(body, list) else set()

    def before():  # already-blocked entries that would collide
        return _stable([r for r in _rows(_read_json("number/blocked"))
                        if isinstance(r, dict) and str(r.get("number")) in nums])

    return _gated("talk_block_numbers",
                  {"numbers_json": numbers_json, "confirm": confirm},
                  "block numbers", "PUT", "number/blocked", body,
                  before=before, tier="high")


@mcp.tool()
def talk_unblock_numbers(ids_json: str, confirm: str = "") -> str:
    """Unblock caller numbers by id. `ids_json` e.g. '[1,2]'. Preview-then-
    confirm: call WITHOUT `confirm` for a preview + token; re-call with
    confirm='<token>'."""
    ids, perr = _parse_json(ids_json, "ids_json")
    if perr or ids is None:
        return perr or "ERROR: ids_json required."
    idset = {str(i) for i in ids} if isinstance(ids, list) else set()

    def before():
        return _stable([r for r in _rows(_read_json("number/blocked"))
                        if isinstance(r, dict) and str(r.get("id")) in idset])

    return _gated("talk_unblock_numbers",
                  {"ids_json": ids_json, "confirm": confirm},
                  "unblock numbers", "POST", "number/delete_blocked",
                  {"ids": ids}, before=before, tier="high")


# ==========================================================================
# Call log / recordings / transcripts
# ==========================================================================

@mcp.tool()
def talk_call_log(query: str = "", user_id: str = "", limit: int = 25,
                  offset: int = 0, concise: bool = True) -> str:
    """Call history (CDR), paginated and concise by default. `limit` (default
    25, max 200) and `offset` (records to skip, newest-first) window the
    result; the API's own limit/page params are sent but not trusted (Talk
    ignores them), so the window is enforced client-side. `query`
    adds extra UI filters (e.g. "status=missed"). Give `user_id` to scope to
    one user. concise=True returns one line per call; concise=False returns
    the windowed rows as JSON."""
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    fetch = min(offset + limit, 500)
    q = f"limit={fetch}&page=0"
    if query:
        extra = [p for p in query.split("&")
                 if p and not p.startswith(("limit=", "page="))]
        if extra:
            q += "&" + "&".join(extra)
    path = f"call_log/user/{user_id}?{q}" if user_id else f"call_log?{q}"
    try:
        rows = _rows(_read_json(path))[offset:offset + limit]
    except Exception as e:
        return _err("call_log", e)
    if not rows:
        return f"No call-log entries (limit={limit} offset={offset} query='{query}')."
    if not concise:
        return hmc.redact(hmc.cap_output(
            f"call_log rows={len(rows)} offset={offset} limit={limit}\n" +
            json.dumps(rows, indent=1, ensure_ascii=False, default=str)))
    lines = [f"call_log rows={len(rows)} offset={offset} limit={limit} "
             "(concise=False for full JSON)"]
    for c in rows:
        if not isinstance(c, dict):
            lines.append(f"- {c}")
            continue
        when = _pick(c, "created_at", "createdAt", "start_time", "startTime",
                     "time", "date")
        frm = _pick(c, "from", "src", "caller", "from_number")
        to = _pick(c, "to", "dst", "callee", "to_number")
        status = _pick(c, "status", "disposition", "result")
        dur = _pick(c, "duration", "talk_duration", default="")
        uuid = _pick(c, "uuid", "id", "call_uuid")
        lines.append(f"- {when} {frm} -> {to} status={status} dur={dur} uuid={uuid}")
    return hmc.redact(hmc.cap_output("\n".join(lines)))


@mcp.tool()
def talk_get_call(call_uuid: str) -> str:
    """Full detail + routing flow trace for one call (from talk_call_log uuids)."""
    return ("== call ==\n" + _get(f"call_log/call/{call_uuid}") +
            "\n== flow ==\n" + _get(f"call_log/flow/{call_uuid}", limit=20000))


@mcp.tool()
def talk_get_recording(call_uuid: str) -> str:
    """Download the recording of a call to disk and return the file path."""
    return _get(f"call_log/recording/{call_uuid}")


@mcp.tool()
def talk_get_transcription(call_uuid: str) -> str:
    """Get the AI transcription of a call (if transcription is enabled)."""
    return _get(f"call_log/transcription/{call_uuid}")


@mcp.tool()
def talk_search_transcripts(query: str = "") -> str:
    """Search stored AI call transcripts. `query` is the query string, e.g.
    "q=delivery&limit=20" (empty lists recent)."""
    return _get(f"transcript/search?{query}" if query else "transcript?limit=20")


@mcp.tool()
def talk_delete_call_logs(uuids_json: str, confirm: str = "") -> str:
    """Bulk-delete call-log entries. `uuids_json` e.g. '["uuid1","uuid2"]'.
    Irreversible. Preview-then-confirm: call WITHOUT `confirm` for a preview +
    token; re-call with confirm='<token>'."""
    uuids, perr = _parse_json(uuids_json, "uuids_json")
    if perr or uuids is None:
        return perr or "ERROR: uuids_json required."
    return _gated("talk_delete_call_logs",
                  {"uuids_json": uuids_json, "confirm": confirm},
                  f"DELETE {len(uuids)} call log entries", "POST",
                  "delete_call_logs", {"uuids": uuids},
                  before=lambda: {"deleting_uuids": uuids, "count": len(uuids)})


# ==========================================================================
# Voicemail
# ==========================================================================

@mcp.tool()
def talk_voicemails(extension: str) -> str:
    """List voicemail messages for an extension (see talk_list_users for extensions)."""
    return _get(f"voicemail/data/{extension}")


@mcp.tool()
def talk_get_voicemail_audio(path: str, call_uuid: str) -> str:
    """Download a voicemail recording to disk. `path` and `call_uuid` come from
    the talk_voicemails listing."""
    err = _config_error()
    if err:
        return err
    try:
        r = _request("POST", API + "/voicemail/recording",
                     body={"path": path, "call_uuid": call_uuid})
        r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        if not any(t in ctype for t in ("json", "text")) and r.content:
            safe = re.sub(r"[^A-Za-z0-9._-]", "_", call_uuid)[:18]
            out = _save_media(f"voicemail_{safe}.mp3", r.content)
            return f"Saved voicemail audio to: {out}"
        return hmc.redact(_pretty(r))
    except Exception as e:
        return _err("voicemail/recording", e)


@mcp.tool()
def talk_delete_voicemails(uuids_json: str, confirm: str = "") -> str:
    """Bulk-delete voicemails by uuid. Irreversible. Preview-then-confirm: call
    WITHOUT `confirm` for a preview + token; re-call with confirm='<token>'."""
    uuids, perr = _parse_json(uuids_json, "uuids_json")
    if perr or uuids is None:
        return perr or "ERROR: uuids_json required."
    return _gated("talk_delete_voicemails",
                  {"uuids_json": uuids_json, "confirm": confirm},
                  f"DELETE {len(uuids)} voicemails", "POST",
                  "/voicemail/delete", {"uuids": uuids},
                  before=lambda: {"deleting_uuids": uuids, "count": len(uuids)})


# ==========================================================================
# SMS
# ==========================================================================

@mcp.tool()
def talk_sms_conversations() -> str:
    """List SMS conversations."""
    return _get("sms/conversations")


@mcp.tool()
def talk_sms_conversation(conversation_id: str) -> str:
    """Read one SMS conversation's messages."""
    return _get(f"sms/conversation/{conversation_id}")


@mcp.tool()
def talk_send_sms(message_json: str, confirm: str = "") -> str:
    """Send an SMS from a Talk number. OUTWARD-FACING: this messages a real
    person, in the user's name, so send only what the user asked for. `message_json` is the message object the UI sends
    (from/to/body). Preview-then-confirm: call WITHOUT `confirm` for a preview
    + token; re-call with confirm='<token>'."""
    body, perr = _parse_json(message_json, "message_json")
    if perr or body is None:
        return perr or "ERROR: message_json required."
    return _gated("talk_send_sms",
                  {"message_json": message_json, "confirm": confirm},
                  "SEND SMS (external message!)", "POST", "sms", body,
                  before=lambda: {"outward_facing": True, "message": body},
                  preview_extra=("OUTWARD-FACING: this sends a real SMS to a "
                                 "real person. Check the exact text and "
                                 "recipient before confirming."))


# ==========================================================================
# Contacts
# ==========================================================================

@mcp.tool()
def talk_list_contacts() -> str:
    """List Talk shared contacts and their phone numbers."""
    return ("== contacts ==\n" + _get("contacts") +
            "\n== contact_lists ==\n" + _get("contact_list", limit=8000))


@mcp.tool()
def talk_create_contacts(contacts_json: str, confirm: str = "") -> str:
    """Create contacts. `contacts_json` is an array of contact objects
    (first_name, last_name, phone_numbers, organization...). Preview-then-
    confirm: call WITHOUT `confirm` for a preview + token; re-call with
    confirm='<token>'."""
    body, perr = _parse_json(contacts_json, "contacts_json")
    if perr or body is None:
        return perr or "ERROR: contacts_json required."
    names = set()
    if isinstance(body, list):
        for c in body:
            if isinstance(c, dict):
                names.add((str(c.get("first_name", "")).lower(),
                           str(c.get("last_name", "")).lower()))

    def before():  # would-collide contacts by name
        return _stable([r for r in _rows(_read_json("contacts"))
                        if isinstance(r, dict) and
                        (str(r.get("first_name", "")).lower(),
                         str(r.get("last_name", "")).lower()) in names])

    return _gated("talk_create_contacts",
                  {"contacts_json": contacts_json, "confirm": confirm},
                  "create contacts", "POST", "contacts", {"contacts": body},
                  before=before)


@mcp.tool()
def talk_update_contact(contact_id: str, contact_json: str, confirm: str = "") -> str:
    """Update a contact by id. Preview-then-confirm: call WITHOUT `confirm` for
    a preview + token; re-call with confirm='<token>'."""
    body, perr = _parse_json(contact_json, "contact_json")
    if perr or body is None:
        return perr or "ERROR: contact_json required."
    return _gated("talk_update_contact",
                  {"contact_id": contact_id, "contact_json": contact_json,
                   "confirm": confirm},
                  f"update contact {contact_id}", "PUT", f"contact/{contact_id}",
                  body,
                  before=lambda: _match_rows("contacts", ("id", "unique_id"), contact_id))


@mcp.tool()
def talk_delete_contacts(ids_json: str, confirm: str = "") -> str:
    """Delete contacts by id array. Preview-then-confirm: call WITHOUT `confirm`
    for a preview + token; re-call with confirm='<token>'."""
    ids, perr = _parse_json(ids_json, "ids_json")
    if perr or ids is None:
        return perr or "ERROR: ids_json required."
    idset = {str(i) for i in ids} if isinstance(ids, list) else set()

    def before():
        return _stable([r for r in _rows(_read_json("contacts"))
                        if isinstance(r, dict) and
                        (str(r.get("id")) in idset or
                         str(r.get("unique_id")) in idset)])

    return _gated("talk_delete_contacts",
                  {"ids_json": ids_json, "confirm": confirm},
                  f"DELETE {len(ids)} contacts", "POST", "contact/delete",
                  {"ids": ids}, before=before)


# ==========================================================================
# Ring groups / queues / IVR / ring flows / parking
# ==========================================================================

@mcp.tool()
def talk_list_groups() -> str:
    """List ring groups (members, ring strategy)."""
    return _get("group_list")


@mcp.tool()
def talk_upsert_group(group_json: str, group_id: str = "", confirm: str = "") -> str:
    """Create a ring group (leave group_id empty) or update one (give its id).
    `group_json` is the group object (name, members, strategy). Preview-then-
    confirm: call WITHOUT `confirm` for a preview + token; re-call with
    confirm='<token>'."""
    body, perr = _parse_json(group_json, "group_json")
    if perr or body is None:
        return perr or "ERROR: group_json required."
    path = f"group/{group_id}" if group_id else "group"
    verb = "update" if group_id else "create"
    if group_id:
        before = lambda: _match_rows("group_list", ("id", "unique_id"), group_id)
    else:
        name = str(body.get("name", "")).lower() if isinstance(body, dict) else ""
        before = lambda: _stable([g for g in _rows(_read_json("group_list"))
                                  if isinstance(g, dict) and
                                  str(g.get("name", "")).lower() == name])
    return _gated("talk_upsert_group",
                  {"group_json": group_json, "group_id": group_id,
                   "confirm": confirm},
                  f"{verb} ring group", "PUT", path, body, before=before)


@mcp.tool()
def talk_delete_group(group_id: str, confirm: str = "") -> str:
    """Delete a ring group. Check the switchboard/IVR for references first.
    Preview-then-confirm: call WITHOUT `confirm` for a preview + token;
    re-call with confirm='<token>'."""
    return _gated("talk_delete_group",
                  {"group_id": group_id, "confirm": confirm},
                  f"DELETE ring group {group_id}", "DELETE", f"group/{group_id}",
                  None,
                  before=lambda: _match_rows("group_list", ("id", "unique_id"), group_id))


@mcp.tool()
def talk_list_queues() -> str:
    """List call-center queues (agents, schedules, status)."""
    return _get("call_center/queue")


@mcp.tool()
def talk_upsert_queue(queue_json: str, queue_id: str = "", confirm: str = "") -> str:
    """Create a call queue (leave queue_id empty -> POST) or update one (give id
    -> PUT). Preview-then-confirm: call WITHOUT `confirm` for a preview +
    token; re-call with confirm='<token>'."""
    body, perr = _parse_json(queue_json, "queue_json")
    if perr or body is None:
        return perr or "ERROR: queue_json required."
    args = {"queue_json": queue_json, "queue_id": queue_id, "confirm": confirm}
    if queue_id:
        return _gated("talk_upsert_queue", args,
                      f"update queue {queue_id}", "PUT",
                      f"call_center/queue/{queue_id}", body,
                      before=lambda: _match_rows("call_center/queue",
                                                 ("id", "unique_id"), queue_id))
    name = str(body.get("name", "")).lower() if isinstance(body, dict) else ""
    return _gated("talk_upsert_queue", args,
                  "create queue", "POST", "call_center/queue", body,
                  before=lambda: _stable([q for q in _rows(_read_json("call_center/queue"))
                                          if isinstance(q, dict) and
                                          str(q.get("name", "")).lower() == name]))


@mcp.tool()
def talk_set_queue_agents(queue_id: str, ulp_ids_json: str, confirm: str = "") -> str:
    """Set the agent list of a queue. `ulp_ids_json` e.g. '["id1","id2"]'.
    Preview-then-confirm: call WITHOUT `confirm` for a preview + token;
    re-call with confirm='<token>'."""
    ids, perr = _parse_json(ulp_ids_json, "ulp_ids_json")
    if perr or ids is None:
        return perr or "ERROR: ulp_ids_json required."
    return _gated("talk_set_queue_agents",
                  {"queue_id": queue_id, "ulp_ids_json": ulp_ids_json,
                   "confirm": confirm},
                  f"set agents on queue {queue_id}", "PUT",
                  f"call_center/queue/{queue_id}/agent", {"ulp_ids": ids},
                  before=lambda: _match_rows("call_center/queue",
                                             ("id", "unique_id"), queue_id))


@mcp.tool()
def talk_get_switchboard() -> str:
    """Get the full auto-attendant / IVR routing tree ("switchboard"): menus,
    keypress routing, time-based rules, transfer targets."""
    return _get("switchboard", limit=40000)


@mcp.tool()
def talk_upsert_switchboard_item(item_json: str, confirm: str = "") -> str:
    """Create/update an IVR node. `item_json` shape:
    {"id":..., "parent":..., "data":{...}, "skip_audio_generation":bool}
    (omit id to create). IVR edits affect live call routing. Preview-then-
    confirm: call WITHOUT `confirm` for a preview + token; re-call with
    confirm='<token>'."""
    body, perr = _parse_json(item_json, "item_json")
    if perr or body is None:
        return perr or "ERROR: item_json required."
    item_id = body.get("id") if isinstance(body, dict) else None
    if item_id is not None:
        before = lambda: _find_in_tree(_read_json("switchboard"), "id", item_id)
    else:
        before = lambda: _stable(_read_json("switchboard"))
    return _gated("talk_upsert_switchboard_item",
                  {"item_json": item_json, "confirm": confirm},
                  "upsert IVR/switchboard node", "PUT", "switchboard/item",
                  body, before=before)


@mcp.tool()
def talk_delete_switchboard_item(item_id: str, confirm: str = "") -> str:
    """Delete an IVR node (and its subtree routing). Preview-then-confirm: call
    WITHOUT `confirm` for a preview + token; re-call with confirm='<token>'."""
    return _gated("talk_delete_switchboard_item",
                  {"item_id": item_id, "confirm": confirm},
                  f"DELETE IVR node {item_id}", "DELETE",
                  f"switchboard/item/{item_id}", None,
                  before=lambda: _find_in_tree(_read_json("switchboard"), "id", item_id))


@mcp.tool()
def talk_assign_switchboard_targets(item_id: str, target_type: str,
                                    targets_json: str, confirm: str = "") -> str:
    """Assign routing targets to an IVR node. `target_type` is one of:
    users, groups, contacts, queues. `targets_json` is the id array.
    Preview-then-confirm: call WITHOUT `confirm` for a preview + token;
    re-call with confirm='<token>'."""
    if target_type not in ("users", "groups", "contacts", "queues"):
        return "ERROR: target_type must be users|groups|contacts|queues."
    ids, perr = _parse_json(targets_json, "targets_json")
    if perr or ids is None:
        return perr or "ERROR: targets_json required."
    return _gated("talk_assign_switchboard_targets",
                  {"item_id": item_id, "target_type": target_type,
                   "targets_json": targets_json, "confirm": confirm},
                  f"assign {target_type} on IVR node {item_id}", "PUT",
                  f"switchboard/item/{item_id}/{target_type}", ids,
                  before=lambda: _find_in_tree(_read_json("switchboard"), "id", item_id))


@mcp.tool()
def talk_list_ring_flows() -> str:
    """List ring flows (multi-step ring sequences usable as routing targets)."""
    return _get("ring_flow")


@mcp.tool()
def talk_list_parking_lots() -> str:
    """List call parking lots."""
    return _get("parking_lots")


# ==========================================================================
# Settings / E911 / SIP gateways
# ==========================================================================

@mcp.tool()
def talk_get_settings() -> str:
    """The FULL Talk settings object (setting/config): system settings, area
    code, dialing country, fallback number, notifications, call recording,
    CNAM, AI transcription, voicemail, hold music, ringback. This is the
    endpoint behind the whole Settings UI - read it before changing anything."""
    return _get("setting/config", limit=40000)


@mcp.tool()
def talk_update_setting(setting_path: str, value_json: str, confirm: str = "") -> str:
    """Update one Talk setting. `setting_path` is the path under setting/, e.g.
    "system_settings", "call_recording", "default_area_code", "fallback_number",
    "notifier_settings", "voicemail_global_timeout", "hold_music", "ringback",
    "ai_call_transcriptions", "cnam_lookup", "dialing_country",
    "emergency_address" (E911 - safety-critical!). `value_json` is the body,
    e.g. '{"enabled":true}'. See talk_endpoint_catalog("settings") for bodies.
    Preview-then-confirm: call WITHOUT `confirm` for a preview + token;
    re-call with confirm='<token>'."""
    body, perr = _parse_json(value_json, "value_json")
    if perr or body is None:
        return perr or "ERROR: value_json required."
    sp = setting_path.lower()
    is_emergency = "emergency" in sp or "e911" in sp
    extra = ""
    if is_emergency:
        extra = ("E911/emergency setting - a wrong address misroutes emergency "
                 "calls. Double-check before confirming.")

    def before():  # current settings subtree
        cfg = _read_json("setting/config")
        sub = cfg.get(setting_path) if isinstance(cfg, dict) else None
        if sub is None and isinstance(cfg, dict):
            return {"setting_path": setting_path,
                    "config": _stable(cfg)}  # not a top-level key: bind whole config
        return {"setting_path": setting_path, "current": _stable(sub)}

    return _gated("talk_update_setting",
                  {"setting_path": setting_path, "value_json": value_json,
                   "confirm": confirm},
                  f"update setting/{setting_path}", "PUT",
                  f"setting/{setting_path}", body, before=before,
                  tier="critical" if is_emergency else "high",
                  preview_extra=extra)


@mcp.tool()
def talk_emergency_info() -> str:
    """Emergency (E911) registration status and the configured emergency addresses."""
    return ("== status ==\n" + _get("setting/emergency_status") +
            "\n== addresses ==\n" + _get("emergency_address/list", limit=10000))


@mcp.tool()
def talk_list_sip_gateways() -> str:
    """List third-party SIP gateways/trunks (custom gateways) with their
    registration state and config.
    (SIP passwords in the output are redacted.)"""
    return _get("third_party_sip/gateway_list", limit=40000)


def _gateway_rows(gateway_id):
    return _match_rows("third_party_sip/gateway_list", ("id",), gateway_id)


@mcp.tool()
def talk_upsert_sip_gateway(gateway_json: str, confirm: str = "") -> str:
    """Create or update a third-party SIP gateway/trunk. `gateway_json` shape:
    {"id":..., "data":{...}} (omit id to create; the id is an INTEGER). Read talk_list_sip_gateways first and change only the fields you
    mean to. CRITICAL: a wrong gateway config drops ALL inbound/outbound
    calling (incl. E911 dialing). Preview-then-confirm: call WITHOUT `confirm`
    for a preview + token; re-call with confirm='<token>'."""
    body, perr = _parse_json(gateway_json, "gateway_json")
    if perr or body is None:
        return perr or "ERROR: gateway_json required."
    gid = body.get("id") if isinstance(body, dict) else None
    if gid is not None:
        before = lambda: _gateway_rows(gid)
    else:
        before = lambda: _stable(_rows(_read_json("third_party_sip/gateway_list")))
    return _gated("talk_upsert_sip_gateway",
                  {"gateway_json": gateway_json, "confirm": confirm},
                  "upsert third-party SIP gateway", "PUT",
                  "third_party_sip/gateway", body, before=before,
                  tier="critical",
                  preview_extra=("CRITICAL: SIP trunk config - errors break all "
                                 "calling. Verify against talk_list_sip_gateways."))


@mcp.tool()
def talk_enable_sip_gateway(gateway_id: int, enabled: bool, confirm: str = "") -> str:
    """Enable or disable a third-party SIP gateway. `gateway_id` is the INTEGER
    id from talk_list_sip_gateways. Disabling
    stops all calls through the trunk. Preview-then-confirm: call WITHOUT
    `confirm` for a preview + token; re-call with confirm='<token>'."""
    gateway_id = int(gateway_id)
    return _gated("talk_enable_sip_gateway",
                  {"gateway_id": gateway_id, "enabled": enabled,
                   "confirm": confirm},
                  f"{'enable' if enabled else 'DISABLE'} SIP gateway {gateway_id}",
                  "PUT", "third_party_sip/gateway/enabled",
                  {"id": gateway_id, "enabled": enabled},
                  before=lambda: _gateway_rows(gateway_id),
                  tier="critical")


@mcp.tool()
def talk_recording_rules() -> str:
    """List call-recording rules."""
    return _get("call_recording_rule")


option_map.attach(mcp, "unifi-talk")  # find_option and refresh_map; how the map is read: map_source.py

if __name__ == "__main__":
    mcp.run()
