<div align="center">

<img src="docs/images/logo.svg" alt="" width="96" height="96">

# Network Agent

**It finds every device on your network, builds its own way into each one, and looks after them with you.**

![Version: v1.1.2 public](https://img.shields.io/badge/version-v1.1.2_public-0e8f87)
[![License: MIT with the Commons Clause](https://img.shields.io/badge/license-MIT_%2B_Commons_Clause-0b2a3c)](LICENSE)
![Platforms: Windows, macOS, Linux](https://img.shields.io/badge/platforms-Windows_%7C_macOS_%7C_Linux-lightgrey)
[![Runs in Claude Code](https://img.shields.io/badge/runs_in-Claude_Code-e9a23b)](https://code.claude.com/docs/en/overview)

### [Download Network Agent (ZIP)](https://github.com/qSbinA/network-agent/archive/refs/tags/v1.1.2-public.zip)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/screen-home-dark.png">
  <img src="docs/images/screen-home-light.png" alt="The control screen: a green, yellow or red light for every way into the network, quick buttons and four ways to work. The devices are made up." width="640">
</picture>

</div>

**Three guides to read or print** (PDF):

- [**Getting started**](docs/Getting-started.pdf): from nothing to the first scan, one step at a time.
- [**Full guide**](docs/Full-guide.pdf): the screen, every command and connector, updates, undoing, removing, common problems.
- [**What's new in 1.1.2**](docs/Whats-new-1.1.2.pdf): coming from v1 or v1.1? Read this, then take [one step](#from-v1-or-v11-public).

## What it is

Network Agent is a folder you open in [Claude Code](https://code.claude.com/docs/en/overview), Anthropic's assistant that can run programs on your computer. Inside that folder, Claude becomes the caretaker of your network. It finds what is connected: your UniFi gear, and also modems, cameras, phones, servers, printers and the rest. It sets up its own way into each device that allows one, and guides you through the steps only you can do. After that you ask in your own words, such as "why is the Wi-Fi slow in the garage?", and it looks, explains, fixes, and offers to make the network better.

## Who it is for

You have a home or a small office with a **UniFi console**, the box that runs your UniFi network (a Dream Machine, Dream Router, Cloud Gateway or Cloud Key, for example). You don't need to be a network expert or a programmer. You do need a computer on that network, a Claude plan that includes Claude Code (the free plan doesn't), and admin access to your console. See [Requirements](#requirements).

## Who is in control

During setup you answer one question: may the agent make changes? If you say yes, then starting a session and typing in it is the permission, and the agent changes your network without asking you each time. **Nothing blocks a wrong move.** The agent is told to think ahead, save a copy of the settings first where it can (a snapshot) and check each change, but it can still make a mistake, and a mistake can take your internet down. No connector has made a change on a real device yet ([what was tried](#known-limitations)).

- **Only want an answer?** With changes on, the agent makes the changes that your request needs. Say "only look, change nothing" when you don't want any. It is told to follow that; it isn't a lock.
- **The record:** every change it makes through a connector or over SSH is logged in `local/logs/` (`mutations.jsonl`, and `reach.jsonl` for SSH), and the agent writes what was there before, what is there now and how to undo it in `network/changelog/`.
- **The off switch:** run `python setup/setup.py --changes off` in a terminal in this folder. From then on the agent puts its key on no device and takes none off. From the next session on, the connectors refuse to change anything, and the agent is told to only look and explain. A session that is open already can still change things, so close it. SSH commands, the browser and a device's own API are held back by that instruction, not by a lock ([SECURITY.md](SECURITY.md#what-the-agent-can-change)).
- **If a change takes your internet down,** the agent is gone too, because Claude runs online. What it changed, and how to undo it, is in `network/changelog/`, plain text files on this computer that you can open without it. Undo it on the device's own page.
- **Until you answer the question, changes are off.**
- **What leaves your computer:** what the agent reads (device names, addresses, settings) becomes part of the conversation with Claude, which is sent to Anthropic's servers. Passwords are typed in your own terminal, never in the chat, and kept in this folder in plain files that are **not encrypted** ([SECURITY.md](SECURITY.md#what-claude-sees)).
- **It updates itself.** New releases of this project, with the packages your connectors need, are downloaded and installed by themselves at the start of a session. To stop that: `python scripts/update.py --off`, or the switch on the control screen ([how it works](#updates)).

Claude Code has permission prompts of its own, and they are separate from this. You may still see one for something this project doesn't set up for you, such as opening a website.

## Get started

You can stop after any step, and the next session tells you where you were. A *session* is one conversation in Claude Code. A *terminal* is a separate window where you type commands: PowerShell on Windows, Terminal on macOS and Linux. When you have to run something there, the agent gives you the whole line to paste, with the folder's place in it, so it works wherever the terminal opens. A line that starts with `python setup/` needs a terminal that is open in this folder ([how](#open-a-terminal-in-this-folder)). [Getting started](docs/Getting-started.pdf) goes through each step in more detail.

1. **Install Claude Code**, if you don't have it: [how to install it](https://code.claude.com/docs/en/setup). The desktop app works too. Sign in with your Claude account.
2. **[Download the ZIP](https://github.com/qSbinA/network-agent/archive/refs/tags/v1.1.2-public.zip) and unpack it** in a place where it can stay. Setup builds things inside the folder that stop working when you move it.
3. **Open the folder in Claude Code.** In the desktop app, go to its Code tab and choose the folder that has `README.md` directly in it. After unpacking on Windows, that is often a folder inside another one of the same name. In a terminal, go into the folder and type `claude`. Claude Code asks whether you trust the folder, because it holds small programs that run by themselves: the ones in [`hooks/`](hooks/), and the [control screen](#the-control-screen) in [`.claude/skills/network-agent-screen/`](.claude/skills/network-agent-screen/). Without your yes, neither works. What the screen may do is in [SECURITY.md](SECURITY.md#the-control-screen).
4. **Type `/setup`.** The agent checks what is missing, such as Python, and helps you install it. Then it gives you a line to run in your own terminal. It ends in `setup/setup.py`. That program, in this order:
   - asks once whether it may install what is missing, and asks for the address of your console;
   - walks you through **making a local account for the agent on your console**, the first step only you can do. It has to be a local admin account without two-step sign-in, because the ui.com account you may use for the UniFi app doesn't work here. A view-only role is enough if the agent should only read; to let it change things, give it full management. [SETUP.md](SETUP.md#the-account-on-your-console) shows how;
   - asks for that account's user name and password, and whether it may sign in once as a test. You type passwords there, hidden, and never in the chat;
   - asks the one question about changes.
5. **Start a new session**: close Claude Code and open the same folder again. Claude Code asks whether it may use the new connector. Say yes.
6. **Type `/first-scan`.** The agent looks at the whole network and writes a map of it into `network/`. It changes nothing on the network. At the end it switches on the connectors that fit your devices, and gives you a line to run for each password it still needs.
7. **Start a new session again**, and approve the new connectors.
8. **Type `/maps`.** The agent notes, for each connector, where every option of your device is: menu, steps and what it needs. It builds this from your own devices and keeps it in `local/maps/`. A device that no connector fits is offered one through `/new-connector`.
9. **Type `/reach`.** The agent makes its own way into each device, one at a time, and tells you when it needs your hands, for example to switch something on. Every device ends up as reachable, waiting for you, or without a way in. While changes are off, it puts no key on a device; the devices then wait until you switch changes on.
10. **Decide about `/optimize`.** The agent offers it once. It lists what could be better, and asks which of those changes to make: all, some or none.

#### Open a terminal in this folder

The lines on this page and in the startup table that start with `python` are for a terminal that is open in this folder. On Windows, open the folder in File Explorer, right click an empty spot and choose **Open in Terminal**. On macOS and Linux, type `cd `, drag the folder into the window and press Enter. If your computer doesn't know `python`, use `python3`.

Would you rather press buttons? From step 4 on you can type `/control` instead. Its Setup tab goes through the same steps and has a button for the next one.

## How it works

<img src="docs/images/how-it-works.svg" alt="You ask in your own words. Claude Code, with the Network Agent folder open, reaches your devices through a connector, SSH or your browser, and writes down each change." width="960">

The agent picks the best way in for the job. [ENVIRONMENT.md](ENVIRONMENT.md) has the details.

<details>
<summary><b>The six ways in</b></summary>

| Way in | What it is | Good for |
|---|---|---|
| Connector | A small program made for one kind of device. It gives Claude a set of tools (the standard behind it is called MCP). | The first choice for everything it covers: clear answers, and a preview before each change |
| SSH | A command line on the device itself. The agent signs in with a key of its own, which works like a password nobody has to type. | Logs, services and servers, and what no connector shows |
| Browser | Claude works in your own Chrome, with the sign-ins you already have there. | Settings that only a web page offers, such as a modem's |
| A device's own API | The door a device keeps open for other programs. | Smart-home hubs and other devices without a connector |
| UniFi cloud | Ubiquiti's overview of your consoles, read with a key you create. | A look from outside, when you're away. Optional |
| Remote VPN | A protected tunnel into your network. | Using the other ways in from somewhere else. Optional |

</details>

## The control screen

Type `/control` in this folder, and a screen with lights and buttons opens. It is another way to use the same agent: the chat and all commands work as before. The picture at the top of this page is drawn from the screen's own code with made-up devices; how it looks in your app differs a little.

<details>
<summary><b>Its six tabs, where it opens, and how to remove it</b></summary>

| Tab | What it does |
|---|---|
| Home | A green, yellow or red light for every way into your network, **Run check**, buttons for the common jobs, and four ways to work: a quick look, an analysis, an audit or a change |
| Setup | The first run step by step, what is still missing, and the switch that says whether the agent may change things |
| Devices | Each device the agent signs in to over SSH or in another way: add, test, leave out or remove one |
| Connectors | Switch a connector on or off, test its sign-in, or get the line that sets its password |
| All tools | Every command, helper skill and workflow in this folder |
| Log | The last changes, with a button to undo one, and the last commands that ran on devices |

- **Where it opens:** in the Claude desktop app (the Code tab), in the VS Code extension, and in a terminal from Claude Code 2.1.299 on. `claude --version` shows yours, and `claude update` brings the newest. In the app, update the app.
- **If `/control` isn't there,** open the folder that has `README.md` directly in it, not one above or inside it, and say yes when Claude Code asks whether you trust it. Then start a new session.
- **What a press means:** it counts like typing the request. While changes are off, **Edit** sends nothing and shows you the switch; after other buttons, the agent only looks and plans. Buttons that install software, or that sign in to a device which can lock, say so on them.
- **Passwords** have no field on it. Where one is needed, it shows the line for your own terminal, with a button to copy it.
- **To remove it,** delete the folder `.claude/skills/network-agent-screen` and start a new session. Everything else works as before.

It does nothing while you don't use it. [SECURITY.md](SECURITY.md#the-control-screen) says what it stores and what it never opens.

</details>

## What you see when you start

Every session begins with a table of the ways into your network.

<details>
<summary><b>An example table (made up)</b></summary>

> Network Agent v1.1.2 public - STARTUP CHECK (quick, 2.3s, read-only)<br>
> Changes: on (the agent may change your network)

| path | status | details |
|---|---|---|
| unifi-network: UniFi Network (gateway, switches, access points, clients) | answers, sign-in passed on 2030-01-31 | 192.0.2.1:443 open; wrong sign-ins can lock it, so --login skips it |
| hikvision: Hikvision recorder and cameras | not enabled: needs HIKVISION_PASSWORD | python setup/connectors.py configure hikvision |
| huawei-ont: Huawei fibre modem (GPON ONT) | not reachable | 192.0.2.254:80 no answer |
| UniFi console (web) | answers, sign-in not tested | https://192.0.2.1:443 answers (UniFi OS) |
| Console SSH | not enabled | port 22: refused; SSH is off until you switch it on (ENVIRONMENT.md) |
| SSH links | answers, sign-in not tested | 3 of 4 answer; needs you: garage-switch |
| Browser (Claude in Chrome) | answers, sign-in not tested | the extension is there; confirm with list_connected_browsers |
| UniFi cloud (Site Manager API) | not enabled | optional, for when you're away: python setup/connectors.py activate unifi-cloud |
| Remote VPN (WireGuard) | not available here | optional, for when you're away |

"Answers" is the normal state of a path that is set up: the device is there, and this quick check doesn't sign in, because some devices lock after a few wrong passwords. For a connector it adds the day of its last sign-in test, `python setup/connectors.py test <name>`. "Works" is only for what was proved just now.

</details>

## Connectors

Fourteen connectors are in the folder, switched off. None has made a change on a real device yet. Setup switches on the first one, and `/first-scan` adds those that fit your devices. **Your device isn't here?** `/new-connector` helps you find or build one.

<details>
<summary><b>The fourteen connectors</b> (each name links to what it reads, changes and risks)</summary>

| Connector | Devices it serves |
|---|---|
| [`unifi-network`](connectors/archive/unifi-network/README.md) | UniFi consoles, gateways, switches and access points, and everything connected to them |
| [`unifi-access`](connectors/archive/unifi-access/README.md) | UniFi Access: doors, readers, intercoms, visitors |
| [`unifi-protect`](connectors/archive/unifi-protect/README.md) | UniFi Protect: cameras, sensors, lights, chimes, alarms. |
| [`unifi-talk`](connectors/archive/unifi-talk/README.md) | UniFi Talk: phones, numbers, voicemail, call log |
| [`hikvision`](connectors/archive/hikvision/README.md) | Hikvision recorders and the cameras on them, written for the DS-7600 series |
| [`ht813`](connectors/archive/ht813/README.md) | The Grandstream HT813, a box that connects a normal phone and a phone line to internet calling |
| [`huawei-ont`](connectors/archive/huawei-ont/README.md) | Huawei fibre modems, written for the HG8240N |
| [`home-server`](connectors/archive/home-server/README.md) | A Linux server at home: mini PC, Raspberry Pi, NVIDIA Jetson, NAS |
| [`unifi-console`](connectors/archive/unifi-console/README.md) | The UniFi console's own settings: name, backups, updates, notifications |
| [`unifi-cloud`](connectors/archive/unifi-cloud/README.md) | Your consoles as the UniFi cloud sees them, also when you're away. Reads only |
| [`unifi-options`](connectors/archive/unifi-options/README.md) | The maps of where each option is, for the three UniFi recipes. It goes on with them |
| [`home-assistant`](connectors/archive/home-assistant/README.md) | A Home Assistant smart home |
| [`mac`](connectors/archive/mac/README.md) | A Mac you reach over SSH, such as a Mac mini server |
| [`vpn`](connectors/archive/vpn/README.md) | Whether this computer is on a VPN. Reads only |

How connectors work, and how to make one: [connectors/README.md](connectors/README.md).

</details>

## Commands, helpers and tools

You can always just say what you want; [RECIPES.md](RECIPES.md) has examples. The commands are shortcuts, typed in Claude Code.

<details>
<summary><b>All commands</b></summary>

| Command | What it does |
|---|---|
| `/control` | Opens the [control screen](#the-control-screen) |
| `/setup` | The first run |
| `/first-scan` | Finds and maps everything on the network, and switches on the connectors that fit |
| `/maps` | Builds the maps of where each option of your devices is |
| `/reach` | Gives the agent its own way into each device |
| `/optimize` | Finds what could be better and asks once which changes to make |
| `/new-connector` | Finds or builds a connector for a device that has none |
| `/start` | Shows the startup table again |
| `/health` | Checks what is down or struggling right now |
| `/diagnose` | Finds the cause of a problem you describe |
| `/audit` | Scores the security of your network from 0 to 100, with fixes |
| `/create` | Builds or changes something, such as a guest Wi-Fi |
| `/snapshot` | Saves your UniFi network settings, to go back to later |
| `/rollback` | Puts them back from a snapshot |
| `/doctor` | Checks the agent itself. It starts every connector once, which signs in to your UniFi console |

Five of them follow a prompt, a text you can read and change: [`first-scan`](prompts/first-scan.md), [`maps`](prompts/maps.md), [`reach`](prompts/reach.md), [`optimize`](prompts/optimize.md) and [`new-connector`](prompts/new-connector.md). [prompts/README.md](prompts/README.md) says when to use each again.

</details>

<details>
<summary><b>Helpers the agent calls when a job needs them</b></summary>

| Helper | What it does |
|---|---|
| `solve` (skill) | A playbook for hard problems with many steps |
| `investigate` (workflow) | Several helpers look at one problem from different sides, and others try to prove them wrong |
| `network-diagnostician` (helper agent) | Digs deep into one problem and changes nothing |
| `network-builder` (helper agent) | Prepares a change and shows what it would do |
| `verifier` (helper agent) | Attacks a conclusion before a risky change is built on it |

</details>

<details>
<summary><b>Tools for a terminal</b> (mostly the agent runs them, or gives you the line; <a href="SETUP.md">SETUP.md</a> explains them)</summary>

| Tool | What it does |
|---|---|
| `python setup/setup.py` | The first run. `--changes on` or `off` switches changes. `--check` shows what is set, by name only. `--yes`, `--answers FILE` and `--dry-run` are for the agent and for tests |
| `python setup/connectors.py` | `list`, `activate`, `configure`, `test`, `archive` or `renew` connectors. `--set KEY=VALUE` gives a plain setting, never a password. `--check`, `--yes`, `--answers`, `--dry-run` as above |
| `python setup/reach.py` | `list`, `add`, `test`, `run`, `skip` or `remove` the agent's own links to devices. Options: `--address`, `--user`, `--port`, `--type`, `--kind`, `--note`, `--why`, `--timeout`, `--record-only`, `--check`, `--yes`, `--answers`, `--dry-run` |
| `python scripts/startup_check.py` | The startup table. `--deep` also starts each connector once, `--login` also tests sign-ins where wrong ones can't lock anything, `--json` is for a program |
| `python scripts/update.py` | Looks for a new release and installs it now. `--off`, `--on`, `--status` (with `--json`), `--undo`, `--renew`. `--session-start` and `--session-end` are used by the hooks |
| `python connectors/validate.py` | Checks that every connector is complete (for people who build one) |
| `python connectors/smoketest.py` | Starts a connector with made-up settings, without a device (for people who build one). `--python`, `--set KEY=VALUE`, `--active`, `--timeout` |
| `python connectors/common/launch.py` | Starts one connector. `--check`, `--selftest`, `--clear-lockout`, `--from`, `--root` |

</details>

## Requirements

A UniFi console (or a UniFi Network server that you run yourself), a Claude plan that includes Claude Code, Claude Code, Python 3.12 or newer, and Windows, macOS or Linux.

<details>
<summary><b>The full list, with notes</b></summary>

| What | Notes |
|---|---|
| A UniFi console | Or a UniFi Network server that you run yourself |
| A Claude plan that includes Claude Code | Pro, Max or higher, or a team plan. The agent's work counts towards your plan's usage |
| Claude Code | The desktop app, or the `claude` program in a terminal. There the control screen needs version 2.1.299 or newer: `claude update` |
| Python 3.12 or newer | `/setup` helps you install it |
| `uv` | A free tool that installs what each connector needs. The UniFi connectors need Python 3.13, and `uv` fetches that too. Setup asks once, before the first download, and puts all of it inside this folder |
| Git for Windows | Optional, on Windows only. The project works without it |
| Chrome with the Claude extension | Optional, for settings that only a web page offers |

</details>

## Known limitations

**Read this before you rely on it.** It was tested on one Windows 11 PC, the connectors have hardly been used on real devices, no connector has made a change on a real device, and the control screen is new.

<details>
<summary><b>Everything that is untried or can go wrong</b></summary>

- **Tested on one Windows 11 PC.** The setup tools and the automatic checks in [`checks.yml`](.github/workflows/checks.yml) were also tried on Linux, without a real device. On a Mac nobody has used it yet; only those checks are made to run there.
- **Updating by itself is new.** On one Windows PC, both ways passed from the real GitHub, in test folders with made-up settings: a v1.1 folder took the one step, and a copy labelled 1.1.1 downloaded 1.1.2 and installed it at the next start. Not tried yet: a Mac, the background update and the check for other open sessions inside a live Claude Code session, and rebuilding a connector's packages while Claude Code is using them (`python scripts/update.py --renew`, with Claude Code closed, does it by hand).
- **The option maps and six connectors have only met stand-ins.** `unifi-console`, `unifi-cloud`, `unifi-options`, `home-assistant`, `mac` and `vpn` have not been used on a real device from this folder, and no map has been built from one. So the reading of console and device web pages, the menu paths, the field names and the steps after which an option appears are unconfirmed; `mac` has never run against macOS, and `vpn` reads macOS and Linux unconfirmed. When a map doesn't know an option it says so and says where to look next.
- **The control screen is new.** Automatic tests press every button, with made-up answers in place of real devices. Nobody has worked with it on a real network yet.
- **The connectors have hardly been used on real devices yet.** On one real network, seven of the eight that existed then signed in and read, with changes off. `huawei-ont` was only tried with made-up settings, and no connector has made a change on a real device. What the UniFi ones can't show is in [RECIPES.md](RECIPES.md#what-the-unifi-connectors-cant-show). If something is off with your device, please [tell us](https://github.com/qSbinA/network-agent/issues).
- **Four connectors have no official way in to use**: `unifi-talk`, `unifi-console`, `ht813` and `huawei-ont` work through what the device's own web page uses. A firmware update, or another model, can break them.
- **Your modem's settings** can be read, but changing them usually has to happen on the modem's own web page.
- **SSH needs a device that offers it.** A UniFi console has it switched off until you turn it on, and a firmware update can wipe the agent's key. Most phones and TVs offer no way in at all.
- **`home-server` signs in with a password.** For a server that accepts only keys, use `/reach`.
- **The browser** needs a Chrome window that is open and signed in, on this computer.
- **From outside your home** you need a VPN. The UniFi cloud gives only an overview.
- **If your internet is down, so is the agent**, because Claude runs online.
- **The agent can be wrong**, as any AI can. Read what it says before you rely on it.

</details>

## Updates

From 1.1.2 on, Network Agent updates itself. You do nothing.

<details>
<summary><b>Where from, when, what it touches, and how to stop it</b></summary>

- **From where:** the published releases of this repository, over HTTPS to GitHub, and nowhere else. No setting changes that. Each release has a SHA-256 checksum and a signature, and one that doesn't match is refused.
- **When:** at most once a day it looks, in the background. A newer release is installed at the next new session, and not while another session is open in the folder. That session says in one line what is new.
- **What it touches:** the project's own files and the copies of the connectors you switched on. Your settings, passwords, map, logs and the connectors in `connectors/mine/` stay as they are. A project file that you had changed is saved in `local/saved/` first. It never switches changes on.
- **If something is wrong:** a release that fails its checks on your computer is put back and skipped. `python scripts/update.py --undo` goes back by hand.
- **To stop it:** `python scripts/update.py --off`, or the switch on the control screen's Setup tab. `--on` starts it again.
- A folder that is a git checkout, or a computer that can't check signatures, is only told that a release is out.

</details>

### From v1 or v1.1 public

Those have no updater, so take this one step, once. It needs Python 3.12 or newer. Close Claude Code, open a terminal in your Network Agent folder, and run one line.

Windows (PowerShell):

```powershell
curl.exe -fsSL --create-dirs -o local/upgrade.py https://github.com/qSbinA/network-agent/releases/download/v1.1.2-public/upgrade.py; if ($?) { python local/upgrade.py }
```

macOS and Linux:

```bash
curl -fsSL --create-dirs -o local/upgrade.py https://github.com/qSbinA/network-agent/releases/download/v1.1.2-public/upgrade.py && python3 local/upgrade.py
```

It keeps your settings, passwords, map, logs and connectors, renews the connectors you switched on, and saves any project file you changed. Then start a new session; if Claude Code asks again whether you trust the folder, say yes, and type `/maps`.

## Remove it

Do this while the agent still has its links, so that nothing of it stays behind on your devices.

<details>
<summary><b>The five steps</b></summary>

1. Run `python setup/reach.py list`, then `python setup/reach.py remove <device>` for each device. That takes the agent's key off it, and needs changes switched on: `python setup/setup.py --changes on`. For UniFi access points and switches it tells you how to take the key out of the settings yourself.
2. Delete the agent's local account on your console, and any API key you made for it.
3. Switch SSH off again on devices where you turned it on only for this.
4. Close Claude Code and delete the folder. Passwords, keys, map, logs and everything setup installed are inside it.
5. Delete Claude Code's own copy of the conversations, which can hold details of your network: in `.claude/projects/` in your home folder, the folder named after this one's path. The control screen's last lights are in `.claude/plugins/store/` there, in a file with `network-agent-screen` in its name.

Python stays on your computer, because other programs may use it. Changes the agent made to your network stay too. To undo some, do that before you delete the folder: `network/changelog/` says how.

</details>

## License

Free to use, change, customise and share, never for sale. In a few more words: do what you like with it at home or at work, pass it on, and build on it. You may not sell it, or sell a product or service that is mostly this project. Keep the license text with it when you share it. There is no warranty: you use it at your own risk. The exact terms are the MIT license with the Commons Clause, in [LICENSE](LICENSE), and they decide.

## Credits

The three UniFi connectors below are install recipes. The programs they install are other people's work, and none of their code is in this folder. Thank you.

| Connector | Program | Author | License |
|---|---|---|---|
| `unifi-network` | `unifi-network-mcp` 0.62.1 | [sirkirby/unifi-mcp](https://github.com/sirkirby/unifi-mcp), by sirkirby and contributors | MIT |
| `unifi-access` | `unifi-access-mcp` 0.15.1 | the same | MIT |
| `unifi-protect` | `unifi-protect-mcp` 0.22.1 | the same | MIT |

This is a community project. It is not affiliated with, or endorsed by, Ubiquiti or any other device maker, or Anthropic. Product names belong to their owners.

## More to read

[All documents](docs/README.md) · [SETUP](SETUP.md) · [RECIPES](RECIPES.md) · [ENVIRONMENT](ENVIRONMENT.md) · [SECURITY](SECURITY.md) · [CONTRIBUTING](CONTRIBUTING.md) · [LICENSE](LICENSE)
