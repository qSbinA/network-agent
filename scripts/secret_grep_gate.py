#!/usr/bin/env python
"""secret_grep_gate.py - finds one of your secrets in a file that git would publish.

Only of use if you keep your own copy of this folder in git, or send a change back to the
project. Run it before you commit:  python scripts/secret_grep_gate.py

It takes every secret from local/secrets/, .env and .mcp.json into memory and looks for it in
each file git tracks or would add. It names the file, the line and the key, never the value.
Exit code 0 is clean, 1 is a find, 2 means git couldn't list the files.
Python's standard library only.
"""

import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import registry  # noqa: E402

# A secret this ordinary would match everywhere. Change such a password instead of searching for it.
COMMON = {"admin", "password", "default", "12345", "123456", "12345678", "changeme", "ubnt", "network"}


def main():
    try:
        listing = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                                 cwd=registry.ROOT, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        print("git can't list the files here, so nothing was checked.")
        return 2
    files = [name for name in listing.decode("utf-8", "replace").split("\0") if name]
    secrets = registry.secret_values()
    skipped = sorted({key for value, key in secrets.items() if value.lower() in COMMON})
    secrets = {value: key for value, key in secrets.items() if value.lower() not in COMMON}
    found = 0
    for name in files:
        try:
            with open(os.path.join(registry.ROOT, name), encoding="utf-8", errors="ignore") as f:
                for number, line in enumerate(f, 1):
                    for value, key in secrets.items():
                        if value in line:
                            print("%s:%d holds the value of %s" % (name, number, key))
                            found += 1
        except OSError:
            continue
    for key in skipped:
        print("Not searched for: %s is an everyday word. Change that password." % key)
    print("%s: %d files, %d secrets, %d found" % ("SECRET_GATE_FAIL" if found else "SECRET_GATE_OK", len(files),
                                                  len(secrets), found))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
