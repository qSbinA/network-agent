"""Self-test for the Huawei modem: signs in ONCE, reads, and shows previews.
Every switch is off, so nothing is changed and it doesn't restart. A rejected
password is never tried again, because the modem locks after three.

Run it with the setup tools, or: python selftest.py [--offline]
--offline tests only the parts that need no modem.
"""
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
checks = Checks("huawei-ont")

TREE = """<InternetGatewayDeviceConfig><InternetGatewayDevice>
<LANDevice NumberOfInstances="2">
 <LANDeviceInstance InstanceID="1" Enable="1" Address="192.0.2.1" Name="a"/>
 <LANDeviceInstance InstanceID="2" Enable="0" Address="192.0.2.2" Name="b"/></LANDevice>
<WANDevice><WANConnectionDevice Speed="5"/></WANDevice>
<Time NTPServer1="ntp.example.com" Password="hidden"/>
</InternetGatewayDevice></InternetGatewayDeviceConfig>"""
sections = server._build_catalog(ET.fromstring(TREE))
options = {o["attr"]: o for rows in sections.values() for o in rows}
checks.check("the list of options is built from a configuration",
             sorted(sections) == ["LANDevice", "Time", "WANDevice"]
             and len(sections["LANDevice"]) == 3
             and options["Enable"]["type"] == "0/1"
             and options["Address"]["type"] == "address", sections)
checks.check("the list holds no values", "ntp.example.com" not in str(sections)
             and "192.0.2.1" not in str(sections))
checks.check("protected and secret options are marked",
             options["Speed"]["risk"].startswith("blocked")
             and options["Password"]["risk"].startswith("blocked")
             and options["NTPServer1"]["risk"] == "normal", options)
OBJECT = "InternetGatewayDevice.LANDevice.1.LANHostConfigManagement"
checks.check("the internet connection is protected", server.modem_preview_change(
    "InternetGatewayDevice.WANDevice.1.WANConnectionDevice.1", {"Enable": "0"}
).startswith("BLOCKED"))
checks.check("remote access and the default route are protected", all(
    server.modem_preview_change("InternetGatewayDevice." + path, {name: "1"}).startswith("BLOCKED")
    for path, name in (("X_HW_Security.AclServices", "HTTPLanEnable"),
                       ("X_HW_Security.Example", "HTTPWanEnable"),
                       ("WANDevice.1.WANCommonInterfaceConfig", "EnabledForInternet"),
                       ("Layer3Forwarding", "Enable"), ("X_HW_CLITelnetAccess", "Access"))))
checks.check("a second object can't hide in the page name", server.modem_preview_change(
    OBJECT, {"DHCPServerEnable": "1"}, request_page="a.asp&x=b").startswith("Error"))
checks.check("secret fields are protected", server.modem_preview_change(
    OBJECT, {"Password": "x"}).startswith("BLOCKED"))
checks.previews_only("change a setting", lambda confirm: server.modem_preview_change(
    OBJECT, {"DHCPServerEnable": "1"}, confirm=confirm))
if OFFLINE:
    checks.finish()

backup = server.modem_backup_config(save=False)
if not checks.check("sign in (one try) and read the configuration",
                    "top-level sections" in backup and "sections: -1" not in backup, backup):
    checks.finish()
status = server.modem_status()
checks.check("the status can be read", "WAN connections:" in status, status)
if "Model:" not in status:
    checks.note("the model isn't shown: this modem's pages differ from the HG8240N's")
checks.check("the options are listed", "options in" in server.modem_list_options())
checks.previews_only("restart", lambda confirm: server.modem_reboot(confirm=confirm))
checks.finish()
