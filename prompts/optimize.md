# Optimize

Read `prompts/README.md` first.

**Goal.** A network that is measurably better, with nothing broken that people rely on.

Start from the connection table, the map in `network/`, the known issues and the changelog. If
`network/state/mission.md` holds an answered optimize list with open steps, go on from there and
don't ask again. With an unanswered one, measure again what may have changed, then ask. A finished
list is history: keep it, learn from what was undone, and start a new dated section above it. If the
map is empty, `/first-scan` comes first.

## What to examine
Every pillar, with every path that works:
- **Internet:** speed against the plan, delay under load, loss, double NAT, IPv6, backup line.
- **Gateway and routing:** load, addresses, DHCP, routes.
- **Switching and VLANs:** port errors, slow links, loops, power over Ethernet, wrong networks.
- **Wi-Fi:** channels, width, power, roaming, weak clients, retries.
- **Firewall and security:** what is kept apart, what is open from outside, old encryption.
- **DNS:** who answers, how fast, what happens when it stops.
- **Remote access,** and who can use it.
- **Firmware and backups:** how old, and whether a backup exists that could be restored.
- **Each connected system:** cameras, doors, phones, servers, hubs, storage.

Base each finding on something you measured or read now, next to a healthy example of its kind.
"This is fine" is a finding too. Say what you couldn't see. A setting that only differs from the
usual advice isn't a fault: find out why it is so. Use the console's own speed test, and say first
that it fills the line for about a minute.

## One list, one question
Show the findings, then the proposed changes, ranked by benefit against risk. For each: what and
where, the evidence, the gain, what could break and for how long, and how to undo it. Mark plainly
every change that **can cut the connection**. Anything that needs a purchase or someone's hands goes
in a list of its own. Propose nothing from the never-list in `.claude/rules/safety.md`.

Then ask once: all, some or none? Change nothing before the answer; a backup is fine. A time they name
for an interruption is part of it.

## After the answer
Write the chosen changes and the answer into `network/state/mission.md` as a checklist, open
lines starting with `- [ ]`, and work through it without asking again:
- A snapshot or backup first.
- One change at a time, the riskiest last. Before one that can cut the connection, say how long it
  will drop and how to get back.
- After each: measure the same thing again, check that the internet, DNS and your own way in still
  work, and write the changelog entry.
- When a check fails, undo that change. One corrected try at the same thing is fine. After that, go on
  with what doesn't depend on it. If the way back fails, stop and tell the person.
- Close every line, or it counts as still to do: `- [x] done`, or `- [x] undone: why`. A declined
  change gets no box.
- A new idea waits for the final report.

## With changes off
Don't ask which to apply. Save the findings and the ranked list in `network/state/mission.md`, marked
as not answered yet. Say that switching changes on, a new session and `/optimize` carry on from there.

## End with
A table of every change made: what, where, before, after, how to undo it. The same goes into
`network/changelog/`. Then what got better, in numbers, what you left alone and why, and what waits
for hands or parts (`network/next-actions.md`). Update the map.
