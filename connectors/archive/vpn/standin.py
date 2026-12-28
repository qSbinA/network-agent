"""A stand-in for a computer with a VPN, for tests: the system's commands give made-up answers.

start() -> (plain settings, secrets, stop, state). CHECKS says what scripts/selftest_maps.py asks of the map.
"""
CHECKS = {"deep": ("connect the Example Office VPN connection", "profile.Example-Office"),
          "made_up": "quantum toaster brownness level", "appears_after": None}

# Added to the throwaway copy of the server: Windows' commands, answered from here
CANNED = '''
PLATFORM = "win32"


def run(*argv, timeout=30):
    line = " ".join(argv)
    if "Get-VpnConnection" in line:
        return '{"Name":"Example Office","TunnelType":"Ikev2","State":"Disconnected"}'
    if "Get-NetAdapter" in line:
        return '{"Name":"wg0","InterfaceDescription":"WireGuard Tunnel","State":"Up"}'
    if line.startswith("sc query"):
        return "SERVICE_NAME: WireGuardTunnel$wg0\\\\n        STATE              : 4  RUNNING\\\\n"
    if line.startswith("route print"):
        return "0.0.0.0  0.0.0.0  192.0.2.1  192.0.2.5  5"
    return None


'''


def start():
    return {}, {}, lambda: None, {}


def patch(project, plain):
    path = project / "connectors" / "archive" / "vpn" / "server.py"
    text = path.read_text(encoding="utf-8")
    mark = "option_map.attach(mcp,"
    assert mark in text, "correct standin.py"
    path.write_text(text.replace(mark, CANNED + mark), encoding="utf-8")


def extra_checks(call, root, state):
    status = call("vpn_status")
    made = (root / "local" / "maps" / "vpn.json").read_text(encoding="utf-8")
    return [("the status says which VPN looks up", status.startswith("A VPN looks up: wg0") and "Example Office (Ikev2): Disconnected" in status, status),
            ("the map holds no address", "192.0.2." not in made, made[:300])]
