"""A made-up console for scripts/selftest_maps.py, with the three UniFi recipes switched on and a made-up copy of the
tool lists that their packages ship. Everything listens on this computer; nothing is real."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "common"))
import standin_console  # noqa: E402

SYSTEMS = {"unifi-network": ("UNIFI_NETWORK", "unifi_network_mcp", "unifi-network-mcp", "0.62.1"),
           "unifi-access": ("UNIFI_ACCESS", "unifi_access_mcp", "unifi-access-mcp", "0.15.1"),
           "unifi-protect": ("UNIFI_PROTECT", "unifi_protect_mcp", "unifi-protect-mcp", "0.22.1")}
CHECKS = {
    "deep": ("block ads for the whole network", "page.settings.cybersecure.protection.adBlocking"),
    "made_up": "quantum flux capacitor warp",
    "appears_after": ("how long the door operator delays before it opens", "hub.aux_delay_dry"),
    "systems": [("unifi-network", "block ads advertisements", "page.settings.cybersecure.protection.adBlocking"),
                ("unifi-access", "how long the lock stays open after an unlock", "hub.hold_relay_seconds"),
                ("unifi-protect", "night vision infrared", "camera.ispSettings.irLedMode")],
}


def _tool(name, title, read=False):
    return {"name": name, "description": title + ".", "annotations": {"title": title, "readOnlyHint": read, "destructiveHint": False},
            "permission_action": "read" if read else "update", "risk": "none"}


TOOLS = {
    "unifi-network": [_tool("unifi_update_wlan", "Update a WiFi network"), _tool("unifi_get_wlan_details", "Read a WiFi network", True), _tool("unifi_tool_index", "Index", True)],
    "unifi-access": [_tool("access_update_device_config", "Update the config of a device"), _tool("access_list_users", "List users", True)],
    "unifi-protect": [_tool("protect_update_camera_settings", "Update the settings of a camera"), _tool("protect_toggle_recording", "Switch recording")],
}


def _network_pages():
    entries = [("network.settings.cybersecure.protection.adBlocking", "Ad Blocking", "Blocks advertisements on the chosen networks with DNS"),
               ("network.settings.wifi.record.macAddressFilter", "MAC Address Filter", "Only the listed devices may join")]
    entries += [("network.settings.filler.item%d" % i, "Filler %d" % i, "Made-up entry number %d" % i) for i in range(120)]
    entry = ('var a={id:"network",kind:"app",title:"Network",body:"The app"};r.u=e=>"js/"+e+"."+{101:"aaaaaaaaaaaaaaaaaaaa"}[e]+".js";'
             'r.miniCssF=1;(0,o.A7)(()=>Promise.all([r.e(101)]).then(x));')
    chunk = "".join('{id:"%s",kind:"setting",title:"%s",body:"%s"},' % e for e in entries)
    return entry, chunk


def _routes():
    entry, chunk = _network_pages()
    net = "/proxy/network/api/s/default/"
    v2 = "/proxy/network/v2/api/site/default/"
    access = "/proxy/access/api/v2/"
    apps = {"apps": [{"name": "network", "version": "9.9.9", "ui": {"entrypoint": "react/main.js"}},
                     {"name": "access", "version": "3.3.3", "ui": {"entrypoint": "main.js"}},
                     {"name": "protect", "version": "6.6.6", "ui": {}}]}
    js = "application/javascript"
    camera = {"name": "Camera", "featureFlags": {"hasLedIr": True, "hasMic": True}, "ispSettings": {"irLedMode": "auto"},
              "recordingSettings": {"mode": "always", "retentionDurationMs": 0}, "micVolume": 50, "isMicEnabled": True}
    nothing = {"trigger_categories": [], "action_categories": []}
    hub = {"capabilities": ["is_hub", "double_badge"], "configs": [{"key": "hold_relay_seconds", "value": "5"}, {"key": "aux_delay_dry", "value": "0"},
                                                                  {"key": "aux_mode_dry", "value": ""}, {"key": "alias", "value": "Hub"}]}
    return {
        "/api/system": {"hardware": {"shortname": "made-up"}},
        "/api/apps": apps,
        "/app-assets/network/react/main.js": (js, entry),
        "/app-assets/network/react/js/101.aaaaaaaaaaaaaaaaaaaa.js": (js, chunk),
        "/app-assets/access/main.js": (js, 'var t={"time_format":"Time format"};'),
        net + "rest/networkconf": {"data": [{"purpose": "corporate", "name": "Default", "vlan_enabled": False}]},
        net + "rest/wlanconf": {"data": [{"name": "Home", "x_passphrase": "made-up-wifi-secret", "enabled": True}]},
        net + "rest/setting": {"data": [{"key": "mgmt", "x_ssh_password": "made-up-ssh-secret", "led_enabled": True}]},
        net + "stat/device": {"data": [{"name": "Switch", "led_override": "default"}]},
        v2 + "described-features": [{"name": "ZONE_BASED_FIREWALL", "feature_exists": True}],
        v2 + "firewall-policies": [], v2 + "firewall/zone": [], v2 + "content-filtering": [], v2 + "global/config/network": {},
        access + "settings": {"data": {"time_format": "24h", "pin_code_length": 4, "auto_update_device": False}},
        access + "devices": {"data": [[hub]]},
        access + "access_policies": {"data": []}, access + "schedules": {"data": []}, access + "holiday_groups": {"data": []},
        access + "door_groups": {"data": []}, access + "visitors": {"data": []}, access + "users": {"data": []},
        "/proxy/protect/api/bootstrap": {"cameras": [camera], "nvr": {"timeFormat": "24h", "systemInfo": {"ustorage": {"disks": [{"state": "normal"}]}}}},
        "/api/v2/alarms/network/manifest": nothing, "/api/v2/alarms/access/manifest": nothing, "/api/v2/alarms/protect/manifest": nothing,
    }


_ADDRESS = []  # start() keeps it for prepare(), which writes the settings of the three recipes


def start():
    host, port, stop, state = standin_console.start(_routes())
    _ADDRESS.append((host, port))
    return {}, {}, stop, state


def prepare(root, plain, secrets):
    host, port = _ADDRESS[-1]
    blocks = {}
    for system, (prefix, module, package, version) in SYSTEMS.items():
        blocks[system] = {"command": "python", "args": [], "env": {prefix + "_HOST": host, prefix + "_PORT": str(port),
                                                                   prefix + "_USERNAME": standin_console.USER}}
        (root / "local" / "secrets" / (system + ".json")).write_text(json.dumps({prefix + "_PASSWORD": standin_console.PASSWORD}), encoding="utf-8")
        site = root / "local" / "venvs" / system / "Lib" / "site-packages"
        (site / module).mkdir(parents=True)
        (site / module / "tools_manifest.json").write_text(json.dumps({"tools": TOOLS[system]}), encoding="utf-8")
        info = site / ("%s-%s.dist-info" % (package.replace("-", "_"), version))
        info.mkdir()
        (info / "METADATA").write_text("Metadata-Version: 2.1\nName: %s\nVersion: %s\n" % (package, version), encoding="utf-8")
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": blocks}), encoding="utf-8")


def extra_checks(call, root, state):
    out = [("one sign-in served all three recipes", state["logins"] == 1, state["logins"])]
    maps = "".join(p.read_text(encoding="utf-8") for p in (root / "local" / "maps").glob("*.json"))
    out.append(("no password and no secret value in the maps", not any(x in maps for x in (standin_console.PASSWORD, "made-up-wifi-secret", "made-up-ssh-secret")), ""))
    text = call("find_option", words="mac address filter", system="unifi-network")
    out.append(("a field behind a choice says so", "[appears_after:" in text.split("\n2. ")[0] or "api.wlan" in text, text))
    # the password changes: one refused try, then none
    (root / "local" / "secrets" / "unifi-access.json").write_text(json.dumps({"UNIFI_ACCESS_PASSWORD": "wrong-made-up"}), encoding="utf-8")
    before = state["logins"]
    first, second = call("refresh_map", system="unifi-access"), call("refresh_map", system="unifi-access")
    out.append(("a refused password is tried once and then never", state["logins"] == before + 1 and "not tried again" in first and "STOPPED" in second,
                "%d tries\n%s\n%s" % (state["logins"] - before, first, second)))
    return out
