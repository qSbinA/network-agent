"""Self-test for the Mac: signs in once over SSH, reads, and shows one preview. Every switch is off, so nothing is
changed.

Run it with the setup tools, or: python selftest.py [--offline]
--offline tests only the parts that need no Mac.
"""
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
checks = Checks("mac")

# --- without the Mac -------------------------------------------------------------
for command in ("sudo shutdown -h now", "rm -rf /", "diskutil eraseDisk APFS x disk2", "systemsetup -setremotelogin off",
                "launchctl unload /System/Library/LaunchDaemons/ssh.plist"):
    checks.check("dangerous: " + command, server._denied(command) and server.mac_run(command).startswith("REFUSED"))
checks.check("ordinary commands aren't on that list", not server._denied("ls -la ~ && docker ps"))
checks.check("files with keys are refused",
             all(server.mac_read_file(p).startswith("REFUSED") for p in ("~/.ssh/id_ed25519", "/x/.env", "~/app/secrets.yaml"))
             and server.mac_run("cat ~/.ssh/id_rsa").startswith("REFUSED"))
checks.check("only the short list of commands runs without a token",
             all(any(p.fullmatch(c) for p in server.FREE) for c in ("sw_vers", "pmset -g custom", "docker ps -a", "ls -la /tmp"))
             and not any(any(p.fullmatch(c) for p in server.FREE) for c in ("ls; rm x", "pmset -a sleep 0", "docker rm x", "ls $(id)")))
checks.check("a password in a settings file is masked", "hunter2x" not in server._redact("  password: hunter2x\n"))
checks.check("a wrong name never reaches the Mac", server.mac_logs("a;b").startswith("ERROR"))
if OFFLINE:
    checks.finish()

# --- with the Mac ----------------------------------------------------------------
status = server.mac_status()
if not checks.check("sign in (one try) and read the status", "load average" in status, status):
    checks.finish()
checks.check("what runs there can be listed", "ERROR" not in server.mac_services("ports"))
checks.previews_only("run a command", lambda confirm: server.mac_run("true", confirm=confirm))
checks.finish()
