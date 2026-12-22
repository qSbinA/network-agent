---
description: Save the current network config, to roll back to later
argument-hint: (optional label)
---

Save a point to go back to.

1. Read the current firewall policies, zones, address and port groups, networks and VLANs, Wi-Fi
   networks, port forwards and routes with the UniFi Network connector.
2. Write them to `network/snapshots/unifi-network/<UTC-timestamp><-label>.json`. Mask Wi-Fi
   passwords and other secrets in the file as `"***"`, and say in the file that they were masked:
   a rollback leaves those fields as they are.
3. For another system in play, use its connector's own backup tool.
4. Note the file name in `network/changelog/<YYYY-MM>.md`.
5. Report the path and, in one line, what it holds.

`/rollback` restores from it.

Label (optional): $ARGUMENTS
