# Changelog

Every change that was applied, in one file per month: `changelog/<YYYY-MM>.md`, newest on top.
Entries go there, not here, and are never rewritten. The hooks keep their own raw log in
`local/logs/mutations.jsonl`: that one proves that something changed, these files say what and why.

The form of an entry:

```
## YYYY-MM-DD HH:MM: <what changed>
- Why:
- Before:
- After:
- How: <connector and tool, or device and command>
- Checked by: <what was read afterwards>
- Undo: <the exact step or values, or the snapshot file>
```
