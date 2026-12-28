"""How the option map of UniFi Protect is read: the tools of the installed package, the settings that every camera and
Protect itself report, the feature flags that decide which of them show, and Alarm Manager. Served by server.py. A menu
name that no live answer can prove is `unknown`."""
import re

import option_map
import unifi_api
import unifi_ui as ui
import upstream

SYSTEM = "unifi-protect"
API = "/proxy/protect/api/"
LOOK_NEXT = {
    "tools": "the live tool list: protect_tool_index(search=\"...\") of the MCP unifi-protect",
    "api": "the Protect API: " + API + "bootstrap holds every camera and the recorder; Alarm Manager is under /api/v2/alarms/protect",
    "web": "the web page in the browser: the console's address, or unifi.ui.com, > Protect > Settings, Protect > Devices > (camera) > Settings (gear) and Recording Manager",
    "docs": "the maker's documentation: https://help.ui.com (Protect)",
}
GEAR = ["Protect", "Devices", "(camera)", "Settings (gear)"]
RECORD = ["Protect", "Devices", "Recording Manager", "(camera)"]
SET = ["Protect", "Settings"]
DRIVE = "installing a drive for recordings in the console"
MODE = DRIVE + ", then choosing a recording mode other than Never"
ISP = GEAR + ["Advanced Settings", "Picture Preferences"]
SOUND = GEAR + ["Doorbell Tone"]
# Which of the installed package's tools writes a field: field -> (tool, what to pass)
WRITES = {
    "name": ("protect_update_camera_settings", "name"), "hdrMode": ("protect_update_camera_settings", "hdr_mode (needs an API key)"),
    "ispSettings.irLedMode": ("protect_update_camera_settings", "ir_led_mode"), "isMicEnabled": ("protect_update_camera_settings", "mic_enabled"),
    "micVolume": ("protect_update_camera_settings", "mic_volume (needs an API key)"), "ledSettings.isEnabled": ("protect_update_camera_settings", "status_light_on"),
    "speakerSettings.speakerVolume": ("protect_update_camera_settings", "speaker_volume"), "recordingSettings.enableMotionDetection": ("protect_update_camera_settings", "motion_detection"),
    "recordingSettings.mode": ("protect_toggle_recording", "enabled (only always or never)"),
}

# Settings of a camera: (field, name, words, path, feature flag or step it depends on)
CAMERA = [
    ("name", "Camera name", "rename label", GEAR, ""), ("hdrMode", "HDR mode of a camera", "high dynamic range backlight", GEAR, "hasHdr"),
    ("ispSettings.irLedMode", "Night vision: automatic, on or off", "infrared dark black white", GEAR + ["Night Vision"], "hasLedIr"), ("ispSettings.irLedLevel", "Strength of the infrared light", "ir led power night", GEAR + ["Night Vision"], "canAdjustIrLedLevel"),
    ("ispSettings.icrSensitivity", "When night vision switches on: sensitivity", "infrared dark threshold", GEAR + ["Night Vision", "Custom"], "hasIcrSensitivity"), ("ispSettings.icrSwitchMode", "Night vision with the infrared filter only, light off", "ir led filter", GEAR + ["Night Vision", "Custom"], "hasAutoICROnly"),
    ("ispSettings.isColorNightVisionEnabled", "Color night vision", "spotlight dark colour", GEAR + ["Night Vision"], "hasFlash"), ("ispSettings.isExternalIrEnabled", "External infrared light", "ir extender", GEAR + ["Night Vision"], "hasExternalIr"),
    ("ledSettings.isEnabled", "Status light of a camera", "led blue off", GEAR + ["Status Light"], "hasLedStatus"), ("ledSettings.welcomeLed", "Welcome light of a doorbell", "led ring button", GEAR + ["Status Light"], "reader.supportWelcomeLed"),
    ("speakerSettings.areSystemSoundsEnabled", "Status sounds of a camera", "beep system", GEAR + ["Status Sounds"], "hasSpeaker"), ("speakerSettings.ringtoneId", "Ringtone of the doorbell", "melody tone sound chime", SOUND + ["Ringtone"], "supportCustomRingtone"),
    ("speakerSettings.ringVolume", "Ring volume of the doorbell", "loud quiet quieter louder make sound", SOUND + ["Ring Volume"], "hasSpeaker"), ("speakerSettings.repeatTimes", "How often the ringtone repeats", "times loop", SOUND + ["Repeat Times"], "hasSpeaker"),
    ("speakerSettings.speakerVolume", "Speaker volume of a camera", "talk loud", SOUND + ["Speaker Volume"], "canAdjustSpeakerVolume"), ("chimeDuration", "Wired door chime: type and length", "mechanical digital bell", GEAR + ["Paired Chimes"], "hasChime"),
    ("ispSettings.brightness", "Brightness of the picture", "image light", ISP, "canAdjustIspSettings"), ("ispSettings.contrast", "Contrast of the picture", "image", ISP, "canAdjustIspSettings"), ("ispSettings.saturation", "Saturation of the picture", "image color", ISP, "canAdjustIspSettings"),
    ("ispSettings.hue", "Hue of the picture", "image color tint", ISP, "canAdjustIspSettings"), ("ispSettings.sharpness", "Sharpness of the picture", "image blur", ISP, "canAdjustIspSettings"), ("ispSettings.denoise", "Noise reduction of the picture", "image grain", ISP, "canAdjustIspSettings"),
    ("ispSettings.wdr", "WDR of the picture", "dynamic range", ISP, "hasWdr"), ("ispSettings.isAggressiveAntiFlickerEnabled", "Flicker: frequency setting 50 or 60 Hz", "anti flicker lamp", GEAR + ["Advanced Settings", "Frequency Setting"], ""),
    ("videoMode", "Shutter exposure: standard, sport, slow", "motion blur video mode fps", GEAR + ["Advanced Settings", "Shutter Exposure"], ""), ("ispSettings.isFlippedHorizontal", "Flip the picture left to right", "mirror orientation rotate camera", GEAR + ["Orientation", "Horizontal Flip"], "hasHorizontalFlip"),
    ("ispSettings.isFlippedVertical", "Turn the picture upside down", "flip rotate ceiling orientation", GEAR + ["Orientation", "Vertical Flip"], "hasVerticalFlip"), ("hallwayMode", "Hallway mode: tall picture", "rotate portrait corridor", GEAR + ["Orientation"], "hasHallwayMode"),
    ("ispSettings.isLdcEnabled", "Lens distortion correction", "fisheye wide straight", GEAR + ["Advanced Settings"], "hasLdc"), ("ispSettings.zoomPosition", "Optical zoom", "lens closer", ["Protect", "Live View", "(camera)", "Zoom"], "canOpticalZoom"), ("ispSettings.focusMode", "Focus of the lens", "autofocus sharp", GEAR + ["Focus"], "canTouchFocus"),
    ("activePatrolSlot", "Patrol of a turning camera", "ptz preset tour move", ["Protect", "Live View", "(camera)", "Patrols"], "isPtz"), ("isMicEnabled", "Microphone on or off for good", "audio sound record mute", RECORD + ["Microphone", "Disable Permanently"], "hasMic"), ("micVolume", "Microphone sensitivity", "audio level volume", RECORD + ["Microphone", "Sensitivity"], "hasMic"),
    ("audioSettings.style", "Noise reduction of the microphone", "audio natural wind", RECORD + ["Microphone", "Noise Reduction"], "hasMic"), ("recordingSettings.recordAudio", "Sound in recordings", "microphone audio disable when recording", RECORD + ["Microphone", "Disable When Recording"], "hasMic"),
    ("osdSettings.isDateEnabled", "Time written on the picture", "overlay osd clock date", RECORD + ["Overlay Information", "Time"], ""), ("osdSettings.isNameEnabled", "Camera name written on the picture", "overlay osd", RECORD + ["Overlay Information", "Camera Name"], ""),
    ("osdSettings.isLogoEnabled", "Logo on the picture", "overlay osd watermark unifi", RECORD + ["Overlay Information", "Logo"], ""), ("osdSettings.isDebugEnabled", "Bitrate written on the picture", "overlay osd", RECORD + ["Overlay Information", "Bitrate"], ""), ("osdSettings.overlayLocation", "Corner of the picture for the overlay", "osd position", RECORD + ["Overlay Information", "Position within Frame"], ""),
    ("recordingSettings.mode", "Recording mode: always, on detections, schedule, never", "record motion continuous", RECORD + ["Recording Mode"], DRIVE), ("recordingSchedulesV2", "Recording schedule", "hours days timetable record only during certain time", RECORD + ["Recording Mode", "Schedule"], DRIVE + ", then choosing Schedule at the recording mode"),
    ("recordingSettings.prePaddingSecs", "Seconds recorded before an event", "pre record motion", RECORD + ["Recording Details"], MODE), ("recordingSettings.postPaddingSecs", "Seconds recorded after an event", "post record motion", RECORD + ["Recording Details"], MODE),
    ("recordingSettings.retentionDurationMs", "How long recordings of a camera are kept", "retention days delete storage longer keep", RECORD + ["Retention"], MODE), ("recordingSettings.enableMotionDetection", "Motion detection", "movement alert", RECORD + ["Detections", "Motion"], DRIVE), ("motionZones", "Motion zones", "area movement mask", GEAR + ["Spatial Intelligence", "Motion Zones"], DRIVE),
    ("privacyZones", "Privacy zones: black out part of the picture", "mask hide neighbour area", GEAR + ["Spatial Intelligence", "Privacy Zones"], DRIVE), ("smartDetectSettings.objectTypes", "Smart detections: person, vehicle, animal", "ai object recognition human car", RECORD + ["Detections"], DRIVE), ("smartDetectSettings.audioTypes", "Sound detections: smoke alarm, baby, speech", "audio cry", RECORD + ["Detections"], DRIVE),
    ("smartDetectZones", "Smart detection zones", "area person", GEAR + ["Spatial Intelligence", "Smart Detection Zones"], DRIVE), ("smartDetectLines", "Line crossing", "count virtual line", GEAR + ["Spatial Intelligence", "Line Crossing"], DRIVE), ("smartDetectLoiterZones", "Loitering: someone stays too long", "zone wait", GEAR + ["Spatial Intelligence"], DRIVE),
    ("smartDetectSettings.enableTamperDetection", "Tamper detection: covered or turned camera", "sabotage", RECORD + ["Detections"], "hasTamperDetection"), ("streamSharing.enabled", "Public link to the live picture", "share livestream", GEAR + ["Share Livestream", "Public Share-Link"], ""), ("channels.isRtspEnabled", "RTSPS output of a camera", "stream url vlc rtsp", GEAR + ["Share Livestream", "Secure RTSPS Output"], ""),
    ("videoCodec", "Video codec: standard or enhanced (H.264, H.265)", "encoding hevc", RECORD, DRIVE), ("lcdMessage", "Message on the doorbell's screen", "lcd text display", GEAR + ["Doorbell Message"], "hasLcdScreen"), ("enableNfc", "NFC cards at the doorbell", "badge tag", GEAR + ["NFC Cards"], "supportNfc"),
    ("packageCameraResolution", "Package camera of a doorbell", "parcel floor second lens", GEAR + ["Package Camera"], "hasPackageCamera"), ("brightnessSettings.brightness", "Brightness of a reader's screen", "display dim", GEAR + ["Display"], "reader.canAdjustBrightness"), ("greetingSettings.greetingText", "Greeting on a reader's screen", "welcome text", GEAR + ["Greeting"], "reader.supportGreetings"),
    ("pinCodeSettings.pinCodeShuffle", "Shuffled PIN keypad of a reader", "code keypad", GEAR + ["PIN"], "reader.supportPinCodeShuffle"),
]
# Settings of Protect itself: (field of nvr, name, words, path, step)
NVR = [
    ("timeFormat", "Device time format: 12 or 24 hours", "clock", SET + ["General", "Device Time Format"], ""), ("temperatureUnit", "Temperature: Celsius or Fahrenheit", "unit", SET + ["General", "Temperature"], ""), ("streamEncryptionEnabled", "Stream encryption between cameras and console", "secure video", SET + ["General", "Stream Encryption"], ""),
    ("deviceFirmwareSettings.isAutoUpdateEnabled", "Automatic firmware updates of cameras", "upgrade device", SET + ["General", "Device Firmware"], ""), ("deviceFirmwareSettings.schedule.hour", "Hour of the automatic camera updates", "firmware schedule time", SET + ["General", "Device Firmware"], ""),
    ("enableThirdPartyCamerasDiscovery", "Discover cameras of other makers (ONVIF)", "third party adopt", SET + ["General", "Advanced", "Discover 3rd-Party Cameras"], ""), ("enableBridgeAutoAdoption", "Adopt bridge devices by themselves", "auto", SET + ["General", "Advanced", "Auto-Adopt Bridge Devices"], ""),
    ("locationSettings.isGeofencingEnabled", "Geofencing: who is home changes the alarms", "location away phone", SET + ["General", "Advanced", "Geofencing"], ""), ("locationSettings.radius", "Size of the home circle for geofencing", "distance radius meters", SET + ["General", "Advanced", "Geofencing"], "turning on Geofencing"),
    ("timelapseEnabled", "Previews while scrubbing the timeline", "thumbnails timelapse", SET + ["General", "Advanced", "Timeline Scrubbing Previews"], ""), ("isAiReportingEnabled", "Report false detections to the maker", "privacy ai improve", SET + ["General", "Advanced", "Report False Detections"], ""),
    ("isVideoSigningEnabled", "Evidence Trust: signed video exports", "proof court tamper watermark", SET + ["Evidence Trust", "Enroll in Evidence"], ""), ("recordingRetentionDurationMs", "How long recordings are kept", "retention days delete storage", SET + ["Recording & Storage"], DRIVE), ("autoRetentionEnabled", "Automatic retention", "storage delete old", SET + ["Recording & Storage"], DRIVE),
    ("storageAllocationMode", "How the drive is shared between quality and length", "storage balance retention", SET + ["Recording & Storage"], DRIVE), ("isGapRecoveryEnabled", "Fill gaps in recordings from the camera's memory", "recovery edge missing", SET + ["Recording & Storage"], DRIVE), ("isHomekitEnabled", "HomeKit in Protect", "apple home", SET + ["General"], ""),
    ("aiFeatureSettings.faceRecognitionSettings.enabled", "Face recognition", "who known people ai", SET + ["Intelligence"], "adopting an AI Key, AI Port or a camera that knows faces"), ("aiFeatureSettings.licensePlateRecognitionSettings.enabled", "License plate recognition", "car number lpr", SET + ["Intelligence"], "adopting an AI Key, AI Port or a camera that reads plates"),
    ("aiFeatureSettings.speechToTextSettings.enabled", "Speech to text in recordings", "transcript ai", SET + ["Intelligence"], "adopting an AI Key"), ("aiFeatureSettings.aiSummarySettings.enabled", "AI summaries of events", "describe", SET + ["Intelligence"], "adopting an AI Key"), ("cefSettings.syslogMode", "Send Protect's log to a log server", "siem syslog cef", SET + ["General"], ""),
]
# Menu entries: (name, words, path, what a tool lists them with)
PAGES = [("Audio files: own ringtones and messages", "upload sound mp3 ringtone", SET + ["General", "Audio Files", "Manage"], ""), ("Where recordings are archived outside the house", "google drive onedrive dropbox nas cloud backup", SET + ["Off-Site Archiving"], ""),
         ("Low latency video", "delay live view", SET + ["General", "Low Latency Video"], ""), ("Heatmap", "movement", SET + ["General", "Heatmap"], ""), ("Adopt a camera from another place", "remote", SET + ["General", "Remote Camera Adoption"], ""),
         ("Live view layouts", "grid multi view", ["Protect", "Live View", "Create"], "protect_list_liveviews"), ("Manual recovery of a camera: its recovery code", "password reset ssh", GEAR + ["Manual Recovery"], ""), ("Restart or remove a camera", "reboot unadopt forget", GEAR + ["Manage"], ""), ("Pair a chime with the doorbell", "plug in bell", GEAR + ["Paired Chimes"], "protect_list_chimes")]
FLAG = {"hasFlash": "a spotlight", "hasExternalIr": "external infrared", "canAdjustIrLedLevel": "adjustable infrared", "hasVerticalFlip": "vertical flip", "hasHallwayMode": "hallway mode", "hasLdc": "lens correction", "canOpticalZoom": "optical zoom", "canTouchFocus": "a focusing lens", "isPtz": "motors (PTZ)",
        "hasChime": "a wired chime", "hasLcdScreen": "a screen", "supportNfc": "an NFC reader", "hasPackageCamera": "a package camera", "hasTamperDetection": "tamper detection"}


def version():
    return upstream.version(SYSTEM, "protect")


def collect():
    f = option_map.Found()
    c = upstream.console(SYSTEM)
    b = c.get(API + "bootstrap")
    cams, nvr = b["cameras"], b["nvr"]
    drive = any(d.get("state") != "nodisk" for d in ((nvr.get("systemInfo") or {}).get("ustorage") or {}).get("disks", []))
    try:
        known = upstream.tools(SYSTEM)
    except (OSError, ValueError, KeyError):
        known = {}

    def flag(cam, name):
        return bool(unifi_api.pick(cam.get("featureFlags") or {}, name))

    def route(key, path):
        tool, what = WRITES.get(key, ("", ""))
        got = upstream.runner(SYSTEM, tool, known) if tool else None
        return (got[0], "%s with %s; or the web page" % (got[1], what)) if got else ("", "web page: " + " > ".join(path))

    def add(src, id, name, words, path, step, how, key):
        run, call = route(key, path)
        f.add(src, id, name, words, path, call, tool=run, state="appears_after" if step else "present", after=step, chain=[x.strip() for x in re.split(r", then ", step)] + [name] if step else [], how=how)

    def cameras():
        have = {k for cam in cams for k, _ in unifi_api.shape(cam)} | {k for cam in cams for k in cam}
        for key, name, words, path, on in CAMERA:
            if key not in have and not any(h.startswith(key + ".") for h in have):
                continue
            if on and " " not in on:  # a feature flag
                step = "" if any(flag(cam, on) for cam in cams) else "adopting a camera with " + FLAG.get(on, ui.human(on.split(".")[-1].removeprefix("support").removeprefix("canAdjust")).lower())
                how = "field %s of the live cameras; their feature flag %s is %s" % (key, on, "off, so the page doesn't show it" if step else "on")
            else:
                modes = {unifi_api.pick(cam, "recordingSettings.mode") for cam in cams}
                met = drive and (on == DRIVE or (on == MODE and modes - {None, "never"}) or ("Schedule" in on and "schedule" in modes))
                step = "" if met else on
                how = "field %s of the live cameras" % key + ("; that step is still open, as the live cameras and recorder show" if step else "")
            add("cameras", "camera." + key, name, words.split() + [key], path, step, how, key)
        listed = {x[0] for x in CAMERA}
        for key in sorted(have):
            part = key.split(".")[0]
            if "." in key and part in ("ispSettings", "osdSettings", "overlaySettings", "ledSettings", "speakerSettings", "recordingSettings", "smartDetectSettings", "readerSettings", "interfaceSettings", "faceUnlockSettings", "homekitSettings") and key not in listed and not key.endswith(("Id", "deviceId", "lastUpdateTime")):
                f.add("cameras", "camera." + key, "Camera: " + ui.human(key.split(".", 1)[1]), [key, ui.human(part)], ["Protect", "Devices", "(camera)", ui.human(part), ui.human(key.split(".", 1)[1])],
                      "web page; the API field %s is on each camera" % key, how="field %s of the live cameras; the page wasn't matched to it, so the path is inferred" % key)

    def general():
        have = {k for k, _ in unifi_api.shape(nvr)}
        for key, name, words, path, step in NVR:
            if key in have:
                met = (step == DRIVE and drive) or (step.startswith("turning on Geof") and unifi_api.pick(nvr, "locationSettings.isGeofencingEnabled"))
                add("nvr", "nvr." + key, name, words.split() + [key], path, "" if met else step, "field %s of the live settings of Protect" % key + ("; the step is still open" if step and not met else ""), key)

    def pages():
        for name, words, path, tool in PAGES:
            got = upstream.runner(SYSTEM, tool, known) if tool else None
            f.add("pages", "page." + "-".join(name.lower().split()[:4]).strip(":"), name, words.split(), path, "web page: " + " > ".join(path) + ("; read with " + got[1] if got else ""),
                  tool=got[0] if got else "", state="unknown", how="recorded from the maker's pages, not read on this console")

    def features():
        for cam in cams:
            for key, value in (cam.get("featureFlags") or {}).items():
                if value is True:
                    f.add("features", "feature." + key, "Camera can: " + ui.human(re.sub(r"^(has|can|support|is)(?=[A-Z])", "", key)), [key, "capability", "support"], ["Protect", "API", "featureFlags", key], "a fact of the camera, not a setting", how="feature flag of a live camera")

    def met(key):
        """Whether the place has what a trigger of Alarm Manager needs."""
        if key.startswith("SENSOR_"):
            return bool(b.get("sensors"))
        if key in ("RING", "PACKAGE_DETECTION"):
            return any(flag(cam, "isDoorbell") for cam in cams)
        one = {"NFC": "supportNfc", "FINGERPRINT": "hasFingerprintSensor", "LINE_CROSSING": "hasLineCrossing", "TAMPERING": "hasTamperDetection", "SMART_DETECTIONS": "hasSmartDetect", "RADAR": "radar"}.get(key)
        if one:
            return any(flag(cam, one) for cam in cams)
        return {"RELAY_INPUT": bool(b.get("relays")), "ALARM_HUB_EMERGENCY_PIN": bool(b.get("hubs")), "ALARM_HUB_COVER": bool(b.get("hubs")), "AI_ENHANCER": bool(b.get("aiprocessors")), "TAB_CAMERA": bool(cams)}.get(key)

    seen, real = set(), f.add
    f.add = lambda src, id, *a, **k: None if id in seen else (seen.add(id), real(src, id, *a, **k))[1]
    try:
        for name, read in (("tools", lambda: upstream.add_tools(f, SYSTEM)), ("cameras", cameras), ("nvr", general), ("pages", pages), ("features", features),
                           ("alarms", lambda: ui.alarms(c, f, "protect", "Protect", met))):
            f.source(name, read)
    finally:
        ui.forget(c)
    return f
