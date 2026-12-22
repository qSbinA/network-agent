---
description: Start here. Install what is missing, connect to your console, and get ready for the first scan
---

Someone has just opened this folder. Bring them to a finished setup and the start of `/first-scan`.
Assume they don't program: plain words, one step at a time, and say what they should see.

**Where are they?** This has to work before Python is installed, so look with the shell alone until
you know that Python runs. Then `python setup/setup.py --check` shows what is set, never the values.
- `local/first-run.json` has `setup` in `done` and the check shows nothing it needs as MISSING: say so
  and send them to the command in `next`. If the file says done and the check doesn't, the check is
  right about setup: have them run the line below, and leave the file alone.
- Otherwise carry on from what is there.

**What setup needs.** Check everything you can yourself, and say in a short list what is there and
what is missing:
- **Python 3.12 or newer.** Try `python`, `python3` and `py`. On Windows a `python` that only prints a
  message about the Microsoft Store isn't Python.
- **`uv`,** which builds the connectors' environments, a Python 3.13 and the packages for them, and a
  library for SSH. `setup.py` asks once about all of it, before the first download, and puts it inside
  this folder, so don't ask about it yourself.
- **A current Claude Code.** `setup.py` says when it is too old.
- **The address of their UniFi console,** or of the computer that runs UniFi Network. It is often this
  computer's default gateway; check that a UniFi page answers there.
- **A local admin account on it, made for the agent,** with a user name and a strong password of its
  own that they keep to themselves. Only they can create it, and `setup.py` shows how. A ui.com cloud
  account doesn't work, nor does an account with two-step sign-in.

Without a UniFi console, say it plainly: setup and the core connector are made for one.

**Installing Python** needs their yes. Then use the system's usual installer (on Windows `winget`), or
show them the maker's download page. A program that was just installed may stay invisible until Claude
Code is closed and opened again. If so, tell them to do that and to type `/setup` again.

**The one line.** Then have them run setup in their own terminal: a separate window, not this chat.
On Windows: press Start, type PowerShell, press Enter; a right click pastes. On a Mac: press Cmd and
Space, type Terminal, press Enter. Give the line ready to paste, with this folder's real path and the
Python name that worked:

    python "<this folder>/setup/setup.py"

Tell them what it asks, in this order:
- may it install what is missing;
- the console's address: say which, if you found it;
- Enter, once the local account is there: it shows how to make one, and waits;
- the account's user name, then its password, which doesn't show while they type;
- may it sign in once, as a test;
- may you make changes to the network. With yes, you make the changes they ask for without asking each
  time, and record how to undo each. With no, you only read and advise. The same line with
  `--changes on` or `off` behind it switches that later.

They can stop and run it again: finished parts are kept. If it asks for the
address again, it shows the one from before, and Enter keeps it.
Ask them to say done.

**Then check** with `python setup/setup.py --check` and `python scripts/startup_check.py`. If
something is missing, explain it in plain words and give the one line that fixes it. A refused
password isn't tried again until they have corrected it.

**End** when setup is complete: tell them to start a new session in this folder, approve the
connector when Claude Code asks, and type the command in `next`, which `setup.py` prints too: usually
`/first-scan`. Don't start the scan here, because the connector
has no tools until then.
