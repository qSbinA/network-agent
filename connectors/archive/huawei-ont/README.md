# Huawei fibre modem

**Device:** a Huawei GPON fibre modem (ONT). Written against an OptiXstar HG8240N; other models with the same web page may work, but weren't tried.

It has no official API, so this connector uses its web page.

**You need:** the modem's address and the user name and password of its web page, often printed on its label. The modem may sit outside your normal network; your computer must be able to open its page.

**Reads:** model, optical signal, internet connections, and every setting with its value; passwords and keys show as "(secret)". The list of settings comes from your own modem. It saves the full configuration to `network/snapshots/huawei-ont/`; that file holds the modem's accounts, so keep it private.

**Where a setting is:** `find_option` takes plain words and says the menu path and the fastest way there, from a map kept in `local/maps/`. `refresh_map` makes that map: it signs in once, reads the web menu's pages and the configuration file, and keeps names and menu paths, not values. A search by itself never signs in. An option that the agent hasn't seen is `unknown`, never `absent`.

**Changes:** it can restart the modem. For a setting it shows the exact request, and with changes switched on it can send it. The modem it was written for ignores such a request from outside its own page, so make the change on the web page. Settings of the internet connection, fibre, remote access, web accounts and factory reset are refused by their names. That list was made for the HG8240N; another model can name them differently, so read a preview with care there.

**Risky:**

- **Three wrong sign-ins lock the account.** After one rejected password this connector stops trying, also when the modem's answer can't be read. Then correct the password with `configure`, and clear the lock with `python connectors/common/launch.py huawei-ont --clear-lockout`. Never guess.
- A restart cuts the internet, and a phone line through the modem, for 1 to 3 minutes. The agent needs the internet too, so it is gone as well.

**Good to know:**

- A 200 answer proves nothing here. Read the value again.
- Your provider may manage the modem from its side and undo your changes.
