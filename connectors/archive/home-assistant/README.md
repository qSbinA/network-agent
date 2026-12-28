# Home Assistant

**Device:** Home Assistant (OS, Container or Core), reached over its own API.

**You need:** its address and a long-lived access token: in Home Assistant, open your profile, then Security, then Long-lived access tokens, then Create token.

**Reads:** version and failing integrations, entities, devices, areas, integrations, dashboards, people, users, services, open repairs, logs, any read command of its API, and the fields of a settings form (opened and cancelled, never saved).

**Where a setting is:** `find_option` takes plain words and says the menu path and the fastest way there. `refresh_map` reads the settings pages, the forms of integrations and helpers, and the services, and keeps a map of them in `local/maps/`. It holds names, not values. An option that the agent hasn't seen is `unknown`, never `absent`.

**Changes:** calls services (lights, locks, heating) and sends other API commands. Each change is previewed with a one-time token first, and only when you allowed changes in setup. Users, tokens, deleting backups, restores and the supervisor are refused.

**Risky:**

- **A service switches real things.** Read the entity in the preview.
- The token has all the rights of the user who made it. It is stored in `local/secrets/`, for your user only.
- A refused token is not sent again, because Home Assistant can ban an address after wrong sign-ins.
- Over plain http, the token crosses your network unencrypted. Use https if Home Assistant offers it.

**Good to know:**

- Opening a settings form is how the fields are read. It is cancelled at once, but an unusual integration could react to the opening itself.
