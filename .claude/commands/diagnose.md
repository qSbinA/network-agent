---
description: Investigate a network problem and find the root cause
argument-hint: <describe the problem>
---

Find out what is behind this: **$ARGUMENTS**

Find the root cause from live evidence, with whatever paths the symptom touches
(`ENVIRONMENT.md`). This command only looks. `network/known-issues.md` may already have the
answer. Hand a deep, many-step dig to the `network-diagnostician` subagent.

Hold the bar in `.claude/rules/evidence.md`. Explain the cause and the evidence, with a healthy
control, then recommend fixes, least risky first. When the user then wants one, make it as
`/create` does. Write a cause that will come back into `network/known-issues.md`.
