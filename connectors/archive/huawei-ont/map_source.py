"""How the option map of the fibre modem (Huawei HG8240N and relatives) is read.

config  the running configuration file (hw_ctree.xml): each attribute in it is an option.
menu    the pages that the modem's web menu offers to this sign-in: they give the menu path and the label of a field,
        and the forms that open only after pressing New.

THE MODEM LOCKS AFTER THREE WRONG SIGN-INS, so a search must never sign in: find_option only reads the map
(REFRESH_ON_FIND). refresh_map signs in once, behind the server's lock, and never after a refused password. For the same
reason version() asks nothing without an open session and never renews one: then the proofs count by their date.
"""
import re

import option_map
import server as ont

REFRESH_ON_FIND = False
LOOK_NEXT = {
    "tools": "modem_find_setting(words) and modem_list_options, then the live tool list",
    "api": "the running configuration: modem_get_config(\"<part of an object path>\") (this signs in to the modem, once)",
    "web": "the web page in Chrome: %s. Its menu depends on who signs in: the provider's own account may see more pages" % ont.BASE,
    "docs": "Huawei's user guide for your model; what your internet provider locked (fibre, remote management, phone lines) only the provider can change",
}
MENU = "/frame.asp"
TEXTS = ["bbspdes.html", "ssmpdes.js", "ampdes.html", "voicedes.html"]
FOLLOW = {"html/bbsp/portmapping/portmapping.asp": "html/bbsp/portmapping/portmappingnew.asp",
          "html/voip/status/voipmaintain.asp": "html/voip/status/sipvoipmaintain.asp"}  # these two only send on to another page
CHANGE = "change it in the web page (this modem family ignores a change sent from outside its own page)"
ACRONYMS = "DHCP DNS NTP WAN LAN IP VLAN SIP RTP ALG FTP TFTP RTSP PPTP L2TP IPSEC H323 UPNP IGMP MLD QOS DSCP MAC URL DMZ ARP MTU PPP NAT TR069 CWMP ACS GPON OMCI SSH SSID WLAN DDNS HTTP HTTPS STUN DTMF CLIP".split()
# Everyday words: (what the path or label holds, words)
SAID = [
    (r"LeaseTime|Leased", "how long does a device keep keeps its address hours days"), (r"DHCPStaticAddress|dhcpstatic", "reserve fixed ip address for one device by its mac reservation"),
    (r"X_HW_ALG|/alg/", "helper passthrough"), (r"PortMapping|portmapping", "port forwarding open port to inside server game"), (r"DMZ|dmz", "put one host outside the firewall exposed all ports"),
    (r"PortTrigger|porttrigger", "open port when used"), (r"MinAddress|StartIP|startip", "address range first pool"), (r"MaxAddress|EndIP|endip", "address range last pool"),
    (r"AutoReboot", "restart reboot automatically by itself at night schedule"), (r"ManagementServer", "provider remote control tr-069"), (r"MacFilter|macfilter", "block a device by mac"),
    (r"IpFilter|ipincoming", "block traffic by ip address"), (r"UrlFilter|urlfilter", "block a website site for the kids children parental"), (r"IPTV|igmp", "tv multicast"),
    (r"IPInterfaceIPAddress|/dhcp\.asp", "own address of the box change lan"), (r"PPPConnection", "internet pppoe user name"), (r"DigitMap", "dialing rules numbers"), (r"DDNS|ddns", "dynamic dns domain name when the public address changes"), (r"Syslog|LogCfg|userlog", "log messages"),
    (r"X_HW_Security|firewalllevel|Dos", "firewall protection attack"), (r"/Time\b|NTPServer", "clock time server ntp"), (r"MTU|MaxMRU", "packet size"),
]
SKIP = {"NumberOfInstances", "InstanceID", "DBEncrypt"}
COMMON = {"Enable", "Name", "Status", "Description", "Interface", "Protocol", "Username", "Password", "Mode", "Port", "Type"}


# ---------- reading over the session that is open ----------
def _page(path):
    """A page over the session that is open now, or None. Unlike the server's _get it never signs in."""
    try:
        ont._latch.check()
    except ont.hmc.GateError:
        return None
    if ont._client is None:
        return None
    r = ont._http(ont._client.get, path)
    return None if r.status_code != 200 or ont._asks_for_sign_in(r) else r.text


def version():
    text = _page("/html/ssmp/deviceinfo/deviceinfo.asp")
    a = ont._ctor_args(text, "stDeviceInfo") if text else None
    return a[3] if a and len(a) > 3 and re.match(r"V\d", a[3]) else None


# ---------- names ----------
def _say(name):
    name = re.sub(r"^(X_(HW|CU|CT|AIS)_)", "", re.sub(r"Instance$", "", name)).replace("IPv", "Ipv").replace("PPPoE", "Pppoe")
    out = []
    for w in re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", name)).replace("_", " ").split():
        out.append(w if w.upper() in ACRONYMS or w.isupper() else w.lower())
    return " ".join(out)


def _more(text):
    return ["modem"] + [w for pattern, words in SAID if re.search(pattern, text) for w in words.split()]


def _short(path):
    """/InternetGatewayDevice/LANDevice/LANDeviceInstance -> LANDevice: one name for all entries of a list."""
    parts = path.strip("/").split("/")[1:]
    return [p for i, p in enumerate(parts) if not (i and p == parts[i - 1] + "Instance")]


def _object(tr):
    """A page's object name in the same form: InternetGatewayDevice.LANDevice.1.Hosts -> LANDevice/Hosts."""
    return "/".join("Service" if p == "Services" else p for p in tr.split(".")[1:] if p and not p.isdigit())


# ---------- the web menu ----------
def _menu(text):
    """[(menu path, page)] from the menu that the modem built for this sign-in."""
    start = text.index("var menuArray")
    text, out, stack, at = text[start:text.index("];", start) + 2], [], [], 0
    for m in re.finditer(r'\{name: "([^"]*)"[^{}\[\]]*?url: "([^"]*)"[^{}\[\]]*?(?:(subMenus:\s*\[)|\})|\]', text[text.index("[") + 1:]):
        if m.group(1) is None:
            stack = stack[:-1]
            continue
        if not m.group(3) and m.group(2):
            out.append((stack + [m.group(1)], m.group(2)))
        if m.group(3):
            stack = stack + [m.group(1)]
    return out


def _texts(get):
    """{language block: {key: text}} of the modem's English label files."""
    out = {}
    for name in TEXTS:
        block = {}
        for line in get("/resource/english/" + name).replace("\ufeff", "").splitlines():
            m = re.match(r"\s*var\s+(\w+)\s*=", line)
            if m:
                block = out.setdefault(m.group(1), {})
            for k, _, v in re.findall(r"""(\w+)['"]?\s*:\s*(['"])(.*?)(?<!\\)\2""", line):
                block.setdefault(k, re.sub(r"<[^>]+>|&nbsp;?", " ", v).strip())
    return out


class _Form:
    """The fields of one page: id -> (label, attribute, opens after New, surely shown)."""

    def __init__(self, page, path, text, labels):
        self.page, self.path, self.fields = page, path, {}
        self.text = text = re.sub(r"<!--.*?-->|/\*.*?\*/", "", text.replace('\\"', '"').replace("\\/", "/"), flags=re.S)
        self.objects = {(_object(t), t.endswith(".")) for t in re.findall(r"InternetGatewayDevice\.[\w.]+", text)}
        mine = [labels[n] for n in dict.fromkeys(re.findall(r"\b(\w+(?:_language|Des)|Languages)\b", text)) if n in labels]
        bound = {i: a for a, i in re.findall(r"""addParameter\(\s*['"]\w+\.(\w+)['"],\s*get\w+\(\s*['"](\w+)['"]""", text)}
        opens = set(re.findall(r"""setDisplay\(\s*['"](\w+)['"]\s*,\s*1\s*\)""", (re.search(r"function setControl\(.*?\n\s{0,4}\}\s*\n(?=\s*\n|\s*function)", text, re.S) or [""])[0]))
        new = bool(re.search(r"ShowButtonFlag\s*=\s*true|HWShowTableListByType\(1, *\"\w+\", *true", text))
        hidden = [(m.start(), self._end(m), m.group(2)) for m in re.finditer(r"""<(div|form|tr|table)\b[^>]*?\bid\s*=\s*["'](\w+)["'][^>]*display:\s*none[^>]*>""", text)]
        writes = [(m.start(), m.end()) for m in re.finditer(r"document\.write\(.*?\);", text, re.S)]
        any_row = bool(re.search(r"""setDisplay\(\s*[^'"\s]""", text))  # the script hides rows by a name it works out
        body = max(text.find("<body"), 0)
        found = [(m.start(), dict(re.findall(r"""(\w+)\s*=\s*["']([^"']*)["']""", m.group(0)))) for m in re.finditer(r"<li\b[^>]*RealType[^>]*>", text)]
        for m in re.finditer(r"""<(input|select)\b[^>]*>""", text[body:]):
            a = dict(re.findall(r"""(\w+)\s*=\s*["']([^"']*)["']""", m.group(0)))
            before = re.findall(r"""BindText\s*=\s*["'](\w+)["']""", text[max(body, body + m.start() - 700):body + m.start()])
            if a.get("id") and before and a.get("type", "text") not in ("hidden", "button", "submit", "file"):
                found.append((body + m.start(), dict(a, DescRef=before[-1])))
        for at, a in found:
            label = next((d[a.get("DescRef")] for d in mine if a.get("DescRef") in d), "").strip(" :*")
            if not a.get("id") or a["id"] in self.fields or len(label) < 2 or a.get("RealType") == "HorizonBar":
                continue
            attr = a.get("BindField", "").split(".")[-1]
            box = [i for s, e, i in hidden if s < at < e]
            after_new = new and bool(box) and all(i in opens for i in box)
            sure = not box and not any_row and not any(s < at < e for s, e in writes) and not re.search(r"""setDisplay\(\s*['"]%s(Row)?['"]""" % re.escape(a["id"]), text)
            self.fields[a["id"]] = (label, attr if attr and attr != "Empty" else bound.get(a["id"], ""), after_new, sure)

    def _end(self, m):
        """Where a hidden block ends: the closing tag that matches its opening one."""
        depth = 0
        for t in re.finditer(r"<(/?)%s\b" % m.group(1), self.text[m.start():]):
            depth += -1 if t.group(1) else 1
            if depth == 0:
                return m.start() + t.end()
        return len(self.text)

    def holds(self, obj):
        """2 when a page names this object, 1 when it lists the objects above it, else 0."""
        exact = any(o == obj for o, _ in self.objects)
        return 2 if exact else 1 if any(more and obj.startswith(o + "/") for o, more in self.objects) else 0

    def field(self, obj, attr):
        """(score, label, after_new) of the field for this attribute, or None."""
        score = self.holds(obj)
        last = re.sub(r"^X_HW_", "", obj.split("/")[-1]).lower()
        near = last in self.page.lower().replace("_", "") or re.sub(r"(new|2)$", "", self.page.split("/")[-1][:-4].lower()) in last
        if not score or attr in COMMON and not near:
            return None
        for label, a, after_new, _ in self.fields.values():
            if a == attr:
                return score + 2 * near, label, after_new
        return None


# ---------- the map ----------
def collect():
    f = option_map.Found()
    try:
        with ont._lock:
            ont._client_get()  # the server's own sign-in: once, behind the latch, never again after a refusal
    except Exception as e:
        f.failed["live modem"] = "%s: %s" % (type(e).__name__, str(e)[:160])
        return f

    forms, seen, used = [], set(), set()

    def get(path):
        with ont._lock:
            return ont._get(path).text

    def optional(path):
        """A page that another model may not have."""
        try:
            return get(path)
        except ont.ONTLoginRejected:
            raise
        except ont.ONTError:
            return ""

    def pages():
        labels = _texts(optional)
        for path, page in _menu(get(MENU)):
            page = FOLLOW.get(page, page)
            text = optional("/" + page)
            if text:
                forms.append(_Form(page, path, text, labels))
        if len(forms) < 3 or sum(len(x.fields) for x in forms) < 5:
            raise ont.ONTError("the web menu gave only %d pages: its layout may have changed" % len(forms))

    def config():
        with ont._lock:
            root = ont._ctree_root()

        def walk(e, path):
            path += "/" + e.tag
            for attr in e.attrib:
                key = _id(path, attr)
                if attr in SKIP or key in seen:
                    continue
                seen.add(key)
                obj = "/".join(_short(path))
                best = max(((x.field(obj, attr), i) for i, x in enumerate(forms) if x.field(obj, attr)), default=None, key=lambda b: (b[0][0], -b[1]))
                _add(f, path, attr, forms[best[1]] if best else None, best[0] if best else None,
                     next((x for x in forms if x.holds(obj) == 2), None))
                if best:
                    used.add((forms[best[1]].page, attr))
            for c in e:
                walk(c, path)
        top = root if root.tag == "InternetGatewayDevice" else root.find(".//InternetGatewayDevice")
        walk(root if top is None else top, "")  # the file's outer element is no part of an option's path
        if len(seen) < 10:
            raise ont.ONTError("the configuration file gave only %d attributes" % len(seen))

    def menu():
        for x in forms:
            for i, (label, attr, after_new, sure) in x.fields.items():
                if (x.page, attr) in used:
                    continue
                state = "appears_after" if after_new else "present" if sure else "unknown"
                f.add("menu", "menu.%s.%s" % (x.page.split("/")[-1][:-4], i), "%s (%s)" % (label, x.path[-1]), [i, attr] * bool(attr) + [i] * (not attr) + _more("/%s/%s" % (x.page, attr)),
                      ["Web page"] + x.path + ["New"] * after_new + [label], "web page only: %s/%s" % (ont.BASE, x.page), state=state,
                      after="pressing New above the list, or choosing an entry of the list" if after_new else "", chain=x.path[-1:] + ["New", label] if after_new else [],
                      how={"present": "the page that the modem gives to this sign-in has the field", "appears_after": "the page holds the form hidden, and opens it with New or an entry of its list",
                           "unknown": "it is in the page, but the page's script decides whether it shows"}[state])

    # The pages come first: they name what the configuration file holds
    f.source("pages", pages)
    f.source("config", config)
    if "pages" in f.read:
        f.read.discard("pages")
        f.source("menu", menu)
    return f


def _id(path, attr):
    return "config." + ".".join(_short(path) + [attr])


def _add(f, path, attr, form, field, page):
    obj = _short(path)
    said = ", ".join(_say(p) for p in obj[-2:])
    label = field[1] if field else ""
    where = ["Web page"] + form.path + ["New or an entry of the list"] * field[2] + [label] if field else \
        ["Configuration file (no field for it was found in the web menu)", _say(obj[0]), said, _say(attr)]
    route = "modem_get_config(\"%s\") reads it; " % "/".join(path.strip("/").split("/")[1:][-2:])
    route += CHANGE if field else "no field for it was found in the web menu of this sign-in%s" % (", nearest page: " + " > ".join(page.path) if page else "")
    blocked = ont._is_blocked(path, attr)
    f.add("config", _id(path, attr), "%s (%s)" % (label, form.path[-1]) if field else "%s: %s" % (said, _say(attr)),
          [attr, _say(attr), obj[-1]] + [_say(p) for p in obj[-2:]] + _more("/".join([path, attr, form.page if form else ""])), where, route,
          tool="modem_get_config", needs=(["an entry in the list"] if field and field[2] else []) + (["the provider: this server refuses to write WAN, fibre, remote management and accounts"] if blocked else []),
          how="the running configuration file has it" + ("; its label comes from the modem's own page" if field else ""))
