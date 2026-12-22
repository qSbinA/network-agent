"""pre_mutation_gate.py - PreToolUse hook on every connector tool.

Logs each change in local/logs/mutations.jsonl before it runs, with the name of the tool
really used when one tool runs another (unifi_change, unifi_disrupt and the like). A change on
the short never-list also gives the agent a warning. It logs and warns; the call always goes on.
"""

import sys


def main():
    import hook_common as hc
    event = hc.read_event()
    server, tool = hc.split_tool(event.get("tool_name"))
    if not server or not hc.is_ours(server):
        return
    console, _ = hc.registry.console_host()
    warnings = []
    for name, args in hc.changes_in(tool, event.get("tool_input")):
        never = hc.never_call(name, args, console)
        hc.log_change({"ts": hc.now(), "when": "before", "session": event.get("session_id"),
                       "id": event.get("tool_use_id"), "connector": server, "tool": tool,
                       "inner_tool": name if name != tool else None, "confirm": hc.confirm_state(args),
                       "args_sha256": hc.digest(args), "tier": hc.registry.tier(server), "never_list": never or None})
        for why in never:
            hc.log_warning("never-list connector=%s tool=%s: %s" % (server, name, why))
        warnings += [f"{name}: {why}" for why in never]
    if warnings:
        hc.warn_agent("PreToolUse", warnings)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        try:
            import hook_common
            hook_common.log_warning("pre_mutation_gate failed, the call went on: %r" % error)
        except Exception:
            pass
    sys.exit(0)
