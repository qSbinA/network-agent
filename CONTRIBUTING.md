# Contributing

[Front page](README.md) · [All documents](docs/README.md)

Thank you for wanting to help. You don't have to write code: telling us that a connector works on your device, or that a sentence confused you, is a real contribution.

## Before you send anything

**Never paste passwords, keys, public addresses, device names, serial numbers or anything else that describes your own network.** Issues and pull requests are public, and they stay in the history. Use made-up values: addresses such as 192.0.2.10, hardware (MAC) addresses that start with 00:00:5E:00:53, and names such as `garage-switch`.

A security problem goes to the [private report](SECURITY.md#reporting-a-problem), not to an issue.

## Ways to help

- **Try it on macOS or Linux**, or on a device nobody has tried, and [open an issue](https://github.com/qSbinA/network-agent/issues/new/choose) that says what worked and what didn't. `huawei-ont` and the six connectors named under [Known limitations](README.md#known-limitations) need this most.
- **Report a bug** or **suggest an idea** with the same link.
- **Fix something** with a pull request. For anything big, open an issue first, so nobody does the work twice.

## Adding a connector

A connector lets the agent talk to one kind of device. The easy way is to open this folder in Claude Code and type `/new-connector`. To do it by hand:

1. Look for a maintained MCP server for the device first. If there is one, write a recipe that installs a fixed version of it, and credit its author.
2. Copy the folder in `connectors/archive/` that is most like yours, and give it a new name. It needs `connector.json`, `README.md`, `selftest.py`, and `server.py` if you write the server yourself.
3. Follow the rules in [connectors/README.md](connectors/README.md). The short version: reading comes first; every change goes through a preview and a switch that is off by default; a refused password is never tried twice; no password in the code or the output; a change counts as done only after it was read back.
4. In the README, say which device and firmware you tried it on, what it can change and what is risky.
5. Check it. The third line adds it to the example files:

   ```
   python connectors/validate.py
   python connectors/smoketest.py <name>
   python setup/make_examples.py
   ```

## Before you open a pull request

These run by themselves on Windows, macOS and Linux when you open one. You can run them first:

```
python -m compileall -q .
python connectors/validate.py
python setup/make_examples.py --check
python scripts/startup_check.py
node --test .claude/skills/network-agent-screen/tests/screen.test.mjs .claude/skills/network-agent-screen/tests/tools.test.mjs
```

- The last line tests the control screen and needs [Node](https://nodejs.org), a current version. You only need it if you change the screen, or the words and options of a tool that the screen runs. Its [README](.claude/skills/network-agent-screen/README.md) has two more checks.
- The hooks, the startup check and the setup tools use only what comes with Python, so that a fresh download works at once. Please keep it that way.
- No drive letters, and no paths that exist only on your computer.
- Write for somebody who has never set up a network: plain words, short sentences.

## License

Network Agent is free to use, change, customise and share, never for sale. That is the MIT license with the Commons Clause, in [LICENSE](LICENSE). What you contribute is shared on the same terms.
