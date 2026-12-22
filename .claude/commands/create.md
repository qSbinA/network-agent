---
description: Build or change network config (VLAN, Wi-Fi, firewall rule, port forward and so on)
argument-hint: <what to create or change>
---

Create or change: **$ARGUMENTS**

If changes are off (the startup table shows it), work out the change, show it, and say how to
switch changes on. Otherwise carry it through in one go:

1. Match the names and addresses already in use: the live networks first, then
   `network/ip-plan.md` and `.claude/rules/conventions.md`. Look for conflicts in the live state.
2. Say the short before and after, and what could break.
3. Take a `/snapshot` when it touches the firewall, routing, the internet side, a network, Wi-Fi
   or DNS.
4. Apply it. The connector's preview is yours to check and confirm (`.claude/rules/safety.md`).
5. Read the live state again to prove it took.
6. Record it in `network/changelog/<YYYY-MM>.md` and in the `network/` files it touches.

One change at a time. If the request takes several, say the order and work through it, with the
one that could cut the connection last.

Common requests are in `RECIPES.md`.
