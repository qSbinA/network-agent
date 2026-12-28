"""How the option map of the UniFi cloud is read: the live fields of the Site Manager API, its measurements of the line,
the connector to the apps, and the menu entries of unifi.ui.com. The API can't see the web page, so those entries are
`unknown`, except where the API proves that a step is still missing."""
import option_map
import server as cloud
import unifi_api

LOOK_NEXT = {
    "tools": "the live tool list of the MCP unifi-cloud: cloud_status, cloud_list, cloud_isp, cloud_read",
    "api": "the Site Manager API: cloud_read(\"v1/hosts\"), v1/sites, v1/devices, v1/isp-metrics, v1/sd-wan-configs, and v1/connector/consoles/<host id>/... for the apps",
    "web": "the web page in the browser: https://unifi.ui.com (Site Manager), Settings for SD-WAN, Identity, API Keys, Cloud Storage, Integrations",
    "docs": "the maker's documentation: https://developer.ui.com (Site Manager API) and https://help.ui.com",
}
TWO_SITES = "adding a second site, which SD-WAN needs"
FIRST = "saving a first SD-WAN configuration"
# (address, field, name, words)
FACTS = [
    ("v1/hosts", "latestBackupTime", "Last backup of the console in the cloud", "backup saved when"), ("v1/hosts", "lastConnectionStateChange", "Since when the console is connected to the cloud", "online offline disconnected"), ("v1/hosts", "isBlocked", "Whether the console is blocked in the cloud", "disabled"),
    ("v1/hosts", "reportedState.hardware.firmwareVersion", "Version of UniFi OS, from outside", "firmware"), ("v1/sites", "statistics.counts.offlineDevice", "Devices that are offline, from outside", "down count"), ("v1/sites", "statistics.counts.pendingUpdateDevice", "Devices that wait for an update, from outside", "firmware upgrade"),
    ("v1/sites", "statistics.counts.wifiClient", "Number of clients on wifi, from outside", "phones connected"), ("v1/sites", "statistics.counts.criticalNotification", "Critical notifications of a site", "alert warning"), ("v1/sites", "statistics.percentages.wanUptime", "Uptime of the internet line in percent", "outage isp"),
    ("v1/sites", "statistics.percentages.txRetry", "Wifi retries in percent", "quality radio"), ("v1/sites", "statistics.internetIssues", "Open problems of the internet line", "outage isp issue"), ("v1/sites", "statistics.gateway.ipsMode", "Intrusion prevention mode, from outside", "ips ids security"),
    ("v1/sites", "statistics.wanMagic.enabled", "WAN Magic subscription", "sd-wan bonding"), ("v1/devices", "devices.status", "State of every UniFi device, from outside", "online offline list"), ("v1/devices", "devices.firmwareStatus", "Firmware state of every UniFi device, from outside", "update version"),
]
LINE = [("avgLatency", "Latency of the internet line over time", "ping delay history slow"), ("packetLoss", "Packet loss of the internet line over time", "history dropped"), ("downtime", "When the internet was down in the last days", "outage history night isp"), ("download_kbps", "Download speed of the line over time", "speed bandwidth"), ("upload_kbps", "Upload speed of the line over time", "speed bandwidth")]
# Menu entries of the web page, from the maker's pages: (id, name, words, path)
PAGES = [("sites", "Sites: all places with a console", "overview", ["Sites"]), ("devices", "Devices of all sites", "list", ["Devices"]), ("isp", "ISP Viewer: the internet lines over time", "latency outage", ["ISP Viewer"]),
         ("people", "People of the account", "invite user admin permission", ["People"]), ("system-log", "System log of the account", "events history", ["System Log"]), ("updates", "Update Manager: updates of consoles and devices", "firmware upgrade", ["Update Manager"]),
         ("api-keys", "Create an API key of the cloud", "token developer integration", ["Settings", "API Keys"]), ("integrations", "Integrations of the account", "connect third party", ["Settings", "Integrations"]),
         ("identity", "Identity settings", "users sign in fabric", ["Settings", "Identity"]), ("storage", "Cloud storage for recordings and backups", "archive video space", ["Settings", "Cloud Storage"]), ("billing", "Services and billing", "subscription invoice pay", ["Settings", "Services & Billing"]),
         ("security", "Physical security: cameras and doors of all sites", "protect access dashboard", ["Physical Security"]), ("fabric", "Organization Fabric, with site groups", "organisation groups", ["Sites"])]
SDWAN = [("sd-wan.create", "SD-WAN: create a configuration that joins sites", "vpn hub spoke mesh connect houses", ["Settings", "SD-WAN", "Create New"], "create"),
         ("sd-wan.routing", "SD-WAN: routing between hubs and spokes", "vpn route traffic", ["Settings", "SD-WAN", "(configuration)", "Routing"], "config"),
         ("sd-wan.status", "SD-WAN: state of the tunnels", "vpn connected down", ["Settings", "SD-WAN", "(configuration)"], "config")]


def version():
    hosts = cloud.get(cloud.KINDS["hosts"])["data"]
    v = ((hosts[0].get("reportedState") or {}).get("hardware") or {}).get("firmwareVersion") if hosts else None
    return v and "Site Manager API v1 / UniFi OS " + v


def collect():
    f = option_map.Found()

    def api():
        fields = {a: {k for k, _ in unifi_api.shape(cloud.get(a)["data"], depth=5)} for a in ("v1/hosts", "v1/sites", "v1/devices")}
        for address, key, name, words in FACTS:
            if any(k == key or k.startswith(key + ".") for k in fields[address]):
                f.add("api", "api." + key, name, words.split() + [key, "cloud"], ["Site Manager API", address, key], "cloud_read(\"%s\", \"data.%s\")" % (address, key), tool="cloud_read", how="field %s in the live answer of %s" % (key, address))

    def line():
        have = {k.split(".")[-1] for k, _ in unifi_api.shape(cloud.get("v1/isp-metrics/5m", duration="24h")["data"])}
        for key, name, words in LINE:
            if key in have:
                f.add("line", "isp." + key, name, words.split() + [key], ["Site Manager", "ISP Viewer"], "cloud_isp(\"7d\")", tool="cloud_isp", how="field %s in the live measurements" % key)

    def through():
        hosts = cloud.get("v1/hosts")["data"]
        if not hosts:
            raise ValueError("the account shows no console")
        for app, words in (("network", "clients wifi vlan devices"), ("protect", "cameras doorbell")):
            name, path, all_words = "%s away from home, through the cloud" % app.capitalize(), ["Site Manager API", "connector", app], words.split() + ["remote", "outside", "connector"]
            try:
                cloud.get("v1/connector/consoles/%s/%s/integration/v1/%s" % (hosts[0]["id"], app, "info" if app == "network" else "meta/info"))
                f.add("connector", "connector." + app, name, all_words, path, "cloud_read(\"v1/connector/consoles/<host id>/%s/integration/v1/...\")" % app, tool="cloud_read", how="the connector answered for this app")
            except unifi_api.UniFiError as e:
                f.add("connector", "connector." + app, name, all_words, path, "web page: unifi.ui.com > (site) > %s" % app.capitalize(), state="unknown", how="the connector answered HTTP %d for this app" % e.status)

    def sdwan():
        sites, configs = len(cloud.get("v1/sites")["data"]), len(cloud.get("v1/sd-wan-configs")["data"])
        for id, name, words, path, needs in SDWAN:
            steps = [TWO_SITES] * (sites < 2 and not configs) + [FIRST] * (needs == "config" and not configs)
            f.add("sdwan", id, name, words.split(), ["Site Manager"] + path, "web page: unifi.ui.com > " + " > ".join(path), state="appears_after" if steps else "unknown", after="; then ".join(steps),
                  chain=steps + [name] if steps else [], how="the API lists %d site(s) and %d SD-WAN configuration(s); the menu entry is from the maker's pages" % (sites, configs))

    def pages():
        for id, name, words, path in PAGES:
            f.add("pages", "page." + id, name, words.split(), ["Site Manager"] + path, "web page: unifi.ui.com > " + " > ".join(path), state="unknown", how="recorded from the maker's pages; the API can't see the web page")

    for name, read in (("api", api), ("line", line), ("connector", through), ("sdwan", sdwan), ("pages", pages)):
        f.source(name, read)
    return f
