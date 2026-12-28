"""Home Assistant connector, over its REST and WebSocket API with a long-lived access token.

Start it through connectors/common/launch.py, which fills in the environment:
  HOMEASSISTANT_HOST, HOMEASSISTANT_PORT, HOMEASSISTANT_TOKEN
  HOMEASSISTANT_USE_HTTPS, HOMEASSISTANT_VERIFY_SSL
  HOMEASSISTANT_ALLOW_WRITE   the change switch, from AGENT_MAY_CHANGE

Few tools, details on request: ha_status, ha_list, ha_read, ha_form (opens a settings form, reads its fields and
cancels it), ha_call_service and ha_change. The last two change things: a preview with a one-time token first, the
change only with that token.

A token that Home Assistant refuses once is never sent again: Home Assistant can ban an address after wrong sign-ins.
"""
import json
import os
import re
import ssl
import sys
import threading
from pathlib import Path

import httpx
from mcp.server.fastmcp import FastMCP
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect as ws_connect

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import home_mcp_common as hmc  # noqa: E402
import option_map  # noqa: E402

HOST = os.environ.get("HOMEASSISTANT_HOST", "").strip()
PORT = os.environ.get("HOMEASSISTANT_PORT", "").strip() or "8123"
TOKEN = os.environ.get("HOMEASSISTANT_TOKEN", "").strip()
USE_HTTPS = os.environ.get("HOMEASSISTANT_USE_HTTPS", "").strip().lower() in ("yes", "true", "1", "on")
VERIFY_SSL = os.environ.get("HOMEASSISTANT_VERIFY_SSL", "").strip().lower() not in ("no", "false", "0", "off")
URL = "%s://%s:%s" % ("https" if USE_HTTPS else "http", HOST, PORT)
TIMEOUT = 20.0
WRITE_SWITCH = "HOMEASSISTANT_ALLOW_WRITE"
_LATCH = hmc.FailClosedLatch("home-assistant")
_lock = threading.Lock()

INSTRUCTIONS = """Home Assistant, the smart home. Not sure where an option is: find_option first; refresh_map reads Home Assistant again.
Reads are free: ha_status, ha_list, ha_read, ha_form (opens a settings form to see its fields, then cancels it).
ha_call_service and ha_change change the house: call without confirm for a preview and a one-time token, check that the
preview is what was asked for, then the same call with confirm='<token>'. confirm=true is always refused. While changes
are switched off, you get the preview only. Setup is step by step: after each step look again with ha_form."""

mcp = FastMCP("home-assistant", instructions=INSTRUCTIONS)


class HAError(Exception):
    """A message that the user can act on."""


class HARefused(HAError):
    """The token was refused."""


def _ready():
    if not HOST or not TOKEN:
        raise HAError("NOT CONFIGURED: run setup/connectors.py configure home-assistant, then restart Claude Code.")
    try:
        _LATCH.check()
    except hmc.GateError as e:
        raise HARefused(e.user_message)


def _refused(where):
    _LATCH.record_rejection("token refused by %s" % where)
    raise HARefused("ERROR: Home Assistant refused the token. It isn't sent again, because Home Assistant can ban an "
                    "address after wrong sign-ins. Make a new token (your profile > Security > Long-lived access tokens), "
                    "give it with %s, and clear the lock with %s." % (hmc.configure_line("home-assistant"), hmc.unlock_line("home-assistant")))


def rest(path, method="GET", body=None):
    """One REST call. Raises HAError with the HTTP status in it."""
    _ready()
    try:
        r = httpx.request(method, URL + path, json=body, timeout=TIMEOUT, verify=VERIFY_SSL, trust_env=False,
                          headers={"Authorization": "Bearer " + TOKEN})
    except httpx.HTTPError as e:
        raise HAError("ERROR: Home Assistant did not answer (%s). Is it on, and is the address right?" % type(e).__name__)
    if r.status_code == 401:
        _refused("the REST API")
    if r.status_code >= 400:
        raise HAError("ERROR: HTTP %s for %s: %s" % (r.status_code, path, hmc.redact(r.text[:200])))
    return r.json() if "json" in r.headers.get("content-type", "") else r.text


def ws_many(calls):
    """Several WebSocket commands over one connection. Each answer is (True, result) or (False, error)."""
    _ready()
    out, more = [], {}
    if USE_HTTPS and not VERIFY_SSL:
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        more["ssl"] = context
    with _lock:
        try:
            with ws_connect(URL.replace("http", "ws", 1) + "/api/websocket", max_size=2 ** 26, open_timeout=TIMEOUT,
                            proxy=None, **more) as ws:
                ws.recv(TIMEOUT)
                ws.send(json.dumps({"type": "auth", "access_token": TOKEN}))
                answer = json.loads(ws.recv(TIMEOUT)).get("type")
                if answer == "auth_invalid":
                    _refused("the WebSocket API")
                if answer != "auth_ok":
                    raise HAError("ERROR: the WebSocket API gave no sign-in answer.")
                for i, call in enumerate(calls):
                    ws.send(json.dumps({**call, "id": i + 1}))
                    while True:
                        m = json.loads(ws.recv(60))
                        if m.get("id") == i + 1 and m.get("type") == "result":
                            break
                    out.append((bool(m.get("success")), m.get("result") if m.get("success") else m.get("error")))
        except (OSError, TimeoutError, ValueError, WebSocketException) as e:
            raise HAError("ERROR: Home Assistant did not answer (%s)." % type(e).__name__)
    return out


def ws(command, **more):
    ok, answer = ws_many([{**more, "type": command}])[0]
    if not ok:
        raise HAError("ERROR: %s: %s" % ((answer or {}).get("code"), (answer or {}).get("message")))
    return answer


LISTS = {"entities": "config/entity_registry/list", "devices": "config/device_registry/list",
         "areas": "config/area_registry/list", "integrations": "config_entries/get", "dashboards": "lovelace/dashboards/list",
         "people": "person/list", "users": "config/auth/list", "services": "get_services", "issues": "repairs/list_issues",
         "logs": "system_log/list"}
KEEP = {"entities": ("entity_id", "name", "original_name", "platform", "area_id", "disabled_by", "hidden_by"),
        "devices": ("id", "name_by_user", "name", "manufacturer", "model", "area_id", "disabled_by"),
        "integrations": ("entry_id", "domain", "title", "state", "reason", "supports_options", "supports_reconfigure"),
        "users": ("id", "name", "is_owner", "is_active", "group_ids")}
# The WebSocket commands that only read
READ_WS = re.compile(r"(?:^|/)(?:list|get|info|status|current_user|list_\w+|get_\w+|\w+_info)$|^(?:network|analytics|get_\w+)$")
# Users, sign-ins, restores and the supervisor are for the user in the web page
OWNERS = re.compile(r"auth|token|password|backup/(restore|delete)|/restore|hassio", re.I)
# Whoever knows such an address can use it without a sign-in
WAY_IN = re.compile(r'("(?:webhook_id|cloudhook_url|webhook_url)"\s*:\s*")[^"]+(")')


def _mask(text):
    return WAY_IN.sub(r"\1***\2", hmc.redact(text))


def _guard(call):
    try:
        return hmc.cap_output(_mask(call()), 14000)
    except HAError as e:
        return hmc.redact(str(e))


def _text(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _fields_of(data):
    """The extra fields of a command, or HAError."""
    try:
        out = json.loads(data) if data.strip() else {}
    except ValueError:
        out = None
    if not isinstance(out, dict) or {"type", "id"} & set(out):
        raise HAError('ERROR: data must be a JSON object, without "type" and "id".')
    return out


@mcp.tool()
def ha_status() -> str:
    """Home Assistant: version, state, integrations that fail, open repairs."""
    def read():
        c = rest("/api/config")
        entries, issues = [a for _, a in ws_many([{"type": "config_entries/get"}, {"type": "repairs/list_issues"}])]
        bad = ["%s (%s: %s)" % (e["domain"], e["state"], e.get("reason") or "no reason given") for e in entries or [] if e["state"] != "loaded"]
        return "Home Assistant %s, %s. %d integrations, not loaded: %s. Open repairs: %d." % (
            c.get("version"), c.get("state"), len(entries or []), ", ".join(bad) or "none", len((issues or {}).get("issues", [])))
    return _guard(read)


@mcp.tool()
def ha_list(what: str, search: str = "") -> str:
    """List entities, devices, areas, integrations, dashboards, people, users, services, issues or logs. `search` keeps
    only what contains that text."""
    def read():
        if what not in LISTS:
            return "ERROR: what must be one of: " + ", ".join(LISTS)
        data = ws(LISTS[what])
        if what == "services":
            data = [{"service": d + "." + s, "fields": list((v.get("fields") or {}))} for d, all_ in data.items() for s, v in all_.items()]
        elif isinstance(data, dict):
            data = next((v for v in data.values() if isinstance(v, list)), [data])
        rows = [{k: r.get(k) for k in KEEP[what] if r.get(k) not in (None, "")} if what in KEEP else r for r in data]
        rows = [_text(r) for r in rows if search.lower() in _text(r).lower()]
        return "%d %s\n%s" % (len(rows), what, "\n".join(rows))
    return _guard(read)


@mcp.tool()
def ha_read(call: str, data: str = "") -> str:
    """Read anything else. `call` is a REST path (/api/states/light.x) or a WebSocket command that only reads
    (backup/info, network, config/entity_registry/get). `data`: JSON with more fields for a WebSocket command."""
    def read():
        if call.startswith("/api/"):
            if hmc.climbs(call):
                return "REFUSED: the path must hold no .."
            return _text(rest(call))
        if not READ_WS.search(call):
            return "REFUSED: %s is not a command that only reads. Use ha_change." % call
        return _text(ws(call, **_fields_of(data)))
    return _guard(read)


def walk_form(kind, handler, steps=(), context=None):
    """Open a settings form, press through its menus only, read what it shows, and cancel it. Never fills in a form.
    kind: 'options' (handler = entry_id) or 'helper' (handler = domain). Returns the last step."""
    base = "/api/config/config_entries/" + ("options/flow" if kind == "options" else "flow")
    step = rest(base, "POST", {"handler": handler, **(context or {})})
    flow = step.get("flow_id")
    try:
        for choice in steps:
            if step.get("type") != "menu":
                raise HAError("ERROR: the form is not at a menu, so %r can't be chosen" % choice)
            step = rest(base + "/" + flow, "POST", {"next_step_id": choice})
        return step
    finally:
        if flow:
            try:
                rest(base + "/" + flow, "DELETE")
            except HAError:
                pass  # it ended by itself


def fields(schema):
    """Field names of a form, those inside its folded sections too."""
    out = []
    for f in schema or []:
        out += fields(f["schema"]) if f.get("type") == "expandable" else [f["name"]]
    return out


@mcp.tool()
def ha_form(kind: str, handler: str, choose: str = "") -> str:
    """See which fields a settings form has, step by step, without saving. kind 'options': handler is an integration's
    entry_id (ha_list integrations). kind 'helper': handler is a helper such as template or group. `choose`: menu choices
    to press, comma-separated. The form is always cancelled."""
    def read():
        if kind not in ("options", "helper"):
            return "ERROR: kind must be options or helper"
        if not re.fullmatch(r"\w+", handler):
            return "ERROR: handler is an entry_id or a helper's name"
        if kind == "helper" and handler not in rest("/api/config/config_entries/flow_handlers?type=helper"):
            return "REFUSED: %s is no helper. Setting up an integration can reach devices, so that is ha_change." % handler
        step = walk_form(kind, handler, [c.strip() for c in choose.split(",") if c.strip()])
        if step["type"] == "menu":
            return "menu %s: choose one of %s" % (step["step_id"], _text(step["menu_options"]))
        return "%s %s: %s. Last step: %s. Cancelled, nothing saved." % (
            step["type"], step.get("step_id"), ", ".join(fields(step.get("data_schema"))) or "no fields", step.get("last_step"))
    return _guard(read)


@mcp.tool()
def ha_call_service(service: str, data: str = "{}", confirm: str = "") -> str:
    """Call a service such as light.turn_on. `data`: JSON with entity_id and the service's fields. Preview first, then the
    same call with the token."""
    try:
        domain, name = service.split(".", 1)
        body = json.loads(data or "{}")
        names = body.get("entity_id") or (body.get("target") or {}).get("entity_id") or []
        names = [names] if isinstance(names, str) else list(names)
        target = body.pop("target", None)
        if isinstance(target, dict):
            body.update(target)
    except (ValueError, AttributeError, TypeError):
        return 'ERROR: use service "domain.name" and a JSON object in data.'
    if not re.fullmatch(r"\w+\.\w+", service) or not all(re.fullmatch(r"\w+(\.\w+)?", str(n)) for n in names):
        return "ERROR: that is no service name or entity id."
    if OWNERS.search(domain):
        return "REFUSED: users, tokens and the supervisor are for you in the web page."

    def before():
        known = ws("get_services")
        if name not in known.get(domain, {}):
            raise hmc.GateError("ERROR: service %s not found. find_option or ha_list services shows what there is." % service)
        return {n: rest("/api/states/" + n)["state"] for n in names if n != "all"}
    try:
        return hmc.gated_mutation("ha_call_service", {"service": service, "data": data, "confirm": confirm}, before,
                                  lambda b: _mask("%s\nwith %s\nnow: %s" % (service, _text(body), _text(b) if b else "no single entity named")),
                                  lambda: _mask("Applied %s. After: %s" % (service, _text(rest("/api/services/%s/%s" % (domain, name), "POST", body))[:2000])),
                                  switch=WRITE_SWITCH)
    except HAError as e:
        return str(e)


_applied = []


@mcp.tool()
def ha_change(call: str, data: str = "{}", confirm: str = "") -> str:
    """Any other change, as a WebSocket command (config/entity_registry/update) or "POST /api/..." with JSON in data.
    Preview first, then the same call with the token. Users, tokens and restores are refused: those are yours to do in
    the web page."""
    if OWNERS.search(call):
        return "REFUSED: users, tokens, deleting backups and restores are for you in the web page."
    try:
        body = _fields_of(data)
    except HAError as e:
        return str(e)
    http = re.fullmatch(r"(POST|DELETE) (/api/\S+)", call)
    if http and hmc.climbs(http[2]):
        return "REFUSED: the path must hold no .."

    def before():
        kind = "entity" if "entity_registry" in call else "device" if "device_registry" in call else ""
        key = body.get(kind + "_id") if kind else None
        if kind == "entity" and key:
            return ws("config/entity_registry/get", entity_id=key)
        if kind == "device" and key:
            return next((d for d in ws("config/device_registry/list") if d["id"] == key), None)
        return "not readable for this call (change %d of this server)" % len(_applied)  # so that a token works once

    def show(b):
        now = {k: b.get(k) for k in body if k in b} if isinstance(b, dict) else b
        return _mask("%s\nnow: %s\nafter: %s" % (call, _text(now), _text(body)))

    def apply():
        _applied.append(1)
        return _mask("Applied. Answer: " + _text(rest(http[2], http[1], body) if http else ws(call, **body))[:3000])
    try:
        return hmc.gated_mutation("ha_change", {"call": call, "data": data, "confirm": confirm}, before, show, apply,
                                  switch=WRITE_SWITCH)
    except HAError as e:
        return str(e)


option_map.attach(mcp, "home-assistant", title="Home Assistant")

if __name__ == "__main__":
    mcp.run()
