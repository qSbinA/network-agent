# Mac

**Device:** a Mac you can reach over SSH: turn on Remote Login in System Settings, General, Sharing.

**You need:** the Mac's address, your short user name on it and its password.

**Reads:** macOS version, load, memory, disk, sleep settings, containers, Homebrew services, launchd jobs, listening ports, sharing services, logs and text files. Files with keys or passwords are refused, and secrets inside other files are masked.

**Where a setting is:** `find_option` takes plain words and says where the setting is and the fastest way there. `refresh_map` reads the Mac: the search words of System Settings, the commands that change macOS settings, launchd and Homebrew, and Docker and mosquitto when they are installed. It keeps names, not values, in `local/maps/`. It needs Python on the Mac (`xcode-select --install`). An option that the agent hasn't seen is `unknown`, never `absent`.

**Changes:** runs commands, with sudo if asked. Each one is previewed with a one-time token first, and only when you allowed changes in setup. A short list of commands that only read runs at once.

**Risky:**

- **A command can do anything.** Read the preview. Commands that could erase the disk, shut the Mac down, change accounts or close the way in need the second switch that setup sets together with the first, and their preview starts with a warning.
- A wrong password, for SSH or for sudo, is tried once.
- The first connection records the Mac's host key in `local/known_hosts`. A changed key stops everything.

**Good to know:**

- The settings of System Settings are listed from the Mac's own search words. The pages themselves aren't opened, so a layer may be missing from a path.
- Changes made in System Settings need you at the screen, or Screen Sharing.
