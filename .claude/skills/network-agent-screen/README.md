# Network Agent control screen

A mod for Claude Code that gives Network Agent a screen of its own. Type `/control` in the Network Agent folder.

- **Home**: a light for every connection, with a word beside it. Green was proved just now, yellow answers but isn't proved, red is off or failing. Press a line for the reason and for help. Below are the quick buttons (Scan, Edit, Reach, Optimize, Snapshot, New connector, Log) and four work modes with their own instructions in `modes/`.
- **Setup**: the first run step by step, a button for the next step, what is still missing, and the switch that says whether Claude may change things. The switch counts from the next session; only the Devices tab follows it at once.
- **Devices**: every device that Claude signs in to with its own key. Add, test, leave out or remove one. Green means that it worked today; a yellow one says on which day it last worked.
- **Connectors**: what Claude can talk to. Switch one on or off, test its sign-in, or configure it.
- **All tools**: every command, skill and workflow in the folder.
- **Log**: the last changes, a button to undo one, flagged actions, and the last commands that ran on devices.

A tab is there only where the folder has its tool: `setup/setup.py`, `setup/reach.py`, `setup/connectors.py`. The same files work in every edition.

## What a press does

- **Run check** runs the startup check, which uses no Claude usage, then sends one agent that only looks to what is still open. The check runs the folder's own sign-in tests. Where those leave out the devices that wrong tries can lock, nothing signs in to them. Where they don't, the button says that it signs in too; a modem is always left out. For a device that can lock and wasn't tested, the agent makes one read through the connector: never for a modem, and only through a connector that itself stops after one refused password. The three UniFi connectors are other people's programs and don't stop by themselves, so there the agent reads only after a sign-in test that passed. A read that failed isn't repeated until you test that sign-in. The agent can be switched off beside the button. After a refused sign-in the check waits half an hour before it signs in again.
- A button on the other tabs runs the folder's own tool once. A second press while it runs starts nothing. Installing programs can take many minutes; the screen shows how far it is, and Stop ends it.
- After an update of the folder, Renew on the Connectors tab brings a connector up to date.
- Three kinds of button say what they agree to: installing software, a sign-in test on a device that wrong tries can lock, and switching changes on.
- After you change a connector its light turns yellow until something proves it again.
- When a tool needs you, the screen shows everything it said, the step for you first, with a button that copies the key or the line for your own terminal.
- **Edit infrastructure** follows the folder's own rule in `.claude/rules/safety.md`. Where that rule says that your session is the permission, Claude makes the change without a second question. Where it says to show the change and wait for your "go", Claude does that, and so do Add and Remove on the Devices tab. While changes are off, Edit sends nothing and offers the switch.

## What it leaves alone

It does nothing while you aren't using it: no timer, no check in the background. Opening it only reads files. It has no field for a password and opens no file that holds one. The screen itself changes no permission, setting or rule of Claude Code. The folder's own tools do: setup, switching a connector on or off, configuring one and the switch for changes write into `.claude/settings.local.json` which tools may run without a question. The buttons on Setup and Connectors run those tools. The last lights and your choices are kept by Claude Code on this computer. The one file it writes is `local/first-run.json`, to note that Optimize was offered.

It works in the terminal, in the Code tab of the Claude desktop app and in the VS Code extension. Claude Code 2.1.299 or later is needed, and Python 3.12 or newer for the tools.

Use one session per folder while setup runs: another session doesn't know that it is going on.

To remove it, delete the folder `.claude/skills/network-agent-screen` and start a new session.

## Tests

    node --test tests/screen.test.mjs tests/tools.test.mjs
    claude plugin validate <this folder>
    claude plugin test <this folder>
