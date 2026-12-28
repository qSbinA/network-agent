"""How the option map of a Mac is read: macOS settings, its commands, launchd and Homebrew, Docker, mosquitto.

The scripts below run on the Mac with its Python and send back names only: a value in a settings file never leaves the Mac.
macOS itself says what its settings are: every pane ships the list of words that the search field in System Settings uses.
What isn't installed (Docker, Homebrew, mosquitto) is skipped.
"""
import base64
import json
import re
import shlex

import option_map
import server as m

LOOK_NEXT = {
    "tools": "mac_services, mac_read_file for a config file, mac_run with the program's --help or man page",
    "api": "the program's own command: pmset -g, networksetup -printcommands, docker compose config --services, brew info",
    "web": "System Settings on the Mac itself, over Screen Sharing (its search field, top left), or Docker Desktop > Settings",
    "docs": "the maker's documentation: support.apple.com/guide/mac-help, docs.docker.com, mosquitto.org/man, docs.brew.sh",
}
SCREEN = "on the Mac's screen (Screen Sharing)"
MOSQ_DIRS = ("/opt/homebrew/etc/mosquitto", "/usr/local/etc/mosquitto")


def version():
    code, out = m._run("sw_vers -productVersion; sw_vers -buildVersion", timeout=15)
    found = re.fullmatch(r"([\d.]+)\s+(\w+)", out.strip())
    return "macOS %s (%s)" % found.groups() if found and not code else None


# ---------- reading ----------
def _py(script, timeout=60, **given):
    """A script on the Mac's Python. Without the command line tools /usr/bin/python3 would open a window to install them,
    so it is not started then."""
    text = "".join("%s=%r\n" % item for item in given.items()) + COMMON + script
    command = ('if [ "$(command -v python3)" = /usr/bin/python3 ] && ! xcode-select -p >/dev/null 2>&1; then echo NO-PYTHON; '
               "else python3 -c %s 2>/dev/null; fi" % shlex.quote(text))
    code, out = m._run(command, timeout)
    last = (out.split() or [""])[-1]
    if last == "NO-PYTHON":
        raise m.MacError("the Mac has no Python: run xcode-select --install on it, then refresh_map")
    if code or not last:
        raise m.MacError("the script on the Mac gave no answer (exit %s)" % code)
    return json.loads(base64.b64decode(last).decode("utf-8"))


def say(key):
    return re.sub(r"[\s._-]+", " ", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", key)).strip().lower()


def first(text, size=110):
    text = re.sub(r"\s+", " ", re.sub(r"\+?\d{7,}", "...", text or "")).strip(" -*#;")
    text = re.split(r"(?<=[a-z)\"'])(?<!e\.g)(?<!i\.e)[.?!:](?: |$)", text)[0]
    return text if len(text) <= size else text[:size].rsplit(" ", 1)[0] + "..."


SMALL = set("the and for this that with are not will can has have from its when which may use used using you your set setting option default "
            "value values true false yes all any only also than then there these they been being does into such other more one".split())


def more(text):
    return [w for w in dict.fromkeys(re.findall(r"[a-z][a-z0-9-]{2,}", re.sub(r"\d{6,}", " ", text or "").lower())) if w not in SMALL][:40]


COMMON = r'''
import base64,json,re,subprocess,glob,os,plistlib
def send(x): print(base64.b64encode(json.dumps(x).encode()).decode())
def sh(*a):
    try: p=subprocess.run(a,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    except OSError: return ""
    return re.sub(r".\x08","",p.stdout.decode("utf-8","replace"))
home=os.path.expanduser("~")
'''

PANES = r'''
E="/System/Library/ExtensionKit/Extensions/"
load=lambda p: plistlib.load(open(p,"rb"))
side=""
for p in glob.glob("/System/Applications/System Settings.app/Contents/Resources/Sidebar*.plist"): side+=json.dumps(load(p),default=str)
out=[]
for a in sorted(glob.glob(E+"*.appex")):
    try: info=load(a+"/Contents/Info.plist")
    except Exception: continue
    if "Settings.extension.ui" not in info.get("EXAppExtensionAttributes",{}).get("EXExtensionPointIdentifier",""): continue
    res=a+"/Contents/Resources/"
    try: name=load(res+"InfoPlist.loctable")["en"]["CFBundleDisplayName"]
    except Exception: name=info.get("CFBundleDisplayName","")
    terms=[]
    for f in glob.glob(res+"en.lproj/*.searchTerms"):
        try: d=load(f)
        except Exception:
            try: d=json.load(open(f))
            except Exception: d={}
        for anchor,v in d.items():
            for t in (v.get("localizableStrings") or []) if isinstance(v,dict) else []:
                if t.get("title") and not t.get("portableOnly"): terms.append([anchor,t["title"],t.get("index","")])
    try:
        t=load(res+"Localizable.loctable"); words=[v for v in (t.get("en") or t.get("en_GB") or {}).values() if isinstance(v,str)]
    except Exception: words=[]
    out.append([os.path.basename(a)[:-6],info["CFBundleIdentifier"],name,not side or info["CFBundleIdentifier"] in side,terms,words])
send([out,"No destinations" in sh("tmutil","destinationinfo")])
'''

COMMANDS = r'''
man=sh("man","pmset").split("SETTINGS\n",1)[-1].split("GETTING")[0]
pm=[[k," ".join(t.split())] for k,t in re.findall(r"^ {5}(\w+) - ((?:.+\n)(?: {5}(?!\w+ - ).+\n)*)",man,re.M)]
has=re.findall(r"^ (\w+) ",sh("pmset","-g","custom"),re.M)
ss=[[k," ".join(t.split())] for k,t in re.findall(r"^ {5}-set(\w+)[^\n]*\n((?: {8,}.+\n)+)",re.sub(r"\t","        ",sh("man","systemsetup")),re.M)]
fw=[[k," ".join(t.split())] for k,t in re.findall(r"^ --(set\w+|add|remove|blockapp|unblockapp) .*?(?:on \| off|<path>) +((?:.+\n)(?: {20,}.+\n)*)",sh("/usr/libexec/ApplicationFirewall/socketfilterfw","-h"),re.M)]
su=[[k," ".join(t.split())] for k,t in re.findall(r"^\s+(?:-\w \| )?(--[\w-]+)(?:\s+<\S+>)?\t+(.+)$",sh("softwareupdate","--help"),re.M)]
nw=re.findall(r"networksetup (-[A-Za-z0-9]+) ?([^\n]*)",sh("networksetup","-printcommands"))
tm=sorted(set(re.findall(r"tmutil ([a-z]+)",sh("tmutil","help"))))
ssh=sorted(set(re.findall(r"^#?([A-Z][A-Za-z]+) \S",open("/etc/ssh/sshd_config",errors="replace").read(),re.M))-{"This","See","The","Example","To","If"})
if not pm and not nw: raise SystemExit(1)
send({"pm":pm,"has":has,"ss":ss,"fw":fw,"su":su,"nw":nw,"tm":tm,"ssh":ssh})
'''

JOBS = r'''
jobs=[]
for d in (home+"/Library/LaunchAgents","/Library/LaunchAgents","/Library/LaunchDaemons"):
    for p in sorted(glob.glob(d+"/*.plist")):
        try: x=plistlib.load(open(p,"rb"))
        except Exception: continue
        if x.get("Label"): jobs.append([p,x["Label"],[k for k in x if k!="Label"],sorted(x.get("EnvironmentVariables") or {})])
try: brew=[b["name"] for b in json.loads(sh("brew","services","list","--json"))]
except (ValueError,OSError): brew=[]
send([jobs,brew])
'''

DOCKER = r'''
projects=[]
def run(*a): return subprocess.run(a,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL).stdout.decode("utf-8","replace")
mounts=set()
for p in json.loads(run("docker","compose","ls","-a","--format","json")):
    f=p["ConfigFiles"].split(",")[0]
    try: d=json.loads(run("docker","compose","-f",f,"config","--format","json"))
    except ValueError: continue
    keys=[]
    for s,v in d["services"].items():
        for k,x in v.items():
            if x is None or (k=="networks" and list(x)==["default"]): continue
            keys.append([s,k,""])
            if isinstance(x,dict): keys+=[[s,k,n] for n in x]
        for x in v.get("volumes") or []:
            if x.get("type")=="bind": mounts.add((s,x["source"]))
    projects.append([p["Name"],f,keys])
boxes=[l.split("|") for l in run("docker","ps","-a","--format","{{.Names}}|{{.Image}}").splitlines()]
def ykeys(p):
    st,out=[],[]
    for l in open(p,errors="replace"):
        x=re.match(r"^(\s*(?:- )?)([A-Za-z_][\w-]*):(\s|$)",l)
        if x:
            n=len(x[1]); st=[y for y in st if y[0]<n]+[(n,x[2])]; out.append(".".join(y[1] for y in st))
    return out
def jkeys(d,at=""):
    out=[]
    if isinstance(d,dict):
        for k,v in d.items():
            out.append(at+k); out+=jkeys(v,at+k+".")
    return out
files={}
BAD=re.compile(r"example|\.bak|secret|auth|token|passw|cred",re.I)
for s,src in sorted(mounts):
    src=src.replace("/host_mnt","")
    for p in ([src] if os.path.isfile(src) else [q for q in glob.glob(glob.escape(src)+"/*") if os.path.basename(q) in ("config.yaml","config.yml","config.json","Caddyfile")] if os.path.isdir(src) else []):
        b=os.path.basename(p)
        if BAD.search(p) or not os.path.isfile(p): continue
        if b.endswith((".yaml",".yml")): k=ykeys(p)
        elif b.endswith("config.json"):
            try: k=jkeys(json.load(open(p)))
            except Exception: continue
        elif b=="Caddyfile": k=[x for x in re.findall(r"^\s*([a-z_]{3,})\b(?!:)",open(p).read(),re.M)]
        else: continue
        k=[x for x in dict.fromkeys(k) if not re.search(r"\d{4}",x) and x.count(".")<5]
        if k: files[p]=[s,k]
desk=[]
for p,label in ((home+"/Library/Group Containers/group.com.docker/settings-store.json","Docker Desktop"),(home+"/.docker/daemon.json","Docker engine")):
    try: desk.append([p,label,jkeys(json.load(open(p)))])
    except Exception: pass
flags=re.findall(r"^ {2,6}(?:-\w, )?--([a-z0-9-]+)(?: [a-z0-9]+)? {2,}(\S.*(?:\n {30,}\S.*)*)",run("docker","run","--help"),re.M)
if not projects and not boxes: raise SystemExit(1)
send({"projects":projects,"boxes":boxes,"files":files,"desk":desk,"flags":[[k,re.sub(r" ?\(e\.g\.[^)]*\)","",re.sub(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}","<mac>"," ".join(t.split())))] for k,t in flags]})
'''

MQTT = r'''
base=BASE+"/mosquitto.conf"
out,sec,sub,note,rule=[],"","",[],0
for l in open(base+".example",errors="replace"):
    s=l.rstrip()
    if re.match(r"# [=-]{20,}",s): rule=1 if rule==0 else 0; big="=" in s; continue
    if rule==1 and s.startswith("# "):
        if big: sec,sub=s[2:],""
        else: sub=s[2:]
        note=[]; continue
    x=re.match(r"#([a-z][a-z0-9_.]+)(?: |$)",s)
    if x:
        if not any(o[2]==x[1] and o[0]==sec for o in out): out.append([sec,sub,x[1]," ".join(note)[:400]])
        note=[]
    elif s.startswith("#"): note.append(s[1:].strip()) if s!="#" else None
    else: note=[]
used=re.findall(r"^\s*([a-z_]+)",open(base,errors="replace").read(),re.M)
send([out,used])
'''

# Panes that show only with certain hardware, an account or a school: unknown without a look at the Mac's screen
NOT_SEEN = {"ClassKitSettings", "ClassroomSettings", "FollowUpSettingsExtension", "HeadphoneSettingsExtension", "CDs & DVDs Settings Extension", "CoverageSettings",
            "TrackpadExtension", "GameControllerMacSettings", "ProfilesSettingsExt", "SecurityImprovementsExtension", "FamilySettings"}
PANE_NAMES = {"PowerPreferences": "Energy (Battery on a laptop)", "SecurityPrivacyExtension": "Privacy & Security"}
# Labels of panes that ship no search words. Taken only when the pane's own text has them.
LABELS = {
    "SoftwareUpdateSettingsExtension": {"Automatic Updates": "auto update", "Beta Updates": "beta", "Download new updates when available": "automatic download",
                                        "Install macOS updates": "automatic install restart", "Security updates": "security response automatic"},
    "TimeMachineSettings": {"Backup Frequency": "schedule hourly daily weekly", "Exclude Items from Backups to “%@”": "exclusion skip folder"},
    "Wi-Fi": {"Auto-Join": "automatic connect known network", "Limit IP address tracking": "privacy"},
    "VPN": {"Add Configuration…": "ikev2 l2tp wireguard new", "Connect on demand": "automatic"},
    "StartupDisk": {"Choose Startup Disk": "boot volume"},
}
WITH_DISK = {"Encrypt Backup": "password encryption", "Disk Usage Limit": "limit space quota size", "Verify Backups": "check"}
PMSET_WORDS = {"autorestart": "start up automatically after a power failure outage cut boot", "womp": "wol wake-on-lan", "sleep": "never sleep", "autorestartatconnect": "start when power plugged"}
SYSTEMSETUP_SKIP = re.compile("xserve|enclosure|kernelboot|modem", re.I)
JOB_KEYS = {"StartInterval": "how often it runs", "StartCalendarInterval": "at which time it runs, how often", "RunAtLoad": "start at login or boot", "KeepAlive": "restart when it stops",
            "ProgramArguments": "the command it runs", "StandardOutPath": "log file", "StandardErrorPath": "error log file", "ThrottleInterval": "shortest time between starts",
            "WorkingDirectory": "working folder", "EnvironmentVariables": "environment"}


# Where compose names a `docker run` flag differently, and other words for it
COMPOSE_KEY = {"log-opt": "logging: options", "log-driver": "logging: driver", "env": "environment", "env-file": "env_file", "publish": "ports", "volume": "volumes", "memory": "mem_limit", "memory-swap": "memswap_limit",
               "add-host": "extra_hosts", "label": "labels", "network": "networks", "device": "devices", "ulimit": "ulimits", "health-cmd": "healthcheck: test", "health-interval": "healthcheck: interval", "workdir": "working_dir",
               "health-retries": "healthcheck: retries", "health-timeout": "healthcheck: timeout", "health-start-period": "healthcheck: start_period", "stop-timeout": "stop_grace_period", "sysctl": "sysctls"}
RUN_WORDS = {"log-opt": "rotation max-size size limit logging logs", "log-driver": "logging logs", "memory": "ram limit", "cpus": "limit", "publish": "port", "env": "variable", "restart": "always boot automatically"}
# What people call a key, by the key's last part
CALLED = {"logging": "log rotation size limit", "stt": "speech to text dictation voice", "tts": "text to speech voice", "restart": "policy always start at boot", "ports": "port publish expose",
          "volumes": "mount folder storage bind", "mem_limit": "memory ram limit", "cpus": "cpu cores limit", "healthcheck": "health check", "image": "version tag update", "environment": "variable env",
          "keepalive_interval": "keep alive ping", "AutoStart": "start docker at login automatically boot", "UseResourceSaver": "resource saver idle memory", "MemoryMiB": "memory ram limit", "Cpus": "cpu cores limit",
          "allow_anonymous": "no password login without", "per_listener_settings": "each port", "reset_hour": "session reset time"}


def called(key):
    return " ".join(CALLED.get(part, "") for part in re.split(r"\.", key)).split()


def collect():
    f = option_map.Found()

    def mosquitto():
        code, out = m._run("ls -d %s 2>/dev/null" % " ".join(d + "/mosquitto.conf.example" for d in MOSQ_DIRS))
        return next((d for d in MOSQ_DIRS if d + "/mosquitto.conf.example" in out.split()), "")

    def panes():
        found, no_disk = _py(PANES)
        for app, bundle, name, in_side, terms, texts in found:
            state = "unknown" if app in NOT_SEEN else "present"
            title = (PANE_NAMES.get(app) or name or say(app)).replace("\u2011", "-")
            top = ["System Settings"] + ([] if in_side or app == "GeneralSettings" else ["General"]) + [title]
            base = "settings." + re.sub(r"\W+", "", app.replace("Settings", "").replace("Extension", "") or app)

            def link(anchor=""):
                return "mac_run(\"open 'x-apple.systempreferences:%s%s'\"), then %s" % (bundle, "?" + anchor if anchor else "", SCREEN)
            f.add("panes", base, "macOS settings: " + title, [bundle, "system settings", "preferences"] + (["login password"] if app.startswith("Touch") else []), top, link(), tool="mac_run", state=state,
                  how="the pane is on this macOS" + ("; it shows only with certain hardware or an account" if state == "unknown" else "") + ("; without a Touch ID keyboard its name may be Login Password" if app.startswith("Touch") else ""))
            seen = set()
            for anchor, label, index in terms:
                id = "%s.%s.%s" % (base, anchor, re.sub(r"\W+", "-", label.lower()).strip("-"))
                if id not in seen:
                    seen.add(id)
                    f.add("panes", id, "macOS %s: %s" % (title, label), [w for w in re.split(r"[,\s]+", index) if w][:40], top + [label], link(anchor), tool="mac_run", state=state,
                          how="the pane's own search words name it; the page itself was not opened, a layer between may be missing")
            for label, words in LABELS.get(app, {}).items():
                if label in texts:
                    clean = label.replace(" to “%@”", "").strip("…")
                    f.add("panes", "%s.%s" % (base, re.sub(r"\W+", "-", clean.lower())), "macOS %s: %s" % (title, clean), words.split(), top + [clean], link(), tool="mac_run", state=state,
                          needs=["a backup disk: tmutil says there is none"] if app == "TimeMachineSettings" and no_disk else [], how="the pane's own text has it; the page itself was not opened")
            if app == "TimeMachineSettings":
                for label, words in WITH_DISK.items():
                    if label in texts:
                        f.add("panes", "%s.%s" % (base, re.sub(r"\W+", "-", label.lower())), "macOS Time Machine: " + label, ["backup"] + words.split(), top + ["Add Backup Disk", label], link(), tool="mac_run",
                              state="appears_after" if no_disk else "present", after="choosing a disk with Add Backup Disk" if no_disk else "", chain=["Time Machine", "Add Backup Disk", "Set Up Disk", label] if no_disk else [],
                              how="the pane's own text has it, for one backup disk" + ("; tmutil destinationinfo says no disk is set" if no_disk else ""))

    def commands():
        d = _py(COMMANDS)
        for key, text in d["pm"]:
            if key in d["has"]:
                f.add("commands", "pmset." + key, "Mac power: " + first(text), [key, "energy", "pmset"] + PMSET_WORDS.get(key, "").split(), ["System Settings", "Energy (Battery on a laptop)", first(text, 60)],
                      "mac_run(\"pmset -a %s <value>\", sudo=true); pmset -g custom shows it" % key, tool="mac_run", how="pmset -g custom lists it on this Mac; the name in System Settings may differ")
        for key, name, words in (("schedule", "Mac power: start, wake, sleep or shut down once at a set time", "timer date"), ("repeat", "Mac power: start, wake, sleep or shut down on set days", "schedule weekly daily timer")):
            f.add("commands", "pmset." + key, name, words.split(), ["Terminal", "pmset " + key], "mac_run(\"pmset %s ...\", sudo=true); pmset -g sched shows it" % key, tool="mac_run", how="its man page on this Mac")
        for key, text in d["ss"]:
            if not SYSTEMSETUP_SKIP.search(key + text):
                f.add("commands", "systemsetup." + key, "Mac system setup %s: %s" % (key, first(text)), [key, "systemsetup"] + more(text), ["Terminal", "systemsetup", "-set" + key], "mac_run(\"systemsetup -set%s ...\", sudo=true); -get%s reads it, with sudo too" % (key, key),
                      tool="mac_run", how="its man page on this Mac; reading it needs sudo, so its value was not read")
        for key, text in d["fw"]:
            f.add("commands", "firewall." + key, "Mac firewall: " + first(text), [key, "firewall", "incoming", "block", "socketfilterfw"], ["System Settings", "Network", "Firewall", "Options"],
                  "mac_run(\"/usr/libexec/ApplicationFirewall/socketfilterfw --%s ...\", sudo=true)" % key, tool="mac_run", how="the firewall's own help lists it; the page itself was not opened")
        for key, text in d["su"]:
            f.add("commands", "softwareupdate." + key.strip("-"), "macOS updates by command: " + first(text), [key, "softwareupdate", "upgrade"], ["Terminal", "softwareupdate", key], "mac_run(\"softwareupdate %s\"); installing and restarting is refused there and stays with the user" % key, tool="mac_run", how="softwareupdate --help lists it")
        for key, args in d["nw"]:
            f.add("commands", "networksetup." + key.strip("-"), "Mac network: " + say(re.sub(r"^(set|get|list)", r"\1 ", key.strip("-"))) + (" " + re.sub(r"[<>\[\]]", "", args)[:60] if args else ""), [key, "networksetup", "network"], ["System Settings", "Network"] if key.startswith("-set") else ["Terminal", "networksetup", key],
                  "mac_run(\"networksetup %s %s\"%s)" % (key, args.strip().replace('"', "'"), ", sudo=true" if not re.match("-(get|list|show|is)", key) else ""), tool="mac_run", needs=[] if re.match("-(get|list|show|is)", key) else ["a way back in: this can cut the SSH connection"], how="networksetup -printcommands lists it")
        for verb in d["tm"]:
            f.add("commands", "tmutil." + verb, "Time Machine by command: " + say(verb), [verb, "backup", "tmutil"], ["Terminal", "tmutil", verb], "mac_run(\"tmutil %s ...\")" % verb, tool="mac_run", how="tmutil help lists it")
        for key in d["ssh"]:
            f.add("commands", "sshd." + key, "SSH server of the Mac: " + say(key), [key, "ssh", "sshd", "login"], ["/etc/ssh/sshd_config", key], "mac_run(\"...\", sudo=true) on a file in /etc/ssh/sshd_config.d", tool="mac_run", needs=["a second way in (Screen Sharing), so that a mistake doesn't lock you out"], how="the file lists it")

    def jobs():
        jobs_, brew = _py(JOBS)
        for path, label, keys, env in jobs_:
            system = "LaunchDaemons" in path
            f.add("jobs", "launchd." + label, "Job %s: start, stop, restart, turn off" % label, ["launchd", "service", "autostart", "login", "launchctl"], ["launchd", path], "mac_run(\"launchctl kickstart -k %s/%s\"%s); logs: mac_logs(\"%s\")" % (
                "system" if system else "gui/$(id -u)", label, ", sudo=true" if system else "", label), tool="mac_run", how="its plist is there")
            for key in keys:
                if key in JOB_KEYS:
                    f.add("jobs", "launchd.%s.%s" % (label, key), "Job %s: %s" % (label, JOB_KEYS[key]), [key, "launchd", "schedule"], ["launchd", path, key], "edit %s with mac_run, then launchctl bootout and bootstrap it" % path, tool="mac_run", how="its plist has it")
            for name in env:
                f.add("jobs", "launchd.%s.env.%s" % (label, name), "Job %s: environment %s" % (label, name), [name, "launchd"], ["launchd", path, "EnvironmentVariables", name], "edit %s with mac_run, then launchctl bootout and bootstrap it" % path, tool="mac_run", how="its plist has it")
        for name in brew:
            f.add("jobs", "brew.service." + name, "Homebrew service %s: start, stop, restart, start at login" % name, ["brew", "autostart"], ["Homebrew", "services", name], "mac_run(\"brew services restart|start|stop %s\")" % name, tool="mac_run", how="brew services list")
        f.add("jobs", "brew.upgrade", "Homebrew packages: upgrade, install, remove, pin", ["brew", "update", "version", "outdated"], ["Homebrew"], "mac_run(\"brew outdated\") to see, mac_run(\"brew upgrade <name>\")", tool="mac_run", how="brew answers")

    def docker():
        d = _py(DOCKER, 90)
        for project, file, keys in d["projects"]:
            for service, key, sub in keys:
                f.add("docker", "compose.%s.%s.%s%s" % (project, service, key, "." + sub if sub else ""), "Docker compose %s, %s: %s%s" % (project, service, say(key), " " + sub if sub else ""), [key, sub, "container", "stack"] + called(key), [file, "services", service, key] + ([sub] if sub else []),
                      "edit %s with mac_run, then mac_run(\"docker compose -f '%s' up -d\")" % (file, file), tool="mac_run", how="docker compose config shows it")
        for name, image in d["boxes"]:
            f.add("docker", "container." + name, "Container %s: start, stop, restart, logs" % name, [image.split("/")[-1].split(":")[0], "docker"], ["Docker", name], "mac_run(\"docker restart %s\"), mac_logs(\"%s\")" % (name, name), tool="mac_run", how="docker ps lists it")
        for file, (service, keys) in d["files"].items():
            for key in keys:
                f.add("docker", "config.%s.%s.%s" % (service, file.rsplit("/", 1)[-1].rsplit(".", 1)[0], key), "%s settings: %s" % (service.capitalize(), say(key)), [key, service, "config"] + called(key), [file] + key.split("."),
                      "edit %s with mac_run, then mac_run(\"docker restart ...\")" % file, tool="mac_run", how="the config file mounted into the container has it")
        for file, label, keys in d["desk"]:
            for key in keys:
                f.add("docker", "%s.%s" % (label.lower().replace(" ", "."), key), "%s: %s" % (label, say(key)), [key, "docker"] + called(key), [label, "Settings", key] if "Desktop" in label else ["Docker Desktop", "Settings", "Docker Engine", key], "Docker Desktop > Settings %s; the file is %s" % (SCREEN, file), how="its settings file has it; the page itself was not opened")
        for key, text in d["flags"]:
            if key not in ("help", "detach", "rm", "attach", "interactive", "tty", "quiet", "sig-proxy", "detach-keys", "cidfile", "name"):
                f.add("docker", "docker.run." + key, "Any container, %s: %s" % (say(key), first(text)), [key, "docker", "container", "compose", "service"] + RUN_WORDS.get(key, "").split(), ["compose file of the stack", "services", "<service>", COMPOSE_KEY.get(key, key.replace("-", "_"))],
                      "add it to the service in its compose file with mac_run, then docker compose up -d; docker inspect <name> shows it", tool="mac_run",
                      how="docker run --help of the installed version lists --%s; the name of the compose key follows Docker's usual naming" % key)
    def mqtt():
        keys, used = _py(MQTT, BASE=mosquitto())
        path = mosquitto() + "/mosquitto.conf"
        for section, sub, key, text in keys:
            bridge = section == "Bridges" and key != "connection"
            wait = bridge and "connection" not in used
            f.add("mqtt", "mosquitto.%s%s" % ("bridge." if section == "Bridges" else "", key), "MQTT (mosquitto) %s%s: %s" % ("bridge " if bridge else "", say(key), first(text) or section), [key, "mqtt", "broker", "mosquitto"] + called(key) + more(text), [path, section] + ([sub] if sub else []) + [key],
                  "edit %s with mac_run, then mac_run(\"brew services restart mosquitto\")" % path, tool="mac_run", state="appears_after" if wait else "present", after="a line `connection <name>` that starts a bridge in mosquitto.conf" if wait else "",
                  chain=["connection <name>", "address <host>", key] if wait else [], how="mosquitto.conf.example of the installed version lists it" + ("; the file in use has no bridge" if wait else ""))

    for name, read in (("panes", panes), ("commands", commands), ("jobs", jobs)):
        f.source(name, read)
    try:
        if m._run("command -v docker")[0] == 0:
            f.source("docker", docker)
        if mosquitto():
            f.source("mqtt", mqtt)
    except m.MacError as e:
        f.failed["docker and mosquitto"] = str(e)[:160]
    return f


def check(option):
    """For options put in by hand: {"file": "/path", "has": "text"}."""
    c = option["check"]
    if not c.get("file") or not c.get("has"):
        return None
    code, _ = m._run("grep -qF -- %s %s" % (shlex.quote(c["has"]), shlex.quote(c["file"])))
    return {0: True, 1: False}.get(code)
