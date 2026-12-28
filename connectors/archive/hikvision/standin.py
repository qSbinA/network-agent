"""A stand-in for a Hikvision recorder with one camera, for tests: digest sign-in, a small web program and a few ISAPI
documents on this computer. The camera's own port (650NN on a real recorder) is a second port here.

start() -> (plain settings, secrets, stop, state). CHECKS says what scripts/selftest_maps.py asks of the map.
"""
import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PASSWORD = "made-up-Pass-5520"
CHECKS = {"deep": ("disk sleep standby", "isapi.ContentMgmt.Storage.extension.enableDormant"),
          "made_up": "quantum toaster brownness level",
          "appears_after": ("wireless network password key", "web.network.basicWifi")}
NS = "http://www.hikvision.com/ver20/XMLSchema"


def _xml(root, body):
    return '<?xml version="1.0" encoding="UTF-8"?><%s version="2.0" xmlns="%s">%s</%s>' % (root, NS, body, root)


RECORDER = {
    "System/deviceInfo": _xml("DeviceInfo", "<model>EXAMPLE-NVR</model><deviceName>Recorder</deviceName><firmwareVersion>V1.0.0</firmwareVersion>"),
    "System/capabilities": _xml("DeviceCap", "<isSupportWifi>true</isSupportWifi>"),
    "ContentMgmt/Storage/extension": _xml("Extension", "<LoopEnable>true</LoopEnable><enableDormant>false</enableDormant>"),
    "ContentMgmt/InputProxy/channels/status": _xml("InputProxyChannelStatusList", "<InputProxyChannelStatus><id>1</id><online>true</online></InputProxyChannelStatus>"),
}
CAMERA = {
    "System/deviceInfo": _xml("DeviceInfo", "<model>EXAMPLE-CAM</model><firmwareVersion>V2.0.0</firmwareVersion>"),
    "Image/channels/1": _xml("ImageChannel", '<IrcutFilter><IrcutFilterType>auto</IrcutFilterType></IrcutFilter>'),
    "Image/channels/1/capabilities": _xml("ImageChannel", '<IrcutFilter><IrcutFilterType opt="day,night,auto,schedule">auto</IrcutFilterType>'
                                                          '<Schedule><scheduleType opt="day,night">day</scheduleType></Schedule></IrcutFilter>'),
}
FIELDS = "".join('<li class="item"><span>Spare setting %d</span><input type="text" ng-model="oWifi.iSpare%d"/></li>' % (i, i) for i in range(12))
WEB = {
    "i18n/en/Config.json": json.dumps({"network": "Network", "wifi": "Wi-Fi"}),
    "i18n/en/Common.json": "{}",
    "script/isapi/device.js": "",
    "script/common/menu.js": "",
    "page/common/menu.asp": '<div name="network"><div><span ng-bind="oLan.network"></span></div><div name="basicWifi"><span ng-bind="oLan.wifi"></span></div></div>',
    "page/config/network/basicWifi.asp": '<div><ul><li class="item"><span>Security mode</span><select ng-model="oWifi.szMode"><option value="none">none</option>'
                                         '<option value="wep">WEP</option></select></li><li class="item" ng-show="oWifi.szMode==\'wep\'">'
                                         '<span>Wireless password key</span><input type="password" ng-model="oWifi.szKey"/></li>%s</ul></div>' % FIELDS,
}


def _handler(documents, state, who):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, text="", headers=()):
            body = text.encode("utf-8")
            self.send_response(code)
            for k, v in headers:
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def signed_in(self):
            sent = self.headers.get("Authorization", "")
            if not sent.startswith("Digest "):
                return False
            a = {k: v.strip('"') for k, v in re.findall(r'(\w+)=("[^"]*"|[^,]+)', sent)}

            def md5(text):
                return hashlib.md5(text.encode()).hexdigest()
            want = md5(":".join([md5("%s:stand-in:%s" % (a.get("username"), PASSWORD)), a.get("nonce", ""), a.get("nc", ""),
                                 a.get("cnonce", ""), a.get("qop", ""), md5("%s:%s" % (self.command, a.get("uri")))]))
            ok = a.get("response") == want and not (who == "camera" and state["camera_refuses"])
            if not ok:
                state["refused_" + who] += 1
            return ok

        def do_GET(self):
            path = self.path.split("?")[0].lstrip("/")
            if path.startswith("doc/"):  # the web program is open without a sign-in
                text = WEB.get(path[4:])
                return self.send(200 if text is not None else 404, text or "")
            if not self.signed_in():
                return self.send(401, "", [("WWW-Authenticate", 'Digest realm="stand-in", nonce="abc123", qop="auth"')])
            text = documents.get(path[len("ISAPI/"):])
            self.send(200 if text is not None else 403, text or "<statusString>notSupport</statusString>")

    return Handler


def start():
    state = {"camera_refuses": False, "refused_recorder": 0, "refused_camera": 0}
    servers = []
    for who, documents in (("recorder", RECORDER), ("camera", CAMERA)):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(documents, state, who))
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
    state["camera_port"] = servers[1].server_address[1]

    def stop():
        for server in servers:
            server.shutdown()
            server.server_close()

    plain = {"HIKVISION_HOST": "127.0.0.1", "HIKVISION_PORT": str(servers[0].server_address[1]), "HIKVISION_USERNAME": "admin",
             "STANDIN_CAMERA_PORT": str(state["camera_port"])}
    return plain, {"HIKVISION_PASSWORD": PASSWORD}, stop, state


def patch(project, plain):
    """A camera's port follows from its channel number; here it is the stand-in's second port."""
    path = project / "connectors" / "archive" / "hikvision" / "server.py"
    text = path.read_text(encoding="utf-8")
    changed = text.replace("65000 + int(channel)", plain["STANDIN_CAMERA_PORT"])
    assert changed != text, "the camera's port is made somewhere else now: correct standin.py"
    path.write_text(changed, encoding="utf-8")


def extra_checks(call, root, state):
    """A camera that refuses the password is asked once, and the recorder's tools go on."""
    state["camera_refuses"] = True
    first = call("refresh_map")
    second = call("refresh_map")
    info = call("device_info")
    return [("a camera that refuses the password is asked once only", state["refused_camera"] - state["refused_recorder"] <= 1
             and state["refused_camera"] <= 2, "%s | %s | %r" % (first[-200:], second[-200:], state)),
            ("the recorder's tools go on after it", "EXAMPLE-NVR" in info, info)]
