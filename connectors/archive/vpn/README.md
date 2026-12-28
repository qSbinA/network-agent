# VPN

**Device:** this computer, when it uses a VPN: WireGuard, OpenVPN, Tailscale, the system's own VPN and others. Windows, macOS and Linux.

**You need:** nothing: no password and no settings.

**Reads:** the VPN connections that the system knows, the adapters and services that VPN programs make, whether one looks up, and the routing table.

**Where a setting is:** `find_option` takes plain words and says where the thing is. `refresh_map` lists this computer's VPN connections, adapters and services by name in `local/maps/`. An option that the agent hasn't seen is `unknown`, never `absent`.

**Changes:** none. Connecting and disconnecting stay with you, in the VPN program.

**Good to know:**

- It can't see a VPN inside a browser, a VPN program's own settings or log, whether the far end answers, or the VPN server on a router.
- A running service is not a connection, and an adapter that is up only looks like one.
- On Windows it reads through PowerShell, on macOS through `scutil` and `ifconfig`, on Linux through `ip`, `nmcli` and `systemctl`. A part that can't be read is shown as unknown.
