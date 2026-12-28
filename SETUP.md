# Setup

[Front page](README.md) · [All documents](docs/README.md)

Three small programs connect the agent to your network:

| Program | What it does |
|---|---|
| `python setup/setup.py` | the first run |
| `python setup/connectors.py` | switches a connector on or off |
| `python setup/reach.py` | makes and tests the agent's own SSH links to your devices |

You run the first one once. After that the agent runs them, or a button on the control screen does (type `/control`), and gives you a line to run yourself when a password is needed. If your computer doesn't know `python`, use `python3`.

They need Python 3.12 or newer, and nothing else to start with. They were tested on Windows and, more briefly, on Linux. They have not been tried on a Mac yet.

## The first run

Open a terminal in this folder and run:

    python setup/setup.py

1. **It checks your computer.** Some things are usually missing: `uv`, which builds the environments the connectors run in, a Python 3.13 for them, the packages of the first connector, and a library for SSH. It lists them and asks once, before the first download, then puts everything into `local/`, inside this folder.
2. **It makes the agent's own files:** a key that signs changes (in `.env`), the agent's SSH key (in `local/keys/`), and an empty knowledge base (`network/`).
3. **It finds your UniFi console.** You type its address. The program works out by itself whether it is a UniFi OS console, such as a Dream Machine or a Cloud Gateway, or a UniFi Network server on a computer of your own. Then it waits while you make the account below, and asks for its user name and password.
4. **It asks one question:** may the agent change things without asking you each time?
5. **It shows the connection table.** Then start a new session in this folder, approve the connector when Claude Code asks, and type `/first-scan`. When it has switched your connectors on, start a new session and type `/maps`, which notes where each option of your devices is.

Setup also tells you that Network Agent updates itself, packages included, and how to stop that: [README.md](README.md#updates).

You can stop at any time and run it again. What is set stays as it is, the console's address too.

### The same with buttons

1. Open this folder, the one with `README.md` directly in it, in Claude Code, and say yes when it asks whether you trust the folder. Without that yes there is no control screen and no connection table.
2. Type `/control`. Until the first run is finished, the screen opens on its **Setup** tab: each step as done, next or waiting, and a button for the next one. **What is missing?** runs `setup.py --check`.
3. When a step needs you, the screen shows everything the program said, with a button that copies the line for your own terminal. Passwords are typed there, never on the screen.

The **Devices** tab does what `reach.py` does and the **Connectors** tab what `connectors.py` does, both described below. The screen opens in the Claude desktop app, and in a terminal from Claude Code 2.1.299 on (`claude update`). To remove it, delete the folder `.claude/skills/network-agent-screen` and start a new session.

### The account on your console

The agent signs in to your console with an account of its own, and only you can make it. Your ui.com account doesn't work here, and neither does an account with two-step sign-in.

1. Open the console's address in your browser, such as `https://192.0.2.1`, and sign in. A warning about the certificate is normal: the console signs its own.
2. Open the console's settings, then **Admins & Users**, and add a new admin.
3. Choose **Restrict to Local Access Only**. On a UniFi Network server of your own, set the password yourself instead of sending an invitation.
4. Give it a user name, such as `network-agent`, and a long password that you use nowhere else.
5. Give it full management if the agent may change things. A view-only role is enough if it should only read.
6. Leave two-step sign-in off for this account, and save.

The words differ a little between versions. **To undo:** delete that account.

### The one question

- **Yes:** when you ask for something in a session, the agent does it, on every device it can reach. It thinks ahead and keeps a log, but nothing stops a wrong move.
- **No:** it reads, explains and plans.

Change your answer at any time. It counts from the next session. Only for putting the agent's key on a device, or taking it off, it counts at once:

    python setup/setup.py --changes on
    python setup/setup.py --changes off

The switch on the screen's Setup tab does the same. With yes, Claude Code also stops asking before each `reach.py` command. With off, it asks again.

## Passwords

You type a password in your own terminal, never in the chat. Nothing shows while you type. To paste, use a right click.

| Where | What |
|---|---|
| `local/secrets/<connector>.json` | the password of a connector |
| `local/secrets/ssh-<device>.json` | the password of a device that refuses SSH keys |
| `.env` | the key that signs changes; the program makes it |

Only your user on this computer can read these files, but they are not encrypted. `.mcp.json` holds addresses and user names, no passwords. A password you type to put the agent's key on a device is used once and not kept.

## Connectors

    python setup/connectors.py list
    python setup/connectors.py activate <name>
    python setup/connectors.py configure <name>
    python setup/connectors.py test <name>
    python setup/connectors.py archive <name>
    python setup/connectors.py renew

- **activate** copies the connector to `connectors/active/` and builds its environment. If it needs a password, it says so and prints the line for you. An update of Network Agent renews the copy by itself and keeps your settings; `renew` does that for all of them, without signing in.
- **configure** asks for the address, the user name and the password. When everything is there, the connector is switched on. It works from the next session.
- **test** signs in once and reads. It asks first, because many wrong passwords can lock an account. The day and whether it passed, nothing else, are kept in `local/sign-in-tests.json`, and the connection table shows them. While the last test has failed, `activate` and `setup.py` say so and end with exit code 1. New settings through `configure`, or `archive`, clear that; an edit of the files by hand doesn't.
- **archive** switches it off again and deletes its settings, its password and its environment. This undoes `activate` and `configure`.

The agent can fill in what isn't secret: `activate <name> --set KEY=VALUE`. You then only press Enter there.

## Links to devices

    python setup/reach.py list
    python setup/reach.py add <device>
    python setup/reach.py test <device>
    python setup/reach.py run <device> -- <command>
    python setup/reach.py skip <device> --why "<reason>"
    python setup/reach.py remove <device>

- **add** puts the agent's key on the device. If SSH is off there, it says how to switch it on and waits. A device that takes only a password keeps it in `local/secrets/`.
- UniFi access points and switches share one setting. `add` prints the key and says where to paste it.
- **run** runs one command there. Every command is logged in `local/logs/reach.jsonl`.
- **skip** notes that a device has no way in, and why.
- **remove** takes the key off the device and forgets it. This undoes `add`. With `--record-only` it forgets the link and leaves the key on the device. For UniFi access points and switches it says where to delete the key yourself.

`add` and `remove` change something on a device, so while changes are off they stop before they touch it, and name the switch. `list`, `test` and `skip` always work. With changes on, nothing asks before it acts, and `run` never does. At the first contact, `add` or `test` shows the device's fingerprint and remembers it. If a device shows another one later, the tool stops: it was reset or replaced, or something else answers at its address. When you know why, run `remove`, then `add`.

## Undo everything

1. `python setup/reach.py remove <device>` for each device in `reach.py list`. Changes have to be on for this.
2. Delete the agent's account on your console, and switch SSH off where you turned it on for this.
3. Delete this folder. `uv`, the environments, the passwords, the key, the map and the logs are all inside it. If you had `uv` before, that one stays.
4. Claude Code keeps its conversations outside this folder, in `.claude/projects/` in your home folder. Delete the folder there that is named after this one's path. The control screen's last lights are in `.claude/plugins/store/`, also in your home folder.

## When something goes wrong

| What you see | What to do |
|---|---|
| "No UniFi console showed itself" | Check the address in a browser. Is this computer on the same network? |
| the console refused the sign-in | It must be a local account without two-step sign-in. Type it again: `python setup/connectors.py configure unifi-network` |
| a connector says that its sign-in was rejected and that it stopped trying | Run `python setup/connectors.py configure <name>`. A new password also clears the lock. If the old one was right, run `python connectors/common/launch.py <name> --clear-lockout`. Then start a new session |
| "not enabled: needs ..." in the table | Run the `configure` line that stands next to it, in your own terminal |
| "no answer this time" next to a connector | Read the reason behind it, then run the check again. Each start of a UniFi connector signs in, so the check never starts one twice by itself |
| "sign-in failed on ..." in the table | Correct the password with `python setup/connectors.py configure <name>`, or run `test <name>` again if only the device was away |
| "its environment is missing" | Did you move the folder? Run `python setup/connectors.py activate <name>` again |
| "is still in use" | Close Claude Code and run the line again |
| `/control` isn't there | Did you open this folder itself, the one with `README.md` directly in it, and say yes to trusting it? In a terminal, `claude --version` has to show 2.1.299 or newer; `claude update` brings it. Then start a new session |
| a tool isn't there in the session | Start a new session, and approve the connector when Claude Code asks |

## Options for tests and for the agent

- `--check` shows what is set, by name only, never a value.
- `--yes` tells the program that you agreed to installing software or to a sign-in test, or, with `--changes on`, to changes. The agent adds it only after you said yes in the chat.
- `--answers <file>` takes the answers from a file. `setup/example-answers.json` shows the form, with made-up values.
- `--dry-run` writes the files, installs nothing and signs in nowhere. The table at the end of `setup.py` still checks whether the address answers. It is for tests in a copy of the folder, and refuses to run where real settings are.

Without a keyboard, which is how the agent runs them, the programs never wait for an answer. They do what needs no secret, say what is missing, and print the line for you. Exit codes: 0 done, 1 failed, 2 wrong usage, 3 waiting for a person; `reach.py` adds 4, the device's fingerprint changed, and 124, out of time.

`.env.example` and `.mcp.json.example` show what the programs write. You don't have to copy them. After you add a connector to `connectors/archive/`, `python setup/make_examples.py` renews them.
