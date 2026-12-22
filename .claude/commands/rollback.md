---
description: Put network config back from a snapshot (undo a change)
argument-hint: (optional snapshot file; omit it for the latest)
---

Go back to a saved snapshot: **$ARGUMENTS** (or the latest). This changes the network, so treat
it with the care of any other change (`.claude/rules/safety.md`).

1. Find the snapshot in `network/snapshots/unifi-network/`. "Undo the last change" means the
   newest one from before that change; the changelog says which. If several could be meant and it
   makes a difference, let the user pick.
2. Compare it with the live config, and say in plain words what will change to get back, object by
   object. Point out anything that touches the internet side, the gateway or management.
3. Take a fresh `/snapshot`, so the rollback itself can be undone.
4. Apply the differences one at a time, and read the live state again after each. The connector's
   previews are yours to check and confirm. Fields the snapshot masked stay as they are.
5. Record it in `network/changelog/<YYYY-MM>.md`: what was reverted, to which snapshot and why.

If something can't be put back cleanly (a deleted object that others depended on), stop there,
explain it and propose the safest way by hand.
