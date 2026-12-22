"""Self-test for the Hikvision recorder: signs in once, reads, and shows one
preview. Every switch is off, so no camera moves and nothing is changed.

Run it with the setup tools, or: python selftest.py [--offline]
--offline tests only the parts that need no recorder.
"""
import datetime
import logging
import xml.etree.ElementTree as ET
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "common"))
import launch  # noqa: E402
from selftest_kit import Checks  # noqa: E402

OFFLINE = "--offline" in sys.argv
launch.prepare_selftest(HERE, offline=OFFLINE)
sys.path.insert(0, str(HERE))
import server  # noqa: E402  (reads its settings when it loads)
logging.getLogger("httpx").setLevel(logging.WARNING)  # it would print each request with the address
checks = Checks("hikvision")

# --- without the recorder: the guards around a change to a channel -------------
DOCUMENT = (
    '<?xml version="1.0" encoding="UTF-8" ?>'
    '<InputProxyChannel version="1.0" xmlns="http://www.hikvision.com/ver20/XMLSchema">'
    "<id>1</id><name>Example</name><sourceInputPortDescriptor>"
    "<proxyProtocol>HIKVISION</proxyProtocol><ipAddress>192.0.2.21</ipAddress>"
    "<managePortNo>8000</managePortNo><userName>example</userName>"
    "<connMode>manual</connMode><devIndex>00000000-0000-0000-0000-000000000001</devIndex>"
    "</sourceInputPortDescriptor></InputProxyChannel>")


def edited(**fields):
    ET.register_namespace("", server._NS)
    root = ET.fromstring(DOCUMENT)
    for element in root.iter():
        if server._tag(element.tag) in fields:
            element.text = fields[server._tag(element.tag)]
    return server._XML_DECL + ET.tostring(root, encoding="unicode")


def refused(call, words):
    try:
        call()
    except server.ISAPIError as e:
        return words in str(e)
    return False


good = edited(connMode="plugplay")
checks.check("a planned change is accepted", server._assert_only_intended_changes(
    DOCUMENT, good, {"connMode": "plugplay"}))
checks.check("the rest of the document stays as it was",
             "ns0:" not in good and "<userName>example</userName>" in good
             and "00000000-0000-0000-0000-000000000001" in good)
for field in ("devIndex", "userName"):
    checks.check("a change to %s is refused" % field, refused(
        lambda: server._assert_only_intended_changes(
            DOCUMENT, edited(connMode="plugplay", **{field: "x"}), {"connMode": "plugplay"}),
        "must never touch"))
checks.check("a change that changes nothing is refused", refused(
    lambda: server._assert_only_intended_changes(DOCUMENT, edited(), {}), "already in"))
checks.check("an unknown document version is refused", refused(
    lambda: server._assert_ns(ET.fromstring('<A xmlns="http://example/ver10"/>'), "x"),
    "unexpected XML namespace"))
checks.check("an unknown adding method gives no verdict on the camera",
             all("UNKNOWN" in server._detector_note(m) for m in ("", None, "?")))
checks.check("wrong arguments never reach the recorder",
             "mode must be" in server.nvr_set_channel(1, mode="turbo")
             and "dotted IPv4" in server.nvr_set_channel(1, ip="1.2.3")
             and "camera number" in server.nvr_set_channel(0, mode="manual")
             and "nothing to change" in server.nvr_set_channel(1))
if OFFLINE:
    checks.finish()

# --- with the recorder ---------------------------------------------------------
info = server.device_info()
if not checks.check("sign in (one try) and read the model",
                    "model:" in info and not info.startswith("ERROR"), info):
    checks.finish()
cameras = server.list_cameras()
checks.check("the cameras are listed", "channel " in cameras, cameras)
now = datetime.datetime.now()
log = server.search_events((now - datetime.timedelta(hours=24)).isoformat(timespec="seconds"),
                           now.isoformat(timespec="seconds"), max_results=5)
checks.check("the recorder's log can be searched", log.startswith("NVR log"), log)
position = server._ptz_state(1)["position"]
if not isinstance(position, dict):
    checks.note("PTZ position of channel 1: %s. After a move, look at a snapshot to see where the "
                "camera points" % position)
checks.previews_only("move a camera", lambda confirm: server.ptz_move(
    channel=1, pan=10, duration=0.3, confirm=confirm))
checks.finish()
