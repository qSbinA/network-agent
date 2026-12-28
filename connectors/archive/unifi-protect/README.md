# UniFi Protect

> **Hardly tried yet.** On one real console with Protect it signed in and read. No change was tried on one. Run the self-test first, and [tell us](https://github.com/qSbinA/network-agent/issues) how it went.

**Device:** a UniFi console or recorder with the Protect application, and through it cameras, sensors, lights, chimes and alarms.

This is an install recipe, not our code. The server is [unifi-mcp](https://github.com/sirkirby/unifi-mcp) by sirkirby and contributors, under the MIT license. Setup installs `unifi-protect-mcp` 0.22.1, which needs Python 3.13; `uv` fetches that by itself.

**You need:** the console's address, and a local account that may use Protect. Some settings, sharper snapshots and alarm webhooks also need an API key.

**Reads:** cameras and their state, snapshots, events, recordings, sensors, lights, known faces and plates, alarms.

**Changes:** camera, light, chime and sensor settings, recording on or off, moving PTZ cameras, live views, alarm rules, arming and disarming. Every change is previewed first and then applied with `confirm=true`.

**Risky:**

- Switching off recording, deleting a recording, disarming an alarm or restarting a camera leaves a gap that can't be filled later.
- Snapshots, faces and plates show real people. They stay on your computer, but whatever the agent looks at is also read by Claude.

**Good to know:** `protect_tool_index` finds a tool and says which of three runs it: `protect_read`, `protect_change` or `protect_disrupt`. It signs in as soon as it starts. The alarm's state can't be read while the console's global alarm manager is on: [what it can't show](../../../RECIPES.md#what-the-unifi-connectors-cant-show).
- Where an option is, and whether it shows only after a step: `find_option` of the companion [unifi-options](../unifi-options/README.md), which is switched on beside it.
