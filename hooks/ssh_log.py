"""ssh_log.py - PreToolUse hook on every shell tool (Bash, and PowerShell on Windows).

Logs each `setup/reach.py run` and each direct ssh, scp, sftp, plink or ssh-copy-id call in
local/logs/mutations.jsonl, so a command that went round reach.py leaves a line too. (reach.py
keeps its own log, with exit codes.) A command on the never-list also gives the agent a
warning. It logs and warns; the command always goes on.
"""

import re
import sys

REACH = re.compile(r"reach\.py[\"']?\s+(?:--\S+\s+)*run\s+(?P<rest>.+)", re.S)
STARTS = re.compile(r"(?:^|[;&|(){}\n`])\s*")  # where a command can start
BEFORE = re.compile(r"(?:sudo|exec|nohup|time|command|then|do|else|if|while|wsl|sshpass|timeout\s+\S+|(?:ba|z|da)?sh\s+-c|"
                    r"-[pu]\s*(?:'[^']*'|\"[^\"]*\"|\S+)|-\w+|\w+=\S*)\s+[\"']?")  # words that can stand in front of it
PROGRAM = re.compile(r"(?:[\"'][^\"'\n]*[/\\]|[^\s\"'|;&]*[/\\])?(ssh|scp|sftp|plink|pscp|ssh-copy-id)(?:\.exe)?[\"']?\s+(?=\S)", re.I)
WRITES = re.compile(r">|\b(tee|rm|mv|cp|chmod|chown|mkdir|touch|truncate|dd|ln|install|rsync|kill|reboot|poweroff|"
                    r"shutdown|passwd|iptables|nft|ufw)\b|sed\s+-i|\b(re)?start\b|\bstop\b|\benable\b|\bdisable\b|"
                    r"\bset\b|\bapt(-get)?\s|\bdocker\s+(compose|run|exec|rm|pull)", re.I)


def direct_ssh(command):
    """(program, the rest of the line) for the first direct ssh-like call, or None."""
    for start in STARTS.finditer(command):
        at = start.end()
        for _ in range(8):
            program = PROGRAM.match(command, at)
            if program:
                return program.group(1).lower(), command[program.end():]
            skip = BEFORE.match(command, at)
            if not skip:
                break
            at = skip.end()
    return None


def main():
    import hook_common as hc
    event = hc.read_event()
    command = str((event.get("tool_input") or {}).get("command") or "")
    reach, direct = REACH.search(command), direct_ssh(command)
    if not reach and not direct:
        return
    program, rest = ("reach.py run", reach.group("rest")) if reach else ("direct " + direct[0], direct[1])
    never = hc.never_command(rest)
    looks_like_change = bool(never or WRITES.search(re.sub(r"\d?>\s*(&\d|/dev/null)", "", rest)))
    hc.log_change({"ts": hc.now(), "when": "before", "session": event.get("session_id"),
                   "id": event.get("tool_use_id"), "connector": "ssh",
                   "tool": program,
                   "shell": event.get("tool_name"), "command": f"{hc.redact(command)[:2000]}",
                   "looks_like_change": looks_like_change, "never_list": never or None})
    for why in never:
        hc.log_warning("never-list over ssh: %s" % why)
    if never:
        hc.warn_agent("PreToolUse", never)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        try:
            import hook_common
            hook_common.log_warning("ssh_log failed, the command went on: %r" % error)
        except Exception:
            pass
    sys.exit(0)
