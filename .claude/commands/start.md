---
description: Run the startup check again and offer to enable what is missing
argument-hint: (optional "deep" to also start each connector, "login" to also test sign-ins)
---

Run `python scripts/startup_check.py` (add `--deep` if **$ARGUMENTS** contains "deep", and
`--login` if it contains "login"). It changes nothing.

`--login` really signs in, but skips every device that wrong sign-ins can lock or slow down. All
the connectors that ship are of that kind, so it usually tests none of them. The table says so in
the row of each one that answers, and in its last lines. Tell the user that plainly: "sign-in not
tested" is then not a fault. To test one, ask first, then run
`python setup/connectors.py test <name> --yes`; it signs in once.

Show the result as a markdown table. If nothing is set up yet, suggest `/setup`; if the map in
`network/` is still empty, suggest `/first-scan`. Otherwise ask one question: continue with
what's available, or help enable what's missing?

To enable something, use `ENVIRONMENT.md`: do the parts you can do yourself, and give the user
one clear instruction for each part that needs their hands. For a password that is one line to
run in their own terminal, never the chat.
