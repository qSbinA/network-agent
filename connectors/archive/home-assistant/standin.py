"""A stand-in for Home Assistant, for tests: its REST and WebSocket API on one port of this computer.

start() -> (plain settings, secrets, stop, state). CHECKS says what scripts/selftest_maps.py asks of the map.
"""
import base64
import hashlib
import json
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "made-up-token-0c1d2e3f"
CHECKS = {"deep": ("scan interval of the example integration", "integration.example.scan_interval"),
          "made_up": "quantum toaster brownness level",
          "appears_after": ("unit of measurement of a template sensor", "helper.template.sensor.unit_of_measurement")}

ENTRY = {"entry_id": "abc123", "domain": "example", "title": "Example", "state": "loaded", "supports_options": True}
RESULTS = {
    "config_entries/get": [ENTRY],
    "repairs/list_issues": {"issues": []},
    "manifest/list": [{"domain": "example", "name": "Example"}, {"domain": "template", "name": "Template"}],
    "frontend/get_translations": {"resources": {}},
    "config/entity_registry/list": [{"entity_id": "light.example"}],
    "config/entity_registry/get": {"entity_id": "light.example", "name": "made-up-hidden-value", "icon": None, "area_id": None},
    "get_services": {"light": {"turn_on": {"fields": {"brightness": {}}}}},
    "config/area_registry/list": [{"area_id": "a", "name": "made-up-hidden-value"}],
}
REST = {
    "/api/config": {"version": "2026.1.0", "state": "RUNNING", "time_zone": "Etc/UTC", "currency": "EUR"},
    "/api/config/config_entries/flow_handlers?type=helper": ["template"],
    "/api/states/light.example": {"state": "off"},
}


def start():
    state = {"token": TOKEN, "refused": 0, "open": set(), "posts": [], "services": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, data):
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def body(self):
            return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

        def allowed(self):
            if self.headers.get("Authorization") == "Bearer " + state["token"]:
                return True
            state["refused"] += 1
            self.send(401, {"message": "no"})
            return False

        def do_GET(self):
            if self.path == "/api/websocket":
                return self.websocket()
            if self.allowed():
                self.send(200 if self.path in REST else 404, REST.get(self.path, {}))

        def do_POST(self):
            sent = self.body()
            if not self.allowed():
                return
            if self.path.startswith("/api/services/"):
                state["services"].append((self.path, sent))
                return self.send(200, [])
            kind = "options" if "/options/" in self.path else "helper"
            if self.path.endswith("/flow"):
                state["open"].add(kind)
                if kind == "helper":
                    return self.send(200, {"flow_id": kind, "type": "menu", "step_id": "user", "menu_options": {"sensor": "Template a sensor"}})
                return self.send(200, {"flow_id": kind, "type": "form", "step_id": "init", "data_schema": [{"name": "scan_interval"}]})
            if sent.get("next_step_id") == "sensor":
                return self.send(200, {"flow_id": kind, "type": "form", "step_id": "sensor",
                                       "data_schema": [{"name": "name"}, {"name": "unit_of_measurement"}]})
            state["posts"].append((self.path, sent))  # a form that was filled in
            self.send(400, {})

        def do_DELETE(self):
            if self.allowed():
                state["open"].discard(self.path.rsplit("/", 1)[-1])
                self.send(200, {})

        def websocket(self):
            accept = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
            self.wfile.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
            self.close_connection = True
            self.say({"type": "auth_required"})
            while True:
                message = self.hear()
                if message is None:
                    return
                if message["type"] == "auth":
                    good = message["access_token"] == state["token"]
                    state["refused"] += not good
                    self.say({"type": "auth_ok" if good else "auth_invalid"})
                    if not good:
                        return
                elif message["type"] in RESULTS:
                    self.say({"id": message["id"], "type": "result", "success": True, "result": RESULTS[message["type"]]})
                else:
                    self.say({"id": message["id"], "type": "result", "success": False, "error": {"code": "unknown_command", "message": "no"}})

        def say(self, data):
            body = json.dumps(data).encode()
            size = bytes([len(body)]) if len(body) < 126 else b"\x7e" + struct.pack(">H", len(body))
            self.wfile.write(b"\x81" + size + body)

        def hear(self):
            head = self.rfile.read(2)
            if len(head) < 2:
                return None
            size = head[1] & 127
            if size > 125:
                size = int.from_bytes(self.rfile.read(2 if size == 126 else 8), "big")
            mask = self.rfile.read(4)
            body = bytes(b ^ mask[i % 4] for i, b in enumerate(self.rfile.read(size)))
            if head[0] & 15 != 1:
                self.wfile.write(b"\x88\x00")  # closing
                return None
            return json.loads(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop():
        server.shutdown()
        server.server_close()

    return ({"HOMEASSISTANT_HOST": "127.0.0.1", "HOMEASSISTANT_PORT": str(server.server_address[1])},
            {"HOMEASSISTANT_TOKEN": TOKEN}, stop, state)


def extra_checks(call, root, state):
    """Forms are cancelled, no value is kept, a change is only previewed while changes are off, a refused token is sent once."""
    made = (root / "local" / "maps" / "home-assistant.json").read_text(encoding="utf-8")
    preview = call("ha_call_service", service="light.turn_on", data='{"entity_id": "light.example"}')
    state["token"] = "another-made-up-token"
    first = call("ha_status")
    call("ha_status")
    call("refresh_map")
    return [("every form that was opened is cancelled, none was filled in", not state["open"] and not state["posts"], state),
            ("the map holds no value and no token", "made-up-hidden-value" not in made and TOKEN not in made, made[:300]),
            ("with changes off a service is previewed only", "PREVIEW" in preview and not state["services"], preview),
            ("a refused token is sent once", state["refused"] == 1, "%r | %s" % (state["refused"], first))]
