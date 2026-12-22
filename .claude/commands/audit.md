---
description: Security audit of the firewall and the separation between networks, with a score
---

Audit how well this network is protected. Read only: propose fixes, don't make them here.

1. Gather, with the UniFi Network connector: firewall policies, zones and groups, networks and
   VLANs, port forwards, VPN servers, Wi-Fi security, and the device map with firmware.
2. Look at: whether IoT, guest and camera networks are kept apart from the main and management
   ones; what is open from the internet, and whether anything there is a management page; outbound
   limits where they matter; rules that are redundant, in conflict, too wide or switched off;
   devices that are offline or behind on firmware; devices still on a factory sign-in.
3. Score from 0 to 100 across Separation, Exposure, Rule hygiene and Upkeep, and say what cost
   the points.
4. List the findings, critical ones first. For each: what it means in plain words, and the exact
   fix.
5. Put the date and the score in `network/changelog/<YYYY-MM>.md`, so the trend shows, and open
   security debts in `network/security-debt.md`.

To have a finding fixed, the user says so, or runs `/create`. `/optimize` covers more than security.
