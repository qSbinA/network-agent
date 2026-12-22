"""Self-test for the home server: signs in once over SSH, reads, and shows
previews. Every switch is off, so nothing is changed and no phone rings.

Run it with the setup tools, or: python selftest.py [--offline]
--offline tests only the parts that need no server.
"""
import math
import struct
import tempfile
import wave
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
checks = Checks("home-server")

for command in ("sudo reboot", "rm -rf /", "mkfs.ext4 /dev/sda1", "RM  -rf  /*",
                "dd if=x of=/dev/nvme0n1", "systemctl stop ssh"):
    checks.check("dangerous: " + command, server._deny_match(command)
                 and server.server_run(command).startswith("REFUSED"))
checks.check("ordinary commands aren't on that list",
             not server._deny_match("ls -la /home && docker ps"))
checks.check("system files are protected",
             server.server_write_file("/etc/passwd", "x").startswith("REFUSED"))
FAR = "+15555555555"  # made up
checks.check("a call never goes to an emergency number, whatever is in front of it",
             all(server.server_place_test_call(n).startswith("REFUSED")
                 for n in ("112", "911", "111", "9911", "1122", "1669", "0110", "#31#110",
                           "141999", "000112", "0049112")))
checks.check("nor does an Asterisk or shell command", all(
    call("channel originate " + rest).startswith("REFUSED")
    for call in (server.server_asterisk,
                 lambda c: server.server_run("docker exec x asterisk -rx '%s'" % c))
    for rest in ("PJSIP/911@trunk extension s@x", "PJSIP/%s extension 112@out" % FAR,
                 "PJSIP/trunk/sip:112@192.0.2.9 application Wait 5",
                 "DAHDI/1/w112 application Wait 5")))
checks.check("ordinary numbers aren't refused", not server._maybe_emergency(FAR)
             and not server._risky_call(
                 "channel originate PJSIP/%s@trunk-1 extension s@testcall123" % FAR)
             and not server._risky_call("channel originate PJSIP/%s@trunk application Wait 5" % FAR))
checks.check("only show and list commands of Asterisk count as reads",
             all(server.AST_READ_RE.fullmatch(c) for c in
                 ("core show channels", "pjsip list endpoints", "database show"))
             and not any(server.AST_READ_RE.fullmatch(c) for c in
                         ("core stop now", "confbridge kick list all", "logger mute list",
                          "mixmonitor start PJSIP/trunk-1 /tmp/list.wav",
                          "core show channels\ncore stop now")))


def tone(on, off, seconds=8.0, rate=8000):
    """A recording of a tone that goes on and off; returns its file name."""
    hz = server.PHONE_TONES[0]
    samples = [int(9000 * math.sin(2 * math.pi * hz * n / rate))
               if (n / rate) % (on + off) < on else 0 for n in range(int(seconds * rate))]
    path = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<%dh" % len(samples), *samples))
    return path


for on, off, expected in ((0.5, 0.5, "busy/congestion"), (1.5, 3.0, "ringback")):
    path = tone(on, off)
    result = server.classify_call_audio(path)
    Path(path).unlink()
    checks.check("a recording sounds like " + expected,
                 result["classification"] == expected, result)
if OFFLINE:
    checks.finish()

try:
    status = server.server_status()
except server.ServerError as e:
    checks.check("sign in (one try)", False, e)
    checks.finish()
checks.check("sign in (one try) and read the status", "LOAD=" in status, status)
health = server.server_service_health()
checks.check("the services answer a check", health and "NO ANSWER" not in health
             and "HTTP 000" not in health, health)
checks.previews_only("run a command", lambda confirm: server.server_run("true", confirm=confirm))
if server.ASTERISK:
    chain = server.phone_chain_status()
    checks.check("the phone system runs", "VERDICT: broken" not in chain, chain)
checks.finish()
