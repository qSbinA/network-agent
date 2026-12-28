"""Read and check connector manifests (`connector.json`).

Used by launch.py, validate.py, smoketest.py and the setup tools. Standard
library only, so it runs before anything is installed.
"""
import ipaddress
import json
import re
from pathlib import Path

CONNECTORS_DIR = Path(__file__).resolve().parent.parent
TOKEN_KEY = "HOME_AGENT_HMAC_KEY"

KEYS = ("name", "title", "kind", "devices", "config", "requires", "start",
        "probe", "selftest", "lockout", "switches", "safety_tier", "core",
        "notes")
OPTIONAL_KEYS = ("companion",)  # upstream: the connector that maps its options (validate.py asks for it)
KINDS = ("upstream", "custom")
TIERS = ("info", "low", "high", "critical")
CORE = "unifi-network"

_ENV_KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")
_NAME = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
_PYTHON = re.compile(r"^(==|>=|~=)?3\.\d+(\.(\d+|\*))?(,\s*<3\.\d+)?$")
_PACKAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[^\]]+\])?\s*(==|>=|~=)\s*[^\s]+$")
_ADDRESS = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_EXAMPLE_NET = ipaddress.ip_network("192.0.2.0/24")


class ManifestError(Exception):
    """A manifest is missing or can't be read."""


def connector_dir(name, where="active"):
    """Folder of a connector: `where` is "active", "archive" or "mine". "archive" means the connector as it can be
    switched on: the user's own in connectors/mine/ first, else the one that ships."""
    if not _NAME.match(name or ""):
        raise ManifestError("not a connector name: %r" % name)
    if where == "archive" and (CONNECTORS_DIR / "mine" / name / "connector.json").is_file():
        return CONNECTORS_DIR / "mine" / name
    return CONNECTORS_DIR / where / name


def load(folder):
    path = Path(folder) / "connector.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ManifestError("cannot read %s (%s)" % (path, e.strerror or e))
    except ValueError as e:
        raise ManifestError("%s is not valid JSON: %s" % (path, e))
    if not isinstance(data, dict):
        raise ManifestError("%s must hold one JSON object" % path)
    return data


def is_required(item):
    """A config value is required unless its default is given and empty."""
    return item.get("default") != ""


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _texts(value):
    return isinstance(value, list) and all(_text(v) for v in value)


def _only(where, obj, allowed, needed, errors):
    for key in needed:
        if key not in obj:
            errors.append("%s: missing key '%s'" % (where, key))
    for key in obj:
        if key not in allowed:
            errors.append("%s: unknown key '%s'" % (where, key))


def _bad_addresses(text):
    out = []
    for match in _ADDRESS.findall(text):
        try:
            address = ipaddress.ip_address(match)
        except ValueError:
            continue
        if address not in _EXAMPLE_NET and not address.is_loopback:
            out.append(match)
    return out


def check(data, folder=None):
    """Return a list of problems; an empty list means the manifest is good.
    With `folder`, the files the manifest names must exist there too."""
    errors = []
    _only("manifest", data, KEYS + OPTIONAL_KEYS, KEYS, errors)

    name = data.get("name")
    if "name" in data and not (isinstance(name, str) and _NAME.match(name)):
        errors.append("name: use lower-case words joined by '-'")
    for key in ("title", "notes", "selftest"):
        if key in data and not _text(data[key]):
            errors.append("%s: must be text" % key)
    if "kind" in data and data["kind"] not in KINDS:
        errors.append("kind: must be one of %s" % ", ".join(KINDS))
    if "safety_tier" in data and data["safety_tier"] not in TIERS:
        errors.append("safety_tier: must be one of %s" % ", ".join(TIERS))
    for key in ("lockout", "core"):
        if key in data and not isinstance(data[key], bool):
            errors.append("%s: must be true or false" % key)
    if "core" in data and isinstance(name, str) and data["core"] is not (name == CORE):
        errors.append("core: true for %s only" % CORE)

    # devices
    devices = data.get("devices")
    if "devices" in data:
        if not isinstance(devices, list) or not devices:
            errors.append("devices: must be a list with at least one entry")
            devices = []
        for i, d in enumerate(devices):
            where = "devices[%d]" % i
            if not isinstance(d, dict):
                errors.append(where + ": must be an object")
                continue
            keys = ("vendor", "model", "ports", "signature")
            _only(where, d, keys, keys, errors)
            for key in ("vendor", "model", "signature"):
                if key in d and not _text(d[key]):
                    errors.append("%s.%s: must be text" % (where, key))
            ports = d.get("ports", [])
            if not isinstance(ports, list) or not all(_port(p) for p in ports):
                errors.append(where + ".ports: must be a list of port numbers")

    # config
    config_keys, secret_keys = [], set()
    config = data.get("config")
    if "config" in data and not isinstance(config, list):
        errors.append("config: must be a list")
    for i, c in enumerate(config if isinstance(config, list) else []):
        where = "config[%d]" % i
        if not isinstance(c, dict):
            errors.append(where + ": must be an object")
            continue
        _only(where, c, ("key", "question", "secret", "default"),
              ("key", "question", "secret"), errors)
        key = c.get("key")
        if not (isinstance(key, str) and _ENV_KEY.match(key)):
            errors.append(where + ".key: must be an upper-case setting name")
        elif key in config_keys:
            errors.append("%s: %s is listed twice" % (where, key))
        else:
            config_keys.append(key)
        if "question" in c and not _text(c["question"]):
            errors.append(where + ".question: must be text")
        if "secret" in c and not isinstance(c["secret"], bool):
            errors.append(where + ".secret: must be true or false")
        if "default" in c and not isinstance(c["default"], str):
            errors.append(where + ".default: must be text")
        if c.get("secret") is True:
            secret_keys.add(key)
            if c.get("default"):
                errors.append("%s: a secret may not ship with a value" % where)

    # requires
    requires = data.get("requires")
    if "requires" in data:
        if not isinstance(requires, dict):
            errors.append("requires: must be an object")
        else:
            _only("requires", requires, ("python", "packages"),
                  ("python", "packages"), errors)
            if "python" in requires and not (isinstance(requires["python"], str)
                                             and _PYTHON.match(requires["python"])):
                errors.append("requires.python: use a form such as '>=3.12' or '3.13'")
            packages = requires.get("packages", [])
            if not _texts(packages):
                errors.append("requires.packages: must be a list of text")
            else:
                errors += ["requires.packages: give a version for %r" % p
                           for p in packages if not _PACKAGE.match(p)]

    # switches
    switch_keys = []
    switches = data.get("switches")
    if "switches" in data and not isinstance(switches, list):
        errors.append("switches: must be a list; an empty one means that the connector only reads")
    for i, s in enumerate(switches if isinstance(switches, list) else []):
        where = "switches[%d]" % i
        if not isinstance(s, dict):
            errors.append(where + ": must be an object")
            continue
        _only(where, s, ("key", "off", "on"), ("key", "off", "on"), errors)
        key = s.get("key")
        if not (isinstance(key, str) and _ENV_KEY.match(key)):
            errors.append(where + ".key: must be an upper-case setting name")
        elif key in switch_keys:
            errors.append("%s: %s is listed twice" % (where, key))
        else:
            switch_keys.append(key)
            if key in config_keys:
                errors.append("%s: %s must not be in config as well" % (where, key))
        for side in ("off", "on"):
            if side in s and not _text(s[side]):
                errors.append("%s.%s: must be text" % (where, side))
        if _text(s.get("off")) and s.get("off") == s.get("on"):
            errors.append(where + ": off and on are the same")

    # start
    start = data.get("start")
    if "start" in data:
        if not isinstance(start, dict):
            errors.append("start: must be an object")
        else:
            _only("start", start, ("command", "args", "env"),
                  ("command", "args", "env"), errors)
            command = start.get("command")
            if not _text(command) or re.search(r"[\\/:]", command):
                errors.append("start.command: must be a bare command name, not a path")
            args = start.get("args", [])
            if not _texts(args):
                errors.append("start.args: must be a list of text")
            elif any(re.match(r"^([A-Za-z]:|[\\/~])", a) for a in args):
                errors.append("start.args: no fixed paths")
            elif folder and args and args[0].endswith(".py") \
                    and not (Path(folder) / args[0]).is_file():
                errors.append("start.args: %s is not in the connector's folder" % args[0])
            env = start.get("env", [])
            if not _texts(env):
                errors.append("start.env: must be a list of setting names")
            else:
                known = set(config_keys) | set(switch_keys)
                errors += ["start.env: %s is missing" % k
                           for k in config_keys + switch_keys if k not in env]
                errors += ["start.env: %s is neither in config nor in switches" % k
                           for k in env if k not in known and k != TOKEN_KEY]

    # probe
    probe = data.get("probe")
    if "probe" in data and probe is not None:  # null: there is no device to look for, such as for this computer
        if not isinstance(probe, dict):
            errors.append("probe: must be an object")
        else:
            _only("probe", probe, ("host_key", "port"), ("host_key", "port"), errors)
            host_key = probe.get("host_key")
            if "host_key" in probe and (host_key not in config_keys or host_key in secret_keys):
                errors.append("probe.host_key: must be one of the plain config keys")
            if "port" in probe and not _port(probe["port"]):
                errors.append("probe.port: must be a port number")

    if "companion" in data and not (isinstance(data["companion"], str) and _NAME.match(data["companion"])):
        errors.append("companion: must be the name of a connector")

    # selftest
    selftest = data.get("selftest")
    if _text(selftest):
        words = selftest.split()
        if words[0] != "python" or len(words) < 2:
            errors.append("selftest: must be 'python <file>'")
        elif folder and not (Path(folder) / words[1]).is_file():
            errors.append("selftest: %s is not in the connector's folder" % words[1])

    for address in _bad_addresses(json.dumps(data)):
        errors.append("a real-looking address is in the manifest: use 192.0.2.x")

    if folder:
        folder = Path(folder)
        if not (folder / "README.md").is_file():
            errors.append("README.md is missing")
        if isinstance(name, str) and folder.name != name:
            errors.append("name: must match the folder name '%s'" % folder.name)
    return errors


def _port(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value < 65536


def made_up_values(data):
    """Values for a test start: nothing real, and no device behind the address."""
    values = {}
    for item in data["config"]:
        if item["key"] == (data["probe"] or {}).get("host_key"):
            values[item["key"]] = "192.0.2.10"
        elif item["secret"]:
            if is_required(item):
                values[item["key"]] = "made-up-password"
        else:
            values[item["key"]] = item.get("default", "made-up")
    return {k: v for k, v in values.items() if v}
