"""How the option map of the HT813 is read: its four settings pages and its status page.

The adapter shows all its settings at once: no page has a script that hides or shows one. So nothing here is
`appears_after`. Where the page's own text says that a setting only works with another one, that stands in `needs`.
Fields that the maker left in a page's source but commented out are `unknown`: the page doesn't show them.
"""
import html
import re

import option_map
import server as ht

LOOK_NEXT = {
    "tools": "the live pages: ht813_find_setting with a shorter word, then ht813_get_config for a whole page",
    "api": "there is no API. The device's own menu is the web page; the phone on the FXS port has a voice menu (dial ***)",
    "web": "the web page in Chrome: http://%s > BASIC, ADVANCED, FXS PORT, FXO PORT" % ht.HOST,
    "docs": "the maker's documentation: Grandstream HT813 Administration Guide, https://documentation.grandstream.com",
}
TITLE = {"basic": "BASIC SETTINGS", "advanced": "ADVANCED SETTINGS", "fxs": "FXS PORT", "fxo": "FXO PORT"}
PORT = {"fxs": "phone port (FXS)", "fxo": "landline port (FXO)"}
MORE = {"fxs": "phone handset telephone extension fxs", "fxo": "landline pstn outside line fxo"}

# Everyday words for the maker's terms: (what the label holds, words)
SAID = [
    (r"Caller ID Scheme", "callerid standard signalling country number display bellcore etsi dtmf"), (r"SLIC", "impedance country line standard"),
    (r"Stage Method", "one two stage dialing dial-tone"), (r"Number of Rings", "how many before answers pick up after"),
    (r"PSTN Ring Thru", "ring phone when landline rings"), (r"^Gain", "volume loud quiet"), (r"Echo", "echo"), (r"AC Termination", "impedance country line"),
    (r"Vocoder", "codec audio quality"), (r"\bVAD\b", "silence voice activity detection"), (r"Life Line", "power failure emergency landline"),
    (r"MWI", "voicemail message waiting light"), (r"Fax", "fax"), (r"Send Anonymous", "hide my number withhold callerid outgoing calls"),
    (r"No Key Entry", "wait after last digit dialing"), (r"Offhook Auto-Dial", "hotline call automatically"), (r"Distinctive Ring", "different ring per caller"),
    (r"Hook Flash|On Hook Timing", "flash button recall"), (r"Session Timer|Session Expiration", "long calls drop"), (r"Jitter", "choppy robotic audio delay"),
    (r"Layer [23] QoS", "priority dscp vlan"), (r"Syslog", "log debug"), (r"Disconnect Tone|Current Disconnect|Polarity", "hang up detect busy tone line stays open"),
    (r"Automatic Upgrade|Firmware", "update firmware"), (r"Unconditional Call Forward", "divert all calls landline"), (r"Blacklist For Incoming", "block numbers spam"),
]
# What the page's own text says a setting depends on: (page, P number, what comes first)
NEEDS = {
    ("fxo", "P764"): "Enable Current Disconnect: Yes (the page says: if set to yes, enter threshold below)",
    ("fxo", "P841"): "Enable PSTN Disconnect Tone Detection: Yes (the page says: the following tone is then used)",
    ("fxo", "P843"): "PSTN Ring Thru FXS: Yes (the page says: calls then ring the FXS port after this delay)",
    ("fxo", "P864"): "AC Termination Model: Country-based", ("fxo", "P849"): "AC Termination Model: Impedance-based",
}
TOKEN = re.compile(r"(?P<select><select.*?</select>)|(?P<area><textarea.*?</textarea>)|(?P<input><input[^>]*>)|(?P<row></?tr[^>]*>)|(?P<b><b>)|<[^>]+>|(?P<text>[^<]+)", re.S | re.I)
NO_TITLE = re.compile(r"STATUS|Confirm |Configuration changed|Grandstream")  # bold rows that head nothing
_page = {}


def version():
    m = re.search(r"\d+\.\d+\.\d+\.\d+", ht._status_header(ht._fetch(ht.STATUS_PATH))["Software Version"])
    return m and m.group(0)


def _clean(text):
    text = re.sub(r"\s+", " ", html.unescape(text).replace("\xa0", " ")).strip()
    return re.sub(r"\([^()]*\)", " ", text).strip(" :-"), " ".join(re.findall(r"\(([^()]*)\)", text))


def _part(body, bold_is_section=False):
    """Fields of a piece of a page: [{p, row, sub, type, choices, hint, more, section}] in the page's order. `row` is the
    label at the left, `sub` the text right before a field where one row holds several."""
    out, row, sub, last, bold, section = [], "", "", None, False, ""
    body = re.sub(r"<script.*?</script>|<style.*?</style>|<tr[^>]*display:none.*?</tr>", "", body, flags=re.S | re.I)
    for t in TOKEN.finditer(body):
        if t.group("row"):
            if bold and row and (last is None or bold_is_section) and not NO_TITLE.match(row):
                section = row  # a bold row is the title of the rows under it
            row, sub, last, bold = "", "", None, False
        elif t.group("b"):
            bold = bold or not row
        elif t.group("text"):
            text, hint = _clean(t.group("text"))
            title = t.group("text").rstrip().endswith(":")
            if last is not None:
                last["hint"] += " " + hint
                if last["type"] == "radio" and text and not title:
                    last["choices"].append(text)
                if row.startswith("Layer 3 QoS") and text:  # here the label stands behind its field
                    last["sub"] = text
                    continue
            if re.search(r"\w", text) or text == "#":
                row, sub = (row, text.lstrip(", ")) if row else (text, "")
        elif t.group("select") or t.group("area") or t.group("input"):
            tag = t.group(0)
            head = tag.split(">", 1)[0] + ">"
            kind = "select" if t.group("select") else "textarea" if t.group("area") else (ht._attr(head, "type") or "text").lower()
            name, before, sub = ht._attr(head, "name") or "", sub, ""
            if kind in ("button", "submit"):
                value = ht._attr(head, "value")
                if row and value in ("Download", "Upload"):
                    out.append(dict(p="", row=row, sub="", type="button", choices=[value], hint="", more=[], section=section))
                continue
            if not re.fullmatch(r"P\d+", name):
                continue
            if kind == "radio" and last is not None and before in last["choices"]:
                before = ""
            at = dict(row=row, sub=before, section="" if bold else section)
            same = next((f for f in out if f["p"] == name), None)
            # A field with the label of an earlier one is its next part (an address) or its next line (port forwarding)
            twin = same or next((f for f in out if f["type"] == kind != "radio" and all(f[k] == v for k, v in at.items())), None)
            if twin:
                last = twin
                twin["more"] += [] if same else [name]
                continue
            last = dict(at, p=name, type=kind, choices=[], hint="", more=[])
            if kind == "select":
                last["choices"] = [ht._clean_text(x) for x in re.findall(r"<option[^>]*>([^<]*)", tag, re.I)]
            out.append(last)
    for f in out:
        if f["type"] == "radio" and not f["sub"] and (not f["row"] or any(o is not f and o["row"] == f["row"] and o["section"] == f["section"] and not o["sub"] for o in out)):
            f["sub"] = " / ".join(f["choices"][:3])  # a choice without a label of its own is named by what it offers
            f["row"] = f["row"] or f["section"]
    return out


def _fields(page):
    """(shown fields, fields that are only in commented-out source) of one page. Each page is read once per refresh."""
    body = _page.get(page) or ht._fetch(ht.PAGES[page])
    _page[page] = body
    body = body[max(0, body.find("action=\"update\"")):]  # what stands before the form is the menu
    hidden = _part(" ".join(re.findall(r"<!--(.*?)-->", body, re.S)))
    shown = _part(re.sub(r"<!--.*?-->", "", body, flags=re.S), page == "basic")
    have = {f["p"] for f in shown} | {p for f in shown for p in f["more"]}
    return shown, [f for f in hidden if f["p"] and f["p"] not in have]


def collect():
    f = option_map.Found()
    _page.clear()

    def settings(page):
        shown, hidden = _fields(page)
        if len(shown) < 40:
            raise ht.HTError("only %d fields on the page: not the settings page" % len(shown))
        for o, seen in [(o, True) for o in shown] + [(o, False) for o in hidden]:
            label = o["row"] + (": " + o["sub"] if o["sub"] else "")
            if not label:
                continue
            words = ([o["p"]] if o["p"] else []) + o["more"] + MORE.get(page, "").split()
            words += [w for pattern, more in SAID if re.search(pattern, label, re.I) for w in more.split()]
            words += [c for c in o["choices"] if c.lower() not in ("yes", "no")][:12] + o["hint"].split()[:20]
            path = ["Web page", TITLE[page]] + [x for x in dict.fromkeys((o["section"], o["row"], o["sub"])) if x]
            if o["type"] == "button":
                f.add(page, "%s.button.%s" % (page, re.sub(r"\W+", "-", label.lower()).strip("-")), label, words, path,
                      "web page only: button %s. ht813_backup_config makes a readable copy of all settings" % o["choices"][0], how="the page shows the button")
                continue
            blocked = o["p"] in ht.BLOCKED_PVALUES
            f.add(page, "%s.%s" % (page, o["p"]), label + (", " + PORT[page] if page in PORT else ""), list(dict.fromkeys(words)), path,
                  "web page only: the user changes the device's own sign-in there" if blocked else
                  "ht813_set_config(\"%s\", {\"%s\": ...}) to change, ht813_get_config(\"%s\", \"%s\") to read" % (page, o["p"], page, o["p"]),
                  tool="" if blocked else "ht813_set_config", needs=[NEEDS[page, o["p"]]] if (page, o["p"]) in NEEDS else [],
                  state="present" if seen else "unknown",
                  how="the settings page shows the field" if seen else "the field is in the page's source but commented out by the maker: the page doesn't show it")

    def status():
        body = re.sub(r"<script.*?</script>|<!--.*?-->", "", ht._fetch(ht.STATUS_PATH), flags=re.S)
        for label in dict.fromkeys(_clean(re.sub(r"<[^>]+>", "", x))[0] for x in re.findall(r"<td[^>]*align=[\"']?right[^>]*>\s*<b>(.*?)</b>", body, re.S | re.I)):
            if label:
                f.add("status", "status." + re.sub(r"\W+", "-", label.lower()).strip("-"), "Status: " + label, ["state", "read"], ["Web page", "STATUS", label],
                      "ht813_device_status()", tool="ht813_device_status", how="the status page shows it")

    for page in ht.PAGES:
        f.source(page, lambda: settings(page))
    f.source("status", status)
    return f
