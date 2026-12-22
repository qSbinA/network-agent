---
description: Check that the agent itself is wired up (paths, connectors, hooks, knowledge base); starts every connector once, which signs in to the UniFi console
---

Look at your own wiring. Read only. Report a short list, each line good, worth a look or broken,
and end with the single most useful next step.

1. **Paths and connectors:** `python scripts/startup_check.py --deep` starts every connector once and
   counts its tools. Starting a UniFi one signs in to the console, so it leaves out any whose last
   sign-in failed. One with "no answer this time" has the reason in its row;
   `python connectors/smoketest.py --active <name>` starts it with made-up settings and shows more.
2. **Live reads:** one cheap read through each connector that has tools in this session. Leave
   alone any that `network/health/lockout_state.json` shows as locked. A name with a slash, such as
   `home-server/sudo`, locks only that part.
3. **A connector that is on but has no tools here** was switched on during this session, or wasn't
   approved when Claude Code asked: a new session fixes it.
4. **Browser:** `list_connected_browsers`.
5. **SSH links:** `python setup/reach.py list`, then `test` each one that should work.
6. **Hooks:** the newest lines of `local/logs/mutations.jsonl` and `local/logs/hook_warnings.log`.
   The hooks only log and warn. No table at session start means that Python wasn't found.
7. **Knowledge base:** are `network/topology.md`, `inventory.md` and `ip-plan.md` still empty
   templates? Then suggest `/first-scan`. Name the open items in `network/security-debt.md`.

Say what is wrong and how to fix it; fixing is a separate request.
