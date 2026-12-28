#!/usr/bin/env python
"""registry.py - reads the connector folders and the settings around them.

The registry is the folders themselves: connectors/active/<name>/connector.json is a
connector that is switched on, connectors/archive/<name>/connector.json one that ships
switched off, and connectors/mine/<name>/ one that the user or the agent built. "archive"
here means both kinds that can be switched on; a connector of one's own goes first. The hooks, startup_check.py and secret_grep_gate.py read them here.

Nothing in this file prints a value. Secret values are only returned by secret_values(),
for redaction and comparison in memory.

Python's standard library only. Run it to list the connectors:  python scripts/registry.py
"""

import json
import os
import re

ROOT = os.environ.get("HOME_AGENT_REPO") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIERS = ("info", "low", "high", "critical")
SECRET_KEY = re.compile(r"passw|secret|token|api_?key|passphrase|hmac|credential", re.I)


def path(*parts):
    return os.path.join(ROOT, *parts)


def read_json(file, default=None):
    try:
        with open(file, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def version():
    """The line in VERSION, as it stands."""
    try:
        with open(path("VERSION"), encoding="utf-8-sig") as f:
            return f.readline().strip() or "?"
    except OSError:
        return "?"


# ---------- connectors ----------
def connectors(where="active"):
    """The manifests in connectors/<where>/, core first, then by name.

    A manifest that can't be read still gives an entry, with "error" set, so a broken
    connector shows up instead of vanishing.
    """
    found = {}
    for kind in ("mine", "archive") if where == "archive" else (where,):
        folder = path("connectors", kind)
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if name in found or name == "__pycache__" or not os.path.isdir(os.path.join(folder, name)):
                continue
            if kind == "mine" and (name == "tools" or not os.path.isfile(os.path.join(folder, name, "connector.json"))):
                continue
            manifest = read_json(os.path.join(folder, name, "connector.json"))
            if not isinstance(manifest, dict):
                manifest = {"error": "connector.json is missing or can't be read"}
            manifest.setdefault("name", name)
            found[name] = manifest
    return sorted(found.values(), key=lambda m: (m.get("core") is not True, m["name"]))


def connector(name):
    """One manifest by name, the active copy first. None when there is no such folder."""
    for where in ("active", "archive"):
        for manifest in connectors(where):
            if manifest["name"] == name:
                return manifest
    return None


def names():
    """Every connector name this folder knows: active, archived or in .mcp.json."""
    known = {m["name"] for where in ("active", "archive") for m in connectors(where)}
    return known | set(mcp_blocks())


def tier(name):
    """How much harm a change through this connector can do. "high" when unknown."""
    value = str((connector(name) or {}).get("safety_tier", "")).lower()
    return value if value in TIERS else "high"


# ---------- settings ----------
def mcp_blocks():
    """The server blocks in .mcp.json."""
    data = read_json(path(".mcp.json"), {})
    blocks = data.get("mcpServers") if isinstance(data, dict) else None
    return {k: v for k, v in blocks.items() if isinstance(v, dict)} if isinstance(blocks, dict) else {}


def dotenv():
    """The lines of .env, read as connectors/common/launch.py reads them, so that both see the same answer."""
    out = {}
    try:
        with open(path(".env"), encoding="utf-8-sig") as f:
            for line in f:
                key, eq, value = re.sub(r"^export ", "", line.strip()).partition("=")
                value = value.strip()
                if eq and not key.startswith("#"):
                    quoted = len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'"
                    out[key.strip()] = value[1:-1] if quoted else re.sub(r"(^|\s+)#.*$", "", value)
    except OSError:
        pass
    return out


def secrets_of(name):
    data = read_json(path("local", "secrets", name + ".json"), {})
    return data if isinstance(data, dict) else {}


def plain_settings(name):
    """The settings that aren't secret: the block in .mcp.json, else what was noted before the password was there."""
    noted = read_json(path("connectors", "active", name, "settings.json"), {})
    return dict(noted if isinstance(noted, dict) else {}, **(mcp_blocks().get(name, {}).get("env") or {}))


def lock_of(name):
    """The entry of a connector whose own password was refused, from the file with the sign-in locks. None without one."""
    locks = read_json(path("network", "health", "lockout_state.json"), {})
    entry = locks.get(name) if isinstance(locks, dict) else None
    return entry if isinstance(entry, dict) and entry.get("latched") else None


def sign_in_tests():
    """{connector: {"date": "2026-12-22", "passed": true}}, as setup/connectors.py keeps it after each sign-in test."""
    tests = read_json(path("local", "sign-in-tests.json"), {})
    return {k: v for k, v in tests.items() if isinstance(v, dict)} if isinstance(tests, dict) else {}


def _set(value):
    """True for a real value: not empty, and not a <placeholder> from an example file."""
    text = str(value if value is not None else "").strip()
    return bool(text) and not re.fullmatch(r"<.*>", text)


def settings(manifest):
    """(values, missing): the values that aren't secret, and the keys that still need one, secrets first.

    A key with a default, or marked optional, is never missing.
    """
    name = manifest["name"]
    env = plain_settings(name)
    stored = secrets_of(name)
    values, need_secret, need_plain = {}, [], []
    for item in manifest.get("config") or []:
        key = item.get("key")
        needed = "default" not in item and not item.get("optional") and item.get("required") is not False
        if item.get("secret"):
            if needed and not _set(stored.get(key)):
                need_secret.append(key)
            continue
        if _set(env.get(key)):
            values[key] = str(env[key])
        elif _set(item.get("default")):
            values[key] = str(item["default"])
        elif needed:
            need_plain.append(key)
    return values, need_secret + need_plain


def console_host():
    """The UniFi console's address and port, from the core connector's settings. (None, None) if unset."""
    for manifest in connectors("active"):
        if manifest.get("core") is True:
            env = plain_settings(manifest["name"])
            probe = manifest.get("probe") or {}
            key = probe.get("host_key") or ""
            if _set(env.get(key)):
                return split_host(env[key], port_of(probe, env))
    return None, None


def port_of(probe, values):
    """The port to try: the user's own <X>_PORT next to <X>_HOST when it is set, else the manifest's."""
    own = values.get(probe.get("port_key") or re.sub(r"HOST$", "PORT", probe.get("host_key") or ""))
    return own if str(own or "").isdigit() else probe.get("port")


def split_host(text, port):
    """'https://192.0.2.1:8443/x' -> ('192.0.2.1', 8443)."""
    m = re.match(r"(?:\w+://)?(\[[^\]]+\]|[^/:]+)(?::(\d+))?", str(text).strip())
    if not m:
        return str(text).strip(), int(port or 443)
    return m.group(1).strip("[]"), int(m.group(2) or port or 443)


def may_change():
    """The one answer setup asks for: True, False, or None before it is answered."""
    answer = dotenv().get("AGENT_MAY_CHANGE", "").lower()
    if answer in ("yes", "true", "on", "1"):
        return True
    return False if answer else None


def first_run():
    data = read_json(path("local", "first-run.json"), {})
    return data if isinstance(data, dict) else {}


def is_set_up():
    """True when a connector has its block in .mcp.json, or setup has finished and its answer is still in .env.
    The list of finished steps isn't enough by itself: in a copied folder it can be there without the settings."""
    done = [str(s).lstrip("/") for s in first_run().get("done") or []]
    return "setup" in done and may_change() is not None or any(m["name"] in mcp_blocks() for m in connectors("active"))


# ---------- secrets, in memory only ----------
def secret_values():
    """{value: key name} for every secret this folder holds. Never print the values."""
    found = {}

    def take(key, value):
        if isinstance(value, str) and len(value.strip()) >= 5 and value.strip().lower() not in ("true", "false"):
            found[value.strip()] = key

    folder = path("local", "secrets")
    for file in os.listdir(folder) if os.path.isdir(folder) else []:
        data = read_json(os.path.join(folder, file), {})
        for key, value in data.items() if isinstance(data, dict) else []:
            take(key, value)
    pairs = [dotenv()] + [b.get("env") or {} for b in mcp_blocks().values()]
    for key, value in ((k, v) for d in pairs for k, v in d.items()):
        if SECRET_KEY.search(key):
            take(key, value)
    return found


if __name__ == "__main__":
    for group in ("active", "archive"):
        for m in connectors(group):
            print("%-8s %-18s %s" % (group, m["name"], m.get("error") or m.get("title", "")))
