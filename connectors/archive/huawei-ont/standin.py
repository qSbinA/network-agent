"""A stand-in for a Huawei fibre modem, for tests: its sign-in, web menu, label file, two pages and configuration file
on this computer.

start() -> (plain settings, secrets, stop, state). CHECKS says what scripts/selftest_maps.py asks of the map.
"""
import base64
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PASSWORD = "made-up-Pass-8830"
CHECKS = {"deep": ("how long does a device keep its DHCP address", "config.LANDevice.LANHostConfigManagement.DHCPLeaseTime"),
          "made_up": "quantum toaster brownness level",
          "appears_after": ("reserve a fixed ip address for one device", "menu.dhcpstatic.ipAddr")}

CONFIG = """<InternetGatewayDeviceConfig><InternetGatewayDevice>
<LANDevice NumberOfInstances="1"><LANDeviceInstance InstanceID="1">
<LANHostConfigManagement DHCPServerEnable="1" DHCPLeaseTime="86400" MinAddress="192.0.2.2" MaxAddress="192.0.2.200"/>
<WLANConfiguration SSID="x" KeyPassphrase="made-up-key" Channel="1" Enable="1"/>
</LANDeviceInstance></LANDevice>
<Time NTPServer1="ntp.example.com" LocalTimeZone="x"/>
</InternetGatewayDevice></InternetGatewayDeviceConfig>"""
MENU = ('<script>var menuArray = [{name: "LAN", url: "", subMenus: [{name: "DHCP Server", url: "html/bbsp/dhcpservercfg/dhcp2.asp"},'
        '{name: "DHCP Static Address", url: "html/bbsp/dhcpstatic/dhcpstatic.asp"},{name: "Time", url: "html/ssmp/time/time.asp"}]}];</script>')
LABELS = """var page_language = {
 'lease': 'Lease Time', 'start': 'Start IP Address', 'ip': 'IP Address', 'mac': 'MAC Address', 'ntp': 'NTP Server'
};
"""
PAGES = {
    "/html/bbsp/dhcpservercfg/dhcp2.asp": """<html><script>var t = page_language; var o = "InternetGatewayDevice.LANDevice.1.LANHostConfigManagement";</script><body>
<form><li id="leaseTime" RealType="TextBox" DescRef="lease" BindField="x.DHCPLeaseTime"></li>
<li id="startIp" RealType="TextBox" DescRef="start" BindField="x.MinAddress"></li></form></body></html>""",
    "/html/bbsp/dhcpstatic/dhcpstatic.asp": """<html><script>var t = page_language; var ShowButtonFlag = true;
var o = "InternetGatewayDevice.LANDevice.1.LANHostConfigManagement.DHCPStaticAddress.";
function setControl(index)
{
    setDisplay('TableConfigInfo', 1);
}

function nothing() {}
</script><body><form id="TableConfigInfo" style="display:none;">
<li id="ipAddr" RealType="TextBox" DescRef="ip" BindField="y.Yiaddr"></li>
<li id="macAddr" RealType="TextBox" DescRef="mac" BindField="y.Chaddr"></li></form></body></html>""",
    "/html/ssmp/time/time.asp": """<html><script>var t = page_language;</script><body>
<form><li id="ntpServer" RealType="TextBox" DescRef="ntp" BindField="x.NTPServer1"></li></form></body></html>""",
    "/html/ssmp/deviceinfo/deviceinfo.asp": '<script>var info = new stDeviceInfo("EXAMPLE-ONT", "x", "y", "V5R022C00");</script>',
    "/html/ssmp/cfgfile/cfgfileroot.asp": '<input type="hidden" name="onttokenBackup" value="0a1b2c">',
    "/html/ssmp/common/StartFileLoad.asp": "ok",
    "/index.asp": "<html>Welcome</html>",
    "/frame.asp": MENU,
    "/resource/english/ssmpdes.js": LABELS,
}
SIGN_IN = '<html><input id="txt_Password"></html>'


def start():
    state = {"password": PASSWORD, "session": 0, "logins": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, text, code=200, cookie=""):
            body = text.encode("utf-8")
            self.send_response(code)
            if cookie:
                self.send_header("Set-Cookie", cookie + "; path=/")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def signed_in(self):
            return "stand_in=s%d" % state["session"] in self.headers.get("Cookie", "") and state["session"] > 0

        def do_GET(self):
            path = self.path.split("?")[0]
            if not self.signed_in():
                return self.send(SIGN_IN)
            self.send(PAGES.get(path, "not here"), 200 if path in PAGES else 404)

        def do_POST(self):
            path = self.path.split("?")[0]
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            if path == "/asp/GetRandCount.asp":
                return self.send("0123456789abcdef0123456789abcdef")
            if path == "/login.cgi":
                state["logins"] += 1
                sent = dict(urllib.parse.parse_qsl(body))
                if base64.b64decode(sent.get("PassWord", "")).decode() == state["password"]:
                    state["session"] += 1
                    return self.send("", cookie="stand_in=s%d" % state["session"])
                return self.send(SIGN_IN)
            if path == "/cfgfiledown.cgi" and self.signed_in():
                return self.send(CONFIG)
            self.send(SIGN_IN)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop():
        server.shutdown()
        server.server_close()

    return ({"MODEM_HOST": "127.0.0.1", "MODEM_PORT": str(server.server_address[1]), "MODEM_USERNAME": "admin"},
            {"MODEM_PASSWORD": PASSWORD}, stop, state)


def extra_checks(call, root, state):
    """A search never signs in, the map holds no key, and a refused password is sent once."""
    before = state["logins"]
    call("find_option", words="change the wifi channel")
    made = (root / "local" / "maps" / "huawei-ont.json").read_text(encoding="utf-8")
    after_search = state["logins"]
    state["password"], state["session"] = "another-made-up-one", 0  # the session ends and the password is no longer right
    first = call("refresh_map")
    call("refresh_map")
    return [("the map was made with one sign-in, and a search adds none", before == 1 and after_search == 1, state),
            ("the map holds no key and no value", "made-up-key" not in made and "ntp.example.com" not in made and "86400" not in made, made[:300]),
            ("a refused password is sent once", state["logins"] == 2, "%r | %s" % (state, first[-300:]))]
