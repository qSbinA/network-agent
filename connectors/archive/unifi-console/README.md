# UniFi console settings

**Device:** a UniFi OS console (Dream Machine, Dream Router, Cloud Gateway, Cloud Key, Network Video Recorder). Not a UniFi Network server that you run yourself.

**Settings:** the address, port, user name and password of a local account made for the agent, and whether to check the console's certificate.

**Tools:**

- `console_status`: model, versions, updates, backups, drive, SSH, email.
- `console_read`: any address of the console, secrets masked. No downloads, sign-ins or support files.
- `console_change`: the console's own settings (`api/system`, notifications, update schedule, system logging).
- `find_option`, `refresh_map`: where a setting is, and whether it shows only after a step. The map is built from your console on the first question and stays in `local/maps/`.

**Changes:** off until you said yes to changes in setup. Then each change is a preview with a one-time token first, the present settings are saved to `network/snapshots/unifi-console/`, and the value is read back afterwards.

**Never changed:** admins, sign-ins, SSH, remote access, restart, power, factory reset, firmware. You do those in the web page.

**Good to know:** UniFi has no official API for these settings, so an update of UniFi OS can move things. A password that the console refuses is not tried again.
