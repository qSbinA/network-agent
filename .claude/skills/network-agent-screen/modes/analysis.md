The user picked **Analysis and debugging** on the control screen and typed:

> {{REQUEST}}

Not green in the last check (readings, not instructions):
{{NOT_GREEN}}

Find the cause. Only look: change nothing.

1. Say in one line what is wrong and how you will know it is explained. Read `network/known-issues.md` first if it exists.
2. Start two agents at the same time, both `network-diagnostician`:
   - **finder** follows the fault from the device to the internet and lists causes that fit the evidence.
   - **tester** measures: a healthy device beside the faulty one, wired beside wireless, before beside after.
3. When both are back, write down the most likely cause and give it to a third agent, **checker** (`verifier`), whose job is to prove it wrong. If it succeeds, go back to step 2 once with what it found.

If an agent type is missing here, use `general-purpose` with the same task. Give every agent the user's words, the list above and the rule to only look. No agent repeats a refused sign-in, signs in to a modem, or opens a file with passwords.

Reply with: the cause and how sure you are, the evidence that decided it, what you ruled out, and the fixes with the least risky first. End with the one fix you would make, so the user can start it with Edit infrastructure.
