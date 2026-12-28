"""How the option map of UniFi Access is read: the tools of the installed package, the app's settings, and the settings of
the door hub with its terminals. Served by server.py. A menu name that no live answer can prove is `unknown`."""
import option_map
import unifi_api
import unifi_ui as ui
import upstream

SYSTEM = "unifi-access"
API = "/proxy/access/api/v2/"
LOOK_NEXT = {
    "tools": "the live tool list: access_tool_index(search=\"...\") of the MCP unifi-access",
    "api": "the console's API: " + API + "settings, devices, access_policies, schedules, door_groups",
    "web": "the web page in the browser: the console's address, or unifi.ui.com, > Access > Settings, and Access > Devices > (door hub) > Settings and Terminal Manager",
    "docs": "the maker's documentation: https://help.ui.com (Access)",
}
GENERAL = ["Access", "Settings", "General"]
HUB = ["Access", "Devices", "(door hub)"]
TERMINAL = HUB + ["Settings", "Terminal Manager"]
FACE = "adopting a reader that knows faces (such as G3 Reader Pro or G6 Entry)"
CAPTURE = "installing a drive in the console"

# Settings of the app: (field, name, words, path, step it appears after)
SETTINGS = [
    ("time_format", "Time format", "12 24 hour clock", GENERAL, ""), ("enable_recording_in_protect", "Video recording of door events in Protect", "camera unlock", GENERAL + ["Video Recording"], ""),
    ("pin_code_length", "PIN length: number of digits", "code digits", GENERAL + ["PIN"], ""), ("pin_code_length_type", "PIN length fixed or variable", "code digits", GENERAL + ["PIN"], ""),
    ("pin_code_length_range", "PIN shortest and longest length", "code digits minimum maximum", GENERAL + ["PIN"], "choosing a variable PIN length"),
    ("pin_code_shuffle", "Shuffle the digits of the PIN keypad", "random keypad code", GENERAL + ["PIN"], "adopting a reader with a keypad on its screen"),
    ("enbale_user_remote_unlock", "Remote unlock through UniFi Endpoint", "app phone open door away", GENERAL + ["Remote Unlock"], ""),
    ("notify_to_admin", "Notify admins of doorbell rings", "push notification phone bell", GENERAL + ["Doorbell"], ""),
    ("door_bell_ring_expire_second", "End an active doorbell call after some time", "ring length timeout seconds", GENERAL + ["Doorbell", "End Active Doorbell Call"], ""),
    ("disabled_live_view_for_clients", "Live view on or off", "video camera", GENERAL + ["Live View"], ""), ("live_view_timeout_for_doorbell", "End live view after some time", "timeout seconds video", GENERAL + ["End Live View"], ""),
    ("mngt_network_id", "Network that Access devices are looked for in", "vlan discovery", GENERAL + ["Network"], ""), ("discovery_broadcast_ips", "Addresses where devices are looked for", "discovery broadcast", GENERAL + ["Network"], ""),
    ("allow_third_party_nfc_cards", "Allow NFC cards of other makers", "rfid tag badge", ["Access", "Settings", "Card Inventory"], ""),
    ("enable_express_mode", "Express mode of Touch Pass", "apple wallet phone unlock without face id", ["Access", "Settings", "Touch Pass"], "adding Touch Pass to a reader that supports it"),
    ("auto_update_device", "Update Access devices by themselves", "firmware automatic", ["Access", "Devices", "Update"], ""), ("auto_update_device_time", "Time of the automatic device updates", "firmware hour", ["Access", "Devices", "Update"], "turning on automatic updates"),
    ("capture_enable", "Record who is at the reader", "photo video capture", GENERAL + ["Video Recording"], CAPTURE), ("capture_record_seconds", "Length of a reader's recording", "video seconds", GENERAL + ["Video Recording"], CAPTURE),
    ("capture_save_minute", "How long reader recordings are kept", "retention days", GENERAL + ["Data Retention"], CAPTURE), ("record_audio", "Sound in reader recordings", "microphone audio", GENERAL + ["Video Recording"], CAPTURE),
    ("face_enable", "Unlock by face", "facial recognition", GENERAL + ["Face Unlock"], FACE), ("face_anti_spoofing_level", "Protection against photos in face unlock", "anti spoofing", GENERAL + ["Face Unlock"], FACE),
    ("face_detect_distance", "Distance of face detection", "facial", GENERAL + ["Face Unlock"], FACE), ("allow_storing_face_photo", "Keep face photos", "privacy", GENERAL + ["Face Unlock"], FACE),
    ("entry_greet", "Greeting when someone enters", "welcome message voice", ["Access", "Devices", "(reader)", "Settings", "Greeting"], "adopting a reader with a screen or voice"),
    ("exit_greet", "Greeting when someone leaves", "goodbye message voice", ["Access", "Devices", "(reader)", "Settings", "Greeting"], "adopting a reader with a screen or voice"),
    ("unlock_failure_limit", "Lock a reader after wrong tries", "failed attempts limit brute force", GENERAL, ""), ("lockdown", "Emergency lockdown of all doors", "lock everything", ["Access", "Dashboard", "Emergency"], ""),
    ("evacuation", "Emergency evacuation: unlock all doors", "fire open everything", ["Access", "Dashboard", "Emergency"], ""), ("language", "Language", "translation", GENERAL, ""),
]
AUX = TERMINAL + ["Auxiliary (AUX)"]


def _aux(kind):
    return "choosing %s at the mode of the AUX terminal" % kind


# Settings of the door hub: (field, name, words, path, step it appears after)
HUBS = [
    ("alias", "Name of the door hub", "rename", HUB + ["Settings"], ""), ("lock_type", "Door state: scheduled, kept locked, kept unlocked", "leave unlocked hold open", HUB + ["Overview", "Leave Unlocked"], ""),
    ("unlock_time_period", "Unlock schedule: hours in which the door stays open", "timetable office automatic", HUB + ["Settings", "Unlock Schedule"], "ticking Enable Unlock Schedule"),
    ("hold_relay_seconds", "How long the lock stays open after an unlock", "relay seconds duration strike time", TERMINAL + ["Lock"], ""),
    ("input_rex_mode", "Exit button: normally open or closed (trigger level)", "request to exit rex nc no", TERMINAL + ["Button"], ""), ("rex_button_mode", "What the exit button does", "request to exit push rex", TERMINAL + ["Button"], ""),
    ("input_ren_mode", "Motion terminal: normally open or closed (trigger level)", "request to enter ren nc no sensor", TERMINAL + ["Motion"], ""), ("ren_button_mode", "What the motion terminal does", "request to enter ren", TERMINAL + ["Motion"], ""),
    ("dps_mode", "Door position sensor: normally open or closed", "contact dps open closed magnet", TERMINAL + ["Door Position"], ""), ("input_emer_mode", "Emergency input: normally open or closed", "fire alarm nc no", TERMINAL + ["Emergency"], ""),
    ("emergency_mode", "What the emergency input does: evacuate or lock down", "fire alarm unlock", TERMINAL + ["Emergency"], ""), ("lockdown", "Lockdown of this door", "emergency lock", HUB + ["Settings", "Manage", "Lockdown"], ""),
    ("aux_mode_dry", "What the dry AUX terminal drives: door operator, siren or chime", "auxiliary relay opener bell", AUX, ""), ("aux_mode_wet", "What the 12 V AUX terminal drives: door operator, siren or chime", "auxiliary wet opener bell", AUX, ""),
    ("aux_delay_dry", "Delay before the door operator opens", "auxiliary opener wait", AUX, _aux("Door Operator")), ("aux_hold_dry", "How long the door operator is held", "auxiliary opener duration", AUX, _aux("Door Operator")),
    ("aux_dry_siren_time", "How long the siren on the AUX terminal sounds", "alarm duration", AUX, _aux("Siren")), ("aux_dry_bell_time", "How long the chime on the AUX terminal sounds", "wired bell duration", AUX, _aux("Chime")),
]
CAPABLE = [("double_badge", "Double-badge override: badge twice to keep the door open", "card twice toggle unlock", HUB + ["Settings", "Double-Badge Override"]),
           ("first_person_in", "First person in: the schedule starts when someone enters", "unlock schedule arrival", HUB + ["Settings", "Unlock Schedule"]),
           ("dps_alarm", "Alarm when the door is held or forced open", "door position warning ajar", HUB + ["Settings"]), ("two_factor_auth", "Two ways to prove who you are at a door", "card and pin", ["Access", "Settings", "Policies & Schedules"])]
PAGES = [("access_policies", "Access policies: who may open which door when", "permission rights user group", ["Access", "Settings", "Policies & Schedules"], "access_update_policy"),
         ("schedules", "Access schedules", "hours timetable", ["Access", "Settings", "Policies & Schedules", "Schedules"], "access_list_schedules"), ("holiday_groups", "Holidays in schedules", "vacation closed", ["Access", "Settings", "Policies & Schedules", "Holidays"], ""),
         ("door_groups", "Door groups", "site floor", ["Access", "Settings", "Policies & Schedules"], "access_list_door_groups"), ("visitors", "Visitors and their passes", "guest temporary code qr", ["Access", "Visitors"], "access_create_visitor"),
         ("users", "People: cards, PINs, assigned policies", "credential nfc user", ["Access", "People"], "access_list_users")]
# Entries of the menus that no API answer proves: recorded from the maker's pages
SEEN = [("hub.manage.firmware", "Manual firmware update of the hub", "upgrade url", HUB + ["Settings", "Manage"]), ("hub.manage.support", "Download the hub's support file", "logs diagnostics", HUB + ["Settings", "Manage"]),
        ("hub.manage.locate", "Locate the hub: blink its light", "find led", HUB + ["Settings", "Manage"]), ("hub.manage.restart", "Restart the hub", "reboot", HUB + ["Settings", "Manage"]),
        ("hub.manage.remove", "Remove the hub", "unadopt forget", HUB + ["Settings", "Manage"]), ("page.token", "API token of Access", "developer key integration", GENERAL + ["API Token"]),
        ("page.logs", "How long Access logs are kept", "data retention history delete", GENERAL + ["Data Retention"]),
        ("page.cards", "Card inventory: register NFC cards", "badge tag add", ["Access", "Settings", "Card Inventory"]), ("page.touchpass", "Touch Pass: unlock with the phone's wallet", "apple google wallet", ["Access", "Settings", "Touch Pass"])]


def version():
    return upstream.version(SYSTEM, "access")


def hub(c):
    """The first device that is a door hub, with its configs."""
    todo = list(c.rows(API + "devices"))
    while todo:
        d = todo.pop(0)
        if isinstance(d, list):
            todo += d
        elif "is_hub" in (d.get("capabilities") or []):
            return d
    raise ValueError("no door hub in the device list")


def collect():
    f = option_map.Found()
    c = upstream.console(SYSTEM)
    try:
        known = upstream.tools(SYSTEM)
    except (OSError, ValueError, KeyError):
        known = {}

    def route(name, note=""):
        got = upstream.runner(SYSTEM, name, known) if name else None
        return (got[0], got[1] + note + "; or the web page") if got else ("", "")

    def add(src, id, name, words, path, call, step, how, tool=""):
        f.add(src, id, name, words, path, call, tool=tool, state="appears_after" if step else "present", after=step, chain=[path[-1], step, name] if step else [], how=how)

    def settings():
        now = c.get(API + "settings")["data"]
        labels, listed = ui.texts_access(c), {s[0] for s in SETTINGS}
        met = {FACE: bool(now.get("support_face_devices")), CAPTURE: bool(now.get("has_hdd_exist")), "choosing a variable PIN length": now.get("pin_code_length_type") not in (None, "", "fixed"),
               "turning on automatic updates": bool(now.get("auto_update_device"))}
        for key, name, words, path, step in SETTINGS:
            if key in now:
                add("settings", "setting." + key, name, words.split() + [key], path, "web page: %s; the API field is in %ssettings" % (" > ".join(path), API), "" if met.get(step) else step,
                    "field %s of the live settings%s" % (key, "; that step is still open, as the live settings or the devices show" if step and not met.get(step) else ""))
        for key in unifi_api.fields(now):
            top = key.split(".")[0]
            if top not in listed and not key.startswith(("has_", "support_", "show_", "is_", "face_error", "mgnt_", "all_", "agreed", "face_anti_spoofing_device", "controller_ip", "touch_pass_count")):
                f.add("settings", "setting." + key, "Access: " + (labels.get(key) or ui.human(key)), [key], ["Access", "Settings", ui.human(key)], "web page; the API field %s is in %ssettings" % (key, API),
                      how="field %s of the live settings; the menu path is inferred" % key)

    def hubs():
        d = hub(c)
        have, can = {x["key"] for x in d["configs"]}, set(d["capabilities"])
        run, call = route("access_update_device_config", "")
        for key, name, words, path, step in HUBS:
            if key in have:
                add("hub", "hub." + key, name, words.split() + [key, "hub"], path, "%s with %s" % (call, key) if call else "web page: " + " > ".join(path), step,
                    "config %s of the live door hub" % key, tool=run)
        for key, name, words, path in CAPABLE:
            if key in can:
                f.add("hub", "hub." + key, name, words.split() + [key], path, "web page: " + " > ".join(path), how="the live door hub reports the capability " + key)

    def pages():
        for key, name, words, path, tool in PAGES:
            c.rows(API + key)
            run, call = route(tool)
            f.add("pages", "page." + key, name, words.split(), path, call or "web page: " + " > ".join(path), tool=run,
                  how="%s%s answered; the menu path is inferred" % (API, key))

    def recorded():
        for id, name, words, path in SEEN:
            f.add("recorded", id, name, words.split(), path, "web page: " + " > ".join(path), state="unknown",
                  how="recorded from the maker's pages, not read on this console")

    try:
        for name, read in (("tools", lambda: upstream.add_tools(f, SYSTEM)), ("settings", settings), ("hub", hubs), ("pages", pages), ("recorded", recorded),
                           ("alarms", lambda: ui.alarms(c, f, "access", "Access"))):
            f.source(name, read)
    finally:
        ui.forget(c)
    return f
