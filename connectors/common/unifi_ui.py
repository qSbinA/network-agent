"""Reads the option index that UniFi's own web pages carry, for the maps of the UniFi apps.

UniFi's pages hold a list of pages, panels and controls (id, title, what it does, how to get there) for their own search
and help. The console serves these files itself, so the list fits the installed version. Each app packs it differently:
`network()`, `talk()` and `shell()` (UniFi OS) return it as {id: Waypoint}. The Access pages carry no such list;
`texts_access()` returns their English labels. When a release packs the files differently, the source fails and says so.

`console` is anything with get(path) (JSON) and fetch(path) (the HTTP answer), such as unifi_api.Console.
"""
import json
import re
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

Waypoint = namedtuple("Waypoint", "kind title body path steps reason may_be_absent")
STRING = r'"(?:[^"\\]|\\.)*"'


def apps(console):
    """{app: {version, ui}} of what is installed."""
    data = console.get("/api/apps")
    return {a["name"]: a for part in data.values() if isinstance(part, list) for a in part if isinstance(a, dict) and a.get("name")}


def app_version(console, name):
    a = apps(console).get(name) or {}
    return a.get("version") or None


def files(console, paths):
    """{path: text} of page files, read side by side. A missing one is left out: old names stay in the packed lists."""
    kept = console.__dict__.setdefault("_page_files", {})
    todo = [p for p in dict.fromkeys(paths) if p not in kept]
    if todo:
        console.get("/api/apps")  # sign in before the threads start
    with ThreadPoolExecutor(6) as pool:
        def one(p):
            r = console.fetch(p)
            return r.text if r.status_code == 200 and "html" not in r.headers.get("content-type", "") else None
        for p, t in zip(todo, pool.map(one, todo)):
            kept[p] = t
    return {p: kept[p] for p in paths if kept[p] is not None}


def forget(console):
    """Drop the files after a refresh: they are large and the next version has others."""
    console.__dict__.pop("_page_files", None)


def _said(text):
    text = text.strip()
    try:
        return json.loads(text) if text[:1] == '"' else text.strip("`")
    except ValueError:
        return text.strip('"`')


def _ui_files(console, app):
    ui = apps(console)[app]["ui"]
    names = [ui["entrypoint"]] + list(ui.get("prefetch") or [])
    return ["/app-assets/%s/%s" % (app, n.lstrip("/")) for n in dict.fromkeys(names) if n.split("?")[0].endswith(".js")]


# ---------- Network ----------
NETWORK_RE = re.compile(r'id:"([a-z][\w.-]+)",kind:"(\w+)",title:(.{0,200}?),body:(?:\(\{?[^)]*\)=>)?[^"]{0,60}?(' + STRING + r')')


def network(console):
    base = "/app-assets/network/react/"
    entry = next(t for t in files(console, _ui_files(console, "network")).values() if '",kind:"app"' in t and ".u=e=>" in t)
    table = entry[entry.index(".u=e=>"):]
    table = table[:table.index(".miniCssF") if ".miniCssF" in table else 400000]
    hashes = dict(re.findall(r'(\d+):"([0-9a-f]{20})"', table))
    names = {k: v for k, v in re.findall(r'(\d+):"([^"]+)"', table) if not re.fullmatch(r"[0-9a-f]{20}", v)}

    def chunk(n):
        return "%sjs/%s.%s.js" % (base, names.get(n, n), hashes[n])
    # the index is a tree: each part names the files of its children in a call of A7
    texts, seen, todo = [entry], set(), [entry]
    while todo:
        more = {n for t in todo for part in re.findall(r'\.A7\)\(\(\)=>(.{0,1500}?)\.then\(', t) for n in re.findall(r"\.e\((\d+)\)", part)} - seen
        seen |= more
        todo = list(files(console, [chunk(n) for n in more if n in hashes]).values())
        texts += todo
    labels = {}
    parts = re.findall(r'"\./en/([\w-]+)\.json":\[\d+,(?:\d+,)?\[?(\d+)', entry)
    urls = set()
    for t in files(console, [chunk(n) for _, n in parts if n in hashes]).values():
        urls |= set(re.findall(r"data/locales/en/[\w.-]+\.json", t))
    urls |= set(re.findall(r"data/locales/en/[\w.-]+\.json", entry))
    for u in urls:
        for t in (files(console, [base + u]) or files(console, ["/app-assets/network/" + u])).values():
            labels.update({k: v for k, v in json.loads(t).items() if isinstance(v, str)})
    for k, v in re.findall(r'"?([A-Z][A-Z0-9_]{5,})"?:(' + STRING + ")", entry):
        labels.setdefault(k, _said(v))
    out = {}
    for m in NETWORK_RE.finditer("\n".join(texts)):
        key = re.search(r'id:"(\w+)"', m[3])
        plain = re.search(STRING, m[3])
        title = labels.get(key[1]) if key else _said(plain[0]) if plain else None
        out[m[1]] = Waypoint(m[2], title or human(m[1].split(".")[-1]), _said(m[4]), "", [], "", False)
    return out


# ---------- UniFi OS and Talk ----------
OBJECT_RE = re.compile(r'\{id:"([a-z][\w.-]+)",kind:"(\w+)",path:(' + STRING + r'|`[^`]*`),(.{0,400}?)title:(' + STRING + r'),body:(' + STRING + r'|`[^`]*`)', re.S)


def _objects(texts):
    out = {}
    for text in texts:
        for m in OBJECT_RE.finditer(text):
            reason = re.search(r'reason:(' + STRING + ")", m[4])
            shared = re.search(r"availability:(\w+),", m[4])  # several entries share one condition, kept in a variable before them
            if shared and not reason:
                reason = re.search(r"\b" + shared[1] + r"=\{isAvailable:.{0,300}?reason:(" + STRING + ")", text)
            out[m[1]] = Waypoint(m[2], _said(m[5]), _said(m[6]), _said(m[3]), re.findall(r'via:"([^"]+)",action:"(\w+)"', m[4]),
                                 _said(reason[1]) if reason else "listed with a condition" if "availability:" in m[4] else "", "mayBeAbsent" in m[4])
    return out


def talk(console):
    paths = _ui_files(console, "talk")
    entry = max(files(console, paths).values(), key=len)
    found = re.search(r'\{numbers:\w+\(+\)=>.{0,4000}', entry, re.S)
    ids = re.findall(r"\.e\((\d+)\)", found[0]) if found else []
    return _objects(list(files(console, ["/app-assets/talk/%s.js" % n for n in ids]).values()) + [entry])


def shell(console):
    page = console.request("GET", "/").text
    return _objects(files(console, ["/" + n.lstrip("/") for n in re.findall(r'(?:src|href)="([^"]+\.js)"', page)]).values())


# ---------- labels only ----------
def texts_access(console):
    """The Access page keeps its English in one file with code; the labels of its settings and devices are enough."""
    out = {}
    for t in files(console, _ui_files(console, "access")).values():
        for key, value in re.findall(r'"([A-Za-z_]\w{2,60})":(' + STRING + ")", t):
            out.setdefault(key, _said(value))
    return out


# ---------- words ----------
SHORT = {"ap": "AP", "aps": "APs", "ip": "IP", "dns": "DNS", "dhcp": "DHCP", "vlan": "VLAN", "vpn": "VPN", "ssid": "SSID", "ssh": "SSH", "wan": "WAN", "lan": "LAN",
         "led": "LED", "ntp": "NTP", "poe": "PoE", "stp": "STP", "sip": "SIP", "rtsp": "RTSP", "hdr": "HDR", "ptz": "PTZ", "nfc": "NFC", "osd": "OSD", "ir": "IR", "api": "API",
         "mac": "MAC", "url": "URL", "id": "ID", "wifi": "WiFi", "wlan": "WiFi", "pmf": "PMF", "igmp": "IGMP", "mdns": "mDNS", "upnp": "UPnP", "ipv6": "IPv6", "ipv4": "IPv4",
         "radius": "RADIUS", "lcm": "screen", "na": "5 GHz", "ng": "2.4 GHz", "6e": "6 GHz", "dtim": "DTIM", "wpa": "WPA", "wpa3": "WPA3", "sae": "SAE", "isp": "ISP", "fps": "FPS"}


def human(key):
    """isHdrEnabled or hdr_enabled -> 'HDR enabled'."""
    key = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", str(key)))
    words = [w for w in re.split(r"[\s_.\-]+", key) if w and w.lower() not in ("is", "has")] or [key]
    said = " ".join(SHORT.get(w.lower(), w.lower()) for w in words)
    return said[:1].upper() + said[1:]


def words(body, limit=30):
    """What a description adds to the search: its words, without the ones every description has."""
    dull = set("the this that a an and or of to in on for from with is are use when its it by at as sets lets chooses shows each one all be can which instead per into only so".split())
    got = [w for w in re.findall(r"[A-Za-z0-9][\w./-]*", body) if w.lower() not in dull]
    return list(dict.fromkeys(got))[:limit]


def condition(body):
    """The sentence in which the maker says when an option shows, or ''."""
    m = re.search(r"((?:Only )?(?:[Ss]hown|[Aa]ppears?|[Oo]nly (?:shown|available|relevant))\b[^.;]*\b(?:when|once|if|while|until|on|for)\b[^.;]*)", body)
    return m[1].strip().replace("**", "") if m else ""


# ---------- Alarm Manager ----------
def alarms(console, found, app, label, met=lambda key: None):
    """Every trigger and action that Alarm Manager offers for an app, from its forms' own description. What needs a device
    first says so there ("requires"); met(key) tells whether it is there: True, False, or None when not known."""
    m = console.get("/api/v2/alarms/%s/manifest" % app)
    for part, inside, title in (("trigger_categories", "triggers", "Trigger"), ("action_categories", "actions", "Action")):
        for c in m.get(part) or []:
            for t in c.get(inside) or []:
                needs = {k: re.sub(r"\s*\[Learn more\]", "", v["ui:text"]) for k, v in {**(c.get("requires") or {}), **(t.get("requires") or {})}.items() if isinstance(v, dict) and v.get("ui:text")}
                open_ = [v for k, v in needs.items() if met(k) is False]
                name = t.get("title") or human(t["id"].split(":")[-1])
                found.add("alarms", "alarm.%s.%s" % (title.lower(), t["id"]), "Alarm %s: %s" % (title.lower(), name),
                          [t["id"], c.get("title", ""), "notify", "notification", "alert", "rule", "automation"], [label, "Alarm Manager", "Create New", title, c.get("title") or human(c["id"].split(":")[-1]), name],
                          "web page: %s > Alarm Manager > Create New" % label, needs=[v for k, v in needs.items() if met(k) is None],
                          state="appears_after" if open_ else "present", after="; ".join(open_), chain=[open_[0], "Create New", title, name] if open_ else [],
                          how="in the live description of Alarm Manager's forms" + (", which names that need; the live device list doesn't meet it" if open_ else ""))
