"""How the option map of UniFi Talk is read: the option index inside the Talk pages, the settings and devices that the
Talk API reports, and the server's reference of its endpoints (talk_endpoint_catalog). It reads only, with the session
of the server."""
import re

import option_map
import server as talk
import unifi_ui as ui

LOOK_NEXT = {
    "tools": "the live tool list of the MCP unifi-talk, and talk_endpoint_catalog(section)",
    "api": "the Talk API: talk_api_get(\"setting/config\"), \"devices\", \"users\" and the other paths of the reference",
    "web": "the web page in the browser: the console's address, or unifi.ui.com, > Talk > Settings: Phone Lines, Call Handling, Notifications, System",
    "docs": "the maker's documentation: https://help.ui.com (Talk)",
}
LINES = ["Talk", "Settings", "Phone Lines"]
CALLS = ["Talk", "Settings", "Call Handling"]
MENUS = [  # start of an id -> menu path
    ("talk.settings.numbers", LINES + ["UniFi Talk Service"]), ("talk.settings.third-party-sip", LINES + ["3rd Party SIP"]), ("talk.settings.call-handling.general", CALLS + ["General"]),
    ("talk.settings.call-handling.call-parking", CALLS + ["Call Parking"]), ("talk.settings.call-handling.call-blocking", CALLS + ["Call Blocking"]), ("talk.settings.call-handling.webhooks", CALLS + ["Webhooks"]),
    ("talk.settings.notifications", ["Talk", "Settings", "Notifications"]), ("talk.settings.system", ["Talk", "Settings", "System"]), ("talk.devices", ["Talk", "Phones"]), ("talk.contacts", ["Talk", "Insights", "Contacts"]),
    ("talk.call-logs", ["Talk", "Insights", "Call Logs"]), ("talk.sms", ["Talk", "Insights", "SMS"]), ("talk.ai-transcripts", ["Talk", "Insights", "AI Transcripts"]), ("talk.groups", ["Talk", "Call Routing", "Groups"]),
    ("talk.call-queues", ["Talk", "Call Routing", "Call Queues"]), ("talk.smart-attendant", ["Talk", "Call Routing", "Smart Attendant"]), ("talk.interface-designer", ["Talk", "Interface Designer"]), ("talk", ["Talk"]),
]
ROUTES = [("talk.settings.third-party-sip", "talk_upsert_sip_gateway", "talk_list_sip_gateways"), ("talk.settings.call-handling.call-blocking", "talk_block_numbers", "talk_list_blocked_numbers"),
          ("talk.settings.numbers", "", "talk_list_numbers"), ("talk.settings", "talk_update_setting", "talk_get_settings"), ("talk.devices", "talk_update_device_settings", "talk_list_devices"),
          ("talk.contacts", "talk_update_contact", "talk_list_contacts"), ("talk.call-logs", "talk_delete_call_logs", "talk_call_log"), ("talk.sms", "talk_send_sms", "talk_sms_conversations"),
          ("talk.groups", "talk_upsert_group", "talk_list_groups"), ("talk.call-queues", "talk_upsert_queue", "talk_list_queues"), ("talk.smart-attendant", "talk_upsert_switchboard_item", "talk_get_switchboard")]
# What the page of UniFi Talk Service offers before there is a number of its own
BEFORE_A_NUMBER = {"talk.settings.numbers", "talk.settings.numbers.purchase-plan", "talk.settings.numbers.porting-start"}
SETTINGS = [  # field of setting/config: (field, name, words, path)
    ("voicemail_enabled", "Voicemail on or off", "answering machine", CALLS + ["General", "Voicemail"]), ("global_voicemail_timeout", "Rings before voicemail answers", "timeout seconds pick up", CALLS + ["General", "Voicemail Timeout"]),
    ("global_voicemail_greeting", "Default voicemail greeting", "message recording", CALLS + ["General", "Default Voicemail Greeting"]), ("voicemail_email_enabled", "Voicemail by email", "mail notification", ["Talk", "Settings", "Notifications", "Voicemail"]),
    ("voicemail_email_transcriptions_enabled", "Voicemail written out in the email", "transcription text", ["Talk", "Settings", "Notifications", "Voicemail"]), ("call_log_recording_enabled", "Call recording", "record calls audio", CALLS + ["General", "Call Recording"]),
    ("caller_id_passthrough_enabled", "Caller ID passthrough: forwarded calls show the real caller", "number forward clip", CALLS + ["General", "Caller ID Passthrough"]), ("nat_needs_static_port", "Static signalling port", "sip nat port", ["Talk", "Settings", "System"]),
    ("advanced_call_routing_enabled", "Advanced call routing", "media path", ["Talk", "Settings", "System"]), ("logging_level", "Debug logging of Talk", "log level", ["Talk", "Settings", "System", "Debug Logging"]),
    ("sip_trace", "SIP trace in the logs", "debug packets", ["Talk", "Settings", "System"]), ("audio_codec_list", "Audio codecs in use and their order", "g711 opus quality", ["Talk", "Settings", "System", "Audio Codec"]),
    ("ai_call_transcriptions_enabled", "AI transcription of calls", "text transcript", CALLS + ["General", "AI Transcriptions"]),
]


class Session:
    """The server's one session, in the shape that unifi_ui reads. A page that is refused is not a reason to sign in
    again, so everything after the first call goes past the server's sign-in."""

    def __init__(self):
        r = talk._request("GET", talk.API + "/info")
        if r.status_code != 200:
            raise ValueError("HTTP %d for Talk's info" % r.status_code)

    def fetch(self, path):
        return talk._client.request("GET", talk.BASE + path)

    def request(self, method, path):
        r = self.fetch(path)
        r.raise_for_status()
        return r

    def get(self, path):
        r = self.request("GET", path)
        if "json" not in r.headers.get("content-type", ""):
            raise ValueError("%s is not found as an API" % path)
        return r.json()

    def talk(self, path):
        answer = self.get(talk.API + "/" + path)
        return answer.get("data", answer) if isinstance(answer, dict) else answer


def version():
    v = ui.app_version(Session(), "talk")
    return v and "Talk " + v


def collect():
    f = option_map.Found()
    s = Session()

    def pages():
        index = {k: w for k, w in ui.talk(s).items() if not k.startswith("talk.setup")}
        if len(index) < 60:
            raise ValueError("the option index of the Talk page has only %d entries: its format changed" % len(index))
        own_number = bool(talk._rows(s.talk("number/list")))
        for id, w in index.items():
            path = list(next(p for k, p in MENUS if id == k or id.startswith(k + ".") or k == "talk"))
            if w.title not in path:
                path.append(w.title)
            state, after, chain, how = "present", "", [], "in the option index of the Talk page"
            if w.steps:
                via, action = w.steps[0]
                step = index[via].title if via in index else ui.human(via.split(".")[-1])
                state, after, chain = "appears_after", "%s \"%s\"" % ("turning on" if action == "select" else "opening", step), [step, w.title]
                how += ", which names that step"
            elif id.startswith("talk.settings.numbers") and id not in BEFORE_A_NUMBER and not own_number:
                state, after, chain = "appears_after", "buying or porting a number of UniFi Talk Service", ["Purchase Plan or Port Existing Number", w.title]
                how += "; the console lists no number of its own"
            elif ui.condition(w.body):
                state, after = "appears_after", ui.condition(w.body)
                how += ", which names the condition"
            if w.reason and not w.reason.startswith("listed"):
                state, after = "appears_after", "; ".join(x for x in (after, "the maker's condition: " + w.reason) if x)
            route = next((r for r in ROUTES if id.startswith(r[0])), ("", "", ""))
            if re.search(r"\b(?:delete|remove)", id.split(".")[-1]) and "delete" not in route[1]:
                route = ("", "", route[2])
            f.add("pages", "page." + id.removeprefix("talk."), w.title, ui.words(w.body) + re.split(r"[.-]", id)[2:], path,
                  (route[1] + "(...), read with " + route[2] if route[1] else "read with %s; change it in the web page" % route[2] if route[2] else "web page: " + " > ".join(path)),
                  tool=route[1] or route[2], state=state, after=after, chain=chain, how=how)

    def settings():
        now = s.talk("setting/config")
        for key, name, words, path in SETTINGS:
            if key in now:
                f.add("settings", "setting." + key, name, words.split() + [key], path,
                      "talk_update_setting (its path is in talk_endpoint_catalog(\"settings\")), read with talk_get_settings", tool="talk_update_setting",
                      how="field %s of the live setting/config" % key)

    def devices():
        now = {k for d in talk._rows(s.talk("devices")) for k in d}
        for key, name, words in (("display_name", "Name shown on a phone", "label screen"), ("contact_list", "Contact list of a phone", "phone book"), ("user_id", "Who a phone belongs to", "assign extension owner"),
                                 ("user_id_line2", "Second line of a phone or adapter", "assign extension ata"), ("secretary_mode", "Secretary mode of a phone", "assistant answer for"), ("additional_config", "Extra configuration of a phone", "raw p-values")):
            if key in now:
                f.add("devices", "device." + key, name, words.split() + [key], ["Talk", "Phones", "(phone)", "Settings"], "talk_assign_device or talk_update_device_settings; read with talk_list_devices",
                      tool="talk_update_device_settings", how="field %s of the live devices; the place in the panel is inferred" % key)

    def answers(path):
        """Whether a plain GET of the reference still answers. Files, exports and paths with a parameter aren't tried."""
        if "{" in path or re.search(r"audio|file|export|download|csv|diagnos|auth|capture|greeting|record", path):
            return False
        try:
            return s.fetch(talk.API + "/" + path.strip("/")).status_code == 200
        except Exception:
            return False

    def catalog():
        part, done = "", set()
        for line in talk._CATALOG.splitlines():
            head = re.match(r"\[([^\]]+)\]", line)
            part = head[1] if head else part
            for verb, path, said in re.findall(r"(?:^|\|\s*)(GET|POST|PUT|DELETE) ([\w/{}.\[\]-]+)\s*([^|]*)", line):
                if (verb, path) in done:
                    continue
                done.add((verb, path))
                said = said.strip(" -")
                live = verb == "GET" and answers(path)
                tool = "talk_api_get" if verb == "GET" else "talk_api_call"
                f.add("catalog", "api.%s.%s" % (verb.lower(), path.strip("/")), "Talk API: " + (said[:70] or ui.human(path)), [part, path, verb], ["Talk API", part, verb + " " + path],
                      "talk_api_get(\"%s\")" % path if verb == "GET" else "talk_api_call(\"%s\", \"%s\", ...)" % (verb, path), tool=tool,
                      state="present" if live else "unknown", needs=[] if live else ["not tried on this console: it is from the server's reference"],
                      how="the endpoint answered" if live else "in the server's endpoint reference")

    try:
        for name, read in (("pages", pages), ("settings", settings), ("devices", devices), ("catalog", catalog)):
            f.source(name, read)
    finally:
        ui.forget(s)
    return f
