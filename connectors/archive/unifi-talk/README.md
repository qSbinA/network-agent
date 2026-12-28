# UniFi Talk

**Device:** a UniFi console with the Talk application, and through it the UniFi phones.

Talk has no official API. This connector uses the same internal one as the Talk web page, read from Talk 5.2.5. Another version may differ; the self-test says so when it does.

**You need:** the console's address, and a local account that may use Talk, without multi-factor sign-in.

**Reads:** phones, users, numbers, groups, queues, the switchboard, contacts, the call log and call quality, voicemail, recordings, text messages, settings, SIP gateways and the emergency address.

**Changes:** all of the above. Each change is previewed with a one-time token first. The Talk settings and the item being changed are saved to `network/snapshots/unifi-talk/` before a larger change.

**Risky:**

- A wrong SIP gateway stops every call, to emergency services too.
- A wrong emergency address sends help to the wrong place.
- `talk_send_sms` writes to a real person, in your name.
- Wiping Talk, releasing or buying a number, billing and transferring ownership can't be undone. They are possible only while changes are switched on, and the preview warns.

**Good to know:**

- When calls fail, ask the phone company's side first: the subscription, the number, caller ID. The settings here are often right.
- An "answered" call in the log doesn't prove that people heard each other.
- A gateway's id is a whole number, not text.

## Where an option is

`find_option` says where a setting of Talk is, the fastest way to it, and whether it shows only after a step. `refresh_map` reads it again. The map is built from your own console on the first question and stays in `local/maps/`.
