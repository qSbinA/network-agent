# UniFi Protect

> **Not tried on a real console yet.** This recipe was started with made-up settings and it lists its tools; nobody has connected it to a console with Protect. Run the self-test first, and [tell us](https://github.com/qSbinA/network-agent/issues) how it went.

**Device:** a UniFi console or recorder with the Protect application, and through it cameras, sensors, lights, chimes and alarms.

This is an install recipe, not our code. The server is [unifi-mcp](https://github.com/sirkirby/unifi-mcp) by sirkirby and contributors, under the MIT license. Setup installs `unifi-protect-mcp` 0.22.1, which needs Python 3.13; `uv` fetches that by itself.

**You need:** the console's address, and a local account that may use Protect. Some settings, sharper snapshots and alarm webhooks also need an API key.

**Reads:** cameras and their state, snapshots, events, recordings, sensors, lights, known faces and plates, alarms.

**Changes:** camera, light, chime and sensor settings, recording on or off, moving PTZ cameras, live views, alarm rules, arming and disarming. Every change is previewed first and then applied with `confirm=true`.

**Risky:**

- Switching off recording, deleting a recording, disarming an alarm or restarting a camera leaves a gap that can't be filled later.
- Snapshots, faces and plates show real people. They stay on your computer, but whatever the agent looks at is also read by Claude.

**Good to know:** `protect_tool_index` finds a tool and says which of three runs it: `protect_read`, `protect_change` or `protect_disrupt`.
