"""What the companion knows about the three outside packages: which are switched on, their settings and passwords, the
tools of the installed version, and one console session for each sign-in.

It reads the block of each connector in .mcp.json and its local/secrets/<name>.json, as the launcher does. A connector
without a block is not switched on and is left alone. No password leaves this process except to that connector's console.
"""
import json
import os
from importlib import metadata

import home_mcp_common as hmc
import launch
import manifest
import unifi_api
import unifi_ui as ui

# system: (prefix of its settings, prefix of its tools, module of the package, package)
SYSTEMS = {
    "unifi-network": ("UNIFI_NETWORK_", "unifi", "unifi_network_mcp", "unifi-network-mcp"),
    "unifi-access": ("UNIFI_ACCESS_", "access", "unifi_access_mcp", "unifi-access-mcp"),
    "unifi-protect": ("UNIFI_PROTECT_", "protect", "unifi_protect_mcp", "unifi-protect-mcp"),
}
META = ("tool_index", "execute", "load_tools", "read", "change", "disrupt", "batch", "batch_status", "batch_cancel")
_consoles = {}


def blocks():
    try:
        return json.loads((hmc.data_root() / ".mcp.json").read_text(encoding="utf-8-sig"))["mcpServers"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def switched_on():
    have = blocks()
    return [s for s in SYSTEMS if s in have]


def manifest_of(system):
    active = manifest.connector_dir(system, "active")
    return manifest.load(active if (active / "connector.json").is_file() else manifest.connector_dir(system, "archive"))


def settings(system):
    """{HOST, PORT, USERNAME, PASSWORD, VERIFY_SSL, SITE ...} of one connector. The password also goes into this process's
    environment, so that hmc.redact and the map's check for secrets know it."""
    prefix = SYSTEMS[system][0]
    env = (blocks().get(system) or {}).get("env") or {}
    stored = launch.read_secrets(system, hmc.data_root())
    out = {}
    for item in manifest_of(system)["config"]:
        key = item["key"]
        value = stored.get(key, "") if item["secret"] else str(env.get(key) or item.get("default", ""))
        if value and item["secret"]:
            os.environ[key] = value
        out[key.removeprefix(prefix)] = value
    return out


def console(system):
    """One session for each distinct sign-in. A refused one locks every switched-on connector that uses the same."""
    s = settings(system)
    who = tuple(s.get(k, "") for k in ("HOST", "PORT", "USERNAME", "PASSWORD"))
    if who not in _consoles:
        same = [system] + [o for o in switched_on() if o != system
                           and tuple(settings(o).get(k, "") for k in ("HOST", "PORT", "USERNAME", "PASSWORD")) == who]
        _consoles[who] = unifi_api.Console(*who, verify=s.get("VERIFY_SSL", "false").lower() == "true", names=same)
    return _consoles[who]


# ---------- the installed package ----------
def site_packages(system):
    venv = hmc.data_root() / "local" / "venvs" / system
    return next((p for p in list(venv.glob("Lib/site-packages")) + list(venv.glob("lib/python*/site-packages"))), None)


def installed(system):
    folder = site_packages(system)
    if not folder:
        return None
    package = SYSTEMS[system][3]
    return next((d.version for d in metadata.distributions(path=[str(folder)]) if (d.metadata["Name"] or "").lower() == package), None)


def pinned(system):
    package = SYSTEMS[system][3] + "=="
    return next((p[len(package):] for p in manifest_of(system)["requires"]["packages"] if p.startswith(package)), None)


def renew_hint(system):
    """One line when the installed version is not the one this project now asks for, else ''."""
    now, wanted = installed(system), pinned(system)
    if now and wanted and now != wanted:
        return "%s %s is installed and the project now asks for %s: python setup/connectors.py activate %s" % (SYSTEMS[system][3], now, wanted, system)
    return ""


def version(system, app):
    """'Network 9.0 / package 0.62.1', or None when the console can't be asked."""
    c = console(system)
    if app == "network" and c.kind() == "self-hosted":
        v = (c.get("/status").get("meta") or {}).get("server_version")
    else:
        v = ui.app_version(c, app)
    return v and "%s %s / package %s" % (app.capitalize(), v, installed(system) or "?")


def tools(system):
    """{name: (title, description, which of read/change/disrupt runs it)} of the installed package."""
    folder = site_packages(system)
    if not folder:
        raise ValueError("%s is not installed here (no local/venvs/%s)" % (system, system))
    data = json.loads((folder / SYSTEMS[system][2] / "tools_manifest.json").read_text(encoding="utf-8"))
    prefix, out = SYSTEMS[system][1], {}
    for t in data["tools"]:
        name = t["name"]
        if name.startswith(prefix + "_") and name[len(prefix) + 1:] in META:
            continue
        hints, action, risk = t.get("annotations") or {}, t.get("permission_action"), t.get("risk")
        # the package's own rule (unifi_mcp_shared/tool_effect.py): what declares nothing counts as disruptive
        if hints.get("readOnlyHint") is True and action in (None, "read"):
            effect = "read"
        elif action == "delete" or hints.get("destructiveHint") is True or risk not in (None, "none"):
            effect = "disrupt"
        else:
            effect = "change" if hints.get("destructiveHint") is False or action is not None else "disrupt"
        out[name] = (t.get("title") or ui.human(name), t.get("description") or "", effect)
    if not out:
        raise ValueError("the tool list of %s is empty" % system)
    return out


def runner(system, name, known=None):
    """('unifi_change', 'unifi_change(tool="x", arguments={...})') for a tool of the installed package, else None."""
    try:
        entry = (tools(system) if known is None else known).get(name)
    except (OSError, ValueError, KeyError):
        return None
    if not entry:
        return None
    run = "%s_%s" % (SYSTEMS[system][1], entry[2])
    return run, "%s(tool=\"%s\", arguments={...})" % (run, name)


def add_tools(found, system):
    """Every tool of the installed package as an option of the map."""
    known = tools(system)
    for name, (title, said, _) in known.items():
        run, route = runner(system, name, known)
        found.add("tools", "tool." + name, title, [name] + ui.words(said), ["MCP " + system, name], route, tool=run,
                  how="in the tool list of the installed package")
