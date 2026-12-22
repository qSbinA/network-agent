---
name: solve
description: >
  Playbook for hard network and home-infrastructure problems with many steps: a symptom with
  no obvious cause ("the wifi upstairs is terrible", "calls sound robotic", "the cameras keep
  dropping"), or a build that spans several systems. Use it when a problem needs real
  investigation; skip it for lookups and small, obvious fixes.
---

# Solving a hard problem

The user states the problem; you choose the method. Use whatever mix of reading, live probes,
subagents and workflows it deserves. This is what tends to work, not a fixed sequence.

**Frame it.** Put the problem in one line, and decide what "solved" will look like as something you
can observe. For a symptom that comes and goes that is a rate over a time you choose (so many good
calls in a row, fewer than so many drops in a day), not one clean test.

**Ground it.** `network/INDEX.md`, the files for the systems involved, `known-issues.md` (it may be
known already), `pending-verifications.md`, and what depends on what in `inventory.md` and
`topology.md`. Then look at the live state, because notes go stale.

**Go wide when the problem is wide.** The saved workflow
`Workflow({name: "investigate", args: {problem, context, acceptance}})` looks through several lenses
at once and has every finding attacked. The `network-diagnostician` subagent suits one deep thread.
If a round turns up nothing, change the method (a new instrument, a control, a capture), not only
the effort.

**Hold the evidence bar** (`.claude/rules/evidence.md`): a negative finding needs a detector that
was provably looking, a diagnosis names a healthy control, and anything that comes from a provider
starts at the provider.

**Fix and prove.** Changes follow `.claude/rules/safety.md`. Then run the test for "solved" that you
defined. If it fails, say so plainly, write down the dead end and go on.

## Tests that need a person
Arm every instrument first: note the log positions, start the captures. Then give exactly one
instruction, such as "Call the house number now, let it ring for 20 seconds, then say done." On
their "done", read that window.

- A test that others will notice (a doorbell, a call, a siren) disturbs real people. Say so
  first, and look for a passive proof, such as the log of the last real ring.
- Sound quality and "does it connect" are different questions and need different instruments. A
  statistic covers only its own stretch of the path, so it can read clean while the fault sits in
  the next one. Listen to, or analyse, a recording from beyond that point, and mind the direction:
  an outgoing test says nothing about incoming calls.

## Closing out
A changelog entry for everything applied, `known-issues.md` up to date, what is believed but not
proven in `pending-verifications.md`, and a lasting lesson in memory. Tell the user: before and
after, what to check, how to undo it.
