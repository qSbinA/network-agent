# Option maps for the UniFi recipes

**Device:** none of its own. It goes with [unifi-network](../unifi-network/README.md), [unifi-access](../unifi-access/README.md) and [unifi-protect](../unifi-protect/README.md), which are somebody else's servers and have no option map.

It gives the agent two tools:

- `find_option`: where a setting is, the fastest way to it, what has to be done first, and whether it is there now (`present`), only after a step (`appears_after`), not proved (`unknown`) or proved missing (`absent`).
- `refresh_map`: reads your console again and updates the map. It also takes one option that the agent found and the map lacks.

**Reads:** the settings pages that your console serves, the field names of its settings (never their values), its devices, and the list of tools of the installed packages. It signs in with the account of the recipe, once per console.

**Changes:** nothing on the console. The maps are files in `local/maps/`.

**Good to know:**

- No map ships with the project. The first question builds it, from your console.
- It only maps what is switched on.
- UniFi has no official list of options. A new version can move things: what was proved on another version is served as `unknown` until a refresh proves it again.
- A password that the console refuses is not tried again. All recipes that use the same sign-in are locked, so correct it once and clear each lock.
- After a project update asks for a newer package, `find_option` says which command renews it.
