# Home server

**Device:** a Linux machine you can reach over SSH: a mini PC, Raspberry Pi, NVIDIA Jetson, old laptop or NAS. Docker is optional.

**You need:** its address, a user name and that user's password. The same password is used for `sudo`. A server that accepts only SSH keys doesn't work with this connector; use the agent's own SSH link instead (`/reach`).

**Reads:** health, containers and their logs, the system journal, services, files, compose projects, processes.

**Where a setting is:** `find_option` takes plain words and says where the setting is and the fastest way there, from a map kept in `local/maps/`. `refresh_map` makes it by reading the server: services, SSH and system settings, Docker compose projects, and, when they run there, Pi-hole, Asterisk and Homebridge. It keeps names and descriptions, not values. It needs `python3` on the server. An option that the agent hasn't seen is `unknown`, never `absent`.

**Changes:** starts, stops and restarts containers, writes files, runs any command (with `sudo` if asked), restarts the server. Each change is previewed with a one-time token first.

**Optional parts**, each switched on by a setting:

| Setting | What it adds |
|---|---|
| `HOME_SERVER_SERVICES` | Checks your web pages, for example `Dashboard=http://127.0.0.1:8123/` |
| `HOME_SERVER_DNS` | Checks that the server answers DNS |
| `HOME_SERVER_CONTAINER_IMPACT` | Says in a preview what stops, for example `dns=names stop resolving for everyone` |
| `HOME_SERVER_DOCS_DIR` | Reads the notes you keep on the server |
| `HOME_SERVER_ASTERISK_CONTAINER`, `HOME_SERVER_PHONE_TRUNKS` | Tools for an Asterisk phone system: status, commands, a test call |
| `HOME_SERVER_PHONE_TONE_HZ` | The busy and ringing tones of your country, so that a test call is judged correctly |
| `HOME_SERVER_EMERGENCY_NUMBERS` | Every emergency number of your country, so that none is called. Fill this in when you use the phone tools |
| `HOME_SERVER_SHORT_NUMBERS` | Short inside numbers that may be called, for example `101, 102` |

**Risky:**

- Other devices may depend on it. Stop the DNS container and names stop working for the whole network; stop Asterisk and the phones go quiet.
- `server_run` runs whatever it is given. With changes switched on, that includes commands that can wipe the server; the preview warns about those.
- `server_write_file` replaces a file and keeps no copy. For a long file the preview shows the start of the changes and says how many lines it left out.
- `server_read_file` masks values under names such as `password`, `secret` or `token`. A password under another name comes through, and then it is in the chat.
- `server_place_test_call` rings a real phone and may cost money. Recording a call isn't allowed everywhere; `record=false` leaves it out.
- **Emergency numbers.** They differ per country, so a call is refused to 112, 911, 999, 000, the numbers you list, and every number under seven digits that you didn't allow. Prefixes and codes such as `*31#` don't get around that. **The check can't be complete:** a dial plan can turn an ordinary number or a name into an emergency call, and `server_run` or a file can place a call that it doesn't see.

**Good to know:**

- The first connection stores the server's host key in `local/known_hosts`. If the key changes later, the connector stops before it sends the password. After a reinstall that is expected.
- Containers come back after a restart only if their restart policy says so.
- An "answered" test call doesn't prove that anybody picked up. Go by the recording.
- After one rejected password this connector stops trying, also when the server breaks off after it. If only `sudo` refuses, everything without `sudo` goes on working. Correct the password with `configure`, then clear the lock with `python connectors/common/launch.py home-server --clear-lockout`.
- Of the Asterisk commands, only those whose second word is `show` or `list` run as a read. All others are changes.
