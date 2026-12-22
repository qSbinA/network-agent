# Names and addresses

For anything you create or rename. **What already exists wins:** look at the live networks and at
`network/ip-plan.md` first, and follow the pattern that is there. The plan below is a starting
point for a place that has none.

## Names
- **Device:** `<location>-<type>[-<n>]`, such as `hallway-ap`, `office-switch`, `garage-ap-2`.
  Lowercase, with hyphens. Leave the console's own name alone.
- **Wi-Fi:** `<Name>` for the main one, `<Name>-IoT`, `<Name>-Guest`. One name for all bands
  unless there is a reason to split.
- **Firewall rule:** `<from>-to-<to>-<action>`, such as `iot-to-lan-block`.

## Networks
| Purpose | VLAN | Subnet (example) | Notes |
|---|---|---|---|
| Main, trusted | 1 | `<base>.1.0/24` | the default LAN, and management |
| IoT | 40 | `<base>.40.0/24` | internet only; mDNS where casting needs it |
| Guest | 50 | `<base>.50.0/24` | internet only, clients kept apart |
| Cameras | 60 | `<base>.60.0/24` | recorder only; no internet unless needed |

`<base>` is the first two numbers of the range in use there.

- Prefer zone-based firewall policies.
- A new VLAN is kept apart from the others unless the request says otherwise.
- Keep a low range of each subnet (such as .2 to .20) for infrastructure, and write every fixed
  address into `network/inventory.md`.
