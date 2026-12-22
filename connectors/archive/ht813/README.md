# Grandstream HT813

**Device:** the HT813 telephone adapter, with one port for a phone (FXS) and one for a telephone line (FXO). Written against firmware 1.0.13. Other HT models have other pages and weren't tried.

It has no official API, so this connector uses its web pages.

**You need:** the adapter's address and the user name and password of its web page.

**Reads:** model, firmware, uptime, the state of both ports, and every setting on the four pages. It saves all settings to `network/snapshots/ht813/`.

**Changes:** any setting except the web passwords, and it can restart the adapter. Each change is previewed with a one-time token first, and all settings are saved before a setting is changed. Factory reset and configuration upload aren't possible here.

**Risky:**

- The adapter takes a whole page of settings at once. The connector compares every value afterwards and reports what changed without being asked.
- A restart drops a call in progress and takes the phone line down for about a minute.

**Good to know:**

- Settings have numbers such as `P747`. Find them by their label with `ht813_find_setting`; never guess.
- For some minutes after a restart the sign-in page gives an empty token. That is normal. Don't restart it again.
- When calls fail, ask the phone company's side first: the line, the subscription, caller ID.
- The adapter can answer the telephone line by itself, so an "answered" call doesn't prove that anybody picked up. Busy tones come as sound on an "answered" call.
- After one rejected password this connector stops trying, also when no clear answer comes. Correct the password with `configure`, then clear the lock with `python connectors/common/launch.py ht813 --clear-lockout`.
