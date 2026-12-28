# First scan

Read `prompts/README.md` first.

**Goal.** A map of this whole network and everything attached to it, and the connectors that fit it
switched on. Nobody has described this place to you, so find out.

Start from the connection table and combine every path that works: the console's connector, the
browser, and what this computer sees by itself. The console knows most, so if its connector isn't on,
get that working first, new session included, unless the person wants to go on without it. Don't stop
for questions: what only they know goes into your closing message.

## What to find
- The console and its apps. If nothing lists the apps, go by its page, the ports in the connectors'
  manifests, and devices that belong to an app.
- The internet side: provider, modem or fibre box, kind of address, IPv6 and who hands it out, DNS,
  a backup line. The modem can be named **without signing in**: the maker from its MAC address in the
  gateway's or this computer's table, then the title and text of its sign-in page, the `Server`
  header and the name in its certificate. Load the page once, and try no password.
- Every gateway, switch and access point, also other makers' with the same Wi-Fi name, and what is
  plugged in where.
- Networks, VLANs and Wi-Fi, what is kept apart, and which addresses are reserved. If nothing lists
  those, look at the servers, network gear and wired devices one by one.
- Every client that is present: what it most likely is, and why. Of the offline ones the console
  remembers, list equipment singly and group the rest by kind.
- Firewall rules, built-in ones too, port forwards and VPNs.
- Servers and their services, cameras and recorders, door access, phones, smart-home hubs, printers
  and storage.
- What depends on what, DNS first.

## The safety line
Read only, on this person's own networks, with no sign-in beyond the ones already set up. Go gently:
one ping per address, the neighbor table for those that ignore it, then a few common ports at a time:
22, 53, 80, 443, 445, 554, 8080, 8443, 8123, 9100, and those in the connectors' manifests. That takes
some minutes for each network of 254 addresses, so say so first and run it in the background. Reading
a greeting, such as SSH's, can leave a failed connection in that server's log: once per server, and
mention it at the end.

## Complete means
- Each kind above is filled in, marked "none found", or marked "couldn't look", with how you looked.
- You say where your view ends: other VLANs, devices behind a recorder or second router, things
  asleep, an app whose connector isn't on yet.
- Every device is identified by evidence, "most likely" with the reason, or unknown with the next
  step. A random MAC address names no maker.
- Your count of clients, other makers' access points included, agrees with the console's list of
  connected ones, or you can explain the difference. Go by that list, not by a summary or by the
  status in a history.

## Results
`topology.md`, `inventory.md` and `ip-plan.md` in `network/`, the file of each system you found, and
the dates in `INDEX.md`. Weak spots go into `security-debt.md`, faults into `known-issues.md`.

## Then place the connectors
Compare each device with `devices` and `notes` in every `connectors/archive/*/connector.json`, and in
`connectors/mine/*/connector.json` if this folder has connectors of its own.
Switch on each one that fits: `python setup/connectors.py activate <name> --set <KEY>=<address>`,
with the `host_key` from its manifest. It names the secret it still needs. The rest stay archived.

- The UniFi connectors all match a console. One fits only when its app runs there.
- A likely model is enough if you say which part is a guess. The right maker alone isn't.
- A connector serves one address: the device that matters most. The others are for `/reach`.
- `unifi-console` fits the console too. `unifi-cloud` helps only someone who wants to look in from away.
  `unifi-options` needs nothing: it goes on by itself with the UniFi recipes.
- `vpn` fits a computer that is used from outside as well. `home-assistant` and `mac` fit what their
  names say.
- `home-server` suits a machine whose containers, DNS or phones others rely on. For any other
  server, SSH is enough.
- Say so when the connector's `README.md` doesn't call that model tested.

A device worth reading or controlling that no connector fits goes into `network/next-actions.md` for
`/new-connector`, the most useful first. `/maps` offers it then.

## End with
1. In a few lines: what is there, what surprised you, what is still unknown.
2. The connectors you switched on, and why. For each secret still needed: its key name, the one line
   that sets it, and what to answer to the other questions. The connectors of one console can share
   its local account.
3. `local/first-run.json` updated, `next` being `/maps`.
4. The request to run those lines, start a new session, approve the connectors and type `/maps`.
