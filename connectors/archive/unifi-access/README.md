# UniFi Access

**Device:** a UniFi console with the Access application, and through it door hubs, readers, intercoms and visitors.

This is an install recipe, not our code. The server is [unifi-mcp](https://github.com/sirkirby/unifi-mcp) by sirkirby and contributors, under the MIT license. Setup installs the tested version, `unifi-access-mcp` 0.15.1, which needs Python 3.13; `uv` fetches that by itself.

**You need:** the console's address, and a local account that may use Access. An API key, made in Access itself, opens some more tools (port 12445).

**Reads:** doors, devices, policies, schedules, credentials, visitors and door events.

**Changes:** locks and unlocks doors, creates and removes visitors and credentials, changes policies and device settings, restarts a device. Every change is previewed first and then applied with `confirm=true`.

**Risky:**

- Unlocking a door opens the building, whoever is in front of it.
- A wrong policy or credential locks people out or lets them in. Read who has access before the change and again after it.
- Restarting a hub can leave its door without control for a moment.

**Good to know:**

- `access_tool_index` finds a tool and says which of three runs it: `access_read`, `access_change` or `access_disrupt`.
- It signs in as soon as it starts. It doesn't say whether a door is locked or open, and visitors need the API key: [what it can't show](../../../RECIPES.md#what-the-unifi-connectors-cant-show).
- Which paths exist differs per Access version. The self-test tries several.
- A press on the doorbell or intercom can ring every phone in the building. Look at the events instead of pressing it.
- Where an option is, and whether it shows only after a step: `find_option` of the companion [unifi-options](../unifi-options/README.md), which is switched on beside it.
