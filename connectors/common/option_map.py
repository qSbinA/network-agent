#!/usr/bin/env python3
"""option_map - a living map of the options of each system, and the two tools every connector serves from it.

A map is local/maps/<system>.json: what can be set or read there, the way through the menus, the fastest route, what
has to be done first, and on which day and version that was proved. No map ships with the project: each one is built
from the user's own devices and stays with the personal files.

A server of our own adds the two tools with one line, before mcp.run():

    option_map.attach(mcp, "ht813")

  find_option(words)   plain words in, the best matches out, each with path, route, needs and state
  refresh_map(...)     reads the live system again and updates the map

How a system is read live is in map_source.py beside the server (a companion has one map_<system>.py for each outside
package it serves). Without one, the map holds the connector's own tools. A map source has:
  LOOK_NEXT            dict: where to look when the map has no answer (tools, api, web, docs)
  version()            the live firmware or package version as a short text. None when it can't be told cheaply
  collect()            a Found: what the live system shows now
  check(option)        optional: True, False or None for one option that was put in by hand
  REFRESH_ON_FIND      optional: False where a find must not sign in by itself (only refresh_map reads live then)

Rules that this file enforces, so that no caller has to remember them:
  * No match is `unknown`, never `absent`.
  * What was proved on another version is served as `unknown` with its last known route.
  * `absent` counts only with proof: the live places looked at, this version, and the setup steps considered.
  * An option that a refresh no longer finds becomes `unknown`. Only a person or agent with proof makes it `absent`.
  * A map holds names and ways, never a current value and never a secret.

No timer and no background process: a refresh happens inside a call, when the version changed, when a call failed
because something moved, or when asked. Python's standard library only.

By hand:  python connectors/common/option_map.py list | lint | show <system> | find <system> <words>
"""

import datetime
import difflib
import hashlib
import importlib.util
import json
import logging
import math
import os
import re
import sys
import time
from pathlib import Path

import home_mcp_common as hmc

logging.getLogger("httpx").setLevel(logging.WARNING)
CONNECTORS = Path(__file__).resolve().parent.parent
STATES = ("present", "absent", "unknown", "appears_after")
OLD_DAYS = 30          # how long a proof holds when the version can't be read
VERSION_SECONDS = 600  # one version check serves the finds of ten minutes
ENOUGH = 0.6           # share of the question's weight that a match has to cover
NEEDED = ("id", "name", "path", "route", "state")
TEXTS = ("id", "name", "route", "state", "after", "tool", "note", "src")
LISTS = ("words", "path", "needs", "chain", "more")
PLACES = ("tools", "api", "web", "docs")


def map_dir() -> Path:
    return Path(os.environ.get("OPTION_MAP_DIR") or hmc.data_root() / "local" / "maps")


def note_file() -> Path:
    return Path(os.environ.get("OPTION_MAP_NOTES") or hmc.data_root() / "local" / "option-map.json")


def today() -> str:
    return datetime.date.today().isoformat()


class Found:
    """What one look at the live system showed. `read` names each source that answered: only for those does a missing
    option mean anything. `failed` says why the others didn't."""

    def __init__(self):
        self.options, self.read, self.failed = [], set(), {}

    def add(self, src, id, name, words, path, route, *, needs=(), state="present", after="", chain=(), how="",
            tool=""):
        self.options.append({"id": id, "name": name, "words": list(words), "path": list(path), "route": route,
                             "tool": tool, "needs": list(needs), "state": state, "after": after,
                             "chain": list(chain), "src": src, "how": how})

    def source(self, name, read):
        """Run read() for one source. A failure of one source leaves the others standing."""
        try:
            read()
            self.read.add(name)
        except Exception as e:
            self.failed[name] = hmc.redact("%s: %s" % (type(e).__name__, e))[:200]


# ---------- file ----------
def load(system) -> dict:
    try:
        data = json.loads((map_dir() / (system + ".json")).read_text(encoding="utf-8"))
        data.setdefault("options", [])
        return data
    except FileNotFoundError:
        return {"system": system, "version": "", "refreshed": "", "options": []}


def save(system, data):
    """One option per line, so that a person can compare two."""
    data["options"].sort(key=lambda o: o["id"])
    head = {k: v for k, v in data.items() if k != "options"}
    lines = [json.dumps({k: v for k, v in o.items() if v not in ("", [], None, {})}, ensure_ascii=False)
             for o in data["options"]]
    text = json.dumps(head, ensure_ascii=False, indent=1)[:-2] + ',\n "options": [\n  ' + ",\n  ".join(lines) + "\n ]\n}\n"
    problems = lint(data)
    if problems:
        raise hmc.GateError("The map was not saved: " + "; ".join(problems[:5]))
    folder = map_dir()
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / ("%s.json.tmp.%d" % (system, os.getpid()))
    tmp.write_text(text, encoding="utf-8", newline="\n")
    hmc._when_free(lambda: os.replace(tmp, folder / (system + ".json")))


def proof_problem(option):
    """Why an `absent` doesn't count, or ''."""
    proof = option.get("proof") or {}
    if len(proof.get("looked") or []) < 2:
        return "absent needs proof.looked: at least two live places that were looked at"
    if not proof.get("steps"):
        return "absent needs proof.steps: the setup steps that could reveal it and why they don't"
    return ""


def lint(data):
    """What is wrong with a map. Names the option, never the text of a secret."""
    out, seen = [], set()
    secrets = [v for k, v in os.environ.items() if hmc._SECRET_ENV_KEY_RE.search(k) and len(v) >= 6
               and v.lower() not in hmc._COMMON_WORDS]
    for o in data["options"]:
        name = str(o.get("id", "?"))
        out += ["%s: no %s" % (name, k) for k in NEEDED if not o.get(k)]
        wrong = ["%s: %s has to be text" % (name, k) for k in TEXTS if not isinstance(o.get(k, ""), str)]
        wrong += ["%s: %s has to be a list of texts" % (name, k) for k in LISTS
                  if not isinstance(o.get(k, []), list) or not all(isinstance(x, str) for x in o.get(k, []))]
        wrong += ["%s: %s has to be an object" % (name, k) for k in ("proof", "proved") if not isinstance(o.get(k) or {}, dict)]
        if wrong:
            out += wrong
            continue
        if name in seen:
            out.append("%s: twice in the map" % name)
        seen.add(name)
        if o.get("state") not in STATES:
            out.append("%s: state %r" % (name, o.get("state")))
        if o.get("state") == "appears_after" and not o.get("after"):
            out.append("%s: appears_after names no step" % name)
        if o.get("state") == "absent" and proof_problem(o):
            out.append("%s: %s" % (name, proof_problem(o)))
        if o.get("state") != "unknown" and not (o.get("proved") or {}).get("date"):
            out.append("%s: no date of proof" % name)
        text = json.dumps(o, ensure_ascii=False)
        if any(s in text for s in secrets):
            out.append("%s: holds a secret" % name)
    return out


# ---------- notes: how often something without a tool was asked for, and what has to be read again ----------
def _notes():
    try:
        return json.loads(note_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _note(system, change):
    data = _notes()
    change(data.setdefault(system, {}))
    try:
        note_file().parent.mkdir(parents=True, exist_ok=True)
        tmp = str(note_file()) + ".tmp.%d" % os.getpid()
        Path(tmp).write_text(json.dumps(data, indent=1), encoding="utf-8")
        hmc._when_free(lambda: os.replace(tmp, note_file()))
    except OSError:
        pass


def moved(system, what):
    """A call failed in a way that says something moved. The next find_option reads the system again first."""
    _note(system, lambda n: n.__setitem__("moved", hmc.redact(str(what))[:200]))


# Not every "not found": a misspelt name of a door or a file is no option that moved.
MOVED_RE = re.compile(r"\b404\b|\b(?:tool|command|endpoint|page|setting|option|field|api|method|route)\b[^.\n]{0,60}\bnot found\b"
                      r"|not found as an API|unknown[_ ](?:tool|command)|invalid object|no such (?:endpoint|page|command)|invalidOperation|notSupport", re.I)
ERROR_RE = re.compile(r"^\W*(?:error|failed|http|refused|api)", re.I)


def looks_moved(text):
    """True when a tool's answer is an error of the kind that a moved or renamed option gives."""
    head = str(text)[:300]
    return bool(ERROR_RE.search(head) and MOVED_RE.search(head))


# ---------- finding ----------
STOP = set("a an and are at be by can find need not off out there want when way change configure do does edit enable for from get how i in is it list my of on or "
           "set setting settings show the this to turn use what where which with you".split())
SAME = {"wifi": "wlan", "wi-fi": "wlan", "ssid": "wlan", "wireless": "wlan", "fibre": "fiber", "colour": "color",
        "caller": "callerid", "clip": "callerid", "bell": "doorbell", "chime": "doorbell", "pw": "password",
        "backup": "backup", "backups": "backup", "ip": "ip", "nightvision": "infrared", "ir": "infrared",
        "ringtone": "ring", "mic": "microphone", "led": "light", "lights": "light", "cam": "camera",
        "keep": "retention", "kept": "retention", "store": "retention", "stored": "retention", "retain": "retention"}
REFUSED = "refused just now"  # how the stand-in for a document that didn't open is marked
READS = re.compile(r"^\w+_read\([^;]*$", re.I)  # a route that only reads


def words_of(text):
    """Words of a text: camelCase and snake_case taken apart, plural endings off, common synonyms joined."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(text)).lower()
    out = []
    for w in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*|[^\W\d_a-z]+", text.replace("_", " ")):
        for part in [w] if w in SAME else w.split("-"):
            if len(part) > 4 and part.endswith("ies"):
                part = part[:-3] + "y"
            elif len(part) > 3 and part.endswith("s") and not part.endswith("ss"):
                part = part[:-1]
            out.append(SAME.get(part, part))
    return out


def match(options, question, limit=5):
    """[(share, score, option)], best first. `share` is how much of the question's weight the option covers; words
    that no option has weigh most, so a made-up option covers little."""
    asked = [w for w in dict.fromkeys(words_of(question)) if w not in STOP] or words_of(question)
    if not asked or not options:
        return []
    docs = []
    for o in options:
        name, other = set(words_of(o["name"])), set(words_of(" ".join(o.get("words", []))))
        docs.append((o, name, other, set(words_of(" ".join(o.get("path", []) + [o["id"]])))))
    count = {}
    for _, a, b, c in docs:
        for w in a | b | c:
            count[w] = count.get(w, 0) + 1
    known = list(count)
    weight = {}
    for w in asked:
        weight[w] = math.log(1 + len(docs) / (0.5 + count.get(w, 0)))
    near = {w: set(difflib.get_close_matches(w, known, 4, 0.86)) if w not in count and len(w) > 4 else {w} for w in asked}
    total = sum(weight.values())
    out = []
    for o, name, other, way in docs:
        share = score = 0.0
        for w in asked:
            if near[w] & name:
                share, score = share + weight[w], score + weight[w] * 1.3
            elif near[w] & other:
                share, score = share + weight[w], score + weight[w] * 1.2
            elif near[w] & way:
                share, score = share + weight[w], score + weight[w]
        if share:
            extra = len(name - set(asked) - STOP)
            only_reads = READS.search(o["route"]) or "api.get/" in o["id"]  # a fact ranks below a setting that fits as well
            lower = (0.25 if only_reads else 0) + (0.1 if o.get("src") == "tools" else 0)  # a tool ranks below a setting that fits as well
            out.append((share / total, score / total - 0.02 * min(extra, 5) - lower, o))
    out.sort(key=lambda r: (-r[1], len(r[2]["path"]), r[2]["id"]))
    return out[:limit]


def served(option, live, now=None):
    """(state, note) as it may be told. `live` is the version of now, or None when it can't be read."""
    state, proved = option["state"], option.get("proved") or {}
    if state == "unknown":
        return "unknown", option.get("note", "")
    if live and proved.get("version") != live:
        return "unknown", "was %s on version %s, now %s: not proved since" % (state, proved.get("version", "?"), live)
    if not live:
        try:
            age = ((now or datetime.date.today()) - datetime.date.fromisoformat(proved.get("date", ""))).days
        except ValueError:
            age = OLD_DAYS + 1
        if age > OLD_DAYS:
            return "unknown", "was %s on %s; that is old, and the version can't be read now" % (state, proved.get("date", "?"))
    if state == "absent" and proof_problem(option):
        return "unknown", "was called absent without proof"
    return state, ""


class Map:
    """The map of one system together with the way to read it."""

    def __init__(self, system, source=None, tools=None):
        """`source` is a map source, the path of its file, or None for one beside the connector or none at all.
        `tools` returns [(name, description)] of the connector's own tools, so that each of them can be found too."""
        self.system, self._source, self._seen, self.tools = system, source, (0.0, None), tools

    @property
    def source(self):
        if self._source is None:
            self._source = source_file(self.system) or ToolsOnly(self)
        if isinstance(self._source, (str, Path)):
            self._source = load_source(self.system, self._source)
        return self._source

    def own_tools(self):
        return [(n, d) for n, d in (self.tools() if self.tools else []) if n not in ("find_option", "refresh_map")]

    def version(self, fresh=False):
        """The live version, or None. A failure to read it is None too: it proves nothing."""
        at, seen = self._seen
        if fresh or time.time() - at > VERSION_SECONDS:
            try:
                seen = self.source.version() or None
            except Exception:
                seen = None
            self._seen = (time.time(), seen)
        return seen

    def look_next(self):
        ways = getattr(self.source, "LOOK_NEXT", None) or LOOK_NEXT
        return ["%d. %s" % (i + 1, ways[k]) for i, k in enumerate(k for k in PLACES if ways.get(k))]

    # -- refresh_map --------------------------------------------------------
    def refresh(self, why=""):
        """Read the live system and merge. Returns (summary text, found anything)."""
        data = load(self.system)
        found = self.source.collect()
        add_tools(found, self.own_tools())
        live = self.version(fresh=True)
        old = {o["id"]: o for o in data["options"]}
        new, back, gone, held = [], [], [], 0
        if not found.read:
            return ("refresh_map %s: nothing could be read, so the map is unchanged. %s"
                    % (self.system, "; ".join("%s: %s" % f for f in found.failed.items())), False)
        stamp = {"date": today(), "version": live or data.get("version") or "?"}
        for o in found.options:
            how = o.pop("how")
            before = old.pop(o["id"], None)
            if before is None:
                new.append(o["id"])
            else:
                o["words"] = list(dict.fromkeys(o["words"] + before.get("more", [])))
                if before.get("more"):
                    o["more"] = before["more"]
                o["tool"] = o["tool"] or before.get("tool", "")
                if before["state"] == "unknown" and o["state"] != "unknown":
                    back.append(o["id"])
            o["proved"] = dict(stamp, how=how)
            old[o["id"]] = o
        fresh_ids = {o["id"] for o in found.options}
        check = getattr(self.source, "check", None)
        parents = {i[:n] for i in fresh_ids for n in range(len(i)) if i[n] == "."}
        for o in list(old.values()):
            if o["id"] in fresh_ids:
                continue
            if (o.get("proved") or {}).get("how", "").startswith(REFUSED) and o.get("src") in found.read and o["id"] in parents:
                del old[o["id"]]  # it stood for a document that refused; now the document's own options are here
                continue
            if o.get("src") in ("agent", "hand"):
                ok = None
                if check and o.get("check"):
                    try:
                        ok = check(o)
                    except Exception:
                        ok = None
                if ok:
                    o["proved"] = dict(stamp, how=(o.get("proved") or {}).get("how", "") or "checked live")
                    o["state"] = o.pop("was", None) or ("present" if o["state"] == "unknown" else o["state"])
                    o.pop("note", None)
                elif ok is False and o["state"] != "absent":
                    gone.append(o["id"])
                    o["was"], o["state"], o["note"] = o.get("was") or o["state"], "unknown", "its live check no longer passes (%s)" % today()
                else:
                    held += 1
            elif o.get("src") in found.read and o["state"] not in ("unknown", "absent"):
                gone.append(o["id"])
                o["state"] = "unknown"
                o["note"] = "not seen any more on %s, version %s: moved, renamed or hidden behind a setup step" % (today(), stamp["version"])
        before_version = data.get("version")
        data.update(system=self.system, version=stamp["version"], refreshed=today(), options=list(old.values()))
        save(self.system, data)
        _note(self.system, lambda n: n.pop("moved", None))
        lines = ["refresh_map %s: %d options, version %s%s%s" % (
            self.system, len(old), stamp["version"],
            " (was %s)" % before_version if before_version and before_version != stamp["version"] else "",
            ". Why: " + why if why else "")]
        for label, ids in (("new", new), ("found again", back), ("no longer seen, now unknown", gone)):
            if ids:
                lines.append("%s: %d (%s%s)" % (label, len(ids), ", ".join(ids[:8]), ", ..." if len(ids) > 8 else ""))
        if held:
            lines.append("not checked by this refresh, kept with their old proof: %d" % held)
        for name, reason in found.failed.items():
            lines.append("NOT READ, its options keep their old proof: %s: %s" % (name, reason))
        if not live:
            lines.append("The version could not be read. Proofs count for %d days." % OLD_DAYS)
        return "\n".join(lines), True

    def add_found(self, text):
        """Put in one option that an agent found and the map lacks."""
        try:
            o = json.loads(text)
        except ValueError as e:
            return "NOT ADDED: `found` is no JSON (%s)." % e
        if isinstance(o, dict):
            problems = lint({"options": [dict(o, id=o.get("id") or "new", state=o.get("state", "present"), proved={"date": today()})]})
            if problems:
                return "NOT ADDED. " + "; ".join(problems[:5])
        allowed = {"id", "name", "words", "path", "route", "tool", "needs", "state", "after", "chain", "proof", "check", "how"}
        if not isinstance(o, dict) or set(o) - allowed:
            return "NOT ADDED: `found` takes these fields: " + ", ".join(sorted(allowed))
        o.setdefault("state", "present")
        o.setdefault("id", "agent." + "-".join(words_of(o.get("name", "")))[:60])
        how = o.pop("how", "")
        if o["state"] != "unknown" and not how:
            return "NOT ADDED: `how` has to say what on the live system proved it."
        live = self.version(fresh=True)
        data = load(self.system)
        before = next((x for x in data["options"] if x["id"] == o["id"]), None)
        if before and before.get("src") not in ("agent", "hand"):
            if o["state"] == before["state"] and o.get("words"):
                before["more"] = list(dict.fromkeys(before.get("more", []) + o["words"]))
                before["words"] = list(dict.fromkeys(before.get("words", []) + o["words"]))
                save(self.system, data)
                return "Added other words to %s." % o["id"]
            return "NOT ADDED: %s comes from the live system itself. Run refresh_map." % o["id"]
        o["src"], o["proved"] = "agent", {"date": today(), "version": live or data.get("version") or "?", "how": how}
        data["options"] = [x for x in data["options"] if x["id"] != o["id"]] + [o]
        try:
            save(self.system, data)
        except hmc.GateError as e:
            return "NOT ADDED. " + e.user_message
        return "Added %s to the map of %s." % (o["id"], self.system)

    # -- find_option --------------------------------------------------------
    def find(self, words, limit=5):
        lines, live = [], self.version()
        data = load(self.system)
        why = ""
        if _notes().get(self.system, {}).get("moved"):
            why = "a call failed: " + _notes()[self.system]["moved"]
        elif live and data.get("version") != live:
            why = "version changed from %s to %s" % (data.get("version") or "none", live)
        elif not data["options"]:
            why = "the map was empty"
        elif not live and age_of(data.get("refreshed")) > OLD_DAYS:
            why = "the map is older than %d days" % OLD_DAYS
        if why and not getattr(self.source, "REFRESH_ON_FIND", True):
            lines.append("The map was not refreshed by itself (%s): this system is only read when you call refresh_map." % why)
        elif why:
            try:
                text, ok = self.refresh(why)
                lines.append(("Map refreshed first. " if ok else "Refresh failed. ") + text.splitlines()[0])
                data, live = load(self.system), self.version()
            except Exception as e:
                lines.append("The map could not be refreshed (%s), so what follows may be old." % hmc.redact(str(e))[:160])
        hits = match(data["options"], words, max(1, min(int(limit), 15)))
        good = [h for h in hits if h[0] >= ENOUGH]
        head = "find_option %s: \"%s\" (version %s)" % (self.system, words, live or "not readable now, map has %s" % (data.get("version") or "none"))
        lines.insert(0, head)
        unproved = False
        for i, (share, _, o) in enumerate(good):
            state, note = served(o, live)
            unproved |= state == "unknown"
            lines += self._entry(i + 1, o, state, note)
        if not good:
            lines.append("STATE: unknown. The map has no match. That is NOT proof that it doesn't exist.")
            if hits:
                lines.append("Closest, but not the same: " + "; ".join("%s (%s)" % (o["name"], " > ".join(o["path"])) for _, _, o in hits[:3]))
        if not good or unproved:
            lines += ["Where to look next, in this order:"] + self.look_next()
            lines.append("Then put what you find into the map: refresh_map(found='{...}').")
        elif good[0][0] < 0.85:
            lines.append("If none of these is it, the answer is unknown, not absent. Look next: " + " ".join(self.look_next()))
        self._count(good[:1])
        return hmc.redact("\n".join(lines))

    def _entry(self, n, o, state, note):
        proved = o.get("proved") or {}
        out = ["%d. %s  [%s]" % (n, o["name"], state + (": " + o["after"] if state == "appears_after" else "")),
               "   path: " + " > ".join(o["path"]), "   route: " + o["route"]]
        if o.get("needs"):
            out.append("   first: " + "; ".join(o["needs"]))
        if o.get("chain"):
            out.append("   shows step by step: " + " -> ".join(o["chain"]) + ". Look again after each step.")
        if note:
            out.append("   note: " + note)
        if state == "absent":
            out.append("   proof: looked at %s; steps: %s" % ("; ".join(o["proof"]["looked"]), o["proof"]["steps"]))
        out.append("   id %s, proved %s on %s%s" % (o["id"], proved.get("date", "never"), proved.get("version", "?"),
                                                    " by " + proved["how"] if proved.get("how") else ""))
        asked = _notes().get(self.system, {}).get("asked", {}).get(o["id"], 0)
        if not o.get("tool") and n == 1 and asked >= 1:
            out.append("   This was needed before and has a route but no tool of its own. Add one: python scripts/add_tool.py (prompts/maps.md).")
        return out

    def _count(self, hits):
        for _, _, o in hits:
            if not o.get("tool"):
                _note(self.system, lambda n: n.setdefault("asked", {}).__setitem__(o["id"], n.get("asked", {}).get(o["id"], 0) + 1))


# ---------- where a map comes from ----------
LOOK_NEXT = {
    "tools": "the connector's own tools: its list, and a read with a shorter word",
    "api": "the device's own API, if it has one",
    "web": "the device's web page, in the browser",
    "docs": "the maker's documentation",
}


def age_of(date):
    try:
        return (datetime.date.today() - datetime.date.fromisoformat(date or "")).days
    except ValueError:
        return OLD_DAYS + 1


def add_tools(found, tools):
    """Each tool of the connector is an option too, so that a map never starts empty."""
    for name, description in tools:
        found.add("tools", "tool." + name, name.replace("_", " "), words_of(description)[:40], ["Tools of this connector", name],
                  name + "(...)", tool=name, how="the server lists this tool")
    if tools:
        found.read.add("tools")


class ToolsOnly:
    """The source of a connector that has no map_source.py: its own tools are all the map can prove."""

    LOOK_NEXT = LOOK_NEXT

    def __init__(self, the_map):
        self.map = the_map

    def version(self):
        names = sorted(n for n, _ in self.map.own_tools())
        return "tools-" + hashlib.sha256(" ".join(names).encode()).hexdigest()[:8] if names else None

    def collect(self):
        return Found()


def folders(system):
    """The folders that can hold this system's connector, the one in use first."""
    return [CONNECTORS / where / system for where in ("active", "mine", "archive")]


def source_file(system):
    return next((f / "map_source.py" for f in folders(system) if (f / "map_source.py").is_file()), None)


def load_source(system, path):
    name = "map_source_" + system.replace("-", "_")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# ---------- the two tools ----------
FIND_DOC = ("Find where an option of %s is, in plain words (\"turn off the status light\"). Returns the best matches with "
            "menu path, fastest route, what has to be done first and the state: present, appears_after, unknown or absent. "
            "Use it before saying that something can't be done. unknown means: look further, in the places it lists.")
REFRESH_DOC = ("Read %s live again (read-only) and update its option map. Use it when a call failed because an option moved, "
               "and after each setup step that can show more options. `why`: one line for the summary. `found`: JSON of one "
               "option that you found and the map lacks: name, path [..], route, state, how (what proved it live); optional "
               "words, needs, after, chain, check, proof.")


def attach(mcp, system, source=None, title=""):
    """Give a FastMCP server find_option and refresh_map, and notice calls that fail because something moved."""
    main = sys.modules.get("__main__")
    if getattr(main, "__file__", None) and Path(main.__file__).stem == "server":
        sys.modules.setdefault("server", main)  # a map source imports the server: give it this one, not a second sign-in
    caller = sys._getframe(1).f_globals.get("__file__")
    if source is None and caller and (Path(caller).parent / "map_source.py").is_file():
        source = Path(caller).parent / "map_source.py"
    the_map = Map(system, source, tools=lambda: [(t.name, t.description or "") for t in mcp._tool_manager.list_tools()])

    def find_option(words: str, limit: int = 5) -> str:
        return the_map.find(words, limit)

    def refresh_map(why: str = "", found: str = "") -> str:
        try:
            return the_map.add_found(found) if found.strip() else the_map.refresh(why)[0]
        except hmc.GateError as e:
            return e.user_message
        except Exception as e:
            return "refresh_map %s failed, the map is unchanged: %s" % (system, hmc.redact("%s: %s" % (type(e).__name__, e))[:300])

    mcp.tool(description=FIND_DOC % (title or system))(find_option)
    mcp.tool(description=REFRESH_DOC % (title or system))(refresh_map)
    watch(mcp, lambda name, args: system)
    return the_map


def watch(mcp, system_of):
    """After each call of another tool: an error that says 'not found' marks the map for a refresh."""
    manager = mcp._tool_manager
    call = manager.call_tool

    async def call_tool(name, arguments, *args, **kwargs):
        def look(text):
            if name not in ("find_option", "refresh_map") and looks_moved(text):
                moved(system_of(name, arguments), "%s: %s" % (name, str(text)[:120]))
        try:
            result = await call(name, arguments, *args, **kwargs)
        except Exception as e:
            look("error " + str(e))
            raise
        parts = result[0] if isinstance(result, tuple) else result
        look(parts if isinstance(parts, str) else " ".join(getattr(p, "text", "") for p in parts) if isinstance(parts, (list, tuple)) else "")
        return result

    manager.call_tool = call_tool


# ---------- by hand ----------
def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    maps = sorted(f.stem for f in map_dir().glob("*.json"))
    if argv[:1] in (["list"], ["lint"]):
        bad = 0
        for system in maps:
            data = load(system)
            problems = lint(data) if argv[0] == "lint" else []
            bad += len(problems)
            states = ", ".join("%d %s" % (sum(o["state"] == s for o in data["options"]), s) for s in STATES)
            print("%-16s %5d options (%s), version %s, read %s" % (system, len(data["options"]), states, data.get("version"), data.get("refreshed")))
            for p in problems[:10]:
                print("   " + p)
        if not maps:
            print("No map yet. In Claude Code, type /maps.")
        if argv[0] == "lint":
            print("LINT_OK" if not bad else "LINT_FAILED %d" % bad)
        return 1 if bad else 0
    if len(argv) < 2 or argv[0] not in ("find", "show"):
        print(__doc__.split("By hand:")[1].strip())
        return 2
    if argv[0] == "show":
        for o in load(argv[1])["options"]:
            print("%-14s %-50s %s" % (o["state"], o["id"][:50], o["name"]))
        return 0
    live_version = load(argv[1]).get("version")  # by hand, the map is shown as it stands, without a sign-in
    for share, _, o in match(load(argv[1])["options"], " ".join(argv[2:])):
        if share >= ENOUGH:
            print("%-14s %s | %s | %s (version %s)" % (o["state"], o["name"], " > ".join(o["path"]), o["route"], live_version))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
