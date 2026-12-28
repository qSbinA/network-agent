"""How the option map of UniFi Network is read: the tools of the installed package, the option index inside the Network
pages (every page, panel and control with what it does), and the fields of the live API. Served by server.py."""
import re

import option_map
import unifi_api
import unifi_ui as ui
import upstream

SYSTEM = "unifi-network"
LOOK_NEXT = {
    "tools": "the live tool list: unifi_tool_index(search=\"...\") of the MCP unifi-network",
    "api": "the console's API below /proxy/network (a Network server of your own has no /proxy/network): /api/s/<site>/rest/setting, rest/networkconf, rest/wlanconf, stat/device and /v2/api/site/<site>/...",
    "web": "the web page in the browser: the console's address, or unifi.ui.com, > Network > Settings; the search field on top finds settings too",
    "docs": "the maker's documentation: https://help.ui.com (Network)",
}
SETTINGS = ["Network", "Settings"]
# Start of an id -> menu path. The rest of the path comes from the titles of the parents in the index
MENUS = [
    ("device.settings", ["Network", "UniFi Devices", "(device)", "Settings"]), ("device.tools", ["Network", "UniFi Devices", "(device)", "Settings", "Tools"]),
    ("device.power", ["Network", "UniFi Devices", "(device)", "Power"]), ("device", ["Network", "UniFi Devices", "(device)"]),
    ("network.settings.wifi.record", SETTINGS + ["WiFi", "(WiFi network, or Create New)"]),
    ("network.settings.networks.record", SETTINGS + ["Networks", "(network, or New Virtual Network)"]),
    ("network.settings.internet.wan.record", SETTINGS + ["Internet", "(WAN)"]),
    ("network.settings.vpn.server.record", SETTINGS + ["VPN", "VPN Server", "(server, or Create New)"]),
    ("network.settings.vpn.client.record", SETTINGS + ["VPN", "VPN Client", "(client, or Create New)"]),
    ("network.settings.vpn.siteToSite.record", SETTINGS + ["VPN", "Site-to-Site VPN", "(tunnel, or Create New)"]),
    ("network.settings.policyTable", SETTINGS + ["Policy Engine", "Policy Table"]), ("network.settings.zones", SETTINGS + ["Policy Engine", "Zones"]),
    ("network.settings.objects", SETTINGS + ["Policy Engine", "Objects"]), ("network.settings.routing", SETTINGS + ["Policy Engine", "Routing Table"]),
    ("network.settings.highAvailability", SETTINGS + ["High Availability"]),
]
# Start of an id -> the tool that changes it, and the one that reads it. A name the installed package lacks is left out.
ROUTES = [
    ("network.settings.wifi.record", "unifi_update_wlan", "unifi_get_wlan_details"), ("network.settings.wifi.create", "unifi_create_wlan", "unifi_list_wlans"),
    ("network.settings.networks.record", "unifi_update_network", "unifi_get_network_details"), ("network.settings.networks.jumboFrames", "unifi_set_jumbo_frames", ""),
    ("network.settings.networks.ethernetPortsProfileForm", "unifi_update_port_profile", "unifi_get_port_profile_details"),
    ("network.settings.networks.ethernetPortProfiles", "unifi_create_port_profile", "unifi_list_port_profiles"),
    ("network.settings.vpn.server", "unifi_update_vpn_server_state", "unifi_get_vpn_server_details"), ("network.settings.vpn.client", "unifi_update_vpn_client_state", "unifi_get_vpn_client_details"),
    ("network.settings.zones", "unifi_update_firewall_policy", "unifi_list_firewall_policies"), ("network.settings.policyTable.portForwarding", "unifi_update_port_forward", "unifi_list_port_forwards"),
    ("network.settings.policyTable.dns", "unifi_create_dns_record", "unifi_list_dns_records"), ("network.settings.policyTable.qos", "unifi_update_qos_rule", "unifi_list_qos_rules"),
    ("network.settings.policyTable.acl", "unifi_update_acl_rule", "unifi_list_acl_rules"), ("network.settings.policyTable", "unifi_update_firewall_policy", "unifi_list_firewall_policies"),
    ("network.settings.routing", "unifi_update_route", "unifi_list_routes"), ("network.settings.cybersecure.contentFiltering", "unifi_update_content_filter", "unifi_list_content_filters"),
    ("network.settings.cybersecure.trafficLogging.snmp", "unifi_update_snmp_settings", "unifi_get_snmp_settings"),
    ("network.settings.objects", "unifi_update_oon_policy", "unifi_list_oon_policies"), ("device.settings", "unifi_update_gateway_settings", "unifi_get_gateway_settings"),
    ("network.airview.radios.radioSettings", "unifi_update_device_radio", "unifi_get_device_radio"), ("network.ports.portPanel", "unifi_set_switch_port_profile", "unifi_get_switch_ports"),
]
MANUAL = "choosing Manual at Advanced"


def _r(form, names, after, *chain):
    return re.compile(r"network\.settings\.%s\.(?:%s)$" % (form, names)), after, list(chain)


# What shows only after another choice in the same form: recorded from the maker's forms and descriptions
WIFI, NET, WAN = r"wifi\.record", r"networks\.record", r"internet\.wan\.record"
SERVER = r"vpn\.server\.record"
AFTER = [
    _r(WIFI, "hotspotType|hotspotLandingPage", "choosing Hotspot at Application", "Application: Hotspot"),
    _r(WIFI, "passpoint", "choosing Hotspot, then Passpoint", "Application: Hotspot", "Hotspot Type: Passpoint"),
    _r(WIFI, "securityMode", "choosing Open at Security Protocol", "Security Protocol: Open"),
    _r(WIFI, "wepPassword", "choosing WEP at Security Protocol", "Advanced: Manual", "Security Protocol: WEP"),
    _r(WIFI, "highSecurity192BitMode|radiusProfile|nasId|dasDacCoa", "choosing an Enterprise (RADIUS) security protocol", "Advanced: Manual", "Security Protocol: WPA2 or WPA3 Enterprise"),
    _r(WIFI, "saeAntiClogging|saeSyncTime", "choosing a WPA3 security protocol", "Advanced: Manual", "Security Protocol: WPA3"),
    _r(WIFI, "multicastSuppressionAllowlist", "choosing Aggressive at Multicast Suppression", "Advanced: Manual", "Multicast Suppression: Aggressive"),
    _r(WIFI, "bandSteering", "choosing two or more radio bands", "Advanced: Manual", "Radio Band: 2.4 and 5 GHz"),
    _r(WIFI, "(?!name|password|network|broadcastingAps|application|radioBand|advanced|speedLimit|hotspot|pass)\\w+", MANUAL, "Advanced: Manual"),
    _r(NET, "dhcpServers", "choosing DHCP Relay at DHCP Mode", "Advanced: Manual", "DHCP Mode: DHCP Relay"),
    _r(NET, "hopCount|maximumPacketSize|listenAndTransmitPort|relayAgentsHandling", "choosing DHCP Relay on a USG gateway", "Advanced: Manual", "DHCP Mode: DHCP Relay"),
    _r(NET, "ipv6GatewayIp|ipv6AdditionalIps", "choosing Static at IPv6 Interface Type", "IPv6 Interface Type: Static"),
    _r(NET, "ipv6PrefixDelegation\\w+", "choosing Prefix Delegation at IPv6 Interface Type", "IPv6 Interface Type: Prefix Delegation"),
    _r(NET, "ipv6DhcpRange|ipv6AllowSlaac", "choosing DHCPv6 at the client address assignment", "IPv6 Interface Type: Static or Prefix Delegation", "Client Address Assignment: DHCPv6"),
    _r(NET, "ipv6(?!InterfaceType)\\w+", "choosing an IPv6 Interface Type other than None", "IPv6 Interface Type"),
    _r(NET, "cellularBackupDevices", "turning on UniFi Cellular Internet Backup", "Cellular Internet Backup: on"),
    _r(NET, "thirdPartyVlanId", "choosing a third-party gateway at Router", "Router: Third-party Gateway"),
    _r(NET, "(?!name|router|zone|gatewayIp|advanced|removeAction|detachAction|ipv6)\\w+", MANUAL, "Advanced: Manual"),
    _r(WAN, "ipv4Static", "choosing Static IP at IPv4 Connection", "Advanced: Manual", "IPv4 Connection: Static IP"), _r(WAN, "pppoe", "choosing PPPoE at IPv4 Connection", "Advanced: Manual", "IPv4 Connection: PPPoE"),
    _r(WAN, "ipv4Over6Type|dsLite|mapE|ipip", "choosing IPv4 over IPv6 at IPv4 Connection", "Advanced: Manual", "IPv4 Connection: IPv4 over IPv6"),
    _r(WAN, "ipv6Static", "choosing Static IP at IPv6 Connection", "Advanced: Manual", "IPv6 Connection: Static IP"), _r(WAN, "slaac", "choosing SLAAC at IPv6 Connection", "Advanced: Manual", "IPv6 Connection: SLAAC"),
    _r(WAN, "dhcpv6\\w+|prefixDelegationSize", "choosing DHCPv6 at IPv6 Connection", "Advanced: Manual", "IPv6 Connection: DHCPv6"),
    _r(WAN, "dhcpCos|vlanQos|dhcpv6Cos", "setting a VLAN ID on the WAN", "Advanced: Manual", "VLAN ID"),
    _r(WAN, "(?!name|port|portInfo|ispCapabilities|advanced)\\w+", MANUAL, "Advanced: Manual"),
    _r(SERVER, "openVpn\\w+", "choosing OpenVPN at VPN Type", "VPN Type: OpenVPN"), _r(SERVER, "wireguard\\w+|clients|listenOn", "choosing WireGuard at VPN Type", "VPN Type: WireGuard"),
    _r(SERVER, "l2tp\\w+|requireStrongAuthentication|legacyClientSupport|siteToSiteVpn|winsServer", "choosing L2TP at VPN Type", "VPN Type: L2TP"),
    _r(SERVER, "mtu|ipv4Mss|ipv6Mss|dnsServer|ipv4GatewaySubnet|ipv6GatewaySubnet", MANUAL, "Advanced: Manual"),
]
# Pages that show only after a first object or device exists: (ids, what comes first, is it done (None: not known), steps)
NEW = "making a first one with Create New"
GATES = [
    (r"network\.settings\.vpn\.client(?:Form$|\.record)", "Create New under VPN Client", lambda s: "vpn-client" in s["purposes"], ["VPN Client", "Create New"]),
    (r"network\.settings\.vpn\.siteToSite(?:Form$|\.record)", "Create New under Site-to-Site VPN", lambda s: "site-vpn" in s["purposes"], ["Site-to-Site VPN", "Create New"]),
    (r"network\.clients\.hotspot", "a WiFi network with Application = Hotspot exists", lambda s: s["hotspot"], ["Settings > WiFi > (WiFi network)", "Application: Hotspot", "Clients > Hotspot"]),
    (r"network\.settings\.networks\.(?:ethernetPortsProfileForm|radiusProfileForm\.|networkListProfileForm)|network\.settings\.internet\.wanSlaProfileForm", NEW, None, ["Create New"]),
    (r"network\.settings\.objects\.object(?:Manager|Overview)", "making a first object with Create New", None, ["Create New"]),
    (r"network\.settings\.cybersecure\.contentFiltering\.ruleForm", "opening a filter, or Create New, under Content Filter", None, ["Content Filter", "Create New"]),
    (r"network\.settings\.highAvailability\.stacking", "adopting switches that can be stacked", None, []),
    (r"network\.ports\.avManager", "adopting UniFi Pro AV devices", None, []),
    (r"network\.settings\.internet\.lteBackup", "adopting a UniFi LTE or 5G device", None, []),
    (r"network\.settings\.wifi\.meshMonitorCustomHost", "choosing Custom IP at Mesh Monitor", None, ["Mesh Monitor: Custom IP"]),
    (r"network\.clients\.bulkEditPanel", "selecting clients with Bulk Edit", None, ["Clients", "Bulk Edit", "select clients"]),
    (r"network\.devices\.bulkUpdatePanel", "selecting devices with Update Devices", None, ["UniFi Devices", "Update Devices", "select devices"]),
]
MORE = {  # everyday words that the maker's text lacks
    "network.settings.wifi.record.macAddressFilter": "only allow certain block devices whitelist blacklist", "network.settings.wifi.record.blackoutSchedule": "off at night timer hours",
    "network.settings.cybersecure.protection.adBlocking": "ads advertisements dns", "network.settings.wifi.record.clientDeviceIsolation": "guests see each other",
    "network.settings.wifi.record.hideWifiName": "hidden invisible", "network.settings.wifi.record.password": "change key passphrase", "network.settings.wifi.record.speedLimit": "slow down cap",
    "network.settings.networks.record.dnsServer": "dns", "network.settings.cybersecure.protection.regionBlocking": "country block", "network.settings.vpn.teleportSection": "invite phone remote",
    "network.settings.wifi.record.radioBand": "2.4ghz 5ghz 6ghz", "network.settings.internet.wan.record.dnsServer": "internet dns", "network.settings.wifi.record.network": "vlan",
}
FORMS = [  # raw objects of the API: (part of the id, name, path, API path below /api/s/<site>/ or /v2/api/site/<site>/, tool)
    ("wlan", "WiFi network", SETTINGS + ["WiFi", "(WiFi network)"], "v1", "rest/wlanconf", "unifi_update_wlan"),
    ("network", "Network", SETTINGS + ["Networks", "(network)"], "v1", "rest/networkconf", "unifi_update_network"),
    ("policy", "Firewall policy", SETTINGS + ["Policy Engine", "Zones", "(policy)"], "v2", "firewall-policies", "unifi_update_firewall_policy"),
    ("zone", "Firewall zone", SETTINGS + ["Policy Engine", "Zones", "(zone)"], "v2", "firewall/zone", ""),
    ("content", "Content filter", SETTINGS + ["CyberSecure", "Content Filter", "(filter)"], "v2", "content-filtering", "unifi_update_content_filter"),
    ("global", "Switching and multicast of all networks", SETTINGS + ["Networks"], "v2", "global/config/network", ""),
]
DEVICE = [  # fields of a device that can be set: (field, name, words, tool)
    ("led_override", "Status light of a device", "led on off access point switch", "unifi_set_device_led"), ("led_override_color", "Color of a device's light", "led", ""),
    ("led_override_color_brightness", "Brightness of a device's light", "led dim", ""), ("radio_table.channel", "Channel of an access point's radio", "wifi", "unifi_update_device_radio"),
    ("radio_table.ht", "Channel width of an access point's radio", "wifi mhz bandwidth", "unifi_update_device_radio"), ("radio_table.tx_power_mode", "Transmit power of an access point's radio", "wifi strength high low", "unifi_update_device_radio"),
    ("radio_table.min_rssi_enabled", "Minimum RSSI: drop weak clients", "wifi signal kick", "unifi_update_device_radio"), ("config_network.type", "IP settings of a device: DHCP or static", "address", ""),
    ("mesh_sta_vap_enabled", "Meshing of an access point", "wireless uplink", ""), ("port_overrides.name", "Name of a switch port", "label", ""),
    ("port_overrides.poe_mode", "PoE of a switch port", "power off passive", ""), ("port_overrides.portconf_id", "Port profile of a switch port", "vlan", "unifi_set_switch_port_profile"),
    ("stp_priority", "Spanning tree priority of a switch", "root bridge", "unifi_update_switch_stp"), ("stp_version", "Spanning tree version of a switch", "rstp", "unifi_update_switch_stp"),
    ("jumboframe_enabled", "Jumbo frames of a switch", "mtu 9000", "unifi_set_jumbo_frames"), ("flowctrl_enabled", "Flow control of a switch", "pause", ""),
    ("dot1x_portctrl_enabled", "802.1X port control of a switch", "radius", ""), ("snmp_location", "SNMP location of a device", "monitoring", ""), ("name", "Name of a device", "rename alias", "unifi_rename_device"),
]


def version():
    return upstream.version(SYSTEM, "network")


def paths(c):
    """(v1, v2): where the two APIs start for this console and site."""
    site = upstream.settings(SYSTEM).get("SITE") or "default"
    return c.network() + "/api/s/%s/" % site, c.network() + "/v2/api/site/%s/" % site


def menu(index, id):
    """Menu path of an entry: the fixed start, then the titles of its parents."""
    base = next(((p, path) for p, path in MENUS if id == p or id.startswith(p + ".")), ("network", ["Network"]))
    parts, path = id.split("."), list(base[1])
    for n in range(base[0].count(".") + 2, len(parts) + 1):
        w = index.get(".".join(parts[:n]))
        said = w.title if w else ui.human(parts[n - 1])
        if said != path[-1]:
            path.append(said)
    return path


def collect():
    f = option_map.Found()
    c = upstream.console(SYSTEM)
    try:
        known = upstream.tools(SYSTEM)
    except (OSError, ValueError, KeyError):
        known = {}

    def route(name):
        got = upstream.runner(SYSTEM, name, known) if name else None
        return got if got else ("", "")

    def pages():
        index = ui.network(c)
        if len(index) < 100:
            raise ValueError("the option index of the Network page has only %d entries: its format changed" % len(index))
        v1, _ = paths(c)
        nets, wlans = c.rows(v1 + "rest/networkconf"), c.rows(v1 + "rest/wlanconf")
        now = {"purposes": {n.get("purpose") for n in nets}, "hotspot": any(w.get("is_guest") or w.get("hotspot2conf_enabled") for w in wlans)}
        for id, w in index.items():
            path, state, after, chain = menu(index, id), "present", "", []
            how = "in the option index of the Network page"
            entry = next((r for r in ROUTES if id.startswith(r[0])), None)
            if entry and re.search(r"remove|delete", id.split(".")[-1], re.I):
                entry = None  # the tool named there changes, it doesn't delete
            gate = next((g for g in GATES if re.match(g[0], id)), None)
            rule = next((r for r in AFTER if r[0].match(id)), None)
            if gate and not (gate[2] and gate[2](now)):
                state, after, chain = "appears_after", gate[1], list(gate[3])
            if rule:
                state, after, chain = "appears_after", "; then ".join(x for x in (after, rule[1]) if x), chain + rule[2]
                how += "; the step is recorded from the maker's form, look at the live form after it"
            elif state == "present" and ui.condition(w.body):
                state, after = "appears_after", ui.condition(w.body)
                how += ", which names the condition"
            if chain:
                chain = chain + [w.title]
            run, call = route(entry[1]) if entry else ("", "")
            read = route(entry[2])[1] if entry and run else ""
            f.add("pages", "page." + id.removeprefix("network."), w.title, MORE.get(id, "").split() + ui.words(w.body) + [ui.human(id.split(".")[-1])], path,
                  "%s%s; or the web page" % (call, ", read with " + read if read else "") if call else "web page: " + " > ".join(path),
                  tool=run, state=state, after=after, chain=chain, how=how)

    def settings():
        v1, _ = paths(c)
        for section in c.rows(v1 + "rest/setting"):
            key = section["key"]
            for name in unifi_api.fields(section):
                f.add("settings", "setting.%s.%s" % (key, name), "%s: %s" % (ui.human(key), ui.human(name)), [key, name], ["Network", "API", "rest/setting", key, name],
                      "web page: %s (search field of Settings); the API field is in %srest/setting/%s" % (ui.human(name), v1, key), how="field of the live settings section " + key)

    def forms():
        v1, v2 = paths(c)
        for part, title, path, api, tail, tool in FORMS:
            run, call = route(tool)
            for name in unifi_api.fields(c.rows((v1 if api == "v1" else v2) + tail)):
                f.add("forms", "api.%s.%s" % (part, name), "%s: %s" % (title, ui.human(name)), [name], path + [ui.human(name)],
                      "%s with the field %s" % (call, name) if call else "web page: " + " > ".join(path), tool=run,
                      how="field of the live answer of %s; the exact label in the menu is inferred" % tail)

    def devices():
        v1, _ = paths(c)
        listed = c.rows(v1 + "stat/device")
        have = {n for d in listed for n in ("name", "led_override") if n in d} | set(unifi_api.fields(listed))
        for key, name, words, tool in DEVICE:
            if key in have:
                run, call = route(tool)
                f.add("devices", "device." + key, name, words.split() + [key.split(".")[-1]], ["Network", "UniFi Devices", "(device)", "Settings"],
                      call or "web page: Network > UniFi Devices > (device) > Settings", tool=run, how="field %s of the live devices" % key)

    def features():
        _, v2 = paths(c)
        for x in c.rows(v2 + "described-features"):
            if x.get("feature_exists"):
                f.add("features", "feature." + x["name"].lower(), "Feature: " + ui.human(x["name"]), [x["name"], "support", "capability"], ["Network", "API", "described-features", x["name"]],
                      "a fact of this console, not a setting", how="the console says feature_exists")

    try:
        for name, read in (("tools", lambda: upstream.add_tools(f, SYSTEM)), ("pages", pages), ("settings", settings), ("forms", forms), ("devices", devices),
                           ("features", features), ("alarms", lambda: ui.alarms(c, f, "network", "Network"))):
            f.source(name, read)
    finally:
        ui.forget(c)
    return f
