# Things to ask your network agent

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

## Good to know
- To let the agent make changes, or to stop it: `python setup/setup.py --changes on` or `off`, in
  your terminal. It counts from the next session.
- Every change is written down in `network/changelog/`, with how to undo it.
- Never type a password in the chat. The agent gives you a line to run in your own terminal.
- After you move or replace equipment, run `/first-scan` again, so the map stays right.
