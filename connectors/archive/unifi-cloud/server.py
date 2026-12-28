#!/usr/bin/env python3
"""UniFi cloud MCP server: the Site Manager API (api.ui.com), which also answers when nobody is at home.

Reads only, with a read-only API key: cloud_status, cloud_list, cloud_isp and cloud_read. The last one also reaches the
apps of a console through the cloud (connector). The key is sent to api.ui.com and nowhere else: no setting can change
that address. A refused key sets a latch and is never tried again. find_option and refresh_map: map_source.py.
"""
import os
import re
import sys
from pathlib import Path

import httpx
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
import home_mcp_common as hmc  # noqa: E402
import option_map  # noqa: E402
import unifi_api  # noqa: E402

API = "https://api.ui.com/"
INSTRUCTIONS = """UniFi cloud, Site Manager API: the consoles, sites, devices and the internet line as the cloud sees them. Works away
from home. Reads only; at home the local servers know more. Not sure where an option is: find_option first.
cloud_status sums it up, cloud_list lists, cloud_isp shows latency, loss and outages, cloud_read reads any other address,
also Network's official API through the cloud: connector/consoles/<host id>/network/integration/v1/sites.
Settings of the cloud itself (people, SD-WAN, API keys) are changed in the web page, unifi.ui.com."""
KINDS = {"hosts": "v1/hosts", "sites": "v1/sites", "devices": "v1/devices", "sd-wan": "v1/sd-wan-configs"}
PERSONAL = re.compile(r"mail|fullName|firstName|lastName|username|owner$|avatar|picture", re.I)
PAGES = 100

mcp = FastMCP("unifi-cloud", instructions=INSTRUCTIONS)
_latch = hmc.FailClosedLatch("unifi-cloud")


def get(path, **params):
    """A GET at api.ui.com, all pages of it."""
    key = os.environ.get("UNIFI_CLOUD_API_KEY")
    if not key:
        raise unifi_api.UniFiError("ERROR: no API key:  %s" % hmc.configure_line("unifi-cloud"))
    try:
        _latch.check()
    except hmc.GateError as e:
        raise unifi_api.UniFiError(e.user_message)
    out = None
    for _ in range(PAGES):
        try:
            r = httpx.get(API + path.lstrip("/"), params=params or None, headers={"X-API-Key": key, "Accept": "application/json"}, timeout=30)
        except httpx.HTTPError as e:
            raise unifi_api.UniFiError("ERROR: api.ui.com doesn't answer (%s)." % type(e).__name__)
        # A 403 for one address can also mean that this key may not see it: only the general list decides about the key
        if r.status_code == 401 or (r.status_code == 403 and path.strip("/") == KINDS["hosts"]):
            _latch.record_rejection("HTTP %d from api.ui.com" % r.status_code)
            raise unifi_api.UniFiError("REFUSED: api.ui.com doesn't accept the API key, and it is not tried again. Make a new read-only key at unifi.ui.com, "
                                       "then:  %s  and:  %s" % (hmc.configure_line("unifi-cloud"), hmc.unlock_line("unifi-cloud")), r.status_code)
        if r.status_code >= 300:
            raise unifi_api.UniFiError("ERROR: HTTP %d for %s: %s" % (r.status_code, path, hmc.redact(r.text[:200])), r.status_code)
        page = r.json()
        if out is None:
            out = page
        else:
            out["data"] += page.get("data") or []
        if not (isinstance(page, dict) and page.get("nextToken") and isinstance(page.get("data"), list) and page["data"]):
            break
        params = {**params, "nextToken": page["nextToken"]}
    return out


def private(value):
    """Without names and mail addresses of people."""
    if isinstance(value, dict):
        return {k: private(v) for k, v in value.items() if isinstance(v, bool) or not PERSONAL.search(k)}
    return [private(v) for v in value] if isinstance(value, list) else value


@mcp.tool()
def cloud_status() -> str:
    """The cloud's view: is the console connected, its version, devices offline or with updates, internet line, open problems."""
    def read():
        out = []
        for h in get(KINDS["hosts"])["data"]:
            r = h.get("reportedState") or {}
            out.append("%s: UniFi OS %s, %s, last backup in the cloud %s" % (r.get("name"), (r.get("hardware") or {}).get("firmwareVersion"), r.get("state") or "state not reported", h.get("latestBackupTime") or "none"))
        for s in get(KINDS["sites"])["data"]:
            t, meta = s.get("statistics") or {}, s.get("meta") or {}
            c = t.get("counts") or {}
            out.append("Site %s: %s devices, %s offline, %s with an update; %s wifi and %s wired clients; internet up %s %%, open internet problems %d" % (
                meta.get("desc") or meta.get("name"), c.get("totalDevice"), c.get("offlineDevice"), c.get("pendingUpdateDevice"), c.get("wifiClient"), c.get("wiredClient"),
                (t.get("percentages") or {}).get("wanUptime"), len(t.get("internetIssues") or [])))
        return "\n".join(out) or "the account shows no console"
    return unifi_api.guard(read)


@mcp.tool()
def cloud_list(what: str, search: str = "") -> str:
    """List hosts (consoles), sites, devices or sd-wan. `search` keeps only what contains that text."""
    def read():
        if what not in KINDS:
            return "ERROR: what must be one of: " + ", ".join(KINDS)
        rows = get(KINDS[what])["data"]
        if what == "devices":
            rows = [{k: d.get(k) for k in ("name", "model", "productLine", "status", "ip", "version", "firmwareStatus", "updateAvailable")} for h in rows for d in h.get("devices") or []]
        if what == "hosts":
            rows = [{"id": h.get("id"), "type": h.get("type"), **{k: v for k, v in (h.get("reportedState") or {}).items() if k in ("name", "version", "state", "releaseChannel", "timezone")}} for h in rows]
        rows = [unifi_api.text(unifi_api.clean(private(r))) for r in rows]
        rows = [r for r in rows if search.lower() in r.lower()]
        return "%d %s\n%s" % (len(rows), what, "\n".join(rows))
    return unifi_api.guard(read)


@mcp.tool()
def cloud_isp(period: str = "24h") -> str:
    """The internet line over time: latency, packet loss, downtime, speed. period: 24h (every 5 minutes, summed up per
    hour) or 7d or 30d (per hour, summed up per day)."""
    def read():
        if period not in ("24h", "7d", "30d"):
            return "ERROR: period must be 24h, 7d or 30d"
        out = []
        for site in get("v1/isp-metrics/" + ("5m" if period == "24h" else "1h"), duration=period)["data"]:
            groups = {}
            for p in site.get("periods") or []:
                groups.setdefault(p["metricTime"][:13 if period == "24h" else 10], []).append(p["data"].get("wan") or {})
            for t, rows in sorted(groups.items()):
                def mean(k):
                    v = [r[k] for r in rows if r.get(k) is not None]
                    return sum(v) / len(v) if v else 0
                out.append("%s UTC  latency %.0f ms (max %.0f)  loss %.1f %%  downtime %.0f  uptime %.1f %%" % (t, mean("avgLatency"), max((r.get("maxLatency") or 0 for r in rows), default=0), mean("packetLoss"), sum(r.get("downtime") or 0 for r in rows), mean("uptime")))
        return "\n".join(out) or "no measurements in that time"
    return unifi_api.guard(read)


@mcp.tool()
def cloud_read(path: str, field: str = "") -> str:
    """Read any other address of api.ui.com: v1/hosts/<id>, v1/sites, v1/sd-wan-configs/<id>/status, or an app of a
    console through the cloud: v1/connector/consoles/<host id>/network/integration/v1/sites. `field` keeps one part."""
    def read():
        p = path.strip().lstrip("/")
        if p.startswith("connector/"):
            p = "v1/" + p
        if not re.match(r"(v1|ea)/[\w./:?=&-]+$", p) or hmc.climbs(p):
            return "REFUSED: only addresses below v1/ and ea/ of api.ui.com."
        value = unifi_api.clean(private(get(p)))
        for k in [k for k in field.split(".") if k]:
            value = [v.get(k) if isinstance(v, dict) else None for v in value] if isinstance(value, list) else value.get(k) if isinstance(value, dict) else None
        return value
    return unifi_api.guard(read)


option_map.attach(mcp, "unifi-cloud", title="the UniFi cloud (unifi.ui.com)")

if __name__ == "__main__":
    mcp.run()
