#!/usr/bin/env python3
"""Makes the pictures in docs/images/. Nothing is captured from a real screen and no device is contacted.

  python docs/make_pictures.py

The control screen is drawn from its own code (screen_tree.mjs) in a made-up folder, and the drawing is
laid out as a web page and photographed. The setup picture shows what setup.py really prints in a dry run
with the made-up answers of setup/example-answers.json. Needs Node, Playwright for Python and a Chromium
browser (Microsoft Edge or Chrome will do).
"""

import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

DOCS = Path(__file__).resolve().parent
ROOT = DOCS.parent
OUT = DOCS / "images"

THEMES = {
    "light": {"bg": "#ffffff", "frame": "#f4f6f8", "edge": "#d7dde4", "text": "#17222d", "dim": "#63707e",
              "success": "#1a7f4b", "warning": "#a86700", "error": "#c4362c", "suggestion": "#2f5fd0",
              "claude": "#0e7a73", "button": "#eef1f5", "primary": "#0e7a73", "onprimary": "#ffffff", "inactive": "#c3ccd5"},
    "dark": {"bg": "#161b22", "frame": "#0f141a", "edge": "#313a45", "text": "#e6edf3", "dim": "#97a3b0",
             "success": "#4cc48a", "warning": "#e5a93d", "error": "#f07167", "suggestion": "#7ea6ff",
             "claude": "#4fd1c5", "button": "#222a34", "primary": "#1f9e95", "onprimary": "#ffffff", "inactive": "#3b4654"},
}


def launch(play):
    for channel in ("msedge", "chrome", None):
        try:
            return play.chromium.launch(channel=channel) if channel else play.chromium.launch()
        except Exception:  # try the next browser
            continue
    sys.exit("make_pictures: no Chromium browser found")


def made_up_folder(target, fresh):
    """A copy of the project with a made-up home in it: what the screen would read on a set-up computer."""
    names = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.decode().split("\0")
    for name in filter(None, names):
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target / name)
    if fresh:
        return
    local = target / "local"
    local.mkdir(exist_ok=True)
    (local / "first-run.json").write_text(json.dumps({"done": ["setup", "first-scan", "maps", "reach"], "next": "", "optimize_offered": True}))
    (local / "links.json").write_text(json.dumps([
        {"device": "office-server", "address": "192.0.2.50", "kind": "ssh", "type": "server", "user": "agent", "port": 22, "method": "key", "status": "works", "note": "", "last_ok": "2026-01-15"},
    ]))
    for name in ("unifi-network", "hikvision", "unifi-protect"):
        shutil.copytree(target / "connectors" / "archive" / name, target / "connectors" / "active" / name)


def css_of(props, theme):
    """The layout words of the screen (character cells and lines) as CSS."""
    style = []
    kind_box = True
    cells = {"width": "width", "minWidth": "min-width", "columnGap": "column-gap", "paddingLeft": "padding-left",
             "marginLeft": "margin-left",
             "paddingRight": "padding-right", "paddingLeft": "padding-left"}
    for key, css in cells.items():
        if key in props:
            style.append("%s:%sch" % (css, props[key]))
    if "paddingX" in props:
        style.append("padding-left:%sch;padding-right:%sch" % (props["paddingX"], props["paddingX"]))
    if "marginTop" in props:
        style.append("margin-top:%sem" % (props["marginTop"] * 1.1))
    if props.get("flexDirection") == "column":
        style.append("flex-direction:column")
    if "flexWrap" in props:
        style.append("flex-wrap:%s" % props["flexWrap"])
    if props.get("flexShrink") == 0:
        style.append("flex-shrink:0")
    if "borderStyle" in props:
        color = theme.get(props.get("borderColor"), theme["inactive"])
        style.append("border:1.5px solid %s;border-radius:9px;padding-top:.35em;padding-bottom:.35em;box-sizing:border-box" % color)
    return ";".join(style) if kind_box else ""


def to_html(node, theme):
    if isinstance(node, str):
        return html.escape(node)
    props, kids = node["props"], "".join(to_html(c, theme) for c in node["children"])
    kind = node["type"]
    if kind == "Box":
        return '<div class="box" style="%s">%s</div>' % (css_of(props, theme), kids)
    if kind == "Text":
        style = []
        if props.get("color") in theme:
            style.append("color:%s" % theme[props["color"]])
        if props.get("dimColor"):
            style.append("color:%s" % theme["dim"])
        if props.get("bold"):
            style.append("font-weight:700")
        cls = "cut" if props.get("wrap") == "truncate" else "text"
        return '<span class="%s" style="%s">%s</span>' % (cls, ";".join(style), kids)
    if kind == "Button":
        label = html.escape(props.get("label", ""))
        if kids:  # a card or a list line draws itself
            return '<div class="bare">%s</div>' % kids
        if props.get("plain"):
            return '<span class="tab%s">%s</span>' % (" off" if props.get("dimColor") else "", label)
        cls = "btn primary" if props.get("variant") == "primary" else "btn"
        return '<span class="%s">%s</span>' % (cls, label)
    if kind == "Input":
        return '<div class="input"><b>%s</b> <span>%s</span></div>' % (html.escape(props.get("label", "")), html.escape(props.get("placeholder", "")))
    return kids


def page_of(body, theme, columns, title):
    t = theme
    return """<!doctype html><meta charset="utf-8"><style>
html,body{margin:0;background:%(frame)s}
body{padding:26px;display:inline-block}
.window{background:%(bg)s;border:1px solid %(edge)s;border-radius:14px;overflow:hidden;color:%(text)s}
.bar{padding:9px 16px;border-bottom:1px solid %(edge)s;color:%(dim)s;font:13px 'Segoe UI',system-ui,sans-serif}
.screen{width:%(columns)sch;padding:14px 18px 18px;font:14px/1.5 'Cascadia Mono','Consolas','DejaVu Sans Mono',monospace}
.screen>.box{flex-direction:column}
.box{display:flex;flex-direction:row;min-width:0}
.box>.box:empty{display:none}
span{white-space:pre-wrap}
.cut{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;display:block}
.tab{font-weight:700}.tab.off{font-weight:400;color:%(dim)s}
.btn{display:inline-block;background:%(button)s;border:1px solid %(edge)s;border-radius:6px;padding:0 .9ch;margin:2px 0;white-space:nowrap;align-self:flex-start}
.btn.primary{background:%(primary)s;border-color:%(primary)s;color:%(onprimary)s}
.bare{min-width:0}
.input{margin-top:.5em;border:1px solid %(edge)s;border-radius:6px;padding:.25em 1ch}
.input span{color:%(dim)s}
</style><div class="window"><div class="bar">%(title)s</div><div class="screen">%(body)s</div></div>""" % dict(
        t, columns=columns + 2, body=body, title=html.escape(title))


def terminal_page(lines):
    body = "\n".join(html.escape(line) for line in lines)
    return """<!doctype html><meta charset="utf-8"><style>
html,body{margin:0;background:#f4f6f8}body{padding:26px;display:inline-block}
.window{background:#0f141a;border:1px solid #313a45;border-radius:14px;overflow:hidden;color:#e6edf3;width:720px}
.bar{padding:9px 16px;border-bottom:1px solid #313a45;color:#97a3b0;font:13px 'Segoe UI',system-ui,sans-serif}
pre{margin:0;padding:16px 20px;font:13.5px/1.55 'Cascadia Mono','Consolas','DejaVu Sans Mono',monospace;white-space:pre-wrap}
</style><div class="window"><div class="bar">Your own terminal: what setup prints (made-up example, a dry run)</div><pre>%s</pre></div>""" % body


def dry_run_lines(work):
    folder = work / "demo"
    made_up_folder(folder, fresh=True)
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", NETWORK_AGENT_UPDATING="1")
    env.pop("HOME_AGENT_REPO", None)
    done = subprocess.run([sys.executable, "setup/setup.py", "--answers", "setup/example-answers.json", "--dry-run"],
                          cwd=folder, capture_output=True, env=env, timeout=120)
    text = done.stdout.decode("utf-8", "replace")
    for spelled in (str(folder), str(folder).replace("\\", "/"), str(folder.resolve()), str(folder.resolve()).replace("\\", "/")):
        text = text.replace(spelled, "C:/Network-Agent")
    lines = ["> python setup/setup.py"]
    for line in text.replace("C:/Network-Agent\\", "C:/Network-Agent/").replace("scripts\\update.py", "scripts/update.py").splitlines():
        if line.startswith("== 5."):  # the table of the next step is wider than a page
            break
        if not line.startswith("note     Claude Code"):  # says which version this computer has
            lines.append(line)
    at = next(i for i, line in enumerate(lines) if line.startswith("== 3."))
    lines = lines[:2] + ["...what it checked on your computer, and the files it made, then:", ""] + lines[at:]
    lines.append("...then the connection table, and: start a new session, type /first-scan.")
    home = str(Path.home())
    if any(home.lower() in line.lower() or home.replace("\\", "/").lower() in line.lower() for line in lines):
        sys.exit("make_pictures: a path of this computer is in the setup output")
    return lines


def shoot(browser, markup, target, scale=2):
    page = browser.new_page(viewport={"width": 1400, "height": 900}, device_scale_factor=scale)
    page.set_content(markup)
    page.locator("body").screenshot(path=str(target))
    page.close()


def main():
    OUT.mkdir(exist_ok=True)
    columns = 108
    with tempfile.TemporaryDirectory(prefix="na-pictures-", ignore_cleanup_errors=True) as temp, sync_playwright() as play:
        work = Path(temp)
        browser = launch(play)
        for view, themes, cols in (("home", ("light", "dark"), columns), ("setup", ("light",), 84)):
            folder = work / view
            made_up_folder(folder, fresh=view == "setup")
            done = subprocess.run(["node", str(DOCS / "screen_tree.mjs"), str(folder), view, str(cols)], capture_output=True)
            if done.returncode:
                sys.exit("make_pictures: " + done.stderr.decode("utf-8", "replace")[-800:])
            tree = json.loads(done.stdout)
            for name in themes:
                markup = page_of(to_html(tree, THEMES[name]), THEMES[name], cols, "Network Agent: the control screen (made-up devices)")
                shoot(browser, markup, OUT / ("screen-%s-%s.png" % (view, name)))
        terminal = dry_run_lines(work)
        (work / "terminal.txt").write_text("\n".join(terminal), encoding="utf-8")
        shoot(browser, terminal_page(terminal), OUT / "setup-terminal.png")
        # The social preview for GitHub: 1280 x 640
        logo = (OUT / "logo.svg").read_text(encoding="utf-8")
        shot = (OUT / "screen-home-dark.png").as_uri()
        social = work / "social.html"
        social.write_text("""<!doctype html><meta charset="utf-8"><style>
html,body{margin:0}body{width:1280px;height:640px;overflow:hidden;background:#0B2A3C;color:#fff;font-family:'Segoe UI',system-ui,sans-serif;position:relative}
.left{position:absolute;left:64px;top:96px;width:520px}.left svg{width:112px;height:112px;border:2px solid #24485c;border-radius:28px}
h1{font-size:68px;margin:28px 0 12px;letter-spacing:-1px}p{font-size:29px;line-height:1.35;margin:0;color:#cfe8e2}
.foot{margin-top:34px;font-size:22px;color:#7FE0C8}
img{position:absolute;left:620px;top:70px;width:900px;border-radius:14px;box-shadow:0 24px 70px rgba(0,0,0,.55)}
</style><div class="left">%s<h1>Network Agent</h1><p>It finds every device on your network and looks after them with you.</p>
<div class="foot">Runs in Claude Code &middot; Windows, macOS, Linux</div></div><img src="%s">""" % (logo, shot), encoding="utf-8")
        page = browser.new_page(viewport={"width": 1280, "height": 640})
        page.goto(social.as_uri())
        page.wait_for_load_state("networkidle")
        page.screenshot(path=str(OUT / "social-preview.png"))
        page.close()
        browser.close()
    for picture in sorted(OUT.glob("*.png")):
        print("%-28s %6d bytes" % (picture.name, picture.stat().st_size))


if __name__ == "__main__":
    main()
