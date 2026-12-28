"""A made-up Site Manager API for scripts/selftest_maps.py. The real address is fixed in the server, so a throwaway copy
of it is patched to point here. Everything listens on this computer; nothing is real."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "made-up-cloud-key-5520"
CHECKS = {
    "deep": ("when was the internet down in the last days", "isp.downtime"),
    "made_up": "quantum flux capacitor warp",
    "appears_after": ("sd-wan routing between hubs and spokes", "sd-wan.routing"),
}
ANSWERS = {
    "/v1/hosts": {"data": [{"id": "host1", "type": "console", "latestBackupTime": "2030-01-01", "isBlocked": False,
                            "reportedState": {"name": "Console", "hardware": {"firmwareVersion": "4.4.4"}, "controller_secret": "made-up-inner-secret"},
                            "userData": {"email": "person@example.com"}}]},
    "/v1/sites": {"data": [{"meta": {"name": "Site"}, "statistics": {"counts": {"totalDevice": 3, "offlineDevice": 0}, "percentages": {"wanUptime": 100}}}]},
    "/v1/devices": {"data": [{"devices": [{"name": "Switch", "status": "online"}]}]},
    "/v1/isp-metrics/5m": {"data": [{"periods": [{"metricTime": "2030-01-01T00:00:00Z", "data": {"wan": {"avgLatency": 5, "downtime": 0, "packetLoss": 0}}}]}]},
    "/v1/sd-wan-configs": {"data": []},
    "/v1/connector/consoles/host1/network/integration/v1/info": {"applicationVersion": "9.9.9"},
}
_STATE = {"keys": []}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        _STATE["keys"].append(self.headers.get("X-API-Key"))
        answer = ANSWERS.get(self.path.split("?")[0])
        status = 401 if self.headers.get("X-API-Key") != _STATE["key"] else 200 if answer is not None else 404
        data = json.dumps(answer if status == 200 else {}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start():
    _STATE.update(keys=[], key=KEY)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop():
        server.shutdown()
        server.server_close()

    return {"STANDIN_URL": "http://127.0.0.1:%d/" % server.server_address[1]}, {"UNIFI_CLOUD_API_KEY": KEY}, stop, _STATE


def patch(project, plain):
    path = project / "connectors" / "archive" / "unifi-cloud" / "server.py"
    text = path.read_text(encoding="utf-8")
    fixed = 'API = "https://api.ui.com/"'
    if fixed not in text:
        raise RuntimeError("the server no longer holds its address the way the stand-in expects; nothing is started")
    path.write_text(text.replace(fixed, 'API = "%s"' % plain["STANDIN_URL"]), encoding="utf-8")


def extra_checks(call, root, state):
    maps = "".join(p.read_text(encoding="utf-8") for p in (root / "local" / "maps").glob("*.json"))
    status = call("cloud_status")
    listed = call("cloud_read", path="v1/hosts")
    state["key"] = "changed"  # the key stops working: one try, then none
    before = len(state["keys"])
    first, second = call("cloud_status"), call("cloud_status")
    return [("status is read", "UniFi OS 4.4.4" in status, status),
            ("no key and no secret value in the map", not any(x in maps for x in (KEY, "made-up-inner-secret")), ""),
            ("no mail address and no secret value in an answer", "person@example.com" not in listed and "made-up-inner-secret" not in listed, listed),
            ("a refused key is tried once and then never", len(state["keys"]) == before + 1 and "REFUSED" in first and "STOPPED" in second,
             "%d tries\n%s\n%s" % (len(state["keys"]) - before, first, second))]
