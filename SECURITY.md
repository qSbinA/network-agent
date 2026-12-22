# Security

Network Agent can hold the passwords of your network and change its settings. This page says where those passwords are, what Claude sees, what can go wrong, and how to report a problem.

## Where passwords and keys live

They are plain files on your computer, inside this folder. They are not encrypted. Setup makes the files with passwords and keys readable by your user account only. Git ignores everything in this table, so it isn't published when you share a copy through git.

| Place | What is in it |
|---|---|
| `local/secrets/<connector>.json` | The passwords and API keys of a connector |
| `local/secrets/ssh-<device>.json` | The password of a device that refuses SSH keys, kept so that the agent can sign in without you |
| `local/keys/` | The agent's own SSH key. Whoever has this file can sign in to every device that accepts it |
| `.env` | The key that signs the confirmations of changes, your answer about changes, and optional API keys |
| `network/` | A full map of your network. The notes are meant to hold no passwords, but the backups in `network/snapshots/` can hold accounts and passwords, such as those of a Huawei modem or UniFi Talk |

So:

- Any program that runs under your user account can read them. Look after this computer, lock it, and encrypt its disk.
- Don't put this folder in a shared or synced folder, and don't zip it up for someone else. To pass the project on, send the link.
- `python setup/connectors.py archive <name>` switches a connector off and deletes its saved password.
- You type each password in your own terminal, hidden. Never type one in the chat. If you did, change it on the device.

## What Claude sees

Claude runs on Anthropic's servers. What the agent reads becomes part of the conversation and is sent there: your device names, addresses, the map, logs, settings, and camera pictures when you ask about them. Anthropic explains [how Claude Code handles your data](https://code.claude.com/docs/en/data-usage).

Claude Code also keeps the conversations on this computer, unencrypted, in `.claude/projects/` in your home folder. That is outside this folder, so deleting this folder doesn't delete them.

It isn't meant to see your passwords:

- The settings in this folder forbid Claude's file reader to open `.env`, `.mcp.json`, `local/secrets/` and `local/keys/`.
- The programs that sign in read the passwords themselves and don't show them. Connectors hide passwords in what they show.

**This is a rule for the file reader, not a wall.** A script or a command that the agent runs could still open those files. A password in an unusual place, such as in the middle of a log or under an odd name, can also slip through.

## What the agent can change

With a yes in setup, starting a session and typing in it is the permission. The agent then changes your network without asking you each time, and nothing blocks a wrong move. It can do what its accounts can do: networks, Wi-Fi, firewall, doors, phones, cameras, and any command on a server it can sign in to.

- **The log.** Every change through a connector, and every command over SSH, is logged in `local/logs/`: in `mutations.jsonl`, and SSH also in `reach.jsonl`. The agent writes what was before, what is now and how to undo it in `network/changelog/`. A change made in the browser is only in the changelog, and only if the agent wrote it down.
- **The never-list.** The agent is told not to do the most harmful things on its own idea: open the console or SSH to the internet, switch off the firewall, delete the main network or an admin account, change admin sign-ins, allow everything to everything, or show a password. When a change looks like one of these, it gets a warning. **The list only warns. The change still goes through.**
- **Text that isn't yours.** A device name, a web page or a log can hold text that tries to give the agent orders. It is told that only what you type counts. That helps, and it is no guarantee.
- **A few connectors refuse some things** even with changes on, such as calls to known emergency numbers. Their README files say what. That isn't complete protection either.

To switch changes off, run `python setup/setup.py --changes off`. It counts from the next session. The connectors then refuse to change anything. For SSH and the browser it is different: the agent is told to only look, and Claude Code normally asks you before it runs an SSH command, but nothing in this project stops a change there. If you want to be sure, give the agent's account on the console a role that can only view, and take the SSH links away as described below.

## SSH, and taking the agent's key away

SSH is a command line on a device. Ubiquiti [advises against using it](https://help.ui.com/hc/en-us/articles/204909374-Connecting-to-UniFi-with-Debug-Tools-SSH) on UniFi gear unless its support asks you to, because a mistake there can break your setup. The agent can use it, but you don't have to allow it: the UniFi connectors work without it. In `/reach`, say that you don't want it for your UniFi gear.

To take the agent's key away:

1. `python setup/reach.py list` shows the devices.
2. `python setup/reach.py remove <device>` takes the key off a device.
3. UniFi access points and switches share one setting, Device SSH, in the UniFi Network app. The tool tells you how to take the key out of it. Do that yourself, and switch SSH off on the console if you turned it on for this.
4. When every device is done, delete `local/keys/`.

If this computer is lost or stolen, delete the agent's account on the console, change the passwords of the devices it knew, and remove its key from each device.

## Connectors from someone else

A connector is a program. When you install one, it runs on your computer under your account and gets the passwords you type for it. It can do anything you can do. The checks in this project (`python connectors/validate.py` and `python connectors/smoketest.py <name>`) show that a connector is complete and starts. They don't show that it is safe.

Install one only when you trust its author, or when somebody you trust has read its code. The three UniFi recipes here install other people's programs in a fixed version; [the README](README.md#credits) names them.

## Reporting a problem

Please don't open a public issue for a security problem. Use GitHub's private reporting instead:

1. Open [a new private report](https://github.com/qSbinA/network-agent/security/advisories/new). You can also find it on the project page, under "Security and quality", then "Report a vulnerability".
2. Say what can happen, how to make it happen, and which version you have (the file `VERSION`).
3. Leave out your own passwords, addresses and device names. Made-up ones do the job.

Only the people who look after the project can read it. This is a community project, so there is no promised answer time. The newest version is the one that gets fixes.
