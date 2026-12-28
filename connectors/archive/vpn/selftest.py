"""Self-test for the VPN status: reads this computer and changes nothing.

Run it with the setup tools, or: python selftest.py [--offline]
--offline tests only the reading of made-up answers.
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
import server  # noqa: E402
checks = Checks("vpn")

# --- made-up answers of each kind of system --------------------------------------
real_run, real_platform = server.run, server.PLATFORM
SC = ("SERVICE_NAME: WireGuardTunnel$example\n        TYPE               : 10  WIN32_OWN_PROCESS\n        STATE              : 4  RUNNING\n"
      "SERVICE_NAME: Spooler\n        STATE              : 4  RUNNING\n")
MADE_UP = {
    "win32": {"Get-VpnConnection": '{"Name":"Work","TunnelType":"Ikev2","State":"Connected"}',
              "Get-NetAdapter": '[{"Name":"wg0","InterfaceDescription":"WireGuard Tunnel","State":"Up"},{"Name":"Ethernet","InterfaceDescription":"Network card","State":"Up"}]',
              "sc query": SC},
    "darwin": {"scutil": '* (Connected)      00000000-0000-0000-0000-000000000000 IPSec              "Work"             [IPSec]\n',
               "ifconfig": "utun3: flags=8051<UP,POINTOPOINT,RUNNING> mtu 1380\n\tinet 192.0.2.5 --> 192.0.2.5\nen0: flags=8863<UP> mtu 1500\n\tinet 192.0.2.6\n"},
    "linux": {"nmcli": "Work:vpn:wlan0\nHome wifi:802-11-wireless:wlan0\n",
              "ip -o link": "1: lo: <LOOPBACK,UP> mtu 1\n5: wg0: <POINTOPOINT,UP,LOWER_UP> mtu 1420\n",
              "systemctl": "wg-quick@wg0.service loaded active running x\ncron.service loaded active running y\n"},
}
for system, answers in MADE_UP.items():
    server.PLATFORM = system
    server.run = lambda *argv, **kw: next((out for words, out in answers.items() if words in " ".join(argv)), None)
    status = server.vpn_status()
    checks.check("%s: a connection that is up is found" % system,
                 status.startswith("A VPN looks up") and "Work" in status and "Spooler" not in status and "cron" not in status
                 and "Ethernet" not in status and "en0" not in status, status)
    server.run = lambda *argv, **kw: None
    status = server.vpn_status()
    checks.check("%s: what can't be read is unknown, not none" % system, "isn't certain" in status and "none seen" not in status.split("Services")[0], status)
server.run, server.PLATFORM = real_run, real_platform
if OFFLINE:
    checks.finish()

# --- this computer -----------------------------------------------------------------
checks.check("the system lists its adapters", server.adapters() is not None)
checks.check("the routes can be read", server.routes() is not None)
checks.check("the status can be read", "VPN" in server.vpn_status())
checks.finish()
