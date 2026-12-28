# UniFi Network

**Device:** a UniFi console (Dream Machine, Dream Router, Cloud Gateway, Cloud Key) or a UniFi Network server, and through it the gateway, switches, access points and clients.

This is an install recipe, not our code. The server is [unifi-mcp](https://github.com/sirkirby/unifi-mcp) by sirkirby and contributors, under the MIT license. Setup installs the tested version, `unifi-network-mcp` 0.62.1, which needs Python 3.13; `uv` fetches that by itself.

**You need:** the console's address, and a local account made for the agent (console settings, Admins, with local access only and without multi-factor sign-in). Your ui.com account doesn't work here. An API key is optional.

**Reads:** devices, clients, networks, Wi-Fi, firewall, routes, port forwards, VPN, traffic, events and settings.

**Changes:** almost all of those, and it can restart, adopt or upgrade devices. Every change is previewed first and then applied with `confirm=true`; some also need a token from the preview.

**Risky:**

- WAN, networks and VLANs, DHCP, DNS, firewall and switch port profiles. One wrong value can take the network down or lock the agent out, so save the settings first and know the way back.
- Restarting or upgrading the gateway cuts the internet for a few minutes.
- Deleting a backup or forgetting a client erases data for good.

**Good to know:**

- The server starts with a few general tools. `unifi_tool_index` finds the right one among more than 200 and says which of three runs it: `unifi_read`, `unifi_change`, or `unifi_disrupt` for deleting, interrupting service or changing who gets in.
- A phone or laptop that sleeps looks offline. That is normal.
- Cameras or devices behind another recorder or router don't show up as clients.
- It signs in as soon as it starts, in every session. Too many wrong sign-ins block the account for a while.
- Wi-Fi details in the client list, a client's last access point and the switch count can be missing or old: [what it can't show](../../../RECIPES.md#what-the-unifi-connectors-cant-show).
- Where an option is, and whether it shows only after a step: `find_option` of the companion [unifi-options](../unifi-options/README.md), which is switched on beside it.
