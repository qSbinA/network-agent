"""Hikvision recorder (NVR) connector: ISAPI over HTTP with digest sign-in.

Start it through connectors/common/launch.py, which fills in the environment:
  HIKVISION_HOST, HIKVISION_USERNAME, HIKVISION_PASSWORD
  HIKVISION_PORT, HIKVISION_USE_HTTPS, HIKVISION_VERIFY_SSL
  HIKVISION_NVR_UTC_OFFSET   the recorder's clock offset, such as +01:00;
                             empty means the same as this computer
  HIKVISION_ALLOW_WRITE      the change switch, from AGENT_MAY_CHANGE

It reads, moves PTZ cameras, rebinds a camera channel, turns plug-and-play
adoption on or off, and restarts the recorder. It has no tool that deletes a
recording or touches a password.
"""
import datetime
import os
import re
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Optional

import httpx
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import home_mcp_common as hmc  # noqa: E402
import option_map  # noqa: E402

HOST = os.environ.get("HIKVISION_HOST", "").strip()
PORT = os.environ.get("HIKVISION_PORT", "80").strip()
USER = os.environ.get("HIKVISION_USERNAME", "").strip()
PASSWORD = os.environ.get("HIKVISION_PASSWORD", "")
USE_HTTPS = os.environ.get("HIKVISION_USE_HTTPS", "false").lower() in ("1", "true", "yes", "on")
VERIFY_SSL = os.environ.get("HIKVISION_VERIFY_SSL", "false").lower() in ("1", "true", "yes", "on")
NVR_UTC_OFFSET = os.environ.get("HIKVISION_NVR_UTC_OFFSET", "").strip()
WRITE_SWITCH = "HIKVISION_ALLOW_WRITE"
SNAPSHOTS = "hikvision"
MAX_CHANNEL = 64

SCHEME = "https" if USE_HTTPS else "http"
BASE = f"{SCHEME}://{HOST}:{PORT}"

INSTRUCTIONS = """Hikvision recorder (NVR) and its cameras, over ISAPI.
Not sure where a setting is: find_option first. refresh_map reads the recorder again.
Read tools: device_info, list_cameras, snapshot, storage_status, recent_events (live alert stream), search_events (the recorder's log: "what happened last night"), stream_url, isapi_get (any other ISAPI resource), nvr_search_devices, nvr_camera_probe.
Tools that change something: ptz_move, ptz_goto_preset, nvr_set_channel, nvr_set_ipc_autoadd, nvr_reboot. Call one without confirm for a preview and a one-time token, check that the preview is what was asked for, then call it again with the same arguments and confirm='<token>'. confirm=true is always refused. While changes are switched off, you get the preview only.
Log times: many recorders read log-search times as their own local time in spite of the Z suffix. search_events converts a time that carries a zone.
Cameras on the recorder's own PoE ports sit on a private subnet behind it: manage them through the recorder.
Success is judged by reading the state again, because this family of firmware can answer 200 and ignore a change to a channel.
chanDetectResult shows the PoE port's real state only on a plugplay channel. On a manual channel it is only a ping of the stored address, so netUnreachable there doesn't prove that a camera is gone.
Never delete recordings or touch camera passwords. There is no full configuration backup; before a channel change the old document is saved."""

mcp = FastMCP("hikvision", instructions=INSTRUCTIONS)

_latch = hmc.FailClosedLatch("hikvision")


class ISAPIError(Exception):
    """Clear, human-actionable ISAPI failure (bad status, auth, transport)."""


class ISAPIAuthRejected(ISAPIError):
    """Digest credential rejected (final 401) - the latch is set."""


def _client() -> httpx.Client:
    return httpx.Client(auth=httpx.DigestAuth(USER, PASSWORD), verify=VERIFY_SSL, timeout=15.0)


def _tag(t: str) -> str:
    return t.split("}")[-1]


def _config_error():
    missing = [k for k, v in {"HIKVISION_HOST": HOST, "HIKVISION_USERNAME": USER,
                              "HIKVISION_PASSWORD": PASSWORD}.items() if not v]
    if missing:
        return ("NOT CONFIGURED: missing " + ", ".join(missing) +
                ". Run setup/connectors.py configure hikvision, then restart Claude Code.")
    return None


def _isapi_error_detail(r: httpx.Response) -> str:
    """Parse Hikvision <ResponseStatus> into 'statusString (subStatusCode)'."""
    try:
        root = ET.fromstring(r.text)
        d = {_tag(e.tag): (e.text or "") for e in root.iter()}
        s = d.get("statusString", "")
        sub = d.get("subStatusCode", "")
        if s or sub:
            return f"{s} ({sub})" if sub else s
    except Exception:
        pass
    return (r.text or "")[:200]


def _check_response(r: httpx.Response, method: str, path: str,
                    camera=None) -> httpx.Response:
    """raise_for_status with an ISAPIError string; latch on a rejected
    digest credential (final 401 - httpx has already answered the digest
    challenge by the time we see it). 403/timeouts etc. never latch."""
    if r.status_code == 401 and camera is not None:
        camera.record_rejection("the camera refused the recorder's password (401)")
        raise ISAPIAuthRejected(
            "AUTH REJECTED: the camera, or the recorder's proxy to it, refused the "
            "recorder's user name and password. The probe won't send them there "
            "again; the other tools go on working. It needs a camera with the "
            "same user name and password as the recorder. After you changed that: "
            f"{hmc.unlock_line('hikvision')}  and restart Claude Code.")
    if r.status_code == 401:
        _latch.record_rejection(f"digest auth rejected (401) on {method} {path}")
        raise ISAPIAuthRejected(
            f"AUTH REJECTED: NVR returned 401 for {method} {path} after a "
            "digest attempt, so the user name or password is wrong. This "
            f"server won't try again until it is corrected ({hmc.configure_line('hikvision')}) "
            f"and the lock is cleared ({hmc.unlock_line('hikvision')}).")
    if r.status_code >= 400:
        raise ISAPIError(
            f"HTTP {r.status_code} on {method} {path}: {_isapi_error_detail(r)}")
    return r


def _request(method: str, path: str, *, content=None, headers=None,
             timeout=None, base=None, camera=None) -> httpx.Response:
    """Single request path for every ISAPI call: latch check -> request ->
    401-latch / raise-for-status. Transport errors become ISAPIError and do
    NOT latch (a timeout is not a rejection). `base` overrides the target
    origin (e.g. a per-channel :650NN virtual-host proxy); defaults to BASE.
    `camera` is the lock of the camera behind that proxy: it checks passwords
    of its own, so its refusal must not stop the recorder's tools."""
    _latch.check()  # raises hmc.GateError if a rejected credential is latched
    if camera is not None:
        camera.check()
    try:
        with _client() as c:
            kw = {}
            if content is not None:
                kw["content"] = content
            if headers:
                kw["headers"] = headers
            if timeout is not None:
                kw["timeout"] = timeout
            r = c.request(method, (base or BASE) + path, **kw)
    except httpx.HTTPError as e:
        raise ISAPIError(f"transport error on {method} {path}: "
                         f"{type(e).__name__}: {e}")
    return _check_response(r, method, path, camera)


def _get(path: str, **kw) -> httpx.Response:
    return _request("GET", path, **kw)


def _proxy_base(channel: int) -> str:
    """Origin of a channel's virtual-host proxy (NVR port 650NN -> the camera
    itself). Only answers while the channel is ONLINE; an offline channel's
    listener is unbound and the connection is refused."""
    return f"{SCHEME}://{HOST}:{65000 + int(channel)}"


def _post(path: str, body: str = "", **kw) -> httpx.Response:
    # Only declare an XML content-type when there is an XML body to describe.
    headers = {"Content-Type": "application/xml"} if body else None
    return _request("POST", path, content=body, headers=headers, **kw)


# ---------------------------------------------------------------------------
# the recorder's local time (see search_events)
# ---------------------------------------------------------------------------

def _nvr_tzinfo():
    """The recorder's offset, or None for this computer's own time zone."""
    m = re.fullmatch(r"([+-])(\d{2}):?(\d{2})", NVR_UTC_OFFSET)
    if not m:
        return None
    sign = 1 if m.group(1) == "+" else -1
    return datetime.timezone(
        sign * datetime.timedelta(hours=int(m.group(2)), minutes=int(m.group(3))))


def _parse_iso_to_nvr_local(s: str, label: str) -> datetime.datetime:
    """ISO input -> naive NVR-local wall-clock datetime.
    tz-aware input (incl. trailing Z) is converted to the NVR's offset;
    naive input is taken as already NVR-local."""
    raw = s.strip()
    if raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(raw)
    except ValueError:
        raise ISAPIError(
            f"{label} is not ISO 8601: {s!r} (use for example 2030-01-31T22:00:00 "
            "for the recorder's local time, or add Z for UTC)")
    if dt.tzinfo is not None:
        dt = dt.astimezone(_nvr_tzinfo()).replace(tzinfo=None)
    return dt


# ---------------------------------------------------------------------------
# PTZ before/after state (many recorders do not report the position)
# ---------------------------------------------------------------------------

def _channel_online(channel: int):
    """Online flag for one InputProxy channel, or None if unknown."""
    try:
        r = _get(f"/ISAPI/ContentMgmt/InputProxy/channels/{channel}/status")
        root = ET.fromstring(r.text)
        for e in root.iter():
            if _tag(e.tag) == "online":
                return (e.text or "").strip()
    except Exception:
        return None
    return None


def _ptz_state(channel: int) -> dict:
    """PTZ state for the preview and for the check afterwards.

    Some recorders answer 403 to a PTZ position read. The presets and the
    channel's online flag then stand in: they stay the same between preview
    and confirm, and still show a camera that went offline."""
    state = {"channel": channel}
    try:
        r = _get(f"/ISAPI/PTZCtrl/channels/{channel}/status")
        d = {}
        for e in ET.fromstring(r.text).iter():
            t = _tag(e.tag)
            if t in ("azimuth", "elevation", "absoluteZoom"):
                d[t] = (e.text or "").strip()
        if d:
            state["position"] = d
            return state
        state["position"] = "status endpoint answered but carried no position"
    except (ISAPIAuthRejected, hmc.GateError):
        raise  # auth/latch problems must surface, not be swallowed
    except Exception as e:  # no position on this recorder
        code = re.match(r"HTTP \d+", str(e))
        state["position"] = "not reported by this recorder (%s)" % (
            code.group(0) if code else type(e).__name__)
    try:
        r = _get(f"/ISAPI/PTZCtrl/channels/{channel}/presets")
        presets = []
        for pr in ET.fromstring(r.text).iter():
            if _tag(pr.tag) == "PTZPreset":
                pd = {_tag(e.tag): (e.text or "").strip() for e in pr}
                presets.append(f"{pd.get('id', '?')}:{pd.get('presetName', '')}")
        state["presets"] = presets
    except Exception as e:
        state["presets"] = f"unreadable ({type(e).__name__})"
    state["online"] = _channel_online(channel)
    return state


def _describe_state(state: dict) -> str:
    pos = state.get("position")
    if isinstance(pos, dict):
        pos_s = ", ".join(f"{k}={v}" for k, v in sorted(pos.items()))
    else:
        pos_s = str(pos)
    presets = state.get("presets")
    if isinstance(presets, list):
        presets_s = ", ".join(presets) if presets else "(none saved)"
    else:
        presets_s = str(presets)
    return (f"position: {pos_s}\n  presets: {presets_s}\n  "
            f"online: {state.get('online')}")


def _movement_report(before: dict, after: dict, action: str) -> str:
    """Post-apply verdict from the re-read state, not from HTTP 200."""
    lines = [action]
    bpos, apos = before.get("position"), after.get("position")
    if isinstance(bpos, dict) and isinstance(apos, dict):
        if bpos != apos:
            deltas = [f"{k}: {bpos.get(k, '?')} -> {apos.get(k, '?')}"
                      for k in sorted(set(bpos) | set(apos))
                      if bpos.get(k) != apos.get(k)]
            lines.append("OBSERVED MOVEMENT (position re-read): " + "; ".join(deltas))
        else:
            lines.append("WARNING: position re-read is UNCHANGED - the camera "
                         "may not have moved (not-a-PTZ channel, or at a limit).")
    else:
        lines.append("This recorder doesn't report the PTZ position. Now: "
                     f"channel online={after.get('online')} "
                     f"(was {before.get('online')}). Visually confirm with "
                     "snapshot(channel*100+1) if it matters.")
    if before.get("online") != after.get("online"):
        lines.append(f"NOTE: channel online flag changed: "
                     f"{before.get('online')} -> {after.get('online')}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# read-only tools
# ---------------------------------------------------------------------------

@mcp.tool()
def device_info() -> str:
    """Get NVR device info: model, serial number, firmware, device name. Confirms connectivity + auth."""
    err = _config_error()
    if err:
        return err
    try:
        r = _get("/ISAPI/System/deviceInfo")
        root = ET.fromstring(r.text)
        d = {_tag(e.tag): (e.text or "") for e in root}
        keys = ["deviceName", "deviceID", "model", "serialNumber", "macAddress",
                "firmwareVersion", "firmwareReleasedDate", "deviceType"]
        lines = [f"{k}: {d[k]}" for k in keys if k in d]
        return hmc.redact("\n".join(lines) if lines else r.text[:2000])
    except (ISAPIError, hmc.GateError) as e:
        return f"ERROR device_info: {e}"
    except Exception as e:
        return f"ERROR device_info: {type(e).__name__}: {e}"


@mcp.tool()
def list_cameras() -> str:
    """List the cameras/channels on the NVR with id, name, IP, and online status."""
    err = _config_error()
    if err:
        return err
    out = []
    try:
        r = _get("/ISAPI/ContentMgmt/InputProxy/channels")
        root = ET.fromstring(r.text)
        for ch in root.iter():
            if _tag(ch.tag) == "InputProxyChannel":
                cid = name = ip = ""
                for e in ch.iter():
                    t = _tag(e.tag)
                    if t == "id" and not cid:
                        cid = e.text or ""
                    elif t == "name" and not name:
                        name = e.text or ""
                    elif t == "ipAddress" and not ip:
                        ip = e.text or ""
                out.append(f"channel {cid}: name='{name}' ip={ip}")
    except (ISAPIError, hmc.GateError) as e:
        return f"ERROR list_cameras: {e}"
    except Exception as e:
        out.append(f"(InputProxy channels unavailable: {e})")
    try:
        r = _get("/ISAPI/ContentMgmt/InputProxy/channels/status")
        root = ET.fromstring(r.text)
        for ch in root.iter():
            if _tag(ch.tag) == "InputProxyChannelStatus":
                d = {_tag(e.tag): (e.text or "") for e in ch}
                out.append(f"  status ch {d.get('id', '?')}: online={d.get('online', '')}")
    except Exception:
        pass
    if not out or all(x.startswith("(") for x in out):
        try:
            r = _get("/ISAPI/Streaming/channels")
            root = ET.fromstring(r.text)
            for ch in root.iter():
                if _tag(ch.tag) == "StreamingChannel":
                    d = {_tag(e.tag): (e.text or "") for e in ch}
                    out.append(f"stream channel {d.get('id', '?')}: {d.get('channelName', '')}")
        except Exception as e:
            out.append(f"(Streaming channels unavailable: {e})")
    return hmc.cap_output(hmc.redact("\n".join(out)), 12000) if out else "No channels found."


@mcp.tool()
def snapshot(channel: int = 101) -> str:
    """Capture a JPEG snapshot from a channel and save it to disk. channel = cameraID*100 + stream (e.g. 101 = camera 1 main, 201 = camera 2 main). Returns the saved file path."""
    err = _config_error()
    if err:
        return err
    try:
        folder = hmc.snapshot_dir("cameras")
        r = _get(f"/ISAPI/Streaming/channels/{channel}/picture")
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        path = folder / f"cam{channel}-{ts}.jpg"
        with open(path, "wb") as f:
            f.write(r.content)
        return f"Saved snapshot: {path} ({len(r.content)} bytes)"
    except (ISAPIError, hmc.GateError) as e:
        return f"ERROR snapshot ch{channel}: {e}"
    except Exception as e:
        return f"ERROR snapshot ch{channel}: {type(e).__name__}: {e}"


@mcp.tool()
def storage_status() -> str:
    """Get NVR storage / HDD status (capacity, free space, health)."""
    err = _config_error()
    if err:
        return err
    try:
        r = _get("/ISAPI/ContentMgmt/Storage/hdd")
        return hmc.cap_output(hmc.redact(r.text), 6000)
    except (ISAPIError, hmc.GateError) as e:
        return f"ERROR storage_status: {e}"
    except Exception as e:
        return f"ERROR storage_status: {type(e).__name__}: {e}"


@mcp.tool()
def recent_events(seconds: int = 8) -> str:
    """Listen to the NVR LIVE alert stream for N seconds (2-30) and return events seen (motion, line-crossing, intrusion, etc.). Read-only. For PAST events use search_events instead."""
    err = _config_error()
    if err:
        return err
    seconds = max(2, min(30, seconds))
    events = []
    try:
        _latch.check()
        with _client() as c:
            with c.stream("GET", BASE + "/ISAPI/Event/notification/alertStream",
                          timeout=seconds + 5) as r:
                if r.status_code == 401:
                    _latch.record_rejection("digest auth rejected (401) on alertStream")
                    return ("ERROR recent_events: AUTH REJECTED (401) - latch set, "
                            "fix the credential before any retry.")
                if r.status_code >= 400:
                    return f"ERROR recent_events: HTTP {r.status_code} on alertStream"
                start = time.time()
                buf = b""
                for chunk in r.iter_bytes():
                    buf += chunk
                    if time.time() - start > seconds:
                        break
        text = buf.decode("utf-8", "ignore")
        for block in text.split("--"):
            if "eventType" in block:
                try:
                    root = ET.fromstring(block[block.find("<"):])
                    d = {_tag(e.tag): (e.text or "") for e in root.iter()}
                    ch = d.get("channelID") or d.get("dynChannelID") or ""
                    events.append(f"{d.get('dateTime', '')}: {d.get('eventType', '')} "
                                  f"ch={ch} state={d.get('eventState', '')}")
                except Exception:
                    pass
        if not events:
            return f"No events in the {seconds}s window."
        return hmc.cap_output(hmc.redact("\n".join(events)), 15000)
    except hmc.GateError as e:
        return f"ERROR recent_events: {e.user_message}"
    except Exception as e:
        return f"ERROR recent_events: {type(e).__name__}: {e}"


@mcp.tool()
def search_events(start_iso: str, end_iso: str, channel: Optional[int] = None,
                  event_types: Optional[List[str]] = None,
                  max_results: int = 50) -> str:
    """Search the recorder's log for a past time window: "what happened last
    night". Read-only.

    Many recorders read log-search times as their own local time, although
    they demand a Z suffix. This tool corrects for that: a time with a zone
    ('...T19:00:00Z', '...+00:00') is converted to the recorder's local time,
    and a time without one is taken as local already. The times that come
    back are the recorder's local time.

    channel: optional camera number (matches the log's D<n> ids).
    event_types: optional list of words to look for in the event id, such as
      ["motion"], ["Alarm"], ["Exception"], ["addIpc", "delIpc"].
    max_results: 1-200 (default 50).
    """
    err = _config_error()
    if err:
        return err
    try:
        start_dt = _parse_iso_to_nvr_local(start_iso, "start_iso")
        end_dt = _parse_iso_to_nvr_local(end_iso, "end_iso")
    except ISAPIError as e:
        return f"ERROR search_events: {e}"
    if end_dt <= start_dt:
        return "ERROR search_events: end_iso must be after start_iso."
    max_results = max(1, min(200, int(max_results)))
    if isinstance(event_types, str):
        event_types = [event_types]
    filters = [str(f).lower() for f in (event_types or []) if str(f).strip()]

    start_s = start_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    end_s = end_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    matched, scanned, position = [], 0, 0
    try:
        for _page in range(20):
            body = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                "<CMSearchDescription>\n"
                f"<searchID>{uuid.uuid4()}</searchID>\n"
                "<metaId>log.std-cgi.com</metaId>\n"
                f"<timeSpanList><timeSpan><startTime>{start_s}</startTime>"
                f"<endTime>{end_s}</endTime></timeSpan></timeSpanList>\n"
                "<contentTypeList><contentType>metadata</contentType></contentTypeList>\n"
                "<maxResults>50</maxResults>\n"
                f"<searchResultPostion>{position}</searchResultPostion>\n"
                "</CMSearchDescription>")
            r = _request("POST", "/ISAPI/ContentMgmt/logSearch", content=body,
                         headers={"Content-Type": "application/xml"}, timeout=30.0)
            root = ET.fromstring(r.text)
            status_strg = ""
            page_items = 0
            for e in root.iter():
                if _tag(e.tag) == "responseStatusStrg":
                    status_strg = (e.text or "").strip()
            for item in root.iter():
                if _tag(item.tag) != "logDescriptor":
                    continue
                page_items += 1
                d = {}
                for e in item:
                    d[_tag(e.tag)] = (e.text or "").strip()
                meta = d.get("metaId", "")
                event_id = meta.split("log.hikvision.com/")[-1]
                ch = ""
                local_id = d.get("localID") or d.get("localId") or ""
                if local_id.startswith("D"):
                    ch = local_id[1:]
                elif re.search(r"/(\d+)$", event_id):
                    ch = re.search(r"/(\d+)$", event_id).group(1)
                else:
                    m = re.search(r"Camera No\.\s*:\s*D(\d+)",
                                  d.get("additionInformation", ""))
                    if m:
                        ch = m.group(1)
                scanned += 1
                if channel is not None and ch != str(channel):
                    continue
                if filters and not any(f in event_id.lower() for f in filters):
                    continue
                info = d.get("additionInformation", "").replace("\n", " ").strip()
                user = d.get("userName", "")
                line = f"{d.get('StartDateTime', '?')} {event_id}"
                if ch:
                    line += f" ch={ch}"
                if user:
                    line += f" user={user}"
                if info:
                    line += f" info={info[:120]}"
                matched.append(line)
                if len(matched) >= max_results:
                    break
            if len(matched) >= max_results or status_strg != "MORE" or page_items == 0:
                break
            position += page_items
    except (ISAPIError, hmc.GateError) as e:
        return f"ERROR search_events: {e}"
    except Exception as e:
        return f"ERROR search_events: {type(e).__name__}: {e}"

    header = (f"NVR log {start_s[:-1]} -> {end_s[:-1]} (the recorder's local time; "
              f"scanned {scanned} entries, matched {len(matched)}"
              + (f", showing first {max_results}" if len(matched) >= max_results else "")
              + ")")
    if not matched:
        return header + "\nNo matching events."
    return hmc.cap_output(hmc.redact(header + "\n" + "\n".join(matched)), 18000)


@mcp.tool()
def stream_url(channel: int = 101) -> str:
    """Return the RTSP URL template for a channel (credentials NOT embedded). channel like 101 (cam1 main) / 102 (cam1 sub)."""
    err = _config_error()
    if err:
        return err
    return f"rtsp://<user>:<pass>@{HOST}:554/Streaming/Channels/{channel}"


def _page(text: str, start: int, limit: int, again: str) -> str:
    """One part of a long answer. It ends after a whole entry, and says what is
    missing and which call gets it (`again`, with the place to go on from)."""
    start = max(0, int(start))
    if start and start >= len(text):
        return f"Nothing from character {start} on: the answer has {len(text)}."
    end, entries = min(len(text), start + limit), ""
    try:
        tags = [_tag(e.tag) for e in ET.fromstring(text)]
    except ET.ParseError:
        tags = []
    most = max(set(tags), key=tags.count) if tags else ""
    closing = [m.end() for m in re.finditer(rf"</(?:[\w.-]+:)?{re.escape(most)}>", text)] if tags.count(most) > 1 else []
    if end < len(text):
        whole = [c for c in closing if start < c <= end] or [text.rfind("\n", start, end) + 1]
        end = whole[-1] if whole[-1] > start else end
    if start == 0 and end == len(text):
        return text
    if closing:
        entries = (f", with {sum(start < c <= end for c in closing)} of the "
                   f"{len(closing)} {most} entries")
    more = (f"NOT COMPLETE. The next part: {again.format(end)}" if end < len(text)
            else "This is the last part.")
    note = f"[Characters {start}-{end} of {len(text)}{entries}. {more}]"
    return note + "\n" + text[start:end] + ("\n" + note if end < len(text) else "")


@mcp.tool()
def isapi_get(path: str, start: int = 0) -> str:
    """Read-only escape hatch: GET any ISAPI resource. `path` must start with /ISAPI/ . Returns raw XML/JSON (secret-redacted). A long answer comes in parts: the first line then says what is missing and which `start` gets the next part, so read on before you count or conclude anything."""
    err = _config_error()
    if err:
        return err
    if not path.startswith("/ISAPI/") or hmc.climbs(path):
        return "path must start with /ISAPI/ and hold no .."
    try:
        r = _get(path)
        return _page(hmc.redact(r.text), start, 8000,
                     f"isapi_get('{path}', start={{}})")
    except (ISAPIError, hmc.GateError) as e:
        return f"ERROR isapi_get {path}: {e}"
    except Exception as e:
        return f"ERROR isapi_get {path}: {type(e).__name__}: {e}"


# ---------------------------------------------------------------------------
# gated PTZ mutations
# ---------------------------------------------------------------------------

@mcp.tool()
def ptz_move(channel: int = 1, pan: int = 0, tilt: int = 0, zoom: int = 0,
             duration: float = 0.6, confirm: str = "") -> str:
    """Move a PTZ camera briefly, then stop. pan/tilt/zoom -100..100,
    duration 0.1-3 s, channel = camera number. CHANGES the camera's view: call
    without confirm for a preview and a token, then again with the same
    arguments and confirm='<token>'. The result comes from reading the state
    again; not every recorder reports the PTZ position."""
    err = _config_error()
    if err:
        return err
    pan = max(-100, min(100, int(pan)))
    tilt = max(-100, min(100, int(tilt)))
    zoom = max(-100, min(100, int(zoom)))
    duration = max(0.1, min(3.0, float(duration)))
    args = {"channel": channel, "pan": pan, "tilt": tilt, "zoom": zoom,
            "duration": duration, "confirm": confirm}

    def read_before():
        return _ptz_state(channel)

    def render(before):
        return (f"PTZ MOVE preview @ {datetime.datetime.now():%Y-%m-%d %H:%M:%S}\n"
                f"Channel {channel} current state:\n  {_describe_state(before)}\n"
                f"Requested: pan={pan} tilt={tilt} zoom={zoom} for {duration}s, "
                "then auto-stop.")

    def apply():
        before = _ptz_state(channel)
        url_path = f"/ISAPI/PTZCtrl/channels/{channel}/continuous"
        body = f"<PTZData><pan>{pan}</pan><tilt>{tilt}</tilt><zoom>{zoom}</zoom></PTZData>"
        stop = "<PTZData><pan>0</pan><tilt>0</tilt><zoom>0</zoom></PTZData>"
        hdrs = {"Content-Type": "application/xml"}
        _request("PUT", url_path, content=body, headers=hdrs)
        time.sleep(duration)
        try:
            _request("PUT", url_path, content=stop, headers=hdrs)
        except Exception:
            time.sleep(0.5)  # a moving camera MUST stop - one retry
            _request("PUT", url_path, content=stop, headers=hdrs)
        after = _ptz_state(channel)
        return _movement_report(
            before, after,
            f"APPLIED: PTZ ch{channel} pan={pan} tilt={tilt} zoom={zoom} "
            f"for {duration}s, then stopped.")

    return hmc.gated_mutation("ptz_move", args, read_before, render, apply,
                              tier="low", switch=WRITE_SWITCH)


@mcp.tool()
def ptz_goto_preset(channel: int = 1, preset: int = 1, confirm: str = "") -> str:
    """Move a PTZ camera to a saved preset. CHANGES the camera's view: call
    without confirm for a preview (it says whether the preset exists) and a
    token, then again with the same arguments and confirm='<token>'."""
    err = _config_error()
    if err:
        return err
    args = {"channel": channel, "preset": preset, "confirm": confirm}

    def read_before():
        return _ptz_state(channel)

    def render(before):
        presets = before.get("presets")
        known = ""
        if isinstance(presets, list):
            ids = [p.split(":", 1)[0] for p in presets]
            known = ("preset IS in the saved list" if str(preset) in ids else
                     f"WARNING: preset {preset} is NOT in the saved list "
                     f"({', '.join(ids) if ids else 'none saved'}) - the NVR "
                     "may ignore the goto")
        return (f"PTZ GOTO-PRESET preview @ {datetime.datetime.now():%Y-%m-%d %H:%M:%S}\n"
                f"Channel {channel} current state:\n  {_describe_state(before)}\n"
                f"Requested: go to preset {preset}." + (f"\n{known}" if known else ""))

    def apply():
        before = _ptz_state(channel)
        _request("PUT", f"/ISAPI/PTZCtrl/channels/{channel}/presets/{preset}/goto",
                 content="", headers={"Content-Type": "application/xml"})
        time.sleep(1.0)  # give the head a moment before the post-state read
        after = _ptz_state(channel)
        return _movement_report(
            before, after, f"APPLIED: PTZ ch{channel} -> preset {preset}.")

    return hmc.gated_mutation("ptz_goto_preset", args, read_before, render,
                              apply, tier="low", switch=WRITE_SWITCH)


# ---------------------------------------------------------------------------
# changes to a camera channel
#
# A channel can be left pointing at an address where no camera lives, for
# example after the camera restarts with a new address while plug-and-play is
# off. Only a change to the channel's binding brings it back. The scope is
# narrow on purpose: the adding method and the address, nothing else.
# ---------------------------------------------------------------------------

_NS = "http://www.hikvision.com/ver20/XMLSchema"
_XML_DECL = '<?xml version="1.0" encoding="UTF-8" ?>\n'

# The ONLY element names this connector may ever rewrite. Enforced by diffing
# the outgoing body against its source (_assert_only_intended_changes) rather
# than by trusting the edit loop - so an unexpected serializer side effect on
# ANY other element, including identity fields like devIndex, aborts the write.
_CHANNEL_WRITABLE_FIELDS = ("connMode", "ipAddress")

# Flags that live in /System/Network/integrate alongside IPCAddStatus and that
# gate this connector's own control path. If a write to that document clears
# either, every tool here dies and the NVR is manageable only from its local
# GUI - so they are verified unchanged in the post-state read.
_INTEGRATE_LIFELINE_FIELDS = ("ONVIF", "ISAPI")


def _reraise_fatal(e: Exception) -> None:
    """Auth rejection and gate/latch errors must SURFACE, never be downgraded
    into a state string - otherwise the loud, actionable latch message is lost
    and the gate mints a token over garbage state. Mirrors _ptz_state."""
    if isinstance(e, (ISAPIAuthRejected, hmc.GateError)):
        raise e


def _channel_doc(channel: int) -> str:
    """Full InputProxyChannel document for a channel (the PUT body template)."""
    return _get(f"/ISAPI/ContentMgmt/InputProxy/channels/{channel}").text


def _assert_ns(root: ET.Element, what: str) -> None:
    """Refuse to serialize a document whose namespace we did not expect. On a
    ver10 document ET would prefix EVERY element with ns0: and the NVR would
    reject (or worse, partially apply) the body."""
    ns = root.tag.split("}")[0].lstrip("{") if "}" in root.tag else ""
    if ns != _NS:
        raise ISAPIError(
            f"refusing to write {what}: unexpected XML namespace {ns!r} "
            f"(expected {_NS!r}). Serializing this would mangle every element; "
            "the connector must be updated for this firmware first.")


def _element_map(root: ET.Element) -> dict:
    """Path->text map of every element, for an exact before/after body diff."""
    out = {}

    def walk(node, path):
        for i, child in enumerate(node):
            p = f"{path}/{_tag(child.tag)}[{i}]"
            out[p] = (child.text or "").strip()
            walk(child, p)

    out[_tag(root.tag)] = (root.text or "").strip()
    walk(root, _tag(root.tag))
    return out


def _assert_only_intended_changes(src: str, out: str, intended: dict) -> list:
    """Diff the outgoing body against the document it was built from. Any
    element that changed and was not intended aborts the write. Returns the
    list of intended paths that actually changed."""
    a, b = _element_map(ET.fromstring(src)), _element_map(ET.fromstring(out))
    if set(a) != set(b):
        raise ISAPIError(
            "refusing to write: the serialized body does not have the same "
            "element set as the document read from the NVR "
            f"(added={sorted(set(b) - set(a))[:5]}, "
            f"removed={sorted(set(a) - set(b))[:5]}).")
    changed = [k for k in a if a[k] != b[k]]
    unexpected = [k for k in changed
                  if k.rsplit("/", 1)[-1].split("[")[0]
                  not in _CHANNEL_WRITABLE_FIELDS]
    if unexpected:
        raise ISAPIError(
            "refusing to write: serialization would also change fields this "
            f"connector must never touch: {unexpected}. Nothing was sent.")
    if not changed:
        raise ISAPIError(
            "refusing to write: no field would change - the channel is "
            "already in the requested state.")
    for path in changed:
        name = path.rsplit("/", 1)[-1].split("[")[0]
        if name in intended and b[path] != intended[name]:
            raise ISAPIError(
                f"refusing to write: {name} would become {b[path]!r}, not the "
                f"requested {intended[name]!r}.")
    return changed


def _channel_binding(channel: int) -> dict:
    """STABLE binding fields only - this is what the gate hashes into the
    confirm token. Volatile fields (online, chanDetectResult) are deliberately
    excluded: on a flapping channel they drift
    between preview and confirm and would make every token stale."""
    out = {"channel": channel}
    try:
        root = ET.fromstring(_channel_doc(channel))
        _assert_ns(root, f"channel {channel}")
        for e in root.iter():
            t = _tag(e.tag)
            if t in ("connMode", "ipAddress", "managePortNo", "name"):
                out.setdefault(t, (e.text or "").strip())
    except Exception as e:
        _reraise_fatal(e)
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def _channel_volatile(channel: int) -> dict:
    """online + chanDetectResult, read from /status. Shown in previews and
    reports for context; never hashed into the token."""
    out = {}
    try:
        root = ET.fromstring(_get(
            f"/ISAPI/ContentMgmt/InputProxy/channels/{channel}/status").text)
        for e in root.iter():
            t = _tag(e.tag)
            if t in ("online", "chanDetectResult"):
                out.setdefault(t, (e.text or "").strip())
    except Exception as e:
        _reraise_fatal(e)
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def _describe_channel(b: dict, v: Optional[dict] = None) -> str:
    if "error" in b:
        return f"ch{b['channel']}: BINDING UNREADABLE ({b['error']})"
    s = (f"ch{b['channel']} '{b.get('name', '?')}' "
         f"mode={b.get('connMode', '?')} ip={b.get('ipAddress', '?')}")
    if v is not None:
        s += ("  [status unreadable]" if "error" in v else
              f"  online={v.get('online', '?')} "
              f"detect={v.get('chanDetectResult', '?')}")
    return s


def _detector_note(mode: str) -> str:
    """What chanDetectResult can prove in this mode. An unknown mode gets
    its own wording, because the field means different things in each."""
    mode = (mode or "").strip().lower()
    if mode == "manual":
        return ("DETECTOR: on a `manual` channel chanDetectResult is only an "
                "IP reachability probe - the PoE-layer detector is NOT armed, "
                "so `netUnreachable` is NOT evidence a camera is absent.")
    if mode == "plugplay":
        return ("DETECTOR: on a `plugplay` channel chanDetectResult carries "
                "real PoE-layer state - `poePortDetecting`/`connect` mean a "
                "device IS on the port; `notExist` is a genuine armed-detector "
                "absence.")
    return ("DETECTOR: adding-method UNKNOWN - draw NO alive/dead conclusion "
            "from chanDetectResult until the mode is known, because the field "
            "only reports PoE state on plugplay channels.")


def _snapshot_channel(channel: int) -> str:
    """Write the channel's full document to disk BEFORE a write - it is the
    exact body needed to restore the binding. Raising aborts the apply."""
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = hmc.snapshot_dir(SNAPSHOTS) / f"channel{channel}-{ts}.xml"
    path.write_text(_channel_doc(channel), encoding="utf-8")
    hmc.mark_snapshot(SNAPSHOTS)
    return str(path)


@mcp.tool()
def nvr_set_channel(channel: int, mode: str = "", ip: str = "",
                    confirm: str = "") -> str:
    """Rebind a camera channel: switch its adding method between 'plugplay'
    and 'manual', or point it at another camera address. This is how a channel
    that is stuck on an address without a camera comes back.

    CHANGES the recorder: call without confirm for a preview and a token, then
    again with the same arguments and confirm='<token>'. The token holds about
    10 minutes, and only while the binding stays as it was.

    The result comes from reading the channel again, not from the HTTP status.
    When either read fails, the result says UNVERIFIED. Only connMode and
    ipAddress may change: the new document is compared with the old one, and
    nothing is sent if any other element would differ."""
    err = _config_error()
    if err:
        return err
    try:
        channel = int(channel)
    except (TypeError, ValueError):
        channel = 0
    if not 1 <= channel <= MAX_CHANNEL:
        return f"channel must be a camera number, 1-{MAX_CHANNEL}"
    mode = (mode or "").strip().lower()
    if mode and mode not in ("plugplay", "manual"):
        return "mode must be 'plugplay' or 'manual' (or omitted to leave it alone)"
    ip = (ip or "").strip()
    if ip and not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", ip):
        return f"ip must be a dotted IPv4 address, got {ip!r}"
    if ip and any(int(o) > 255 for o in ip.split(".")):
        return f"ip has an octet > 255: {ip!r}"
    if not mode and not ip:
        return "nothing to change: pass mode= and/or ip="
    args = {"channel": channel, "mode": mode, "ip": ip, "confirm": confirm}

    def _build_body(src: str) -> str:
        """Edit ONLY the allowed fields of the document we were given, then
        prove that is all that changed. Takes the source text so the body is
        built from the SAME read that produced the before-state."""
        ET.register_namespace("", _NS)
        root = ET.fromstring(src)
        _assert_ns(root, f"channel {channel}")
        intended = {}
        for e in root.iter():
            t = _tag(e.tag)
            if t == "connMode" and mode:
                e.text = mode
                intended["connMode"] = mode
            elif t == "ipAddress" and ip:
                e.text = ip
                intended["ipAddress"] = ip
        out = _XML_DECL + ET.tostring(root, encoding="unicode")
        _assert_only_intended_changes(src, out, intended)
        return out

    def read_before():
        return _channel_binding(channel)

    def render(before):
        if "error" in before:
            raise hmc.GateError("REFUSED: cannot read channel "
                    f"{channel}'s current binding ({before['error']}). "
                    "Nothing was changed - fix the read first, because a write "
                    "whose before-state is unknown cannot be verified or "
                    "rolled back.")
        # Fail in the preview, not halfway through the change.
        try:
            _build_body(_channel_doc(channel))
        except ISAPIError as e:
            raise hmc.GateError(f"REFUSED (nothing was changed): {e}")
        except Exception as e:
            raise hmc.GateError(f"REFUSED (nothing was changed): could not build the write "
                    f"body ({type(e).__name__}: {e}).")
        vol = _channel_volatile(channel)
        target_mode = mode or before.get("connMode", "?")
        target_ip = ip or before.get("ipAddress", "?")
        lines = [
            f"NVR CHANNEL REBIND preview @ {datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
            f"  before: {_describe_channel(before, vol)}",
            f"  after:  ch{channel} mode={target_mode} ip={target_ip}",
            "",
            _detector_note(target_mode),
        ]
        if target_mode == "plugplay":
            lines.append(
                "BLAST RADIUS: a plugplay channel is re-adopted by the NVR's "
                "PnP machinery. If the NVR's stored PoE camera password is "
                "wrong, adoption fails and can lock the camera's account. "
                "Watch the log for errorUserNameOrPasswd "
                "/ userLocked immediately after applying and revert if seen.")
        else:
            lines.append(
                "BLAST RADIUS: pinning a channel `manual` at an address where "
                "no camera lives strands it: it won't find its camera "
                "again until it is rebound.")
        if before.get("connMode") == "plugplay" and target_mode == "manual":
            lines.append(
                "IDENTITY: this channel carries a devIndex GUID assigned by "
                "PnP. It is round-tripped unchanged, but it may no longer "
                "match once the channel is manual - re-verify the binding "
                "after applying.")
        lines.append(f"ROLLBACK: nvr_set_channel(channel={channel}, "
                     f"mode='{before.get('connMode')}', "
                     f"ip='{before.get('ipAddress')}')")
        return "\n".join(lines)

    def snapshot():
        return _snapshot_channel(channel)

    def apply():
        src = _channel_doc(channel)
        before = _channel_binding(channel)
        body = _build_body(src)
        _request("PUT", f"/ISAPI/ContentMgmt/InputProxy/channels/{channel}",
                 content=body, headers={"Content-Type": "application/xml"})
        time.sleep(8.0)
        after = _channel_binding(channel)
        vol = _channel_volatile(channel)
        rollback = (f"ROLLBACK: nvr_set_channel(channel={channel}, "
                    f"mode='{before.get('connMode')}', "
                    f"ip='{before.get('ipAddress')}')")

        if "error" in before or "error" in after:
            verdict = (
                "UNVERIFIED - the PUT was sent and returned success, but the "
                "before/after state could not be read back, so whether it "
                "applied is UNKNOWN. Do NOT assume either way: re-read "
                f"/ISAPI/ContentMgmt/InputProxy/channels/{channel} directly.")
        else:
            changed = [f"{k}: {before.get(k)} -> {after.get(k)}"
                       for k in ("connMode", "ipAddress")
                       if before.get(k) != after.get(k)]
            verdict = (
                "APPLIED - post-state read confirms: " + "; ".join(changed)
                if changed else
                "NOT VISIBLE YET - the NVR answered 200 but the post-state "
                "read shows no change. Some firmware silently ignores "
                "channel PUTs, so the write most likely did not take - but "
                "8s may also be too short. Re-read before concluding.")
        return (f"{verdict}\n"
                f"  before: {_describe_channel(before)}\n"
                f"  after:  {_describe_channel(after, vol)}\n"
                f"{_detector_note(after.get('connMode', ''))}\n"
                "The detector needs ~30-60s to settle; re-read the channel "
                "status before drawing any alive/dead conclusion.\n"
                f"{rollback}")

    return hmc.redact(hmc.gated_mutation(
        "nvr_set_channel", args, read_before, render, apply,
        tier="high", snapshot=snapshot, switch=WRITE_SWITCH))


@mcp.tool()
def nvr_set_ipc_autoadd(enable: bool, confirm: str = "") -> str:
    """Turn the recorder's plug-and-play adoption of cameras on or off
    (IPCAddStatus in /ISAPI/System/Network/integrate). CHANGES the recorder:
    preview first, then call again with confirm='<token>'.

    Risk: with adoption on and a wrong stored camera password, the recorder
    keeps trying to adopt every camera it finds, fails to sign in, and locks
    the cameras' admin accounts. The cameras then drop in and out. Turn it on
    only when the PoE camera password stored in the recorder is the right one.

    The same document holds the switches for ONVIF and ISAPI, which this
    connector itself needs, so both are checked after the change. The result
    comes from reading the state again."""
    err = _config_error()
    if err:
        return err
    enable = bool(enable)
    args = {"enable": enable, "confirm": confirm}
    path = "/ISAPI/System/Network/integrate"

    def _read_flags() -> dict:
        """IPCAddStatus plus the lifeline flags. Raises on auth/latch."""
        out = {}
        try:
            root = ET.fromstring(_get(path).text)
            for e in root.iter():
                t = _tag(e.tag)
                if t in ("IPCAddStatus",) + _INTEGRATE_LIFELINE_FIELDS:
                    for c in e.iter():
                        if _tag(c.tag) == "enable":
                            out[t] = (c.text or "").strip()
                            break
        except Exception as e:
            _reraise_fatal(e)
            out["error"] = f"{type(e).__name__}: {e}"
        return out

    def read_before():
        return _read_flags()

    def render(before):
        if "error" in before:
            raise hmc.GateError("REFUSED: cannot read the current integrate settings "
                    f"({before['error']}). Nothing was changed.")
        target = "true" if enable else "false"
        current = before.get("IPCAddStatus")
        if current == target:
            raise hmc.GateError(f"NO CHANGE NEEDED: IPCAddStatus is already {target!r}. "
                    "Nothing to do - not sending a write.")
        lines = [
            f"NVR IPC AUTO-ADD preview @ {datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
            f"  before: IPCAddStatus = {current}",
            f"  after:  IPCAddStatus = {target}",
            "  unchanged (verified after): "
            + ", ".join(f"{k}={before.get(k)}"
                        for k in _INTEGRATE_LIFELINE_FIELDS),
        ]
        if enable:
            lines.append(
                "BLAST RADIUS - HIGH: enabling PnP adoption lets the NVR "
                "try every discovered camera with its stored password. If "
                "that password is wrong, camera accounts get locked and "
                "cameras cycle (userLocked / errorUserNameOrPasswd in the "
                "log). Verify the stored PoE camera password FIRST.")
        else:
            lines.append(
                "BLAST RADIUS: disabling PnP means no channel can ever "
                "self-adopt a camera again - every binding becomes manual and "
                "a camera that re-DHCPs is stranded until rebound by hand.")
        lines.append(
            "LIFELINE: this PUT rewrites the document holding ONVIF/ISAPI "
            "enable. If either were cleared, THIS CONNECTOR would lose its "
            "control path - the post-state read checks both and aborts loudly.")
        lines.append(f"ROLLBACK: nvr_set_ipc_autoadd(enable={not enable})")
        return "\n".join(lines)

    def snapshot():
        ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        p = hmc.snapshot_dir(SNAPSHOTS) / f"integrate-{ts}.xml"
        p.write_text(_get(path).text, encoding="utf-8")
        hmc.mark_snapshot(SNAPSHOTS)
        return str(p)

    def apply():
        before = _read_flags()
        if "error" in before:
            return ("ABORTED before writing: could not read the current "
                    f"integrate settings ({before['error']}).")
        ET.register_namespace("", _NS)
        src = _get(path).text
        root = ET.fromstring(src)
        _assert_ns(root, "integrate")
        for e in root.iter():
            if _tag(e.tag) == "IPCAddStatus":
                for c in e.iter():
                    if _tag(c.tag) == "enable":
                        c.text = "true" if enable else "false"
                        break
        _request("PUT", path,
                 content=_XML_DECL + ET.tostring(root, encoding="unicode"),
                 headers={"Content-Type": "application/xml"})
        time.sleep(3.0)
        after = _read_flags()
        rollback = f"ROLLBACK: nvr_set_ipc_autoadd(enable={not enable})"

        if "error" in after:
            return ("UNVERIFIED - the PUT returned success but the post-state "
                    f"read failed ({after['error']}). Whether it applied is "
                    f"UNKNOWN; re-read {path} directly.\n{rollback}")

        broke = [k for k in _INTEGRATE_LIFELINE_FIELDS
                 if before.get(k) != after.get(k)]
        if broke:
            return ("*** CRITICAL - LIFELINE FLAG CHANGED *** " + ", ".join(
                f"{k}: {before.get(k)} -> {after.get(k)}" for k in broke)
                + "\nThis connector's own control path was disturbed by the "
                "write. Restore it from the NVR's local GUI immediately "
                f"(System > Network > Advanced). Snapshot of the prior "
                f"document is in network/snapshots/{SNAPSHOTS}/.")

        target = "true" if enable else "false"
        if after.get("IPCAddStatus") != target:
            return (f"NOT APPLIED - IPCAddStatus is {after.get('IPCAddStatus')!r}, "
                    f"not the requested {target!r}. This firmware may require a "
                    f"reboot grace for this setting.\n{rollback}")
        return (f"APPLIED - post-state read confirms: IPCAddStatus "
                f"{before.get('IPCAddStatus')} -> {after.get('IPCAddStatus')}. "
                "Lifeline flags ONVIF/ISAPI verified unchanged.\n"
                "Watch the NVR log for errorUserNameOrPasswd / userLocked over "
                f"the next 5 minutes; revert immediately if either appears.\n"
                f"{rollback}")

    return hmc.redact(hmc.gated_mutation(
        "nvr_set_ipc_autoadd", args, read_before, render, apply,
        tier="high", snapshot=snapshot, switch=WRITE_SWITCH))


# ---------------------------------------------------------------------------
# find cameras (read-only)
#
# Read-only in effect: it lists what the recorder can see. It uses POST because
# the search resource needs it, and isapi_get only sends GET.
# ---------------------------------------------------------------------------

# Substrings that mark a real discovered-device entry in a search result, so a
# bare 200 with an empty list is never reported as a find.
_DEVICE_MARKERS = ("<ipAddress>", "<serialNumber>", "<VideoSource>",
                   "<macAddress>", "<model>", "SearchMatchItem")


@mcp.tool()
def nvr_search_devices() -> str:
    """List the cameras the recorder can see on its own PoE ports or network,
    with address and model where given. Read-only.

    Use it to find the real address of a camera whose port has power
    (chanDetectResult=poePortDetecting) but which the recorder won't adopt. An
    empty answer is reported as "found nothing". If the recorder refuses the
    search, use its web page: Camera Management, Online Device."""
    err = _config_error()
    if err:
        return err

    now = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}"
    path = "/ISAPI/ContentMgmt/InputProxy/search"
    body = ("<InputProxySearchDescription>"
            "<searchResultPosition>0</searchResultPosition>"
            "<maxResults>64</maxResults></InputProxySearchDescription>")
    web_ui = (f"Run the search in the NVR web UI at {SCHEME}://{HOST} (Camera "
              "Management -> Online Device, or Custom Add -> Search device) and "
              "read the camera IPs from there. That is a READ, not a change.")

    # Precheck the resource exists (GET capabilities) before POSTing anything.
    try:
        _get(path + "/capabilities")
    except (ISAPIAuthRejected, hmc.GateError):
        raise  # auth/latch problems must surface loudly
    except ISAPIError:
        pass   # capabilities may be absent even where search works; continue

    try:
        r = _post(path, body)
    except (ISAPIAuthRejected, hmc.GateError):
        raise
    except ISAPIError as e:
        if "methodNotAllowed" in str(e) or "notSupport" in str(e):
            return (f"NVR device discovery (read-only) @ {now}\n"
                    "[not offered] This recorder's firmware doesn't let programs start "
                    f"the camera search ({str(e).split(' on ')[0]}). Nothing was searched, so this "
                    "says nothing about any camera, and asking again changes nothing."
                    f"\n\n{web_ui}")
        return hmc.redact(
            f"NVR device discovery (read-only) @ {now}\n"
            f"[--] POST {path}: {e}\n\n{web_ui}")

    text = r.text or ""
    if not (200 <= r.status_code < 300):
        return hmc.redact(
            f"NVR device discovery (read-only) @ {now}\n"
            f"[--] POST {path}: HTTP {r.status_code}\n\n{web_ui}")

    if not any(m in text for m in _DEVICE_MARKERS):
        return hmc.redact(
            f"NVR device discovery (read-only) @ {now}\n"
            f"[ran, {r.status_code}] POST {path} returned NO device entries "
            "(empty result). Cameras on stuck ports are NOT "
            "discoverable from here: they may use a fixed address outside the "
            "recorder's range, and may need a reset at the camera. "
            f"Check in the web UI to be sure:\n{web_ui}")

    return hmc.redact(
        f"NVR device discovery (read-only) @ {now}\n"
        f"[OK {r.status_code}] POST {path} - devices found:\n"
        f"{hmc.cap_output(hmc.redact(text), 6000)}\n\n"
        "Next: for a stuck port whose camera appears here, re-add it with "
        "nvr_set_channel(mode='manual', ip='<the address found>'); if the "
        "post-state read stays offline, the camera may hold another password "
        "than the one stored in the recorder.")


# ---------------------------------------------------------------------------
# per-camera probe through the recorder's own proxy (read-only)
#
# For a camera that keeps dropping out, the camera's own uptime decides: if it
# resets, the camera restarts (power, cable, PoE); if it climbs, only its
# session with the recorder is lost (address conflict, stream load).
# ---------------------------------------------------------------------------

def _extract(xml_text: str, *tags) -> dict:
    out = {}
    try:
        root = ET.fromstring(xml_text)
        for e in root.iter():
            t = _tag(e.tag)
            if t in tags and t not in out:
                out[t] = (e.text or "").strip()
    except Exception:
        pass
    return out


@mcp.tool()
def nvr_camera_probe(channel: int) -> str:
    """Read a camera's own model, firmware and uptime through the recorder's
    per-channel proxy (port 65000 + channel). Read-only. Works only while the
    channel is online and virtual host is enabled on the recorder.

    For a camera that keeps dropping out, run it before and after a drop: an
    uptime that starts again means the camera restarts (power or cable); one
    that keeps climbing means only its session is lost.

    It signs in to the camera with the recorder's user name and password. A
    camera with other ones refuses that once, and isn't tried again."""
    err = _config_error()
    if err:
        return err
    try:
        channel = int(channel)
    except (TypeError, ValueError):
        channel = 0
    if not 1 <= channel <= MAX_CHANNEL:
        return f"channel must be a camera number, 1-{MAX_CHANNEL}"

    base = _proxy_base(channel)
    now = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}"
    out = [f"Camera probe ch{channel} via {base} (read-only) @ {now}"]
    camera = hmc.FailClosedLatch(f"hikvision/camera-{channel}")
    got_anything = False
    for path, tags in (
        ("/ISAPI/System/deviceInfo",
         ("deviceName", "model", "serialNumber", "firmwareVersion")),
        ("/ISAPI/System/status",
         ("deviceUpTime", "upTime", "cpuUtilization", "memoryUsage")),
    ):
        try:
            r = _request("GET", path, base=base, timeout=8.0, camera=camera)
        except (ISAPIAuthRejected, hmc.GateError) as e:
            return f"ERROR nvr_camera_probe ch{channel}: {e}"
        except ISAPIError as e:
            out.append(f"[--] GET {path}: {e}")
            continue
        got_anything = True
        vals = _extract(r.text, *tags)
        if vals:
            out.append(f"[OK] {path}: " +
                       ", ".join(f"{k}={v}" for k, v in vals.items()))
        else:
            out.append(f"[OK] {path}: (200, but none of {tags} present)")

    if not got_anything:
        out.append(
            "\nThe camera did not answer through its proxy. This is expected if "
            f"ch{channel} is currently OFFLINE (proxy listener unbound). Re-run "
            "while the channel shows online, timed to straddle a drop.")
    else:
        out.append(
            "\nTo split reboot vs. session-eviction: run this twice across one "
            "drop. deviceUpTime RESET = camera rebooting (physical); deviceUpTime "
            "CLIMBING = management-session eviction (config-fixable).")
    return hmc.redact("\n".join(out))


# ---------------------------------------------------------------------------
# restart
#
# On a recorder with its own PoE ports, a restart is often the only way to cut
# and restore the power of a port from software.
# ---------------------------------------------------------------------------

def _online_summary() -> dict:
    """Per-channel online/detect map - the before/after evidence for a reboot."""
    out = {}
    try:
        root = ET.fromstring(_get(
            "/ISAPI/ContentMgmt/InputProxy/channels/status").text)
        cur = None
        for e in root.iter():
            t = _tag(e.tag)
            if t == "id":
                cur = (e.text or "").strip()
                out[cur] = {}
            elif cur and t in ("online", "chanDetectResult"):
                out[cur][t] = (e.text or "").strip()
    except Exception as e:
        _reraise_fatal(e)
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def _count_online(sm: dict) -> int:
    return sum(1 for k, v in sm.items()
               if isinstance(v, dict) and v.get("online") == "true")


@mcp.tool()
def nvr_reboot(confirm: str = "") -> str:
    """Restart the recorder. CHANGES a live system: preview first, then call
    again with confirm='<token>'.

    No camera is recorded while it restarts (about 2-5 minutes: the start
    itself, then PoE and adoption for each camera). A recorder with a failing
    disk may not find it again after a restart: check storage_status first. A
    restart cuts the power of the recorder's own PoE ports, which often frees
    a camera stuck at `poePortDetecting`.

    The result compares each channel's online state before and after."""
    err = _config_error()
    if err:
        return err
    args = {"confirm": confirm}

    def read_before():
        return _online_summary()

    def render(before):
        if "error" in before:
            raise hmc.GateError("REFUSED: cannot read channel state for the pre-reboot "
                    f"baseline ({before['error']}). Nothing was changed - a "
                    "reboot with no baseline cannot be verified.")
        n, total = _count_online(before), len(before)
        wedged = [c for c, v in before.items()
                  if isinstance(v, dict)
                  and v.get("chanDetectResult") == "poePortDetecting"]
        lines = [
            f"NVR REBOOT preview @ {datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
            f"  before: {n} of {total} channels online",
            f"  after:  whole NVR restarts; expect ~{n} back within ~2-5 min",
            "",
            "BLAST RADIUS - CRITICAL: every channel stops recording for the "
            "duration.",
            "DISKS: a failing disk is most likely to fail for good at a "
            "restart. Check storage_status first.",
            "PURPOSE: cold power-cycles the PoE ports - the only software fix "
            "for a camera wedged at poePortDetecting"
            + (f" (currently: ch{', ch'.join(wedged)})" if wedged else ""),
            "NOTE: reboot re-runs PnP on every port. Verify IPCAddStatus is "
            "OFF first if you do not want auto-adoption attempts.",
            "ROLLBACK: none - a reboot cannot be undone. It is non-destructive "
            "to configuration; recordings already on disk are retained.",
        ]
        return "\n".join(lines)

    def apply():
        before = _online_summary()
        n_before, total = _count_online(before), len(before)
        _request("PUT", "/ISAPI/System/reboot", content="",
                 headers={"Content-Type": "application/xml"}, timeout=20.0)
        back = hmc.wait_for_reboot(HOST, int(PORT), initial_wait_s=45.0,
                                   timeout_s=300.0)
        if not back:
            return ("REBOOT SENT but the NVR did NOT answer within ~5.5 min. "
                    "It may still be booting (a disk check "
                    "can take longer). Re-check with device_info / "
                    "list_cameras before assuming failure. Do NOT power-cycle "
                    "it by hand yet.")
        time.sleep(60.0)  # let cameras renegotiate PoE + re-adopt
        after = _online_summary()
        if "error" in after:
            return (f"REBOOTED - the NVR is answering again, but the "
                    f"post-state channel read failed ({after['error']}). "
                    "Re-read list_cameras to confirm recovery.")
        n_after = _count_online(after)
        regained = [c for c, v in after.items()
                    if isinstance(v, dict) and v.get("online") == "true"
                    and before.get(c, {}).get("online") != "true"]
        lost = [c for c, v in before.items()
                if isinstance(v, dict) and v.get("online") == "true"
                and after.get(c, {}).get("online") != "true"]
        return (f"APPLIED - NVR rebooted and is answering.\n"
                f"  online before: {n_before}/{total}\n"
                f"  online after:  {n_after}/{total}\n"
                f"  newly online:  {('ch' + ', ch'.join(regained)) if regained else 'none'}\n"
                f"  NOT back yet:  {('ch' + ', ch'.join(lost)) if lost else 'none'}\n"
                "Cameras can take a few more minutes to finish re-adopting; "
                "re-read list_cameras before concluding anything is dead.")

    return hmc.redact(hmc.gated_mutation(
        "nvr_reboot", args, read_before, render, apply, tier="critical",
        switch=WRITE_SWITCH))


option_map.attach(mcp, "hikvision")

if __name__ == "__main__":
    mcp.run()
