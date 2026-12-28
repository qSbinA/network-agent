"""A stand-in for the HT813, for tests: its sign-in, four settings pages and status page on this computer.

start() -> (plain settings, secrets, stop, state). CHECKS says what scripts/selftest_maps.py asks of the map.
"""
import base64
import socketserver
import threading
import urllib.parse

PASSWORD = "made-up-Pass-4471"
CHECKS = {"deep": ("how many rings before the landline port answers", "fxo.P798"),
          "made_up": "quantum toaster brownness level", "appears_after": None}

NAMED = {
    "basic": [("P10", "Time Zone")],
    "advanced": [("P28115", "WAN Side Blacklist"), ("P192", "Firmware Server Path")],
    "fxs": [("P853", "Caller ID Scheme")],
    "fxo": [("P798", "Number of Rings"), ("P3304", "Stage Method (1 or 2)")],
}
PATHS = {"/cgi-bin/config2": "basic", "/cgi-bin/config": "advanced", "/cgi-bin/config_a1": "fxs", "/cgi-bin/config_a2": "fxo"}


def _values():
    pages = {}
    for n, (page, named) in enumerate(NAMED.items()):
        values = {p: {"P28115": "198.51.100.7", "P853": "ETSI-FSK"}.get(p, "4") for p, _ in named}
        for i in range(45):
            values["P%d" % (7000 + n * 100 + i)] = "1"
        pages[page] = values
    return pages


def _page(page, values):
    labels = dict(NAMED[page])
    rows = ["<tr><td><b>%s:</b></td><td><input type=\"text\" name=\"%s\" value=\"%s\"></td></tr>"
            % (labels.get(p, "Spare setting %s" % p), p, v) for p, v in values.items()]
    if page == "advanced":  # as on the real page: a second copy of the WAN blacklist, commented out
        rows.append("<!-- <tr><td><b>Old Blacklist:</b></td><td><input type=\"text\" name=\"P28115\" value=\"\"></td></tr> -->")
    return ("<html><body><form name=\"gs\" action=\"update\" method=\"post\"><table>%s</table>"
            "<input type=\"hidden\" name=\"session_token\" value=\"deadbeef\">"
            "<input type=\"hidden\" name=\"gnkey\" value=\"0b82\"></form></body></html>" % "".join(rows))


STATUS = ("<html><body><table><tr><td align=right><b>Product Model:</b></td><td>HT813</td></tr>"
          "<tr><td align=right><b>Software Version:</b></td><td>%s</td></tr></table></body></html>")


def start():
    state = {"pages": _values(), "version": "1.0.13.11", "posts": [], "logins": 0}

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            method, path = self.rfile.readline().decode().split()[:2]
            headers = {}
            while True:
                line = self.rfile.readline().decode().strip()
                if not line:
                    break
                key, _, value = line.partition(":")
                headers[key.lower()] = value.strip()
            body = self.rfile.read(int(headers.get("content-length") or 0)).decode()
            extra, text = "", "<html></html>"
            signed_in = "session_id=abc" in headers.get("cookie", "")
            if path == "/cgi-bin/login":
                text = "<input name=\"session_token\" value=\"\"><input name=\"gnkey\" value=\"0b82\">"
            elif path == "/cgi-bin/dologin":
                state["logins"] += 1
                sent = dict(urllib.parse.parse_qsl(body))
                if base64.b64decode(sent.get("P2", "")).decode() == PASSWORD:
                    extra = "Set-Cookie: session_id=abc; path=/\r\n"
            elif not signed_in:
                text = "<form action=\"dologin\"></form>"
            elif path == "/cgi-bin/index":
                text = STATUS % state["version"]
            elif path == "/cgi-bin/update":
                pairs = urllib.parse.parse_qsl(body, keep_blank_values=True)
                state["posts"].append(pairs)
                for page, values in state["pages"].items():
                    values.update({k: v for k, v in pairs if k in values})  # a later pair wins, as on the device
                text = "<html>Your configuration changes have been saved.</html>"
            elif path in PATHS:
                text = _page(PATHS[path], state["pages"][PATHS[path]])
            payload = text.encode()
            self.wfile.write(("HTTP/1.0 200 OK\r\n%sContent-Length: %d\r\nConnection: close\r\n\r\n" % (extra, len(payload))).encode() + payload)

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop():
        server.shutdown()
        server.server_close()

    return ({"HT813_HOST": "127.0.0.1", "HT813_PORT": str(server.server_address[1]), "HT813_USERNAME": "admin"},
            {"HT813_PASSWORD": PASSWORD}, stop, state)


def prepare(root, plain, secrets):
    """This test saves a setting on the stand-in, so changes are on in its temporary folder."""
    env = root / ".env"
    env.write_text(env.read_text(encoding="utf-8").replace("AGENT_MAY_CHANGE=no", "AGENT_MAY_CHANGE=yes"), encoding="utf-8")


def extra_checks(call, root, state):
    """Saving a setting may not overwrite the WAN blacklist with the commented-out copy of it."""
    before = state["pages"]["advanced"]["P28115"]
    out = call("ht813_set_config", page="advanced", changes={"P192": "fw.example.com"})
    token = out.partition("confirm='")[2].split("'")[0]
    applied = call("ht813_set_config", page="advanced", changes={"P192": "fw.example.com"}, confirm=token) if token else out
    return [("saving a setting keeps the WAN blacklist, and sends it once",
             bool(state["posts"]) and state["pages"]["advanced"]["P28115"] == before
             and sum(k == "P28115" for k, _ in state["posts"][-1]) == 1, "%s | %r" % (applied, state["pages"]["advanced"]["P28115"]))]
