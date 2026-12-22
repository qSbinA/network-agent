---
description: Full health check of the network, with a short report
argument-hint: (optional focus, e.g. "wifi" or "internet")
---

Check the health of the whole network. Read only: this command changes nothing.

1. From the UniFi Network connector: system information, internet and network health, every
   device (state, firmware, load, memory, uplink) and active alarms. One batch call if you can.
2. From every other path that works in the startup table: one cheap read each.
3. Report in this order: **internet, wired, Wi-Fi, remote access, everything else.** Flag what is
   down, degraded, overloaded, out of support or waiting for a firmware update, and name the
   alarms with their severity.
4. Compare with `network/known-issues.md`: say when something flagged is an old acquaintance.
5. Say which systems you could not see, and why.
6. End with one verdict (healthy, needs attention, critical) and the one to three things most
   worth doing.

Focus (optional): $ARGUMENTS
