---
description: Check that the agent itself is wired up (paths, connectors, hooks, knowledge base)
---

Look at your own wiring. Read only. Report a short list, each line good, worth a look or broken,
and end with the single most useful next step.

1. **Paths and connectors:** `python scripts/startup_check.py --deep` starts every connector and
   counts its tools. For one that doesn't start, `python connectors/smoketest.py --active <name>`
   shows the error.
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
