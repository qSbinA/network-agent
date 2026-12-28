# Hikvision

**Device:** a Hikvision recorder (NVR, such as the DS-7600 series) and the cameras on it. A single camera answers some of the read tools, but the recorder tools need a recorder. Written against the DS-7600 series; other models may answer differently.

**You need:** the recorder's address, a user name and its password.

**Reads:** model and firmware, cameras and whether they are online, snapshots, disks, live events, the log of past events, stream addresses, and any other ISAPI page.

**Where a setting is:** `find_option` takes plain words and says the menu path and the fastest way there. `refresh_map` reads the recorder's own web program, its settings documents and one camera of each model, and keeps a map of them in `local/maps/`. The map holds names, not your values. An option that the agent hasn't seen is `unknown`, never `absent`.

**Changes:** moves PTZ cameras, points a channel at another camera address, turns plug-and-play adoption on or off, restarts the recorder. Each change is previewed with a one-time token first. It can't delete recordings or change passwords.

**Risky:**

- **Plug-and-play adoption with a wrong stored camera password.** The recorder keeps trying every camera it finds and locks their accounts, and cameras drop in and out. Check the stored password first.
- Setting a channel to `manual` with an address where no camera lives strands that channel until you change it back.
- A restart stops all recording for 2 to 5 minutes. A failing disk may not come back after it, so look at `storage_status` first.
- Too many wrong sign-ins lock the account for a while. After one rejected password this connector stops trying.

**Good to know:**

- Cameras on the recorder's own PoE ports sit on a private network behind it. They are no clients of your router.
- The recorder can answer 200 and ignore a change to a channel, so the connector reads it again and says what it found.
- On a `manual` channel, `netUnreachable` is only a failed ping. It doesn't prove that the camera is gone.
- Many recorders read log times as their own local time. If the recorder's clock differs from this computer's, set the offset.
- A camera that drops out: `nvr_camera_probe` before and after a drop shows whether it restarted (power or cable) or only lost its session. It signs in to the camera with the recorder's user name and password; a camera with other ones refuses that once and isn't tried again, and the recorder's own tools go on working.
