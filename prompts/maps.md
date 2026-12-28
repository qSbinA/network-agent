# Maps

Read `prompts/README.md` first.

**Goal.** For every connector that is on, a map of where each option of that device is, built from
this person's own devices, so that later the agent looks it up and doesn't guess. No map comes with
the project. They are kept in `local/maps/`, with the person's own files.

## The steps
1. `python setup/connectors.py renew`. It signs in nowhere. It brings the connectors that are on up
   to date and switches on a companion where one is needed. A connector whose tools this session
   doesn't have yet, `find_option` and `refresh_map` among them, needs a new session first: ask for
   it, leave `next` at `/maps`, and go on there.
2. Call `refresh_map` on each connector that is on; a companion once for each system it serves. It
   only reads. Note for each: how many options, which version, and anything it says it could not read,
   with the reason. A refused password isn't tried again.
3. Check each map with one `find_option` for something the device really has.
4. **Devices no connector fits** (`network/next-actions.md`): offer each one a connector of its own
   through `/new-connector`, the most useful first. One offer each; "no" and "later" are answers.
   A connector built that way has `find_option` and `refresh_map` too.

## The rules of a map, now and later
- `find_option` before you look for a setting, and always before you say something can't be done.
- `unknown` is not "doesn't exist". Look on where it says: the connector's tools, the device's API,
  its web page in the browser, the maker's documentation. Say something is not there only with proof:
  the live places looked at, on this version, and the setup steps that could reveal it.
- Options show up step by step (`appears_after`). Look again after each step, then plan the next one
  from what is there now.
- Found something the map lacks: `refresh_map(found=...)`. A version changed, or a call failed
  because something moved: `refresh_map(why=...)`.
- An option with a route and no tool, needed a second time: give the connector the tool with
  `python scripts/add_tool.py <connector> <tool file> <test file>`. It keeps the tool with the
  person's own files, and removes it again when its test fails.

## Complete means
Every connector that is on has a map in `local/maps/`, or a line saying why not and what would help.
`python connectors/common/option_map.py list` shows them.

## End with
1. One line per connector: options in its map, and what is missing.
2. The offers from step 4 and what the person said.
3. `local/first-run.json` updated: `maps` in `done`, `next` being `/reach`.
4. `Type /reach`, after a new session if a connector or a tool was added in this one.
