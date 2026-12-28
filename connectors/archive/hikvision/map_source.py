"""How the option map of the recorder is read. Three sources, all only read; option_map adds the connector's own tools.

web      the recorder's own web program: its menu, its settings pages and its English texts. These files are open without a
         sign-in, so the menu path and the rule that shows or hides a field are the maker's own words. No page is opened
         signed in: whether a tab shows is worked out from the capabilities document that the page itself asks.
isapi    the recorder's settings documents and their capabilities documents: each element is an option.
cameras  the cameras' own documents, one camera of each model, through the recorder's port 650NN.

A document that the recorder refuses (403, notSupport, busy) is `unknown` with that reason, never absent.
"""
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

import httpx

import option_map
import server as nvr

LOOK_NEXT = {
    "tools": "list_cameras and device_info, and nvr_camera_probe to see whether the camera is online",
    "api": "the recorder's API: isapi_get(\"/ISAPI/System/capabilities\") says what it can do; nvr_camera_probe asks a camera itself",
    "web": "the web page in Chrome: %s > Configuration. A camera's own page is on port 650NN (NN = channel) while it is online" % nvr.BASE,
    "docs": "the maker's documentation for your model (user manual, ISAPI guide) on hikvision.com; some settings are only on the recorder's own screen",
}
WEB = nvr.BASE + "/doc/"
TOP = ["Web page", "Configuration"]
GENERIC = re.compile(r"^(save|ok|cancel|close|add|delete|modify|browse|refresh|search|select all|clear( all)?|next|previous|copy to\W*|\W*|\d+)$", re.I)

# The recorder's settings documents: (document, its capabilities document, the web page that shows it, title)
DOCS = [
    ("System/deviceInfo", "System/deviceInfo/capabilities", "system/settingBasic", "Device"),
    ("System/time", "System/time/capabilities", "system/settingTime", "Time"),
    ("System/time/ntpServers", "", "system/settingTime", "Time server"),
    ("System/Network/interfaces", "System/Network/interfaces/capabilities", "network/basicTcpIp", "Network"),
    ("System/Network/extension", "System/Network/extension/capabilities", "network/basicTcpIp", "Network"),
    ("System/Network/DDNS", "System/Network/DDNS/capabilities", "network/basicDdns", "Dynamic DNS"),
    ("System/Network/PPPoE", "System/Network/PPPoE/capabilities", "network/basicPppoe", "PPPoE"),
    ("System/Network/UPnP/ports", "", "network/basicPortMap", "Port mapping (UPnP)"),
    ("Security/adminAccesses", "Security/adminAccesses/capabilities", "network/basicPort", "Ports"),
    ("System/Network/SNMP", "", "network/advancedSnmp", "SNMP"),
    ("System/Network/mailing", "System/Network/mailing/capabilities", "network/advancedEmail", "Email"),
    ("System/Network/EZVIZ", "System/Network/EZVIZ/capabilities", "network/advancedPlatform", "Hik-Connect cloud"),
    ("System/Network/Integrate", "System/Network/Integrate/capabilities", "network/advancedProtocolConfig", "Integration protocol"),
    ("System/Network/interfaces/1/ieee802.1x", "System/Network/interfaces/1/ieee802.1x/capabilities", "network/advanced8021x", "802.1X"),
    ("System/logServer", "System/logServer/capabilities", "network/advancedLogServer", "Log server"),
    ("System/Network/ssh", "", "system/securityService", "SSH"),
    ("System/Video/outputs/channels", "", "system/settingMenu", "Monitor output"),
    ("System/Audio/channels", "", "", "Recorder audio"),
    ("System/TwoWayAudio/channels", "", "storage/advancedTalk", "Two-way audio"),
    ("System/IO/inputs", "", "event/eventAlarmInput", "Alarm input"),
    ("System/IO/outputs", "", "event/eventAlarmOutput", "Alarm output"),
    ("System/Holidays", "System/Holidays/capabilities", "storage/advancedHoliday", "Holiday"),
    ("System/DeviceLanguage", "System/DeviceLanguage/capabilities", "", "Language of the recorder's own screen"),
    ("ContentMgmt/InputProxy/channels", "ContentMgmt/InputProxy/channels/capabilities", "system/channelDigital", "Camera connection"),
    ("ContentMgmt/InputProxy/channels/1", "ContentMgmt/InputProxy/channels/1/capabilities", "system/channelDigital", "Camera connection"),
    ("ContentMgmt/InputProxy/customProtocols", "", "system/channelDigital", "Custom protocol"),
    ("ContentMgmt/StreamingProxy/channels", "", "videoAudio/video", "Video stream"),
    ("ContentMgmt/ZeroStreaming/channels", "", "videoAudio/zeroChannel", "Channel-zero (all cameras in one stream)"),
    ("ContentMgmt/ZeroVideo/channels", "", "videoAudio/zeroChannel", "Channel-zero (all cameras in one stream)"),
    ("ContentMgmt/ImageProxy/channels", "ContentMgmt/ImageProxy/channels/1/capabilities", "image/display", "Image, as the recorder holds it"),
    ("ContentMgmt/Storage/hdd", "ContentMgmt/Storage/hdd/capabilities", "storage/storageManageHarddisk", "Hard disk"),
    ("ContentMgmt/Storage/extension", "ContentMgmt/Storage/extension/capabilities", "storage/advancedSetting", "Recording storage"),
    ("ContentMgmt/Storage/hdd/SMARTTest/config", "", "storage/storageManageHddTest", "Disk health test (S.M.A.R.T.)"),
    ("ContentMgmt/record/tracks/101", "ContentMgmt/record/tracks/101/capabilities", "storage/planRecord", "Record schedule"),
    ("ContentMgmt/record/tracks", "", "storage/planRecord", "Record schedule"),
    ("Event/triggers", "", "event/eventMotion", "What an event does"),
    ("Event/schedules/motionDetections", "", "event/eventMotion", "Motion arming schedule"),
    ("Event/notification/httpHosts", "", "", "Alarm to an HTTP server"),
    ("Security/users", "", "system/userManage", "User"),
    ("Security/onlineUser", "", "system/userOnlineUser", "Who is signed in"),
    ("Security/webCertificate", "Security/webCertificate/capabilities", "system/securityAuth", "Web sign-in method"),
    ("Security/RTSPCertificate", "Security/RTSPCertificate/capabilities", "system/securityAuth", "RTSP sign-in method"),
    ("System/status", "", "", "Recorder status"),
]
# Documents that many recorders refuse, or that only some have. Each refresh asks; one that answers becomes an option.
REFUSED = [
    ("System/Network/ftp", "network/advancedFtp", "FTP upload of pictures"), ("System/Network/qos/dscp", "network/advancedQos", "QoS (DSCP)"),
    ("System/Network/bond", "network/basicTcpIp", "Network bonding (two ports as one)"), ("System/Network/ipFilter", "system/securityAccessRestrict", "IP address filter"),
    ("System/configurationData", "system/maintainUpgrade", "Export of the configuration file"), ("System/autoReboot", "system/maintainUpgrade", "Automatic reboot"),
    ("ContentMgmt/Storage/quota", "storage/advancedSetting", "Disk quota per camera"), ("ContentMgmt/Storage/hddGroup", "storage/advancedSetting", "Disk groups"),
    ("ContentMgmt/Storage/nas/capabilities", "storage/storageManageNfs", "Network disk (NAS)"), ("ContentMgmt/Storage/manualRecord", "storage/planRecord", "Manual recording"),
    ("Event/channels/capabilities", "event/event", "Which events each camera supports"), ("PTZCtrl/channels", "", "PTZ: list of cameras that can turn"),
    ("PTZCtrl/channels/1/homeposition", "", "PTZ home position"), ("PTZCtrl/channels/1/parkaction", "", "PTZ park action"),
    ("Security/illegalLoginLock", "system/securityService", "Lock after wrong sign-ins"),
]
# The cameras' own documents: (settings or "", capabilities, page of the recorder that shows the same, title)
CAMERA = [
    ("Image/channels/1", "Image/channels/1/capabilities", "image/display", "Camera image"),
    ("System/Video/inputs/channels/1/overlays", "System/Video/inputs/channels/1/overlays/capabilities", "image/osd", "Text on the picture (OSD)"),
    ("System/Video/inputs/channels/1/motionDetection", "System/Video/inputs/channels/1/motionDetection/capabilities", "event/eventMotion", "Motion detection"),
    ("", "Streaming/channels/101/capabilities", "videoAudio/video", "Main stream"),
    ("", "Streaming/channels/102/capabilities", "videoAudio/video", "Sub-stream"),
    ("", "System/TwoWayAudio/channels/1/capabilities", "videoAudio/audio", "Camera microphone and speaker"),
    ("", "Smart/LineDetection/1/capabilities", "event/smartLineDetection", "Line crossing detection"),
    ("", "Smart/FieldDetection/1/capabilities", "event/smartFieldDetection", "Intrusion detection"),
    ("", "Smart/FaceDetect/1/capabilities", "event/smartFaceDetect", "Face detection"),
    ("System/Hardware", "System/Hardware/capabilities", "", "Camera hardware"),
]
# Fields that a camera shows only after another one is set. Counts only while the camera lists the field in its
# capabilities and leaves it out of its settings: (document, start of the field, step, chain)
STEPS = [
    ("Image/channels/1", "IrcutFilter/Schedule", "setting Day/Night Switch to schedule", ["Day/Night Switch", "schedule", "start and end time"]),
    ("Image/channels/1", "NoiseReduce/AdvancedMode", "setting Noise Reduction to advanced (Expert Mode)", ["Digital Noise Reduction", "advanced (Expert Mode)", "space and time level"]),
    ("Image/channels/1", "NoiseReduce/GeneralMode", "setting Noise Reduction to general (Normal Mode)", ["Digital Noise Reduction", "general (Normal Mode)", "level"]),
    ("Image/channels/1", "WDR/WDRLevel", "setting WDR to on", ["WDR", "open", "WDR level"]),
    ("Image/channels/1", "HLC/HLCLevel", "switching HLC on", ["HLC", "on", "HLC level"]),
    ("Image/channels/1", "BLC/BLCRegionList", "setting BLC to Region", ["BLC", "Region", "area"]),
    ("Image/channels/1", "Exposure/OverexposeSuppress/DistanceLevel", "setting Smart Supplement Light to manual", ["Smart Supplement Light", "manual", "level"]),
    ("System/Video/inputs/channels/1/motionDetection", "MotionDetectionLayout/layout/RegionList", "setting the area type to region", ["area type", "region", "draw the area"]),
]
# Everyday words for the maker's terms: (what the element path or label holds, words)
SAID = [
    (r"IrcutFilter|Day/Night", "day night switch infrared black white color vision"), (r"SupplementLight|irLight|Smart Supplement", "infrared light night vision lamp brightness"),
    (r"\bWDR|\bBLC", "backlight dark bright sun window"), (r"HLC", "headlights glare"), (r"ImageFlip|Mirror", "upside down rotate turn mirror flip"),
    (r"corridor|Rotate", "rotate portrait hallway"), (r"powerLineFrequency|Video Standard", "flicker 50hz 60hz lamp"), (r"NoiseReduce/", "digital noise reduction grain dnr"),
    (r"Shutter|Exposure", "exposure motion blur"), (r"channelNameOverlay", "camera name on picture"), (r"DateTimeOverlay", "date clock time on picture"),
    (r"TextOverlay", "custom text on picture"), (r"detectionTarget|targetType", "people human vehicle cars only pets"), (r"Track/Duration|^Duration", "how many days keep keeps expire delete old recordings footage retention recorder"),
    (r"PreRecord", "seconds before event recording"), (r"PostRecord", "seconds after event recording keeps recording"), (r"LoopEnable", "overwrite oldest recordings when disk full"),
    (r"enableDormant", "disk sleep standby"), (r"packDuration", "length of one recording file minutes"), (r"SmartCodec", "h.265+ h.264+ smaller recordings"),
    (r"videoCodecType", "h.264 h.265 compression encoding"), (r"BitRate|vbrUpper|vbrLower", "bitrate bandwidth quality size"), (r"GovLength|keyFrame", "i-frame interval keyframe"),
    (r"speakerVolume", "loud loudspeaker"), (r"^noisereduce$", "microphone background noise filter reduce"), (r"\bNTP|ntpServers|synchronizeInterval", "ntp internet clock automatic time"), (r"connMode", "plug and play manual adding method"), (r"SaveAudio", "record sound"),
    (r"verificationCode", "app hik-connect code"), (r"streamEncrypte", "app encrypted stream"), (r"HolidaySchedule|holiday", "holiday vacation"),
    (r"notificationMethod", "send me email when motion is detected beep buzzer notify surveillance center full screen linkage"), (r"timeThreshold", "how long inside before alarm"),
]
# Names for elements whose own name says too little
NAMES = {"record/tracks/Duration": "how long recordings are kept", "record/tracks/Size": "disk space for this camera",
         "extension/LoopEnable": "overwrite the oldest recordings when the disk is full", "extension/enableDormant": "let the disk sleep",
         "extension/packDuration": "length of one recording file", "PreRecordTimeSeconds": "seconds recorded before an event",
         "PostRecordTimeSeconds": "seconds recorded after an event", "DefaultRecordingMode": "record always or only on events",
         "ActionRecordingMode": "record always, on motion or on another event", "IrcutFilter/IrcutFilterType": "day/night switch",
         "IrcutFilter/Schedule/TimeRange/beginTime": "day/night switch, start time of the day picture", "IrcutFilter/Schedule/TimeRange/endTime": "day/night switch, end time of the day picture",
         "IrcutFilter/Schedule/scheduleType": "day/night switch, kind of schedule", "supplementLightMode": "night light (infrared) mode", "irLightBrightness": "infrared light brightness",
         "LineItem/detectionTarget": "which targets count (people, vehicles, all)", "FieldDetectionRegion/detectionTarget": "which targets count (people, vehicles, all)",
         "MotionDetectionLayout/targetType": "which targets count (people, vehicles)", "LineItem/directionSensitivity": "crossing direction",
         "FieldDetectionRegion/timeThreshold": "seconds inside the area before the alarm", "channelNameOverlay/enabled": "show the camera name",
         "DateTimeOverlay/enabled": "show the date and time", "connMode": "adding method (Plug-and-Play or manual)", "TwoWayAudio/noisereduce": "microphone noise filter", "SmartCodec/enabled": "H.264+ / H.265+ (smaller recordings)"}
SKIP = re.compile(r"(^|/)(id|TrackGUID|SrcGUID|ScheduleBlockGUID|SrcUrl\w*|Hyperlinks/.*|normalizedScreen\w*|positionX|positionY|isSup\w+|isSpp\w+|issup\w+|keyIterateNum|salt)$")
_web = {}


# ---------- reading ----------
def version():
    return next(e.text for e in ET.fromstring(nvr._get("/ISAPI/System/deviceInfo").text).iter() if nvr._tag(e.tag) == "firmwareVersion")


def _leaves(text):
    """{element path: its attributes} of a document, without any value."""
    out = {}

    def walk(e, way):
        if not len(e):
            out.setdefault("/".join(way), {}).update({k: v for k, v in e.attrib.items() if k in ("opt", "min", "max")})
        for c in e:
            walk(c, way + [nvr._tag(c.tag)])
    root = ET.fromstring(text)
    walk(root, [])
    out.pop("", None)
    # Lists: drop the list element itself, so that the 1st and the 16th camera give the same option
    first = {k.split("/")[0] for k in out}
    if len(first) == 1 and len(out) > 1 and nvr._tag(root.tag).lower().endswith(("list", "s", "ing", "cap")):
        out = {k.split("/", 1)[-1]: v for k, v in out.items()}
    return out


def _doc(path, channel=0):
    """A document of the recorder, or of the camera on `channel`. A camera checks passwords of its own, so it gets its own
    lock: its refusal must not stop the recorder's tools, and no password is offered to it twice."""
    more = {"base": nvr._proxy_base(channel), "camera": nvr.hmc.FailClosedLatch("hikvision/camera-%d" % channel)} if channel else {}
    return nvr._get("/ISAPI/" + path, timeout=8.0, **more).text


def _refuses(error):
    """The recorder says no to this document. Anything else (busy, no answer in time) tells nothing about its options."""
    return bool(re.search(r"HTTP 40[0345]\b|notSupport|invalidOperation", str(error), re.I)) and "busy" not in str(error).lower()


def _all_answered(busy):
    """Raised at the end of a source: what was read is kept, and what wasn't seen keeps its old proof."""
    if busy:
        raise nvr.ISAPIError("%d didn't answer this time: %s" % (len(busy), ", ".join(busy[:4])))


def _say(way):
    """An element path in words: "IrcutFilter/nightToDayFilterTime" -> "Ircut filter, night to day filter time"."""
    parts = [p for p in way.split("/") if not re.search(r"List$|^(Extensions|CustomExtension|Channel|menu)$", p)][-3:]
    parts = [p for i, p in enumerate(parts) if i == 0 or p.lower() != parts[i - 1].lower()]
    said = [re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", p.replace("UPnP", "Upnp").replace("SNMPv", "Snmpv"))) for p in parts]
    return ", ".join(" ".join(w if w.isupper() or i == 0 else w.lower() for i, w in enumerate(p.split())) for p in said)


def _name(doc, way):
    return next((v for k, v in NAMES.items() if (doc + "/" + way).endswith(k)), "") or _say(way) or "the whole list"


def _more(text):
    return [w for pattern, words in SAID if re.search(pattern, text, re.I) for w in words.split()]


# ---------- the web program ----------
class _Page(HTMLParser):
    """A page template as a tree: [tag, attributes, children, text]."""
    ONE = {"input", "img", "br", "hr", "link", "meta", "param"}

    def __init__(self, text):
        super().__init__()
        self.root = ["", {}, [], ""]
        self.stack = [self.root]
        self.feed(re.sub(r"<!--.*?-->|<script.*?</script>", "", text, flags=re.S))

    def handle_starttag(self, tag, attrs):
        node = [tag, {k: v or "" for k, v in attrs}, [], ""]
        self.stack[-1][2].append(node)
        if tag not in self.ONE:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.ONE:
            self.stack.pop()

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if data.strip():
            self.stack[-1][2].append(["#", {}, [], data.strip()])


class _Web:
    """The recorder's web program: menu, tabs and fields, with what decides whether they show."""

    def __init__(self):
        self.http = httpx.Client(timeout=10.0, verify=nvr.VERIFY_SSL)
        self.lan = {}
        for name in ("Config", "Common"):
            self._texts(self.http.get(WEB + "i18n/en/%s.json" % name).raise_for_status().json())
        self.caps = {}
        for doc in ("System/capabilities", "System/Network/capabilities", "ContentMgmt/capabilities", "Smart/capabilities", "Event/capabilities", "Security/capabilities"):
            try:
                answer = _doc(doc)
            except (nvr.ISAPIAuthRejected, nvr.hmc.GateError):
                raise
            except nvr.ISAPIError:
                continue  # a recorder without this part: its switches stay unknown
            for e in ET.fromstring(answer).iter():
                said = (e.text or "").strip()
                if said in ("true", "false") or said.isdigit():
                    self.caps.setdefault(nvr._tag(e.tag), said == "true" or said.isdigit() and int(said) > 0)
                if nvr._tag(e.tag) == "SnmpCap":
                    self.caps["SnmpCap"] = "true" in "".join(e.itertext())
        self.device = self.file("script/isapi/device.js")
        self.pages, self.tabs = {}, []  # page -> (path, conditions, script)
        self._menu()

    def _texts(self, data):
        for k, v in data.items():
            if isinstance(v, dict):
                self._texts(v)
            elif isinstance(v, str):
                self.lan.setdefault(k, v)

    def file(self, name):
        r = self.http.get(WEB + name)
        return r.text if r.status_code == 200 else ""

    def label(self, node, deep=True):
        """The words that a node shows, or ''."""
        a = node[1]
        bind = a.get("ng-bind") or (re.findall(r"\{\{(.*?)\}\}", a.get("title", "") or a.get("value", "") or node[3]) or [""])[0]
        m = re.fullmatch(r"\s*\w*[Ll]an\w*\.(\w+)\s*", bind)
        if m:
            return self.lan.get(m.group(1), "")
        if node[0] == "#" and "{{" not in node[3]:
            return node[3]
        if not deep:
            return ""
        return " ".join(x for x in (self.label(c) for c in node[2]) if x)

    def _menu(self):
        def tabs(page, path, conds):
            text = self.file("page/config/%s.asp" % page)
            if not text:
                return
            script = self.file("script/config/%s.js" % page)
            self.pages[page] = (path, conds, text, script)
            for li in _all(_Page(text).root, "li"):
                a = next(iter(_all(li, "a")), None)
                m = a and re.match(r"config/([\w/]+)\.asp", a[1].get("href", ""))
                if m and m.group(1) != page:
                    cond = [(li[1][k], script) for k in ("ng-if", "ng-show") if li[1].get(k)]
                    tabs(m.group(1), path + [self.label(a) or m.group(1).split("/")[-1]], conds + cond)
        script = self.file("script/common/menu.js")
        for top in _Page(self.file("page/common/menu.asp")).root[2]:
            name = top[1].get("name")
            rows = [n for n in top[2] if n[0] == "div"]
            if not name or not rows or name == "local":
                continue
            cond = [(top[1][k], script) for k in ("ng-if", "ng-show") if top[1].get(k)]
            title = self.label(rows[0]) or name
            subs = [n for n in rows if n[1].get("name")]
            for n in subs:
                more = [(n[1][k], script) for k in ("ng-if", "ng-show") if n[1].get(k)]
                tabs("%s/%s" % (name, n[1]["name"]), [title, self.label(n)] if self.label(n) else [title], cond + more)
            if not subs:
                tabs("%s/%s" % (name, name), [title], cond)

    # -- does it show? ------------------------------------------------------
    def switch(self, name, script, deep=0):
        """True or False when the capabilities document decides about this switch of the page, else None."""
        if name in ("bNotPlugin", "true", "!0"):
            return True
        if name in ("bSupportPlugin", "false", "!1"):
            return False
        if deep > 5:
            return None
        for text in (script, self.device):
            whole = text is self.device  # that script reads the capabilities documents, so what they don't name counts as false
            found = [self._expression(text, m.end()) for m in re.finditer(r"(?<![\w$])%s\s*[:=](?!=)\s*" % re.escape(name), text)]
            found = [e for e in found if e not in ("!0", "!1", "")]  # those are only the values before the page is loaded
            said = {self.truth(e, script, deep + 1, whole) for e in dict.fromkeys(found)} - {None}
            if said:
                return said.pop() if len(said) == 1 else None
        return None

    def _expression(self, text, start):
        depth = 0
        for i in range(start, min(len(text), start + 1500)):
            c = text[i]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            if depth < 0 or depth == 0 and c in ",;":
                return text[start:i].strip()
        return ""

    def truth(self, e, script, deep=0, whole=False):
        """An expression of switches in three values: True, False, or None for not known."""
        e = e.strip()
        for sign, decides in (("||", True), ("&&", False)):
            parts = _split(e, sign)
            if len(parts) > 1:
                seen = [self.truth(x, script, deep, whole) for x in parts]
                return decides if decides in seen else None if None in seen else not decides
        if e.startswith("(") and e.endswith(")"):
            return self.truth(e[1:-1], script, deep, whole)
        if e.startswith("!") and e not in ("!0", "!1"):
            v = self.truth(e[1:], script, deep, whole)
            return None if v is None else not v
        m = re.fullmatch(r"\w+\.nodeValue\((.*)[\"'](\w+)[\"'],\s*[\"'](b[\"']\)|i[\"']\)>0)", e)
        if m:
            tag = "SnmpCap" if "SnmpCap" in m.group(1) else m.group(2)
            return self.caps.get(tag, False if whole and m.group(3)[0] == "b" else None)
        return self.switch(e.split(".")[-1], self.device if "m_o" in e else script, deep + 1) if re.fullmatch(r"[\w$.]+", e) or e in ("!0", "!1") else None

    def judge(self, conds):
        """(True, False or None from the switches, conditions that depend on another field)."""
        verdict, form = True, []
        for text, script in conds:
            if "||" in text and "'" not in text and '"' not in text and not re.search("calibra|valid|index", text, re.I):
                v = self.truth(text, script)
                verdict = False if v is False or verdict is False else None if v is None else verdict
                continue
            for part in re.split(r"\s*&&\s*", text.strip()):
                names = re.findall(r"[A-Za-z_$][\w$.]*", re.sub(r"'[^']*'|\"[^\"]*\"", "", part))
                if len(names) == 1 and re.fullmatch(r"!?\(?[\w$.]+\)?", part) and (names[0] in ("true", "false") or re.search(r"[sS]up|[sS]pt|Plugin|[cC]apa?\w*\.", names[0])):
                    v = self.truth(part, script)
                    verdict = False if v is False or verdict is False else None if v is None else verdict
                elif re.search(r"\|\||[sS]up|[cC]ap|\$index|valid|check|calibra|length", part, re.I) or "=" in part and "'" not in part:
                    verdict = verdict if verdict is False else None
                else:
                    form.append(part)
        return verdict, form

    # -- fields -------------------------------------------------------------
    def fields(self, page):
        """[(label, section, kind, choices, conditions, disabled, model)] of one page."""
        path, conds, text, script = self.pages[page]
        out, section = [], [""]

        def walk(node, item, own):
            own = own + [("!(%s)" % node[1][k] if k == "ng-hide" else node[1][k], script) for k in ("ng-if", "ng-show", "ng-hide") if node[1].get(k)]
            cls = node[1].get("class", "").split()
            if "title" in cls and not _all(node, "input"):
                section[0] = self.label(node)
                return
            item = node if "item" in cls or node[0] in ("tr", "li") else item
            kind = {"select": "select", "textarea": "text", "button": "button"}.get(node[0]) or (node[1].get("type", "text") if node[0] == "input" else "")
            model = node[1].get("ng-model", "")
            if kind == "button" and self.label(node):
                out.append([self.label(node), section[0], "button", [], own, "", ""])
            elif kind and kind != "hidden" and model:
                same = next((f for f in out if f[6] == model), None)
                if same:
                    return
                inside = [c for c in _flat(item or node) if c[0] in ("span", "label", "#", "div")]
                order = _flat(item or node)
                at = next((i for i, n in enumerate(order) if n is node), 0)
                before = [self.label(n, False) for n in order[:at] if self.label(n, False)]
                after = [self.label(n, False) for n in order[at:] if n in inside and self.label(n, False)]
                name = (after or before or [""])[0] if kind == "checkbox" else (before or [""])[0]
                choices = [(o[1].get("value", ""), self.label(o)) for o in _all(node, "option")] if kind == "select" else []
                if kind == "radio":
                    radios = [n for n in order if n[0] == "input" and n[1].get("ng-model") == model]
                    for r in radios:
                        i = next(i for i, n in enumerate(order) if n is r)
                        choices.append((r[1].get("value", ""), next((self.label(n, False) for n in order[i + 1:] if self.label(n, False)), "")))
                    if not before and choices:
                        name = " / ".join(c for _, c in choices if c)
                out.append([name, section[0], kind, choices, own, node[1].get("ng-disabled", ""), model])
                if kind == "select":
                    return
            for c in node[2]:
                walk(c, item, own)
        walk(_Page(text).root, None, [])
        return [f for f in out if f[0] and not GENERIC.match(f[0].strip())]

    def step(self, form, fields):
        """The maker's condition as a step: "setting Security mode to WEP". '' when the page doesn't name the field."""
        said = []
        for part in form:
            m = re.fullmatch(r"(!?)\(?\s*([\w.$]+)\s*(?:(===?|!==?)\s*['\"]([^'\"]*)['\"]\s*)?\)?", part)
            if m:
                no, model, op, value = m.groups()
            else:
                m = re.fullmatch(r"(!?)\(?\s*['\"]([^'\"]*)['\"]\s*(===?|!==?)\s*([\w.$]+)\s*\)?", part)
                if not m:
                    return ""
                no, value, op, model = m.groups()
            f = next((f for f in fields if f[6] == model), None)
            if not f:
                return ""
            name = f[0].strip(" :")
            if op:
                other = bool(no) != op.startswith("!")
                said.append("setting \"%s\" to %s%s" % (name, "something other than " if other else "", dict(f[3]).get(value) or value))
            else:
                said.append("switching \"%s\" %s" % (name, "off" if no else "on"))
        return " and ".join(said)

    def needs(self, off, fields):
        """What must be set before a field that shows can be filled in: the opposite of its ng-disabled."""
        said = [self.step(["!(%s)" % x if not x.startswith("!") else x[1:]], fields) for x in _split(off, "||")] if off else []
        return said if all(said) else []


def _split(e, sign):
    """Split at `sign`, but not inside brackets."""
    out, depth, last = [], 0, 0
    for i, c in enumerate(e):
        depth += (c in "([{") - (c in ")]}")
        if depth == 0 and e.startswith(sign, i) and i >= last:
            out.append(e[last:i].strip())
            last = i + len(sign)
    return out + [e[last:].strip()]


def _flat(node):
    out = [node]
    for c in node[2]:
        out += _flat(c)
    return out


def _all(node, tag):
    return [n for n in _flat(node) if n[0] == tag]


# ---------- the map ----------
def collect():
    f = option_map.Found()
    paths = {}  # page -> menu path, for the other sources
    names = {}  # page -> document, for the routes of the web fields
    for doc, _, page, _ in DOCS:
        names.setdefault(page, "/ISAPI/" + doc)

    def web():
        w = _Web()
        seen = set()
        for page, (path, conds, _, _) in w.pages.items():
            paths[page] = TOP + path
            shows, _ = w.judge(conds)
            if page.startswith(("VCA", "IOT")) and shows:
                shows = None  # these menus also depend on what each camera reports
            fields = w.fields(page)
            read = "isapi_get(\"%s\") reads it; change it in the web page" % names[page] if page in names else "web page"
            twice = {n for n in (f[0] for f in fields) if sum(f[0] == n and f[2] != "button" for f in fields) > 1}
            for name, section, kind, choices, own, off, model in fields:
                if name in twice and model:
                    name = "%s (%s)" % (name.strip(" :"), _say(re.sub(r"^(sz|b|i|a|o)(?=[A-Z])", "", model.split(".")[-1])))
                verdict, form = w.judge(own)
                verdict = False if False in (verdict, shows) else None if None in (verdict, shows) else True
                after = w.step(form, fields) if form else ""
                needs = w.needs(off, fields)
                key = "web.%s.%s" % (page.replace("/", "."), re.sub(r"\W+", "-", (model.split(".")[-1] if model else name).strip()).strip("-"))
                if key in seen:
                    continue
                seen.add(key)
                state = "present" if verdict and not form else "appears_after" if verdict and after else "unknown"
                why = "the web program's page has it" if state == "present" else "the maker's page shows it only then" if after and verdict else \
                    "the web program has it, but the recorder's capabilities don't report it, so the page hides it" if verdict is False else \
                    "the web program has it, but shows it only when the device or camera reports it, and that could not be read"
                f.add("web", key, name.strip(" :"), [model.split(".")[-1]] * bool(model) + [c for _, c in choices if c][:12] + _more(name) + path[-1:],
                      TOP + path + [x for x in (section.strip(" :"), name.strip(" :")) if x and x != path[-1]], read, needs=needs, state=state,
                      after=after if state == "appears_after" else "", chain=[after, name.strip(" :")] if state == "appears_after" else [],
                      how=why + " (page %s, read without signing in)" % page, tool="isapi_get" if page in names else "")
        if len(seen) < 10:
            raise nvr.ISAPIError("the web program gave only %d fields: its layout may have changed" % len(seen))

    def leaves(src, key, title, page, settings, caps, route, words=(), doc="", how="", tool="isapi_get"):
        for way in list(dict.fromkeys(list(settings) + list(caps))):
            if SKIP.search(way):
                continue
            a = caps.get(way) or settings.get(way) or {}
            opts = [x for x in a.get("opt", "").split(",") if x and not x.startswith("rtsp")]
            step = next((s for s in STEPS if s[0] == doc and way.startswith(s[1]) and way in caps and way not in settings), None)
            limits = "allowed: " + a["opt"][:120] if opts else "%s to %s" % (a.get("min", ""), a.get("max", "")) if a else ""
            f.add(src, "%s.%s.%s" % (src, key, way.replace("/", ".")), "%s: %s" % (title, _name(key.replace(".", "/"), way)), way.split("/")[-2:] + [w for w in opts if w not in ("true", "false")][:12] + _more(way) + (_more(doc) if src == "isapi" else []) + list(words),
                  (paths.get(page) or TOP + ["(no page found in the web program)"]) + [_name(key.replace(".", "/"), way)], route, tool=tool,
                  state="appears_after" if step else "present", after=step[2] if step else "", chain=step[3] if step else [],
                  how=how + ("; it is listed in the capabilities but not in the settings of now" if step else "") + ("; " + limits if limits else ""))

    def isapi():
        done, busy = set(), []
        for doc, cap, page, title in DOCS:
            try:
                now = _leaves(_doc(doc))
            except (nvr.ISAPIAuthRejected, nvr.hmc.GateError):
                raise
            except nvr.ISAPIError as e:
                if not _refuses(e):
                    busy.append(doc)
                    continue
                f.add("isapi", "isapi." + doc.replace("/", "."), title, [doc], paths.get(page, TOP), "isapi_get(\"/ISAPI/%s\")" % doc, state="unknown", how="refused just now: " + str(e).split(": ", 1)[-1][:80])
                continue
            try:
                caps = _leaves(_doc(cap)) if cap else {}
            except (nvr.ISAPIAuthRejected, nvr.hmc.GateError):
                raise
            except nvr.ISAPIError as e:
                caps = {}
                if not _refuses(e):
                    busy.append(cap)
            key = re.sub(r"/(1|101)(?=/|$)", "", doc).replace("/", ".")
            now, caps = ({k: v for k, v in d.items() if (key, k) not in done} for d in (now, caps))
            done |= {(key, k) for k in list(now) + list(caps)}
            tool = "nvr_set_channel changes adding method and address; " if doc.endswith("InputProxy/channels/1") else ""
            leaves("isapi", key, title, page, now, caps, tool + "isapi_get(\"/ISAPI/%s\") reads it; change it in the web page" % doc, doc=doc, how="the recorder's document %s has it" % doc)
        for doc, page, title in REFUSED:
            try:
                _doc(doc)
                state, how = "present", "its document answers"
            except (nvr.ISAPIAuthRejected, nvr.hmc.GateError):
                raise
            except nvr.ISAPIError as e:
                state, how = "unknown", "the recorder refuses its document: %s. That is no proof that it doesn't exist: look on the web page and on the recorder's own screen" % str(e).split(": ", 1)[-1][:80]
            f.add("isapi", "refused." + doc.replace("/", "."), title, [doc.split("/")[-1]], paths.get(page, TOP), "isapi_get(\"/ISAPI/%s\")" % doc, state=state, how=how, tool="isapi_get")
        _all_answered(busy)

    def cameras():
        models, tried, busy = {}, 0, []
        for c in ET.fromstring(_doc("ContentMgmt/InputProxy/channels/status")):
            d = {nvr._tag(e.tag): (e.text or "").strip() for e in c.iter()}
            if d.get("online") != "true":
                continue
            tried += 1
            try:
                info = _leaves_text(_doc("System/deviceInfo", int(d["id"])))
            except (nvr.ISAPIAuthRejected, nvr.hmc.GateError):
                raise  # never offer a refused sign-in to the next camera
            except nvr.ISAPIError as e:
                if not _refuses(e):
                    busy.append("camera %s" % d["id"])
                continue
            models.setdefault(info["model"], (int(d["id"]), info["firmwareVersion"]))
        if not models:
            raise nvr.ISAPIError("no camera answered (%d online)" % tried)
        for doc, cap, page, title in CAMERA:
            now, caps, who = {}, {}, []
            for model, (channel, firmware) in models.items():
                try:
                    c = _leaves(_doc(cap, channel))
                    n = _leaves(_doc(doc, channel)) if doc and doc != "System/Hardware" else {}
                except (nvr.ISAPIAuthRejected, nvr.hmc.GateError):
                    raise
                except nvr.ISAPIError as e:
                    if not _refuses(e):
                        busy.append("%s of %s" % (cap, model))
                    continue
                now.update(n), caps.update(c), who.append("%s %s" % (model, firmware))
            if who:
                key = re.sub(r"/capabilities$|/channels/1(?=/)|/1(?=/|$)", "", cap).replace("/", ".")
                leaves("cameras", key, title, page, now if doc else {}, caps, "isapi_get(\"/ISAPI/%s\", channel=N) reads it from the camera itself; change it in the web page after choosing the camera there" % (doc or cap),
                       words=["camera"], doc=doc, how="cameras of model %s answer with it" % " and ".join(who))
        _all_answered(busy)

    for name, read in (("web", web), ("isapi", isapi), ("cameras", cameras)):
        f.source(name, read)
    return f


def _leaves_text(text):
    return {nvr._tag(e.tag): (e.text or "").strip() for e in ET.fromstring(text).iter()}
