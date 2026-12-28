# Things to ask your network agent

[Front page](README.md) · [All documents](docs/README.md)

Open this folder in Claude Code and type any of these, in your own words. With changes switched
on, the agent makes the change, checks it and tells you how to undo it. With changes off, it tells
you what it would do.

## Getting started
- `/setup`: the first run.
- `/first-scan`: find and map everything on the network.
- `/reach`: give the agent its own way into each device.
- `/optimize`: get a list of improvements and choose which to apply.

## Every day
- `/health`: is anything down or struggling right now?
- "What is connected to the guest Wi-Fi, and how much has it used today?"
- "Which devices have a firmware update waiting?"
- "Rename the device at 192.0.2.45 to Playroom TV."
- "Restart the office switch."

## When something is wrong
- `/diagnose the wifi keeps dropping in the garage`
- `/diagnose internet is slow tonight` (it tells the line, the wiring and the Wi-Fi apart)
- "Which access point lost the most clients this week?"
- "What was using all the bandwidth in the last hour?"

## Build or change
- `/create a guest Wi-Fi that only reaches the internet`
- `/create a separate network for smart-home gear that can't reach my computers`
- `/create a port forward for my game server, TCP 25565 to 192.0.2.50`
- "Keep the cameras off the internet. Only the recorder may reach them."
- "Pause social media on the kids' devices from 10 in the evening to 7 in the morning."
- "Stop file sharing (BitTorrent) on the guest network."

## Look after it
- `/audit`: a security score from 0 to 100, with fixes in order of importance.
- `/snapshot before the firewall clean-up`: save a point to go back to.
- `/rollback`: go back to it.
- `/doctor`: is the agent itself wired up properly?
- `/new-connector`: teach it a device it doesn't know yet.

Once a month: `/health`, then `/audit`, then "Read network/known-issues.md and tell me what keeps
coming back."

## What the UniFi connectors can't show
These three run a program made by someone else, in the version tested here. Seen on a real network:

| Ask about | What you get | Better |
|---|---|---|
| clients on Wi-Fi (`unifi_list_clients`) | network name, channel and signal can be missing or "Unknown" | the details of one client, or the console's page |
| where a client is (`unifi_get_client_details`) | the last access point can be an old one | go by it only while the client is connected |
| how many switches there are (`unifi_get_network_health`) | the count can differ from the device list | the device list |
| is a door locked or open (`access_get_door_status`) | neither the lock nor the door's position | the door events, or the Access page |
| visitors (`access_list_visitors`) | nothing without an API key made in Access | add that key: `python setup/connectors.py configure unifi-access` |
| the alarm (`protect_alarm_get_status`) | an error (400) while the console's global alarm manager is on | the console's page |

Each of the three signs in to the console as soon as it starts, in every new session. After you
change that password on the console, type the new one with `configure` before the next session.

## Good to know
- To let the agent make changes, or to stop it: `python setup/setup.py --changes on` or `off`, in
  your terminal. It counts from the next session, for the agent's SSH keys at once.
- Every change is written down in `network/changelog/`, with how to undo it.
- Never type a password in the chat. The agent gives you a line to run in your own terminal.
- After you move or replace equipment, run `/first-scan` again, so the map stays right.
