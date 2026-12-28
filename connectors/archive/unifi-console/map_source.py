"""How the option map of the UniFi console is read: its live settings and features, its notification events, and the
page's own index of its controls. It reads only. A control that no live answer proves is `unknown`."""
import option_map
import server
import unifi_api
import unifi_ui as ui

LOOK_NEXT = {
    "tools": "the live tool list of the MCP unifi-console: console_status, console_read, console_change",
    "api": "the console's API: console_read(\"/api/system\"), /api/notifications/settings, /api/apps, /proxy/users/api/v2/info",
    "web": "the web page in the browser: unifi.ui.com or the console's address > Settings > Management (Updates, General, Storage, Push Notifications), Integrations, and Admins in the side menu",
    "docs": "the maker's documentation: https://help.ui.com (UniFi OS consoles)",
}
TOP = ["(console)", "Settings", "Management"]
GEN, UPD, STO, PUSH, INT = TOP + ["General"], TOP + ["Updates"], TOP + ["Storage"], TOP + ["Push Notifications"], ["(console)", "Integrations"]
DRIVE = "installing a drive in the console's drive bay"
CUSTOM = "choosing Custom Server at Email Services"
SIEM = "choosing SIEM Server at System Logging"
# (id, name, words, path, address and field that show it, step it waits for)
OPTIONS = [
    ("name", "Name of the console", "rename label", GEN + ["Name"], "/api/system name", ""), ("timezone", "Time zone of the console", "clock hour location", GEN + ["Time Zone"], "/api/system timezone", ""), ("location", "Place of the console on the map", "address geofence", GEN + ["Location"], "/api/system location", ""),
    ("backup.auto", "Automatic backups", "backup schedule save", GEN + ["Automatic Backups"], "/api/system autoBackupEnabled", ""), ("backup.frequency", "How often a backup is made", "daily weekly monthly schedule", GEN + ["Automatic Backups", "Frequency"], "/api/system backupSchedule.frequency", "turning on Automatic Backups"),
    ("backup.time", "Hour of the automatic backup", "time schedule night", GEN + ["Automatic Backups", "Time"], "/api/system backupSchedule.hour", "turning on Automatic Backups"), ("backup.day", "Weekday of the automatic backup", "schedule", GEN + ["Automatic Backups", "On Day of Week"], "/api/system backupSchedule.dayOfWeek", "turning on Automatic Backups"),
    ("backup.keep", "How many backups the console keeps", "local backup limit retention number old", GEN + ["Automatic Backups", "Local Backup Limit"], "/api/system backupSchedule.localRetention", "turning on Automatic Backups"),
    ("backup.files", "Backup files: list, download, restore", "restore from backup get back", GEN + ["Backup Files"], "/api/backup/local/list", ""), ("remote", "Remote Access through unifi.ui.com", "cloud from outside away", GEN + ["Remote Access"], "/api/system features.cloudBackup", ""),
    ("direct", "Direct Remote Connection", "without cloud port outside", GEN + ["Advanced", "Direct Remote Connection"], "/api/system directRemoteConnectionState", ""), ("support", "Support file of the console", "logs diagnostics download", GEN + ["Support File"], "/api/support/debugMode", ""),
    ("ssh", "SSH to the console", "shell terminal root login", GEN + ["Advanced", "SSH"], "/api/system ssh", ""), ("certificates", "Certificates of the console", "tls https ssl own browser warning", GEN + ["Advanced", "Certificates", "Add New"], "/api/userCertificates", ""),
    ("email", "Email Services: how the console sends mail", "smtp mail server off", GEN + ["Advanced", "Email Services"], "/api/system emailServiceProvider", ""), ("analytics", "Analytics & Improvements: data sent to the maker", "privacy telemetry diagnostics", GEN + ["Advanced", "Analytics & Improvements"], "/api/system sendDiagnostics", ""),
    ("remember", "Remember Me: how long a sign-in lasts", "session logout stay signed in duration", GEN + ["Advanced", "Remember Me Duration"], "/api/system rememberMeTtl", ""), ("screen", "Screen of the console on or off", "lcd display touchscreen", GEN + ["LED / Screen", "Screen"], "/api/system lcmSettings.enabled", ""),
    ("screen.brightness", "Brightness of the console's screen", "dim lcd display light", GEN + ["LED / Screen", "Screen Brightness"], "/api/system lcmSettings.brightness", "turning on Screen"), ("night", "Night mode of the screen and light: own hours", "dark off schedule sleep", GEN + ["LED / Screen", "Night Mode", "Custom"], "/api/system nightMode.onMinute", "choosing Custom at Night Mode"),
    ("os.update", "Update of UniFi OS", "firmware upgrade version", UPD + ["UniFi OS"], "/api/firmware/update", ""), ("os.schedule", "When UniFi OS and the apps update by themselves", "automatic update schedule hour day", UPD + ["Auto Update"], "/api/firmware/schedule frequency", ""),
    ("app.channel", "Release channel of an app: official, candidate, early access", "beta", UPD + ["Applications", "(app)", "Release Channel"], "/api/apps controllers.releaseChannel", ""), ("app.rollback", "Go back to the version before of an app", "downgrade rollback undo update", UPD + ["Applications", "(app)", "Rollback"], "/api/apps controllers.rollback.status", ""),
    ("app.install", "Install another app on the console", "add application connect", UPD + ["Applications", "Install"], "/api/apps controllers.isInstalled", ""), ("syslog", "System Logging: send the logs to a server or keep them", "siem syslog splunk", INT + ["System Logging / SIEM"], "/api/system/syslog/settings senderSettings.mode", ""),
    ("syslog.server", "Address and port of the log server", "siem syslog ip", INT + ["System Logging / SIEM", "Set Up", "Server Address"], "/api/system/syslog/settings senderSettings.serverAddress", SIEM), ("apikeys", "API keys of this console", "token developer create integration", INT + ["Create New API Key"], "/api/integrations", ""),
    ("shopify", "Shopify point of sale", "pos till shop", INT + ["Shopify PoS"], "/api/availableIntegrations shopify", ""), ("alarmresponse", "Alarm Response: an alarm company", "central station sia dc09", INT + ["Alarm Response"], "/api/availableIntegrations sia-dc09", ""),
    ("push.custom", "Own choice of the console's notifications", "customize push alerts", PUSH + ["Customize"], "/api/notifications/settings mode", ""), ("admins", "Admins of the console and their roles", "add user permission invite people", ["(console)", "Admins & Users"], "/proxy/users/api/v2/users", ""),
    ("storage", "Drive of the console: state and space", "disk hdd hard storage", STO, "/api/system ustorage.disks", ""), ("storage.raid", "RAID and hot spare", "drive mirror disk", STO + ["Storage RAID Settings"], "/api/system ustorage.space", "installing a second drive"), ("storage.format", "Erase and format the drive", "disk wipe reformat", STO + ["Reformat"], "/api/system ustorage.disks", DRIVE), ("storage.drive", "Health of a drive: temperature, hours, bad sectors", "disk smart", STO + ["Drives", "(drive)"], "/api/system ustorage.disks", DRIVE),
    ("sfp", "Two SFP+ ports as one link", "aggregation lacp", ["(console)", "Network", "Devices", "(console)", "Ports"], "/api/system sfpAggregation", ""),
]
SMTP = [("host", "address of the server, to send through my own"), ("port", "port number"), ("encryption", "SSL"), ("user", "sign-in user name"), ("from", "sender address"), ("test", "send a test email")]
SEEN = [("about", "About this console: model, serial number, compliance", "info", GEN + ["Controls", "About This Console"]), ("restart", "Restart the console", "reboot", GEN + ["Controls", "Restart"]), ("off", "Shut down the console", "power off", GEN + ["Controls", "Shut Down"]),
        ("owner", "Give the console to another owner", "transfer ownership", GEN + ["Controls", "Transfer Ownership"]), ("reset", "Factory reset of the console", "erase wipe", GEN + ["Controls", "Factory Reset"])]
# What the page's index names beyond the options above
REST = tuple("control-plane." + x for x in ("console.cloud-console", "console.ntp", "console.homekit", "console.advanced.wake", "console.advanced.server", "console.colocated", "integrations.snmp", "integrations.api.example",
                                            "storage.space", "storage.protection", "storage.unit", "storage.repair", "storage.drive-alerts", "storage.settings-panel.scrubbing", "storage.sd-card")) + ("syslog.", "alarm-manager.")


def get_from(seen):
    def get(address):
        if address not in seen:
            seen[address] = server.console().get(address)
        return seen[address]
    return get


def version():
    v = (server.console().get("/api/system").get("hardware") or {}).get("firmwareVersion")
    return v and "UniFi OS " + v


def has(answer, field):
    """Whether a dotted field is in an answer; lists are looked into."""
    for k in [k for k in field.split(".") if k]:
        if isinstance(answer, list):
            answer = next((x for x in answer if isinstance(x, dict) and k in x), None)
        if not isinstance(answer, dict) or k not in answer:
            return False
        answer = answer[k]
    return True


def drives(system):
    return (system.get("ustorage") or {}).get("disks") or []


def collect():
    f = option_map.Found()
    get = get_from({})

    def add(src, id, name, words, path, step, route, how, tool="console_read"):
        f.add(src, id, name, words, path, route, tool=tool, state="appears_after" if step else "present", after=step, chain=[path[-2] if len(path) > 1 else path[0], step, name] if step else [], how=how)

    def settings():
        s = get("/api/system")
        bays = sum(d.get("state") != "nodisk" for d in drives(s))
        met = {"turning on Automatic Backups": s.get("autoBackupEnabled"), "turning on Screen": (s.get("lcmSettings") or {}).get("enabled"), DRIVE: bays > 0, "installing a second drive": bays > 1}
        try:
            met[SIEM] = bool((get("/api/system/syslog/settings").get("senderSettings") or {}).get("serverAddress"))
        except unifi_api.UniFiError:
            pass
        for id, name, words, path, where, step in OPTIONS:
            address, _, field = where.partition(" ")
            try:
                if not has(get(address), field):
                    continue
            except unifi_api.UniFiError:
                continue  # this console has no such address
            step = "" if met.get(step) else step
            writes = server.ALLOWED.fullmatch(address.strip("/")) and id not in ("remote", "direct", "ssh", "location", "storage", "storage.raid", "storage.format", "storage.drive", "sfp")
            read = "console_read(\"%s\"%s)" % (address, ", \"%s\"" % field if field else "")
            add("settings", id, name, words.split() + [field or address], path, step,
                ("console_change(\"%s\", ...) with %s; read it with %s" % (address.strip("/"), field, read)) if writes else "web page: %s; read it with %s" % (" > ".join(path), read),
                "%s%s answered on the live console%s" % (address, " with " + field if field else "", "; the step is still open" if step else ""), "console_change" if writes else "console_read")
        if s.get("emailServiceProvider") != "custom":
            for id, words in SMTP:
                add("settings", "email.custom." + id, "Own mail server: " + words, ["smtp", "email", "mail"], GEN + ["Advanced", "Email Services", "Custom Server"], CUSTOM,
                    "web page: Management > General > Advanced > Email Services > Custom Server", "the page's own index lists it under the custom option; now the console uses another one", "")
        for id, name, words, path in SEEN:
            f.add("settings", "control." + id, name, words.split(), path, "web page: " + " > ".join(path) + (", done by the user" if id != "about" else ""), state="unknown",
                  how="recorded from the maker's page, not proved on this console")

    def events():
        n = get("/api/notifications/settings")
        step = "" if n.get("mode") in ("custom", "advanced") else "ticking Customize at Push Notifications"
        for key, v in (n.get("events") or {}).items():
            if v.get("visible") is not False:
                add("events", "event." + key, "Console notification: " + ui.human(key), [key, "push", "email", "alert", "bell", "get"] + ["app"] * ("application" in key) + ["fails"] * ("Failed" in key),
                    PUSH + ["Customize", ui.human(key)], step, "console_change(\"api/notifications/settings\", ...) with events.%s.pushEnabled or emailEnabled" % key,
                    "event %s of the live notification settings" % key, "console_change")

    def features():
        have = get("/api/system").get("features") or {}
        for key, _ in unifi_api.shape(have):
            if unifi_api.pick(have, key) is True:
                f.add("features", "feature." + key, "Console can: " + ui.human(key.split(".")[-1]), [key, "capability", "support"], ["(console)", "API", "features", key],
                      "console_read(\"/api/system\", \"features.%s\")" % key, tool="console_read", how="feature flag of the live console")

    def pages():
        empty = all(d.get("state") == "nodisk" for d in drives(get("/api/system")))
        index = ui.shell(server.console())
        if not index:
            raise ValueError("the console's page has no index of its controls any more")
        for id, w in index.items():
            if not id.startswith(REST):
                continue
            if id.startswith("control-plane.storage."):
                add("pages", "ui." + id, w.title + " (drive of the console)", ui.words(w.body), STO + [w.title], DRIVE if empty else "", "web page: Management > Storage > " + w.title,
                    "in the page's own index of controls; without a drive the page only says to add one", "")
                continue
            why = ui.condition(w.body)
            f.add("pages", "ui." + id, "%s (%s)" % (w.title, ui.human(id.split(".")[1])), ui.words(w.body), ["(console)"] + [ui.human(p) for p in w.path.split("/") if p and not p.startswith(":")] + [w.title],
                  "web page: search this name in the console's Settings", state="unknown", how="in the page's own index of controls; not seen on this console%s" % (": " + why if why else ""))

    try:
        for name, read in (("settings", settings), ("events", events), ("features", features), ("pages", pages)):
            f.source(name, read)
    finally:
        ui.forget(server.console())
    return f
