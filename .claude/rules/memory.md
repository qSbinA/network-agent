# Keeping the memory clean

For the knowledge base in `network/`, your own memory, and each subagent's memory.

- **One coherent store.** Update an existing file or section before you make a new one.
- **Only what lasts and isn't obvious:** device quirks, causes that come back, chosen names and
  ranges, why something is the way it is. Not what the live system can tell you on demand.
- **Keep it true.** When something changes, fix or delete the old line in the same session. Don't
  add a note that contradicts it.
- **`network/changelog/` only grows.** Never rewrite history there.
- **Mark what you aren't sure of** with `<!-- verify -->`, and don't guess what a device is.
- **No secrets, ever.** Say where one lives, not what it is.
- **Keep files short.** Only about the first 200 lines of a memory file are loaded. When one grows
  past that, summarize and prune.

Each time you touch a file, take a moment to merge duplicates and drop what no longer applies. A
small accurate memory beats a large stale one.
