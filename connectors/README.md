# Connectors

A connector lets the agent talk to one kind of device. They all ship in `archive/`, switched off. Setup copies the ones you need to `active/`.

| Connector | For | Kind |
|---|---|---|
| [unifi-network](archive/unifi-network/README.md) | UniFi gateway, switches, Wi-Fi, clients | recipe |
| [unifi-access](archive/unifi-access/README.md) | UniFi doors | recipe |
| [unifi-protect](archive/unifi-protect/README.md) | UniFi cameras (only read from on a real console so far) | recipe |
| [unifi-talk](archive/unifi-talk/README.md) | UniFi phones | our code |
| [hikvision](archive/hikvision/README.md) | Hikvision recorder and cameras | our code |
| [ht813](archive/ht813/README.md) | Grandstream HT813 telephone adapter | our code |
| [huawei-ont](archive/huawei-ont/README.md) | Huawei fibre modem | our code |
| [home-server](archive/home-server/README.md) | Linux home server over SSH | our code |

A recipe installs somebody else's server, in a tested version. The three UniFi recipes use [unifi-mcp](https://github.com/sirkirby/unifi-mcp) by sirkirby and contributors (MIT license).

## How one starts

Claude Code runs `common/launch.py <name>` with the connector's own Python. The launcher takes the addresses from `.mcp.json`, the secrets from `local/secrets/<name>.json`, and sets every change switch from the one answer in `.env`, `AGENT_MAY_CHANGE`. Without a clear yes, everything only reads. It takes no switch from the environment. It refuses to start while a value is missing, and says which one.

```
python connectors/common/launch.py <name> --check           what is set, and how the switches stand
python connectors/common/launch.py <name> --clear-lockout   after you corrected a rejected password
python setup/connectors.py test <name>                      sign in once and read; the table keeps the day
```

The Connectors tab of the control screen (`/control`) has a button for the last two.

## Checking them

```
python connectors/validate.py             is every manifest complete?
python connectors/smoketest.py <name>     does it start? Made-up settings, no device
```

## Making one

Copy the folder that is most like yours in `archive/`. It holds:

- `connector.json`, the manifest. `validate.py` says what is missing. `switches` stays an empty list when the connector only reads.
- `server.py`, or for a recipe only the start command.
- `selftest.py`, which signs in once, reads, and changes nothing. `common/selftest_kit.py` helps.
- `README.md`: which device, what it reads, what it changes, what is risky.

The control screen needs nothing extra: it takes the name, the questions and whether wrong passwords can lock the device from `connector.json`.

Rules for a server: every tool that changes something goes through `gated_mutation` in `common/home_mcp_common.py` with a switch from the manifest; what counts as a read is decided by an exact form, never by a word somewhere in a command; a rejected password is never tried twice (`FailClosedLatch`), nor is one whose answer stayed unclear; output goes through `redact`; success means that the new value was read back.
