#!/usr/bin/env python3
"""Makes the three PDF guides in docs/ from facts.json and the pictures in docs/images/.

  python docs/make_pictures.py     first, if the pictures changed
  python docs/make_pdfs.py

The facts (version, commands, connectors, steps) live in facts.json; the words around them are here.
Links in a PDF go to GitHub: a path relative to this folder would not work for a reader.
Needs Playwright for Python, a Chromium browser (Edge or Chrome will do) and PyMuPDF.
"""

import html
import json
import sys
import tempfile
from pathlib import Path

import pymupdf
from playwright.sync_api import sync_playwright

DOCS = Path(__file__).resolve().parent
F = json.loads((DOCS / "facts.json").read_text(encoding="utf-8"))
REPO = F["repository"]
VERSION = F["version"]


def e(text):
    return html.escape(text, quote=False)


def web(path, label):
    return '<a href="%s/blob/main/%s">%s</a>' % (REPO, path, e(label))


def pic(name, caption, width="100%"):
    return '<figure><img src="%s" style="width:%s"><figcaption>%s</figcaption></figure>' % (
        (DOCS / "images" / name).as_uri(), width, e(caption))


def table(head, rows, widths=None, keep=False):
    cols = "".join('<col style="width:%s">' % w for w in widths) if widths else ""
    body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in row) for row in rows)
    out = "<table><colgroup>%s</colgroup><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (
        cols, "".join("<th>%s</th>" % e(h) for h in head), body)
    if keep:  # a short table stays on one page
        out = '<div class="keep">%s</div>' % out
    return out


def code(text):
    return "<code>%s</code>" % e(text)


def block(text):
    return "<pre>%s</pre>" % e(text)


def note(title, body, kind="note"):
    return '<div class="%s"><b>%s</b> %s</div>' % (kind, e(title), body)


WARNING = note("Nothing blocks a wrong move.", "If you say yes to changes in setup, the agent changes your "
               "network without asking you each time. It is told to think ahead, save a copy of the settings first where "
               "it can and check each change, but it can still make a mistake, and a mistake can take your internet down.",
               "warn")
ONE_STEP_WIN = ("curl.exe -fsSL --create-dirs -o local/upgrade.py " + F["upgrade"] +
                "; if ($?) { python local/upgrade.py }")
ONE_STEP_UNIX = "curl -fsSL --create-dirs -o local/upgrade.py " + F["upgrade"] + " && python3 local/upgrade.py"


# ---------------------------------------------------------------- Getting started
def step(number, title, body):
    return '<section class="step"><div class="num">%d</div><div><h3>%s</h3>%s</div></section>' % (number, e(title), body)


def getting_started():
    s = F["steps"]
    details = [
        "<p>%s</p><p>How to install it: <a href='https://code.claude.com/docs/en/setup'>code.claude.com/docs/en/setup</a></p>" % e(s[0][1]),
        "<p>%s</p><p>Download: <a href='%s'>Network Agent %s (ZIP)</a>. Unpack it (on Windows: right click, Extract All). "
        "Don't move the folder afterwards.</p>" % (e(s[1][1]), F["zip"], VERSION),
        "<p>%s</p><ul><li><b>Desktop app:</b> the Code tab, then choose the folder. After unpacking on Windows it is often "
        "a folder inside another one of the same name: take the inner one.</li><li><b>Terminal:</b> go into the folder and "
        "type %s.</li></ul><p>It asks for your trust because the folder holds small programs that run by themselves "
        "(%s and the control screen). Without your yes, neither works.</p>" % (e(s[2][1]), code("claude"), code("hooks/")),
        "<p>Type %s in the chat. The agent checks your computer, such as whether Python %s or newer is there, and helps "
        "you install what is missing. Then it gives you one line to run yourself. It looks like this, with the place of your own folder in it:</p>%s"
        "<p>Paste it into a <b>terminal</b>: a new, separate window for commands, never the chat. On Windows press Start, type "
        "PowerShell, press Enter; a right click pastes. On a Mac press Cmd and Space, type Terminal, press Enter. It works "
        "wherever the terminal opens, because the line holds the whole path.</p>"
        "<p>The program then asks, in this order:</p><ul><li>may it install what is missing (it goes inside this folder);</li><li>the address of your "
        "UniFi console;</li><li>Enter, once the agent's own account is there (next page);</li><li>that account's user name "
        "and password (nothing shows while you type);</li><li>may it sign in once, as a test;</li><li>may the agent change "
        "your network (the next page says what each answer means).</li></ul>"
        "<p>If your computer doesn't know %s, type %s in every line.</p>" % (
            code("/setup"), F["python"], block('python "C:/Network-Agent/setup/setup.py"'), code("python"), code("python3")),
    ]
    account = (
        "<h2>The account on your console</h2><p>This is the first thing only you can do. The agent signs "
        "in with an account of its own. <b>Your ui.com account doesn't work here</b>, and neither does an account with "
        "two-step sign-in.</p><ol>"
        "<li>Open your console's address in a browser (your router's address, such as https://192.0.2.1) and sign in. A "
        "warning about the certificate is normal: the console signs its own.</li>"
        "<li>Open the console's settings, then <b>Admins &amp; Users</b>, and add a new admin.</li>"
        "<li>Choose <b>Restrict to Local Access Only</b>. On a UniFi Network server of your own, set the password yourself "
        "instead of sending an invitation.</li>"
        "<li>Give it a user name, such as <code>network-agent</code>, and a long password that you use nowhere else.</li>"
        "<li>Give it a role. View-only is enough if the agent should only read. Full management lets it change things, if you also say yes to the one question below.</li>"
        "<li>Leave two-step sign-in off for this account, and save.</li></ol>"
        "<p>The words differ a little between versions. To undo it, delete that account.</p>"
        "<h3>The one question</h3>" + table(["Your answer", "What happens"], [
            ["<b>Yes</b>", "When you ask for something in a session, the agent does it, on every device it can reach."],
            ["<b>No</b>", "It reads, explains and plans. Connectors refuse changes; for every other way in, such as SSH and the browser, this is an instruction to the agent, not a lock."]], ["18%", "82%"]) + WARNING +
        note("Not tried yet:", "no connector has made a change on a real device. On one real network, seven of the fourteen signed in "
             "and read. With yes, say &ldquo;only look, change nothing&rdquo; when you just want an answer.") +
        "<p>Change your answer later with %s or %s. It counts from the next session (for putting the agent's key on a "
        "device, at once). Until you answer, changes are off.</p>" % (
            code("python setup/setup.py --changes on"), code("python setup/setup.py --changes off")))
    parts = ["""<header class="cover"><img src="%s"><h1>Getting started</h1>
<p class="sub">Network Agent %s. From nothing to the first scan, one step at a time.</p></header>""" % (
        (DOCS / "images" / "logo.svg").as_uri(), VERSION),
        "<h2>What you are setting up</h2><p>%s Network Agent is a folder you open in Claude Code, Anthropic's assistant "
        "that can run programs on your computer. It looks after the devices on your home or small-office network.</p>"
        % e(F["pitch"]),
        pic("how-it-works.svg", "How it works"),
        "<h2>Before you start</h2>" + table(["You need", "Notes"], [
            ["A UniFi console", "A Dream Machine, Dream Router, Cloud Gateway or Cloud Key, or a UniFi Network server you run yourself"],
            ["A Claude plan with Claude Code", "Pro, Max or higher, or a team plan. The free plan doesn't include it. The agent's work counts towards your plan's usage"],
            ["A computer on that network", "Windows, macOS or Linux. Tested on one Windows 11 PC; not yet used on a Mac"],
            ["Admin access to your console", "To make an account for the agent"],
            ["Python " + F["python"] + " or newer", "Step 4 helps you install it. Setup then fetches what the connectors need, Python 3.13 included, into the folder"]], ["34%", "66%"], keep=True)
        + note("Good to know:", "What the agent reads on your network (device names, addresses, settings) becomes part of "
               "the conversation with Claude, which is sent to Anthropic's servers. Passwords are typed in your own "
               "terminal and stored in the folder, not encrypted. Network Agent also updates itself; <code>python scripts/update.py --off</code> stops that."),
        "<h2>The steps</h2>"]
    for i in range(4):
        parts.append(step(i + 1, s[i][0], details[i]))
    parts.append(pic("setup-terminal.png", "Part of what the setup program prints, from a made-up dry run. The file names are for the record; you only answer its questions", "100%"))
    parts.append(account)
    parts.append("<h2>After setup</h2>")
    rest = [
        "<p>A session is one conversation in Claude Code. %s A connector is the small program that lets the agent talk to one kind of device.</p>" % e(s[4][1]),
        "<p>Type %s. %s</p><p>For each password it needs, you get a line like this. It needs a terminal that is open in the folder: on Windows right click an empty spot in the folder and choose <b>Open in Terminal</b>.</p>%s"
        % (code("/first-scan"), e(s[5][1]), block("python setup/connectors.py configure <name>")),
        "<p>%s</p>" % e(s[6][1]),
        "<p>Type %s. %s It builds this from your own devices and keeps it in %s. A device that no connector fits is "
        "offered one through %s.</p>" % (code("/maps"), e(s[7][1]), code("local/maps/"), code("/new-connector")),
        "<p>Type %s. %s, for example to switch something on. Every device ends up as reachable, waiting for you, or "
        "without a way in. While changes are off, it puts no key on a device.</p>" % (code("/reach"), e(s[8][1]).rstrip(".")),
        "<p>%s You are set up. From now on, just say what you want, for example &ldquo;why is the Wi-Fi slow in the "
        "garage?&rdquo;</p>" % e(s[9][1]),
    ]
    for i, body in enumerate(rest):
        parts.append(step(i + 5, s[i + 4][0], body))
    parts.append(
        "<h2>Prefer buttons?</h2><p>From step 4 on you can type %s instead. Its Setup tab goes through the "
        "same steps and has a button for the next one. The screen needs Claude Code %s or newer in a terminal; the "
        "desktop app and VS Code extension show it too.</p>" % (code("/control"), F["claude_code_for_screen"])
        + pic("screen-setup-light.png", "The Setup tab on a new folder (drawn from the screen's own code; your app looks a little different)", "76%"))
    parts.append(
        "<h2>If something goes wrong</h2><p>Type the lines below in a terminal that is open in the folder: on Windows right click an "
        "empty spot in it and choose <b>Open in Terminal</b>; on macOS and Linux type <code>cd </code>, drag the folder in and press Enter.</p>" + table(["What you see", "What to do"], [
            ["&ldquo;No UniFi console showed itself&rdquo;", "Check the address in a browser. Is this computer on the same network?"],
            ["The console refuses the sign-in", "It must be a local account without two-step sign-in. Check the password before you type it again, because many wrong ones lock the account for a while: " + code("python setup/connectors.py configure unifi-network")],
            ["A tool isn't there in the session", "Start a new session, and approve the connector when Claude Code asks"],
            ["The internet is down after a change", "The agent is gone too. What it changed, and how to undo it, is in <code>network/changelog/</code>, text files on this computer. Undo it on the device's own page"],
            ["%s isn't there" % code("/control"), "Open the folder that has README.md directly in it, say yes to trusting it, start a new session"]],
            ["38%", "62%"])
        + "<p>More in the <a href='%s/blob/main/docs/Full-guide.pdf'>Full guide</a> and %s. To remove the agent again, see "
        "the Full guide.</p>" % (REPO, web("SETUP.md", "SETUP.md")))
    return "".join(parts)


# ---------------------------------------------------------------- Full guide
def full_guide():
    connector_cards = "".join(
        "<section class='card'><h3><a href='%s/blob/main/connectors/archive/%s/README.md'><code>%s</code></a> "
        "<span class='tag'>%s</span></h3><p>%s</p>%s</section>" % (
            REPO, c["name"], c["name"], "installs another project's program" if c["kind"] == "recipe" else "this project's code",
            e(c["serves"]), "<dl><dt>You need</dt><dd>%s</dd><dt>Changes</dt><dd>%s</dd><dt>Watch out</dt><dd>%s</dd>"
            "<dt>Tried</dt><dd>%s</dd></dl>" % (e(c["needs"]), e(c["changes"]), e(c["risk"]), e(c["tried"])))
        for c in F["connectors"])
    contents = ["The control screen", "Every command", "Tools for a terminal", "Connectors", "Ways in",
                "Passwords and privacy", "Updates", "Undoing changes", "Removing it", "Common problems", "Not tried yet"]
    parts = ["""<header class="cover"><img src="%s"><h1>Full guide</h1>
<p class="sub">Network Agent %s. Everything it does, and how to undo it.</p></header>""" % (
        (DOCS / "images" / "logo.svg").as_uri(), VERSION),
        "<p>%s New to it? Read <a href='%s/blob/main/docs/Getting-started.pdf'>Getting started</a> first.</p>" % (e(F["pitch"]), REPO),
        "<ol class='toc'>%s</ol>" % "".join("<li><a href='#s%d'>%s</a></li>" % (i, e(t)) for i, t in enumerate(contents)),
        WARNING,
        "<p class='fine'>Free to use, change, customise and share, never for sale: %s. No warranty. A community project, not affiliated "
        "with or endorsed by Ubiquiti, any other device maker or Anthropic. The three UniFi recipes install "
        "%s by sirkirby and contributors (MIT): unifi-network-mcp 0.62.1, unifi-access-mcp 0.15.1, unifi-protect-mcp 0.22.1.</p>" % (
            web("LICENSE", "MIT with the Commons Clause"), "<a href='https://github.com/sirkirby/unifi-mcp'>unifi-mcp</a>")]

    def h2(i, brk=True):
        return "<h2 id='s%d'%s>%s</h2>" % (i, " class='break'" if brk else "", e(contents[i]))

    parts += [h2(0),
        "<p>Type %s in the folder and a screen with lights and buttons opens. It is another way to use the same agent: "
        "the chat and all commands work as before. A press counts like typing the request. While changes are off, "
        "<b>Edit</b> sends nothing and shows you the switch; after other buttons the agent changes nothing on your network.</p>" % code("/control"),
        pic("screen-home-light.png", "Home, with made-up devices (drawn from the screen's own code)", "68%"),
        table(["Tab", "What it does"], [["<b>%s</b>" % e(a), e(b)] for a, b in F["screen_tabs"]], ["18%", "82%"]),
        "<p><b>Lights:</b> green was proved just now, yellow answers but isn't proved, red is off or failing.</p>"
        "<p><b>Where it opens:</b> the Claude desktop app (Code tab), the VS Code extension, and a terminal from Claude "
        "Code %s on. <b>Passwords</b> have no field on it: it shows the line for your own terminal. To remove it, delete "
        "the folder %s and start a new session.</p>" % (F["claude_code_for_screen"], code(".claude/skills/network-agent-screen")),
        h2(1), "<p>Type these in Claude Code. You can also just say what you want.</p>",
        table(["Command", "What it does"], [[code(a), e(b)] for a, b in F["commands"]], ["24%", "76%"]),
        "<h3>Helpers the agent calls by itself</h3>",
        table(["Helper", "Kind", "What it does"], [[code(a), e(b), e(c)] for a, b, c in F["helpers"]], ["27%", "17%", "56%"]),
        "<h3>Examples to type</h3><ul><li>&ldquo;What is connected to the guest Wi-Fi?&rdquo;</li><li>&ldquo;Which devices "
        "have a firmware update waiting?&rdquo;</li><li><code>/diagnose the wifi keeps dropping in the garage</code></li>"
        "<li><code>/create a guest Wi-Fi that only reaches the internet</code></li></ul><p>More: %s.</p>" % web("RECIPES.md", "RECIPES.md"),
        h2(2, False), "<p>Mostly the agent runs these, or gives you the whole line. To type one yourself, open a terminal in the folder: on Windows right click an empty spot in it and choose <b>Open in Terminal</b>; on macOS and Linux type <code>cd </code>, drag the folder in and press Enter.</p>",
        table(["Tool", "What it does"], [[code(a), e(b)] for a, b in F["tools"]], ["38%", "62%"]),
        h2(3), "<p>A connector lets the agent talk to one kind of device. All fourteen are in the folder, switched off; "
        "setup switches on the first and %s adds those that fit. Turn one on or off with %s. <b>Tried</b> says honestly "
        "how far each has been used.</p>" % (code("/first-scan"), code("python setup/connectors.py")),
        connector_cards,
        "<h3>What the UniFi connectors can't show</h3>",
        table(["Ask about", "What you get", "Better"], [
            ["clients on Wi-Fi", "network name, channel and signal can be missing or &ldquo;Unknown&rdquo;", "the details of one client, or the console's page"],
            ["where a client is", "the last access point can be an old one", "go by it only while the client is connected"],
            ["how many switches there are", "the count can differ from the device list", "the device list"],
            ["is a door locked or open", "neither the lock nor the door's position", "the door events, or the Access page"],
            ["visitors", "nothing without an API key made in Access", "add that key with " + code("configure unifi-access")],
            ["the alarm", "an error (400) while the console's global alarm manager is on", "the console's page"]],
            ["24%", "44%", "32%"]),
        h2(4), "<p>The agent picks the best way in for the job.</p>",
        table(["Way in", "What it is", "Good for"], [["<b>%s</b>" % e(a), e(b), e(c)] for a, b, c in F["ways_in"]], ["18%", "48%", "34%"]),
        "<p>SSH: Ubiquiti advises against using it on UniFi gear unless its support asks, because a mistake there can "
        "break your setup. You don't have to allow it: the UniFi connectors work without it.</p>",
        h2(5, False),
        table(["Where", "What is in it"], [
            [code("local/secrets/<connector>.json"), "the passwords and API keys of a connector"],
            [code("local/secrets/ssh-<device>.json"), "the password of a device that refuses SSH keys"],
            [code("local/keys/"), "the agent's own SSH key"],
            [code(".env"), "the key that signs changes, your answer about changes, optional API keys"],
            [code("network/"), "a map of your network; its snapshots can hold accounts and passwords"]], ["42%", "58%"]),
        "<p>These are plain files, <b>not encrypted</b>, readable by your user account. Don't put the folder in a shared "
        "or synced folder, and don't zip it for someone else. What the agent reads is sent to Claude on Anthropic's "
        "servers. A rule stops Claude's file reader from opening the password files; it is a rule, not a wall. Details: "
        "%s.</p>" % web("SECURITY.md", "SECURITY.md"),
        h2(6),
        "<p>From 1.1.2 on, Network Agent updates itself. A folder made with git clone, or a computer that can't check signatures, is only told about a release.</p><ul>"
        "<li><b>From where:</b> the published releases of this repository, over HTTPS to GitHub, nowhere else. Each release has a SHA-256 checksum and a signature; one that doesn't match is refused.</li>"
        "<li><b>When:</b> it looks at most once a day, and installs at the next new session, not while another session is open in the folder.</li>"
        "<li><b>What it touches:</b> the project's files and the copies of the connectors you switched on. Settings, passwords, map, logs and %s stay. A project file you changed is saved in %s first. It never switches changes on.</li>"
        "<li><b>Packages:</b> a new version's packages for your connectors are downloaded without asking again.</li></ul>" % (
            code("connectors/mine/"), code("local/saved/"))
        + table(["To", "Run"], [["stop updates", code("python scripts/update.py --off") + " (or the switch on the Setup tab)"],
                                 ["start them again", code("python scripts/update.py --on")],
                                 ["see how things stand", code("python scripts/update.py --status")],
                                 ["look and install now", code("python scripts/update.py")],
                                 ["go back to the version before", code("python scripts/update.py --undo")],
                                 ["rebuild what a new version needs", code("python scripts/update.py --renew") + " (with Claude Code closed)"]],
                        ["40%", "60%"])
        + note("Coming from v1 or v1.1:", "those have no updater. See <a href='%s/blob/main/docs/Whats-new-1.1.2.pdf'>What's new</a>." % REPO),
        h2(7),
        "<p>Every change the agent makes through a connector or over SSH is logged in %s (%s, and %s for SSH), and the "
        "agent writes what was there before, what is there now and how to undo it in %s. A change made in the browser or "
        "through a device's own API is only in the changelog, if the agent wrote it down.</p>" % (
            code("local/logs/"), code("mutations.jsonl"), code("reach.jsonl"), code("network/changelog/"))
        + table(["To undo", "How"], [
            ["a change you know about", "Say &ldquo;undo that&rdquo;, or use the undo button on the control screen's Log tab. Check the result yourself."],
            ["UniFi network settings", "Before a big change type %s; later %s puts them back. Masked passwords stay as they are." % (code("/snapshot"), code("/rollback"))],
            ["an update of this folder", code("python scripts/update.py --undo")],
            ["letting it change things", code("python setup/setup.py --changes off") + ". Connectors refuse changes from the next session on, so close the open one; for SSH, the browser and a device's own API it is an instruction, not a lock"],
            ["a connector", code("python setup/connectors.py archive <name>") + " (also deletes its saved password)"],
            ["the key on a device", code("python setup/reach.py remove <device>")]], ["32%", "68%"])
        + "<p>Undoing a change on your network, or taking a key off a device, needs changes switched on. A snapshot only covers UniFi network settings. Some things can't be put back, such as deleted recordings.</p>",
        h2(8, False), "<p>Do this while the agent still has its links, so nothing of it stays behind on your devices.</p><ol>"
        "<li>Run %s, then %s for each device. That takes the key off, and needs changes switched on: %s. For UniFi access points and switches it tells you how to remove the key yourself.</li>"
        "<li>Delete the agent's local account on your console, and any API key you made for it.</li>"
        "<li>Switch SSH off again on devices where you turned it on only for this.</li>"
        "<li>Close Claude Code and delete the folder. Passwords, keys, map, logs and everything setup installed are inside it.</li>"
        "<li>Delete Claude Code's own copy of the conversations: in %s in your home folder, the folder named after this one's path. The screen's last lights are in %s there, in a file with %s in its name.</li></ol>"
        "<p>Python stays, because other programs may use it. Changes made to your network stay too: undo what you want to before you delete the folder.</p>" % (
            code("python setup/reach.py list"), code("python setup/reach.py remove <device>"), code("python setup/setup.py --changes on"),
            code(".claude/projects/"), code(".claude/plugins/store/"), code("network-agent-screen")),
        h2(9),
        table(["What you see", "What to do"], [
            ["&ldquo;No UniFi console showed itself&rdquo;", "Check the address in a browser. Same network?"],
            ["The console refused the sign-in", "A local account without two-step sign-in. Then " + code("python setup/connectors.py configure unifi-network")],
            ["A connector says its sign-in was rejected and it stopped trying", "Run " + code("configure <name>") + ". A new password clears the lock. If the old one was right: " + code("python connectors/common/launch.py <name> --clear-lockout") + ". Then a new session"],
            ["&ldquo;not enabled: needs ...&rdquo;", "Run the " + code("configure") + " line shown next to it, in your own terminal"],
            ["&ldquo;no answer this time&rdquo;", "Read the reason behind it, then check again"],
            ["&ldquo;sign-in failed on ...&rdquo;", "Correct the password with " + code("configure <name>") + ", or " + code("test <name>") + " again if the device was away"],
            ["&ldquo;its environment is missing&rdquo;", "Did you move the folder? " + code("python setup/connectors.py activate <name>")],
            ["&ldquo;is still in use&rdquo;", "Close Claude Code and run the line again"],
            [code("/control") + " isn't there", "Open the folder itself (the one with README.md), trust it, start a new session. In a terminal " + code("claude --version") + " must be " + F["claude_code_for_screen"] + " or newer"],
            ["A tool isn't there", "Start a new session and approve the connector"],
            ["The agent says nothing works", "If your internet is down, so is the agent. Look in <code>network/changelog/</code> and undo the last change on the device's own page"]], ["36%", "64%"]),
        h2(10, False), "<ul>"
        "<li>Tested on one Windows 11 PC. The setup tools and automatic checks were also tried on Linux without a real device. Nobody has used it on a Mac.</li>"
        "<li>Updating passed from the real GitHub on one Windows PC, in test folders with made-up settings. Not tried yet: a Mac, and the background update inside a live Claude Code session.</li>"
        "<li>The option maps and six connectors (unifi-console, unifi-cloud, unifi-options, home-assistant, mac, vpn) have only met stand-ins.</li>"
        "<li>The control screen is new; automatic tests press every button, with made-up answers.</li>"
        "<li>On one real network, seven of the eight older connectors signed in and read, with changes off. huawei-ont was only tried with made-up settings. No connector has made a change on a real device.</li>"
        "<li>unifi-talk, unifi-console, ht813 and huawei-ont have no official way in and work the way the device's web page does; an update or another model can break them.</li>"
        "<li>Your modem's settings can be read, but changing them usually has to happen on its web page.</li>"
        "<li>SSH needs a device that offers it; most phones and TVs don't.</li>"
        "<li>The agent can be wrong, as any AI can.</li></ul>"]
    return "".join(parts)


# ---------------------------------------------------------------- What's new
def whats_new():
    new = ["unifi-console", "unifi-cloud", "unifi-options", "home-assistant", "mac", "vpn"]
    by_name = {c["name"]: c for c in F["connectors"]}
    return "".join(["""<header class="cover small"><img src="%s"><h1>What's new in %s</h1>
<p class="sub">For people coming from v1 or v1.1.</p></header>""" % ((DOCS / "images" / "logo.svg").as_uri(), VERSION),
        "<h2>The one step you take</h2><p>v1 and v1.1 have no updater, so do this once. You need Python %s or newer. Close "
        "Claude Code, open a terminal in your Network Agent folder, and run one line.</p><p><b>Windows (PowerShell):</b></p>%s"
        "<p><b>macOS and Linux:</b></p>%s" % (F["python"], block(ONE_STEP_WIN), block(ONE_STEP_UNIX)),
        "<p>It keeps your settings, passwords, map, logs and connectors, renews the connectors you switched on, and saves "
        "any project file you had changed. Then start a new session; if Claude Code asks again whether you trust the "
        "folder, say yes, and type %s.</p>" % code("/maps"),
        note("Then it updates itself.", "From this version on, new releases are installed at the start of a session, after "
             "their checksum and signature are checked. To stop: " + code("python scripts/update.py --off") + ", or the "
             "switch on the control screen. " + code("python scripts/update.py --undo") + " goes back.", "warn"),
        "<h2 class='break'>What's new</h2><ul>"
        "<li><b>It updates itself.</b> Your settings, passwords, map, logs and your own connectors stay as they are.</li>"
        "<li><b>It knows where each option is.</b> Every connector has <code>find_option</code> and <code>refresh_map</code>. "
        "Type <code>/maps</code> once, and the maps are built from your own devices.</li>"
        "<li><b>Six new connectors</b> (below).</li>"
        "<li><b>Truer lights</b> in the startup table, a confirmation that works only once, and saving an HT813 page no "
        "longer empties the WAN blacklist.</li></ul>",
        table(["New connector", "What it does"], [[code(n), e(by_name[n]["serves"])] for n in new], ["28%", "72%"]),
        note("Not tried yet:", "no connector has made a change on a real device. The option maps and these six connectors have only met stand-ins, not real devices. "
             "Updating was tried from the real GitHub on one Windows PC, with made-up settings: the one step from v1.1, and a copy that updated itself. Not tried yet: a Mac, and the background update inside a live Claude Code session. See the <a href='%s/blob/main/docs/Full-guide.pdf'>"
             "Full guide</a>." % REPO)])


CSS = """
@page { size: A4; margin: 18mm 16mm 18mm 16mm }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact }
body { font: 10.5pt/1.5 'Segoe UI', 'Noto Sans', 'DejaVu Sans', sans-serif; color: #17222d; margin: 0 }
h1 { font-size: 27pt; line-height: 1.15; margin: 4mm 0 2mm; color: #0B2A3C }
h2 { font-size: 16pt; color: #0B2A3C; border-bottom: 2.5px solid #0E8F87; padding-bottom: 1.5mm; margin: 7mm 0 3mm; break-after: avoid }
h2.break { break-before: page; margin-top: 0 }
h3 { font-size: 11.5pt; color: #0B2A3C; margin: 4mm 0 1.5mm; break-after: avoid }
p { margin: 0 0 2.5mm; orphans: 3; widows: 3 }
ul, ol { margin: 0 0 3mm; padding-left: 6mm } li { margin-bottom: 1mm }
a { color: #0E706A; text-decoration: none }
code { font: 9pt 'Cascadia Mono', 'Consolas', 'DejaVu Sans Mono', monospace; background: #eef2f5; border-radius: 3px; padding: 0 1mm; overflow-wrap: anywhere }
pre { font: 8.8pt/1.45 'Cascadia Mono', 'Consolas', monospace; background: #0B2A3C; color: #eafaf6; border-radius: 2mm; padding: 3mm 4mm; white-space: pre-wrap; overflow-wrap: anywhere; break-inside: avoid }
table { border-collapse: collapse; width: 100%; margin: 1mm 0 4mm; font-size: 9.5pt; table-layout: fixed }
th { text-align: left; background: #0B2A3C; color: #fff; padding: 1.6mm 2.2mm; font-weight: 600 }
td { border-bottom: 1px solid #d7dde4; padding: 1.6mm 2.2mm; vertical-align: top; overflow-wrap: break-word }
tr { break-inside: avoid } thead { display: table-header-group }
.keep { break-inside: avoid }
figure { margin: 3mm 0 4mm; text-align: center; break-inside: avoid }
figure img { max-width: 100%; max-height: 190mm; object-fit: contain }
figcaption { font-size: 8.5pt; color: #63707e; margin-top: 1mm }
.cover { border-bottom: 1px solid #d7dde4; padding-bottom: 4mm; margin-bottom: 4mm }
.cover img { width: 22mm; height: 22mm }
.cover.small img { width: 16mm; height: 16mm }
.sub { font-size: 12.5pt; color: #56636f; margin: 0 }
.note, .warn { border-radius: 2mm; padding: 2.5mm 3.5mm; margin: 3mm 0; break-inside: avoid }
.note { background: #e8f5f2; border-left: 3px solid #0E8F87 }
.warn { background: #fdf3e2; border-left: 3px solid #E9A23B }
.step { position: relative; padding-left: 13mm; margin: 0 0 2mm; break-inside: avoid }
.step h3 { margin-top: 1mm; font-size: 12.5pt }
.num { position: absolute; left: 0; top: 0; width: 9mm; height: 9mm; line-height: 9mm; text-align: center; border-radius: 50%; background: #0E8F87; color: #fff; font-weight: 700; margin-top: 1mm }
.card { break-inside: avoid; border: 1px solid #d7dde4; border-radius: 2mm; padding: 2mm 3.5mm; margin-bottom: 2.5mm }
.card h3 { margin: 0 0 .5mm } .card p { margin: 0 0 1mm }
.tag { font-size: 8pt; font-weight: 400; color: #63707e; margin-left: 2mm }
dl { display: grid; grid-template-columns: 22mm 1fr; gap: 0 2mm; margin: 0; font-size: 9pt }
dt { color: #63707e } dd { margin: 0 }
.toc { columns: 2; margin-bottom: 4mm }
.fine { font-size: 8.5pt; color: #63707e; margin-top: 6mm }
"""

FOOTER = ('<div style="width:100%%;font-family:Segoe UI,sans-serif;font-size:7.5pt;color:#8793a0;padding:0 16mm;'
          'display:flex;justify-content:space-between"><span>Network Agent %s &middot; %s</span>'
          '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')


def launch(play):
    for channel in ("msedge", "chrome", None):
        try:
            return play.chromium.launch(channel=channel) if channel else play.chromium.launch()
        except Exception:  # try the next browser
            continue
    sys.exit("make_pdfs: no Chromium browser found")


def main():
    documents = (("Getting-started.pdf", "Getting started", getting_started()),
                 ("Full-guide.pdf", "Full guide", full_guide()),
                 ("Whats-new-1.1.2.pdf", "What's new in " + VERSION, whats_new()))
    with tempfile.TemporaryDirectory(prefix="na-pdfs-", ignore_cleanup_errors=True) as temp, sync_playwright() as play:
        browser = launch(play)
        for name, title, body in documents:
            source = Path(temp) / (name + ".html")
            source.write_text("<!doctype html><html lang='en'><meta charset='utf-8'><title>Network Agent: %s</title><style>%s</style><body>%s</body></html>"
                              % (e(title), CSS, body), encoding="utf-8")
            page = browser.new_page()
            page.goto(source.as_uri())
            page.wait_for_load_state("networkidle")
            raw = Path(temp) / name
            page.pdf(path=str(raw), format="A4", print_background=True, prefer_css_page_size=True, outline=True, tagged=True,
                     display_header_footer=True, header_template="<span></span>", footer_template=FOOTER % (VERSION, title))
            page.close()
            # Only a title and the public author name go out; nothing about the computer that made it.
            made = pymupdf.open(raw)
            made.set_metadata({"title": "Network Agent: " + title, "author": "qSbinA"})
            made.del_xml_metadata()
            made.save(DOCS / name, garbage=3, deflate=True)
            print("%-22s %2d pages %7d bytes" % (name, made.page_count, (DOCS / name).stat().st_size))
            made.close()
        browser.close()


if __name__ == "__main__":
    main()
