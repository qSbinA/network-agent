"""How the option map of Home Assistant is read: settings pages, the forms of integrations and helpers, services.

Forms are only opened and cancelled, never filled in. No value of a setting goes into the map.
"""
import option_map
import server as ha

LOOK_NEXT = {
    "tools": "the live tool list: ha_list services, ha_list integrations, and ha_form to open a form step by step",
    "api": "the API: ha_read with a WebSocket command or /api/... path",
    "web": "the web page in Chrome: %s > Settings, with Advanced mode switched on in your profile" % ha.URL,
    "docs": "the maker's documentation: https://www.home-assistant.io/docs/ and /integrations/<name>/",
}
DEV = ["Settings", "Devices & services"]
HELP = DEV + ["Helpers", "Create helper"]
SYS = ["Settings", "System"]

# Pages of the settings menu, each proved by the command its page uses: (id, name, words, path, route, command)
PAGES = [
    ("network.adapters", "Network adapters Home Assistant uses", "interface ethernet discovery", SYS + ["Network", "Network adapter"], "network"),
    ("network.url", "Internal and external URL", "address remote access url", SYS + ["Network", "Home Assistant URL"], "network/url"),
    ("backup.automatic", "Automatic backups: schedule, retention, what is in them", "backup schedule keep copies days", SYS + ["Backups", "Configure automatic backups"], "backup/config/info"),
    ("backup.now", "Backups: list, make, download", "restore copy", SYS + ["Backups"], "backup/info"),
    ("repairs", "Repairs: open problems", "issue warning", SYS + ["Repairs"], "repairs/list_issues"),
    ("logs.level", "Log level per integration", "debug logging verbose", DEV + ["(integration)", "Enable debug logging"], "logger/log_info"),
    ("hardware", "Hardware: board, CPU, memory", "processor", SYS + ["Hardware"], "hardware/info"),
    ("analytics", "Analytics sharing with the makers", "telemetry usage statistics privacy", SYS + ["Analytics"], "analytics"),
    ("recorder", "Recorder: database engine and size", "history database retention", ["Developer tools", "Statistics"], "recorder/info"),
    ("areas", "Areas", "room floor", ["Settings", "Areas, labels & zones"], "config/area_registry/list"),
    ("labels", "Labels", "tag group", ["Settings", "Areas, labels & zones", "Labels"], "config/label_registry/list"),
    ("zones", "Zones on the map", "geofence location radius", ["Settings", "Areas, labels & zones", "Zones"], "zone/list"),
    ("people", "People and the phones that track them", "presence tracker home away", ["Settings", "People"], "person/list"),
    ("users", "Users: administrator, local access only", "account login admin", ["Settings", "People", "Users"], "config/auth/list"),
    ("dashboards", "Dashboards: add, default, sidebar", "lovelace screen", ["Settings", "Dashboards"], "lovelace/dashboards/list"),
    ("dashboards.resources", "Dashboard resources (custom cards)", "javascript card module", ["Settings", "Dashboards", "(menu)", "Resources"], "lovelace/resources"),
    ("voice.expose", "Which entities voice assistants may use", "alexa google assist expose", ["Settings", "Voice assistants", "Expose"], "homeassistant/expose_entity/list"),
    ("voice.pipeline", "Assist pipeline: speech, language, conversation agent", "voice assistant wake word", ["Settings", "Voice assistants", "Assist"], "assist_pipeline/pipeline/list"),
    ("cloud", "Home Assistant Cloud account", "nabu casa remote subscription", ["Settings", "Home Assistant Cloud"], "cloud/status"),
    ("tags", "Tags (NFC)", "nfc rfid", ["Settings", "Tags"], "tag/list"),
]
ENTITY = [
    ("name", "Entity name", "rename label"), ("icon", "Entity icon", "symbol"), ("area_id", "Entity area", "room"),
    ("disabled_by", "Entity enabled or disabled", "turn off disable"), ("hidden_by", "Entity visible or hidden", "hide"),
    ("entity_id", "Entity ID", "rename id"), ("aliases", "Voice assistant names (aliases) of an entity", "alias nickname"),
    ("device_class", "Show as (device class)", "type"), ("options", "Unit of measurement and display precision", "decimals celsius unit"),
    ("labels", "Entity labels", "tag"), ("categories", "Entity category", "group"),
]


def version():
    return ha.rest("/api/config")["version"]


def _texts(category):
    answer = ha.ws("frontend/get_translations", language="en", category=category)
    return answer.get("resources", answer)


def collect():
    f = option_map.Found()

    def pages():
        calls = [p for p in PAGES]
        for (id, name, words, path, call), (ok, _) in zip(calls, ha.ws_many([{"type": p[4]} for p in calls])):
            if ok:
                f.add("pages", "page." + id, name, words.split(), path, "web page, or ha_read(\"%s\") to read it" % call,
                      tool="ha_read", how="WebSocket command %s answered" % call)
        # The energy page keeps no settings until its first setup is done
        ok, answer = ha.ws_many([{"type": "energy/get_prefs"}])[0]
        path = ["Settings", "Dashboards", "Energy"]
        f.add("pages", "page.energy", "Energy dashboard: grid, solar, gas, water", ["electricity", "power", "consumption"], path,
              "web page; ha_read(\"energy/get_prefs\")", tool="ha_read", how="energy/get_prefs answered")
        f.add("pages", "page.energy.devices", "Energy use of individual devices in the energy dashboard", ["electricity", "consumption", "per", "device"],
              path + ["Individual devices"], "web page; ha_read(\"energy/get_prefs\") key device_consumption",
              state="present" if ok else "appears_after", after="" if ok else "saving the first energy source (Settings > Dashboards > Energy > Add grid consumption)",
              chain=["Add grid consumption", "Save", "Individual devices", "Add device"], needs=["a sensor with device class energy"],
              how="energy/get_prefs answered " + ("with settings" if ok else "'No prefs'"))

    def core():
        c = ha.rest("/api/config")
        for key, name, words in (("time_zone", "Time zone", "clock"), ("currency", "Currency", "money"), ("country", "Country", "region location"),
                                 ("language", "Language", "translation"), ("unit_system", "Unit system: metric or US", "celsius fahrenheit"),
                                 ("elevation", "Elevation", "height sea level"), ("latitude", "Home location", "coordinates longitude map"),
                                 ("location_name", "Name of the home", "house title")):
            if key in c:
                f.add("core", "core." + key, name, words.split() + ["home", "general"], SYS + ["General"],
                      "ha_change(\"config/core/update\", {\"%s\": ...})" % key, tool="ha_change", how="/api/config has %s" % key)

    def entities():
        rows = ha.ws("config/entity_registry/list")
        if not rows:
            return
        one = ha.ws("config/entity_registry/get", entity_id=rows[0]["entity_id"])
        for key, name, words in ENTITY:
            if key in one:
                f.add("entities", "entity." + key, name, words.split(), ["Settings", "Devices & services", "Entities", "(entity)", "Settings (gear)"],
                      "ha_change(\"config/entity_registry/update\", {\"entity_id\": ..., \"%s\": ...})" % ("new_entity_id" if key == "entity_id" else key),
                      tool="ha_change", how="the entity registry has %s" % key)

    def integrations():
        texts = _texts("options")
        names = {m["domain"]: m["name"] for m in ha.ws("manifest/list")}
        done = set()
        for e in ha.ws("config_entries/get"):
            d = e["domain"]
            title = names.get(d, d)
            path = DEV + [title]
            if d not in done:
                f.add("integrations", "integration." + d, title + " integration", [d], path, "ha_list(\"integrations\", \"%s\")" % d, tool="ha_list", how="config entry")
            if d in done or not e["supports_options"] or e["state"] != "loaded":
                done.add(d)
                continue
            done.add(d)
            try:
                step = ha.walk_form("options", e["entry_id"])
            except ha.HARefused:
                raise
            except ha.HAError:
                continue  # one integration's form failing hides only its own options
            for name in ha.fields(step.get("data_schema")):
                at = "component.%s.options.step.%s." % (d, step.get("step_id"))
                label = next((v for k, v in texts.items() if k.startswith(at) and k.endswith("data." + name)), name.replace("_", " "))
                f.add("integrations", "integration.%s.%s" % (d, name), "%s: %s" % (title, label), [name, d], path + ["Configure"],
                      "ha_form(\"options\", \"<entry_id>\") to see it; save it in the web page", tool="ha_form", how="its options form shows it")

    def helpers():
        texts = _texts("config")
        names = {m["domain"]: m["name"] for m in ha.ws("manifest/list")}
        for d in ha.rest("/api/config/config_entries/flow_handlers?type=helper"):
            title = names.get(d, texts.get("component.%s.title" % d, d.replace("_", " ").capitalize()))
            f.add("helpers", "helper." + d, "Create helper: " + title, [d, "helper"], HELP + [title], "ha_form(\"helper\", \"%s\")" % d, tool="ha_form", how="listed as a helper")
            step = ha.walk_form("helper", d)
            if step["type"] == "menu":
                menu = step["menu_options"]
                for choice in menu:
                    last = ha.walk_form("helper", d, [choice])
                    said = menu[choice] if isinstance(menu, dict) else choice.replace("_", " ")
                    for name in ha.fields(last.get("data_schema")):
                        f.add("helpers", "helper.%s.%s.%s" % (d, choice, name), "%s helper, %s: %s" % (title, said, name.replace("_", " ")), [d, choice, name],
                              HELP + [title, said, name.replace("_", " ")], "ha_form(\"helper\", \"%s\", \"%s\")" % (d, choice), tool="ha_form",
                              state="appears_after", after="choosing \"%s\" in the first menu of %s" % (said, title),
                              chain=["Create helper", title, said, name.replace("_", " ")], how="opened the form that far and cancelled it")
            else:
                for name in ha.fields(step.get("data_schema")):
                    f.add("helpers", "helper.%s.%s" % (d, name), "%s helper: %s" % (title, name.replace("_", " ")), [d, name], HELP + [title],
                          "ha_form(\"helper\", \"%s\")" % d, tool="ha_form", how="its form shows it")

    def services():
        for d, all_ in ha.ws("get_services").items():
            for s, v in all_.items():
                f.add("services", "service.%s.%s" % (d, s), "Service %s.%s" % (d, s), words_of_fields(v), ["Developer tools", "Actions", "%s.%s" % (d, s)],
                      "ha_call_service(\"%s.%s\", {...})" % (d, s), tool="ha_call_service", how="listed by get_services")

    for name, read in (("pages", pages), ("core", core), ("entities", entities), ("integrations", integrations), ("helpers", helpers), ("services", services)):
        f.source(name, read)
    return f


def words_of_fields(service):
    out = []
    for k, v in (service.get("fields") or {}).items():
        out += list(v["fields"]) if "fields" in v else [k]
    return out[:20]


def check(option):
    """For options put in by hand: {"ws": "<command>"} or {"rest": "/api/..", "has": "key"}."""
    c = option["check"]
    if c.get("ws"):
        return ha.ws_many([{"type": c["ws"]}])[0][0]
    if c.get("rest"):
        answer = ha.rest(c["rest"])
        return not c.get("has") or c["has"] in answer
    return None
