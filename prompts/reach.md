# Reach

Read `prompts/README.md` first.

**Goal.** Your own tested way into every device and server in `network/inventory.md` that allows one,
so later work never waits for access. Start from the connection table and that inventory; if it is
empty, `/first-scan` comes first.

## Complete means
Every known device has a row of its own, with one of three marks in the Reach column; an unknown one
keeps its next step.
- **reachable**: by which path, proven now by a harmless command or read. An open port proves
  nothing: read something behind the sign-in, if there is one. Check that it is the device you meant.
- **waiting**: on which step, and whose.
- **no way in**: why. Record it with `python setup/reach.py skip <device> --why "<reason>"`, only for
  a device with no path at all, not for one that merely lacks SSH.

Then you're finished, even while some steps wait.

First use the connectors that came on since the scan: read what the map still lacks, such as doors,
phones or cameras, and fill it in.

## The paths
- **SSH with your own key** wherever the device allows it, with a password only where it refuses
  keys. `python setup/reach.py add` makes the link, `test` proves it, `list` shows all. Anything you
  do on a device goes through `python setup/reach.py run <device> -- <command>`. Links have short
  names, such as `office-switch`; write them in the Reach column.
- **A connector, an API or the browser** for the rest, and beside SSH where they do more. Note one
  with `add <device> --kind web --address <url> --note "<how>"`, or `--kind api`.
- Most phones, TVs, plugs and bulbs offer nothing: skip them.

Start with what matters most: the console, the network gear, the servers. Then recorders, hubs,
storage and whatever is left.

## Good to know
- A console has SSH off until the person switches it on.
- UniFi access points and switches share one Device SSH page in the UniFi Network app. `add` with
  `--type unifi` prints the steps and your public key, also while you don't know the user name yet. The
  person switches Device SSH on, pastes the key once for all of them, saves, and tells you the user
  name the page shows (not the password). Then `add` each device with `--address`, `--user` and
  `--type unifi`, and `test` it. A console takes `--type console`; without a type, the tool expects
  a server.
- If they don't want SSH on some gear, use its connector or page.
- First do everything that doesn't need the person. Then guide them one device at a time: where to
  click, what they should see, "say done". Test before the next. If they stop, the rest is waiting.
- Putting your key on a device is this job, so don't ask for each one. List them at the end.
- With changes off no key goes anywhere: `add` notes the device, names the switch and stops, and
  `remove` stops too. `test` and `list` still work. Every new SSH link then waits for changes to be
  switched on, also to a device that seems to take only a password.
- A modem, recorder or phone adapter may lock after a few wrong sign-ins, and a refused key can count
  as one. Use its connector or web page, and don't try SSH there.
- A changed host key stops the tool. Find out why before you add the device again.

## The safety line
Your key goes in and nothing else changes: no other keys, passwords, SSH settings or firewall rules.
SSH never opens toward the internet. A path that works stays until the new one is proven.

## Results
The Reach column in `network/inventory.md`, and for each device that has your key now an entry in
`network/changelog/` with how to undo it: `python setup/reach.py remove <device>`, or for access
points and switches deleting the key on the Device SSH page, for all of them at once. A device that
deserves more than a shell or a web page goes into `network/next-actions.md` for `/new-connector`.

## End with
1. A table: device, path, mark.
2. Where your key is now, which passwords this computer keeps, and how to remove both.
3. The steps that wait for the person, the quickest first.
4. In a first run: `local/first-run.json` updated, then the one offer to optimize.
