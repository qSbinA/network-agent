# The knowledge base: what is where

Read this first. One line per file: what it holds, who writes it, and when it was last checked.
Files for systems this place doesn't have can be deleted, line included; add one for a system that
is missing.

## The map
| File | What | Written by | Last checked |
|---|---|---|---|
| `topology.md` | Internet, networks, Wi-Fi, how devices connect, what depends on what | `/first-scan` | not yet |
| `inventory.md` | Every device: what it is, its address, how the agent reaches it | `/first-scan`, `/reach` | not yet |
| `ip-plan.md` | The addressing plan and the reasons behind it | `/first-scan` and you | not yet |

## Systems
| File | What | Written by | Last checked |
|---|---|---|---|
| `modem.md` | The modem or fibre box and the line behind it | agent | not yet |
| `home-server.md` | A home server: its services, and who needs them | agent | not yet |
| `cameras.md` | Recorder and cameras | agent | not yet |
| `access.md` | Doors, readers and who may open what | agent | not yet |
| `doorbell.md` | The doorbell: what it rings and where | agent | not yet |
| `talk.md` | UniFi Talk: phones, numbers, call routing | agent | not yet |
| `ht813.md` | The adapter that joins a landline to the network | agent | not yet |
| `phone-chain.md` | The whole path of a phone call, link by link | agent | not yet |
| `matter.md` | Smart home: hubs, Matter, Thread and what they need from the network | agent | not yet |

## Open threads
| File | What | Written by |
|---|---|---|
| `known-issues.md` | Problems that are open or being watched, and fixes that worked | agent |
| `known-issues-archive.md` | The solved ones | agent |
| `pending-verifications.md` | Believed done, not proven yet | agent |
| `next-actions.md` | What needs hands, parts or a phone call | agent and you |
| `security-debt.md` | Known weak spots, each with an owner | agent and you |
| `state/mission.md` | A long job that runs over several sessions | agent |

## History
| File | What | Written by |
|---|---|---|
| `changelog.md` | How the changelog works | - |
| `changelog/<YYYY-MM>.md` | Every change: before, after, how to undo it | agent |
| `snapshots/` | Saved configurations to go back to | `/snapshot`, connectors |
