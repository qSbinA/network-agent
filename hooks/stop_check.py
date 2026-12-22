"""stop_check.py - Stop hook: a reminder when a change has no changelog entry yet.

Shows you one line when local/logs/mutations.jsonl holds a change newer than the newest file
in network/changelog/. It never keeps the agent from stopping; the agent sees the same count
at the start of the next session.
"""

import json
import sys


def main():
    import hook_common as hc
    if hc.read_event().get("stop_hook_active"):
        return
    count = hc.changelog_debt()
    if count:
        print(json.dumps({"systemMessage": f"{count} change(s) in local/logs/mutations.jsonl have no entry in "
                                           "network/changelog/ yet."}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
