# Every way to reach the network

[Front page](README.md) · [All documents](docs/README.md)

This file explains each **kind** of path: what it is good for, how to use it and how to
enable it. Which ones exist here, and whether they answer right now, is in the startup table:

    python scripts/startup_check.py            a few seconds; runs by itself at session start
    python scripts/startup_check.py --deep     also starts each connector once and counts its tools
    python scripts/startup_check.py --login    also tests the sign-in where wrong ones can't lock anything

**Starting a UniFi Network, Access or Protect connector signs in to the console**, in a new session
and with `--deep` alike. `--deep` starts none whose last sign-in failed: one that is locked in
`network/health/lockout_state.json`, or whose last test failed. "No answer this time" means that
the connector itself gave none; it isn't started again by itself, so look at the reason first.

`--login` leaves out every connector whose `connector.json` says `lockout: true`, and all that
ship say so, except `vpn`. Test one at a time instead: `python setup/connectors.py test <name>` signs in once.
When you run it yourself, ask the user first and add `--yes`. The table then says "answers, sign-in
passed on <date>" (or "failed on") until the connector is configured again or archived; an edit
of the files by hand doesn't clear it. "Works" is only for what was proved just now.

The control screen (`/control`) shows the same table as lights and runs the same tools; after a press
there, read the files again instead of trusting what you saw earlier in the session.

The table is built from `connectors/active/`, `local/links.json` and the user's settings. The
devices themselves, their addresses and what depends on what are in `network/`
(start at `network/INDEX.md`).

## The kinds of path

### 1. Connectors (MCP servers)
Tools made for one kind of device, in this session's tool list as `mcp__<connector>__...`.
**First choice** for anything they cover: structured answers, and a preview before a change.

- Switched on: `connectors/active/`. In stock: `connectors/archive/`. What each serves, what it
  can change and what is risky is in its `README.md`; `python setup/connectors.py list` shows all.
- The UniFi ones keep most tools behind an index. `unifi_tool_index` finds a tool and its
  `run_with` says what runs it: `unifi_read` (reads only; several at once in `calls`),
  `unifi_change` (an ordinary change) or `unifi_disrupt` (deletes something, interrupts service,
  or changes who gets in or what is protected). For Access and Protect the names start with
  `access_` and `protect_`.
- A change comes back as a preview first. Check it, then confirm it yourself: some connectors
  take `confirm=true`, others a one-time token from the preview. The riskiest UniFi changes need
  both: `confirm=true` and the preview's `preview_token`. A tool's own description may say to
  show the preview to the person and wait. With changes on they said yes in setup, so don't wait.
- **Enable one:** `python setup/connectors.py activate <name>`. If it needs a secret, the table
  says "not enabled: needs <key>": give the user the line `python setup/connectors.py configure
  <name>` for their own terminal. A connector switched on now has no tools until a **new
  session**, where Claude Code asks the user to approve it.
- **No connector fits the device?** `/new-connector`.

### 2. SSH, with your own key
A shell on anything that has one: servers, a console, access points, switches, small computers.
Best for logs, captures, services, and for what no connector shows.

- Use it only as `python setup/reach.py run <device> -- <command>`. It signs in with your key
  (`local/keys/`), or, where a device refuses keys, with a password the user typed once, which
  you never see. Every command is logged.
- `reach.py list` shows the links, `test <device>` tries one, `remove <device>` takes your key
  off again. While changes are off, `add` and `remove` stop before they touch a device and name
  the switch; `list`, `test`, `skip` and `remove --record-only` work all the same.
- Device host keys are kept in `local/known_hosts`. When one changes, the tool stops: find out
  why (a reset, a replacement, something else at that address) before you add it again.
- **Enable:** `/reach`, or `python setup/reach.py add <device>`. What the user does:
  - *A UniFi console:* SSH is off until they switch it on in the console's settings and set a
    password. A firmware update can wipe your key; `add` puts it back.
  - *UniFi access points and switches:* one setting for all of them, Device SSH, in the UniFi
    Network app's device settings. They paste in the public key that `reach.py add` prints.
  - *A server or computer:* they switch on its SSH server, then type the password once, in
    their own terminal, so your key can be installed.
- Ubiquiti advises against SSH on its gear unless its support asks for it, because a mistake can
  break a setup. Prefer the connector there, and keep SSH for reading and for what it can't do.

### 3. The browser
Claude in Chrome works in the user's own browser, with the sign-ins they already have. For what
only a web page offers: an app without a connector, a modem's own pages, a setting an API misses.

- Load its tools, call `list_connected_browsers`, and work in a new tab. If several browsers
  answer, use the one on this computer.
- A warning about a self-signed certificate is normal on a console's local address.
- On a sign-in page, stop: the user signs in, never you.
- Say what you will change, change it, reload the page and read it again.
- **Enable:** the user installs the Claude extension in Chrome and signs in to it. Without it,
  the desktop app's built-in browser can open local pages, but it has none of their sign-ins.

### 4. A device's own API
Many hubs, recorders and servers have one. A link of kind `api` or `web` in `local/links.json`
records what was found and how it is used. If you need it more than once, make it a connector
(`/new-connector`), so the secret stays out of your hands.

### 5. UniFi cloud
`unifi.ui.com` in the browser, or the connector `unifi-cloud` with an API key: a read-only overview for when
the user is away from home. **Enable:** `python setup/connectors.py activate unifi-cloud`, then they
create a key at unifi.ui.com and type it in their own terminal. Optional.

### 6. Remote VPN
A WireGuard tunnel makes the local paths work from outside. **Enable:** set up a VPN server on
the console and install its profile on this computer. Not needed at home, and "not available
here" is a fine answer.

## Which path for which job

| Job | First | Then |
|---|---|---|
| UniFi Network: Wi-Fi, clients, VLANs, firewall, devices | `unifi-network` | browser, SSH, cloud (away) |
| Doors and locks | `unifi-access` | browser |
| Phones on UniFi Talk | `unifi-talk` | browser |
| Cameras on UniFi Protect | `unifi-protect` | browser |
| Another maker's cameras or recorder | its connector | its web page |
| Modem or fibre box | its connector, for reading | its web page |
| A home server: containers, DNS, services | `home-server`, or SSH | its web pages |
| One access point or switch misbehaving | `unifi-network` | SSH |
| Anything else | what `network/inventory.md` says | `/reach`, `/new-connector` |

If the console is down, its connectors, its web page and its SSH go together: check power, the
modem and the cable to this computer next. If the machine that serves DNS is down, everything
looks down, so try an address instead of a name.

## Where secrets live
Names only; never open these files, copy a value or put one in a command.

| Place | What |
|---|---|
| `local/secrets/<connector>.json` | a connector's passwords and keys; `connectors/common/launch.py` reads them |
| `local/secrets/ssh-<device>.json` | the password of a device that refuses keys; `setup/reach.py` reads it |
| `local/keys/` | your SSH key |
| `.env` | the key that signs confirm tokens, the changes answer, optional keys |
| the browser | the user's own sign-ins |

`.mcp.json` holds addresses and other plain settings, no secrets, and stays on this computer too.
