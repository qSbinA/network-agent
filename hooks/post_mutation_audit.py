"""post_mutation_audit.py - PostToolUse hook on every connector tool.

Adds a second line to local/logs/mutations.jsonl once a change has run: whether it was
applied or only previewed, and the first words of the answer, with secrets masked.
"""

import json
import re
import sys


def text_of(response):
    """The readable text of a tool's answer, whatever its shape."""
    if isinstance(response, dict) and isinstance(response.get("content"), (list, str)):
        response = response["content"]
    if isinstance(response, list):
        return " ".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in response)
    return response if isinstance(response, str) else json.dumps(response, default=str)


def failed(response, text):
    if isinstance(response, dict) and (response.get("isError") or response.get("is_error") or response.get("error")):
        return True
    return bool(re.match(r'\W*(error|traceback|exception|denied|failed|refused|"?success"?\W+false)', text[:120], re.I))


def main():
    import hook_common as hc
    event = hc.read_event()
    server, tool = hc.split_tool(event.get("tool_name"))
    if not server or not hc.is_ours(server):
        return
    response = event.get("tool_response")
    text = text_of(response)
    bad = failed(response, text)
    for name, args in hc.changes_in(tool, event.get("tool_input")):
        confirm = hc.confirm_state(args)
        # Without a confirm argument it's either a preview or a tool that has none: the answer tells.
        preview = confirm == "no" or (confirm == "absent" and re.search(r"preview|confirm", text, re.I) is not None)
        hc.log_change({"ts": hc.now(), "when": "after", "session": event.get("session_id"),
                       "id": event.get("tool_use_id"), "connector": server, "tool": tool,
                       "inner_tool": name if name != tool else None, "confirm": confirm,
                       "applied": not bad and not preview, "failed": bad,
                       "answer": f"{hc.ascii_safe(hc.redact(text))[:200]}"})


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        try:
            import hook_common
            hook_common.log_warning("post_mutation_audit failed: %r" % error)
        except Exception:
            pass
    sys.exit(0)
