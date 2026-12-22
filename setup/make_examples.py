#!/usr/bin/env python3
"""make_examples.py - write .env.example, .mcp.json.example and setup/example-answers.json.

They come from the manifests in connectors/archive/ and hold placeholders and made-up values
only. Run it after adding or changing a connector there:

  python setup/make_examples.py           write them
  python setup/make_examples.py --check   exit code 1 when one of them is out of date
"""

import argparse
import json

import setup_lib as lib
from setup_lib import manifest, registry

HOSTS = {"HIKVISION_HOST": "192.0.2.20", "HT813_HOST": "192.0.2.30", "MODEM_HOST": "192.0.2.40", "HOME_SERVER_HOST": "192.0.2.50"}


def env_example(connectors):
    signed = ", ".join(m["name"] for m in connectors if lib.TOKEN in m["start"]["env"])
    return """# Setup writes the real .env. You don't have to copy this file. Git ignores .env.

# May the agent change things? yes or no. Change it with: python setup/setup.py --changes on
%s=

# Signs the confirm tokens of %s.
# Setup makes it: 64 hex characters.
%s=

# Optional: a Site Manager API key from unifi.ui.com, to look in from outside.
UNIFI_API_KEY=
""" % (lib.CHANGES, signed, lib.TOKEN)


def mcp_example(connectors):
    """One block per connector, as setup writes them. The secrets aren't in here: they live in local/secrets/."""
    blocks = {}
    for m in connectors:
        env = {c["key"]: c.get("default", "<needed>") for c in m["config"] if not c["secret"] and c.get("default") != ""}
        blocks[m["name"]] = {"command": "<this folder>/local/venvs/%s/bin/python" % m["name"],
                             "args": ["<this folder>/connectors/common/launch.py", m["name"]], "env": env}
    return json.dumps({"mcpServers": blocks}, indent=2) + "\n"


def answers_example(connectors):
    settings = {}
    for m in connectors:
        values = manifest.made_up_values(m)
        for c in m["config"]:
            if c["key"].endswith("_HOST"):
                values[c["key"]] = HOSTS.get(c["key"], "192.0.2.10")
            elif c["key"].endswith("_USERNAME") and "default" not in c:
                values[c["key"]] = "network-agent"
            elif c["secret"] and manifest.is_required(c):
                values[c["key"]] = "made-up-%s-password" % m["name"]
        settings[m["name"]] = values
    return json.dumps({
        "about": "Made-up answers for tests. No device has these addresses or passwords.",
        "changes": "no",
        "connectors": settings,
        "devices": {
            "example-server": {"address": "192.0.2.50", "user": "network-agent", "type": "server", "password": "made-up-server-password"},
            "example-console": {"address": "192.0.2.10", "user": "root", "type": "console", "password": "made-up-console-password"},
            "example-ap": {"address": "192.0.2.11", "user": "network-agent", "type": "unifi"}}}, indent=2) + "\n"


def main():
    p = argparse.ArgumentParser(prog="make_examples.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--check", action="store_true", help="only say whether they are up to date")
    only_check = p.parse_args().check
    found = registry.connectors("archive")
    bad = [m["name"] for m in found if m.get("error") or manifest.check(m)]
    if bad:
        raise lib.Stop("Correct these manifests first: %s" % ", ".join(bad))
    files = {".env.example": env_example, ".mcp.json.example": mcp_example, "setup/example-answers.json": answers_example}
    old = 0
    for name, make in files.items():
        if only_check:
            same = lib._text(registry.path(*name.split("/"))) == make(found)
            old += not same
            print("%s  %s" % ("ok " if same else "OLD", name))
        else:
            print("%s  %s" % ("written  " if lib.write(registry.path(*name.split("/")), make(found)) else "unchanged", name))
    return 1 if old else 0


if __name__ == "__main__":
    lib.run_tool(main)
