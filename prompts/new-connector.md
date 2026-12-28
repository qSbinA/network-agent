# New connector

Read `prompts/README.md` first.

**Goal.** Tools for a device that no connector in `connectors/archive/` or `connectors/mine/` fits. If the person named
none, take the first one listed for `/new-connector` in `network/next-actions.md`. Start from the
connection table and what `network/` says about the device; if it isn't there, find it first. If it
is noted there as built and waiting for its first real read, go straight to that read, at the end of
"Then".

**Complete means** a folder `connectors/mine/<name>/` (your own connectors live there, where an
update leaves them alone) with both `find_option` and `refresh_map`, that passes `python connectors/validate.py`
and `python connectors/smoketest.py <name>`, is switched on, and has read something true from the
real device. Until then, say which part is unproven.

## First, is one needed?
- When running commands is enough, SSH does it: `python setup/reach.py add <device>`.
- Look for a maintained MCP server, first from the device's maker. Read its code before use: who
  publishes it, its license, what it sends and where, how it signs in, what it can change. If its
  changes can't be switched off, it doesn't qualify. Ask the person before installing it. Pin the
  exact version and wrap it as a connector folder, as the UniFi ones are.

## Otherwise, build one
Fill in the brief and start a separate session with it. If you can't, use a sub-agent, and failing
that, do it here. The builder works only inside that connector's folder.

> Build a connector for **<maker, model, firmware>** at **<address>**, in
> `connectors/mine/<name>/`. Work only in that folder, and write 192.0.2.x there, never the real
> address.
> **It should** read <...> and change <... or nothing>. **Known so far:** <ports, API or web pages,
> documentation, kind of sign-in, after how many wrong ones it locks>.
> Read `connectors/README.md` and the archived connector most like this one, and follow their shape.
> - **Server:** small. Read tools first. Then the change tools, each with a preview of before and
>   after that the agent checks and confirms itself, and a fresh read as proof.
> - **The map:** `option_map.attach(mcp, "<name>")` before `mcp.run()`, and a `map_source.py` that reads
>   from the device where each option is (`connectors/common/option_map.py` says how; `connectors/archive/ht813/`
>   is an example). It answers `unknown`, never "not there", and marks what appears only after a step.
> - **`connector.json`:** every key; packages pinned; `switches` that keep each change tool off until
>   changes are on, or an empty list where nothing can be changed; `lockout` true unless the maker says it can't lock.
> - **`README.md`** (what it reads, changes and risks) and **`selftest.py`** (signs in once, reads,
>   changes nothing; `--offline` needs no device).
> - **Password:** `config` names it, such as `<DEVICE>_PASSWORD`, with `"secret": true`. The person
>   types it once through `python setup/connectors.py configure <name>`, and
>   `connectors/common/launch.py` hands it to the server. Never ask for it, look for it or print it.
>   A refused one is never sent twice.
> - Work from the documentation, pages that open without a sign-in, and a stand-in for the device,
>   kept in the folder. On the real device only read, and don't sign in.
>
> **Done when** `validate.py` and `smoketest.py <name>` pass, and the stand-in shows that a wrong
> password is sent once and that nothing is changed with changes off. Report what the real device has not confirmed.

## Then
Read the code yourself. `python setup/connectors.py activate <name> --set <KEY>=<address>`, and the
`configure` line for the person. Its tools need a new session, so note in `network/next-actions.md`
that it is built and waits for its first real read, and have them type `/new-connector <name>` there.

In that session, do one real read with each read tool, and let the person compare a value with the
device itself. Fix what differs, in `connectors/mine/<name>/`, and activate again. Then call `refresh_map`. Update the device's Reach
in `network/inventory.md` and clear its line in `next-actions.md`.

## Two examples
- **A printer with a web page.** `PRINTER_HOST`, and `PRINTER_PASSWORD` as the secret. The server
  signs in to the page with it and reads toner, page count and errors. One change tool: the sleep
  timer.
- **A small computer with SSH.** `python setup/reach.py add box` is usually all. When the same
  commands keep coming back, a connector with `BOX_HOST`, `BOX_USERNAME` and `BOX_PASSWORD` turns
  them into tools of its own.

## The safety line
Code from elsewhere runs with this person's rights, so what you haven't read isn't installed. No
password is guessed, and no change tool is tried on the real device just to see if it works.
