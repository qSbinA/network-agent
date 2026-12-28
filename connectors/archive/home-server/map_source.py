"""How the option map of a home server is read: what runs there, asked over SSH. Each source is one read-only command.

system      services and timers, the SSH server, system and update settings, Docker's engine, the network connections.
compose     what each Docker compose project sets (names only) and the containers there are.
pihole      Pi-hole, when it runs there: its settings file, its web pages and its command.
asterisk    the Asterisk container named in the settings: the options its modules document, its files and commands.
homebridge  Homebridge, when it runs in a container: the settings forms of its plugins.

What isn't there is skipped. The scripts below run on the server and send back names, descriptions and conditions only.
A value in a settings file never leaves the server: that is why the files are taken apart there and not here.
"""
import base64
import json
import re
import shlex

import option_map
import server

LOOK_NEXT = {
    "tools": "server_read_file for a config file, server_compose, server_containers, server_run with --help of the program",
    "api": "the program's own API, if it has one, asked through server_run",
    "web": "the program's web page in Chrome, at the address of the server (%s); some settings show only after an Expert or Advanced switch" % server.HOST,
    "docs": "the maker's documentation for the program and for the system on the server",
}
ALSO_DNS = ["a way back in if the address changes: your network asks this server for names"] if server.ANSWERS_DNS else []


# ---------- reading ----------
def _remote(command, timeout=90):
    """What a script on the server sends back: base64 of JSON, so that the masking of outputs can't bend it."""
    code, out = server._run(command + " 2>/dev/null", timeout=timeout)
    last = (out.split() or [""])[-1]
    if code or not last:
        raise server.ServerError("the script on the server gave no answer (exit %s)" % code)
    return json.loads(base64.b64decode(last).decode("utf-8"))


def _py(script, **given):
    lines = "".join("%s=%r\n" % item for item in given.items())
    return _remote("python3 -c " + shlex.quote(lines + COMMON + script + "\nsend(result())\n"))


def version():
    code, out = server._run(". /etc/os-release 2>/dev/null; echo \"$PRETTY_NAME\"; uname -r", timeout=20)
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    return ", ".join(lines[:2]) if not code and len(lines) >= 2 else None


def say(key):
    """A technical key as words: dns.rateLimit.count becomes 'dns rate limit count'."""
    return re.sub(r"[\s._-]+", " ", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", key)).strip().lower()


def first(text, size=110):
    """The first sentence, shortened, without anything that looks like a phone number or hardware address."""
    text = re.sub(r"\s+", " ", re.sub(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}|\+?\d{7,}", "...", text or "", flags=re.I)).strip(" -*#;")
    text = re.split(r"(?<=[a-z)\"'])(?<!e\.g)(?<!i\.e)[.?!:](?: |$)", text)[0]
    return text if len(text) <= size else text[:size].rsplit(" ", 1)[0] + "..."


SMALL = set("the and for this that with are not will can has have from its when which may use used using you your set setting option default "
            "value values true false yes all any only also than then there these they been being does into such other more one".split())


def more(text):
    """Words of a description, for finding; without the small ones that every description has."""
    return [w for w in dict.fromkeys(re.findall(r"[a-z][a-z0-9-]{2,}", re.sub(r"\d{6,}", " ", (text or "").lower()))) if w not in SMALL][:40]


COMMON = r'''
import base64,glob,json,os,re,subprocess
def sh(*a):
    try: return subprocess.run(a,capture_output=True,text=True,errors="replace").stdout or ""
    except OSError: return ""
def read(p):
    try:
        with open(p,errors="replace") as f: return f.read()
    except OSError: return ""
def send(data): print(base64.b64encode(json.dumps(data).encode()).decode())
'''

BOXES = r'''
def result():
    rows=[l.split("|") for l in sh("docker","ps","-a","--format",'{{.Names}}|{{.Image}}|{{.Label "com.docker.compose.project"}}').splitlines()]
    return {"boxes":[r for r in rows if len(r)==3],"pihole":os.path.exists("/etc/pihole/pihole.toml")}
'''

PIHOLE = r'''
from html.parser import HTMLParser
def inside(*a): return sh(*(PRE+list(a)))
def result():
    text=inside("cat","/etc/pihole/pihole.toml")
    keys,sec,note=[],"",[]
    for l in text.splitlines():
        s=l.strip()
        m=re.fullmatch(r"\[([\w.]+)\]",s)
        if m: sec,note=m[1],[]; continue
        m=re.match(r"\s+([A-Za-z_]\w*) = ",l)
        if m and sec:
            t=" ".join(note).split("Allowed values are")[0].strip()[:900]
            keys.append([sec+"."+m[1],t]); note=[]
        elif s.startswith("#"): note.append(s[1:].strip())
    class P(HTMLParser):
        def __init__(s): super().__init__(); s.stack=[]; s.box=""; s.head=None; s.out=[]
        def handle_starttag(s,t,a):
            a=dict(a)
            if t=="div": s.stack.append("settings-level-expert" in (a.get("class") or ""))
            ks=((a.get("data-configkeys") or "")+" "+(a.get("data-key") or "")).split()
            if a.get("data-configkeys"): s.head=""
            for k in ks: s.out.append([k,any(s.stack),s])
        def handle_endtag(s,t):
            if t=="div" and s.stack: s.stack.pop()
            if t in("h1","h2","h3") and s.head is not None:
                s.box=s.head.strip(); s.head=None
                for o in s.out:
                    if o[2] is s: o[2]=s.box
        def handle_data(s,d):
            if s.head is not None: s.head+=d
    pages=[]
    for name in inside("sh","-c","ls /var/www/html/admin/settings-*.lp").split():
        raw=inside("cat",name)
        title=re.search(r'PageTitle = "([^"]+)"',raw)
        p=P(); p.feed(re.sub(r"<\?.*?\?>","",raw,flags=re.S))
        for o in p.out:
            if o[2] is p: o[2]=p.box
        pages.append([os.path.basename(name)[9:-3],title[1] if title else "",p.out])
    side=inside("cat","/var/www/html/admin/scripts/lua/sidebar.lp")
    menu=re.findall(r'href="<\?=webhome\?>([a-z][\w/?=]*)">(?:(?!href=).)*?<span>([^<]+)</span>',side,re.S)
    env=[]
    if PRE:
        given=sh("docker","inspect","-f","{{json .Config.Env}}",PRE[2])
        env=[e.split("=")[0][8:].replace("_",".") for e in json.loads(given or "[]") if e.startswith("FTLCONF_")]
    cli=re.findall(r"^  (\S[^\n]*?)  +([A-Z][^\n]+)$",re.sub(r"\x1b\[[0-9;]*m","",inside("pihole","--help")),re.M)
    if not keys: raise SystemExit(1)
    return [keys,pages,menu,env,cli]
'''

# Names only: a file's comments and section names can hold what a user wrote there, so they stay on the server
ASTERISK = r'''
import xml.etree.ElementTree as ET
A=["docker","exec",BOX]
def cli(c): return re.sub(r"\x1b\[[0-9;]*m","",sh(*(A+["asterisk","-rx",c])))
def rows(c,r): return re.findall(r,cli(c),re.M)
def text(e): return " ".join("".join(e.itertext()).split()) if e is not None else ""
def result():
    docs=[]
    xml=sh(*(A+["sh","-c","cat /var/lib/asterisk/documentation/core-en_US.xml /usr/share/asterisk/documentation/core-en_US.xml 2>/dev/null"]))
    if xml.strip():
        live=set(cli("config show help").split())
        for ci in ET.fromstring(xml[:xml.index("</docs>")+7]).iter("configInfo"):
            if ci.get("name") not in live: continue
            for cf in ci.iter("configFile"):
                for co in cf.iter("configObject"):
                    for o in co.iter("configOption"):
                        docs.append([ci.get("name"),cf.get("name"),co.get("name"),o.get("name"),text(o.find("synopsis"))[:200],text(o.find("description"))[:250]])
    running=[l.split()[0][:-3] for l in cli("module show").splitlines() if ".so" in l and "Running" in l and "Not Running" not in l]
    there=[f[:-3] for f in sh(*(A+["sh","-c","ls /usr/lib/asterisk/modules /usr/lib/*/asterisk/modules 2>/dev/null"])).split() if f.endswith(".so")]
    files=[]
    for p in sh(*(A+["sh","-c","ls /etc/asterisk/*.conf"])).split():
        sec,keys="",[]
        for l in sh(*(A+["cat",p])).splitlines():
            m=re.match(r"\s*\[([^\]]+)\]",l)
            if m: sec=m[1] if m[1] in ("general","globals","options","modules") else "a section"; continue
            m=re.match(r"\s*([A-Za-z_][\w.-]{1,44})\s*=",l)
            if m and not m[1].isdigit() and [sec,m[1]] not in keys and p.rsplit("/",1)[-1] not in ("extensions.conf","users.conf","voicemail.conf"):
                keys.append([sec,m[1]])
        files.append([p.rsplit("/",1)[-1],keys])
    mounts=json.loads(sh("docker","inspect","-f","{{json .Mounts}}",BOX) or "[]")
    etc=next((m.get("Source","") for m in mounts if m.get("Destination")=="/etc/asterisk"),"")
    if not running and not files: raise SystemExit(1)
    return {"docs":docs,"running":running,"there":there,"files":files,"etc":etc,
     "apps":rows("core show applications",r"^ +(\w+): (.+?) *$"),
     "funcs":rows("core show functions",r"^(\w+) +\S.*?\)? {2,}(\S.*?) *$"),
     "cli":rows("core show help",r"^(\S.*?) +-- (.+?) *$")}
'''

HOMEBRIDGE = r'''
const fs=require("fs"),b="/homebridge/node_modules/";
const cfg=JSON.parse(fs.readFileSync("/homebridge/config.json"));
(async()=>{const out=[];
for(const p of fs.readdirSync(b)){
  let s;try{s=JSON.parse(fs.readFileSync(b+p+"/config.schema.json"))}catch(e){continue}
  const mine=(cfg.platforms||[]).filter(x=>x.platform==s.pluginAlias), fields=[], where={}, cond={};
  const lay=(o,at)=>{if(Array.isArray(o))return o.forEach(x=>lay(x,at));
    if(typeof o=="string"){where[o]=where[o]||at;return}
    if(!o||typeof o!="object")return;
    const t=o.title?at.concat(o.title):at;
    if(o.key&&!o.items)where[o.key]=t;
    if(o.condition&&o.key)cond[o.key]=typeof o.condition=="string"?o.condition:(o.condition.functionBody||"");
    lay(o.items,t)};
  lay(s.layout||s.form||[],[]);
  const walk=(o,key,vals,list)=>{for(const k in o.properties||{}){const q=o.properties[k],full=key?key+"."+k:k;
      const v=vals.filter(x=>x&&typeof x=="object").map(x=>x[k]);
      const c=q.condition?(typeof q.condition=="string"?q.condition:(q.condition.functionBody||"")):cond[full];
      if(q.type=="object"&&q.properties){walk(q,full,v,list);continue}
      const holds=v.some(x=>x!==undefined);
      fields.push([full,q.title||"",String(q.description||"").replace(/<[^>]*>/g,""),where[full]||[],c||"",list,holds]);
      if(q.items&&q.items.properties){const all=v.flat().filter(x=>x!==undefined);
        walk(q.items,full+"[]",all,all.length?list:(q.title||k))}}};
  walk(s.schema||{},"",mine,"");
  out.push({p,alias:s.pluginAlias,fields,set:mine.length>0,ver:JSON.parse(fs.readFileSync(b+p+"/package.json")).version})}
if(!out.length)process.exit(1);
console.log(Buffer.from(JSON.stringify(out)).toString("base64"))})()
'''

SYSTEM = r'''
def result():
    units=[]
    for scope in ([],["--user"]):
        os.environ.setdefault("XDG_RUNTIME_DIR","/run/user/%d"%os.getuid())
        names=[l.split()[0] for l in sh("systemctl",*scope,"list-unit-files","--type=service,timer","--state=enabled,disabled","--no-legend").splitlines() if l.split() and "@." not in l.split()[0]]
        if not names: continue
        for block in sh("systemctl",*scope,"show","-p","Id,Description",*names).split("\n\n"):
            d=dict(l.split("=",1) for l in block.splitlines() if "=" in l)
            if d.get("Id"): units.append([bool(scope),d["Id"],d.get("Description","")])
    files=[]
    for p in sorted(glob.glob("/etc/systemd/*.conf")):
        files.append([p,sorted(set(re.findall(r"^#?\s*([A-Z][A-Za-z0-9]+)=",read(p),re.M)))])
    ssh=sorted(set(re.findall(r"^#?([A-Z][A-Za-z0-9]+) +\S",read("/etc/ssh/sshd_config"),re.M)))
    apt=sorted({m for p in glob.glob("/etc/apt/apt.conf.d/*") for m in re.findall(r"^\s*(?://)?\s*((?:APT|Unattended-Upgrade|Dpkg)::[\w:-]+\w)",read(p),re.M)})
    power=read("/etc/nvpmodel.conf")
    modes=re.findall(r"^< POWER_MODEL ID=(\d+) NAME=(\S+) >",power,re.M)
    profiles=re.findall(r"FAN_PROFILE (\w+)",read("/etc/nvfancontrol.conf"))
    nets=[]
    for l in sh("nmcli","-t","-f","UUID,TYPE,DEVICE","con","show","--active").splitlines():
        parts=l.split(":")
        if len(parts)>2 and "802-" in parts[1]:
            nets.append([parts[1],[k.split(":")[0] for k in sh("nmcli","-f","all","con","show",parts[0]).splitlines() if re.match(r"[a-z0-9-]+\.[a-z0-9-]+:",k)]])
    try: docker=list(json.loads(read("/etc/docker/daemon.json") or "{}"))
    except ValueError: docker=[]
    if not units and not ssh: raise SystemExit(1)
    return {"units":units,"files":files,"ssh":ssh,"apt":apt,"modes":modes,"profiles":profiles,"nets":nets,"docker":docker}
'''

COMPOSE = r'''
def result():
    out=[]
    for p in json.loads(sh("docker","compose","ls","--all","--format","json") or "[]"):
        files=[f for f in str(p.get("ConfigFiles","")).split(",") if f]
        if not files: continue
        args=[x for f in files for x in ("-f",f)]
        try: services=json.loads(sh("docker","compose",*args,"config","--format","json")).get("services") or {}
        except ValueError: continue
        for s,v in services.items():
            for k,x in v.items():
                out.append([files[0],s,k,""])
                if k in ("environment","labels"):
                    out+=[[files[0],s,k,n] for n in (list(x) if isinstance(x,dict) else [str(e).split("=")[0] for e in x])]
    return out
'''

# Which module reads a config file whose name doesn't say so. "" means Asterisk itself.
READER = {"asterisk": "", "logger": "", "cdr": "", "cel": "", "modules": "", "manager": "", "http": "", "dsp": "", "dnsmgr": "", "enum": "",
          "ccss": "", "acl": "", "codecs": "", "features": "", "udptl": "", "indications": "", "extconfig": "", "cli": "", "cli_permissions": "",
          "stasis": "", "sorcery": "", "extensions": "pbx_config", "rtp": "res_rtp_asterisk", "cli_aliases": "res_clialiases",
          "musiconhold": "res_musiconhold", "iax": "chan_iax2", "users": "pbx_config", "queues": "app_queue",
          "calendar": "res_calendar", "phoneprov": "res_phoneprov", "sla": "app_sla", "console": "chan_console",
          "dundi": "pbx_dundi", "agents": "app_agent_pool", "hep": "res_hep"}
SAMPLES = {"app_skel.conf", "config_test.conf", "test_sorcery.conf", "indications.conf", "say.conf", "ast_debug_tools.conf"}
UNIT_WORDS = "autostart start stop enable disable boot service"
NET_WORDS = {"ipv4.method": "static fixed dhcp automatic manual", "ipv4.addresses": "static fixed", "ipv4.gateway": "router", "ipv4.dns": "resolver nameserver server",
             "802-3-ethernet.wake-on-lan": "wol", "connection.autoconnect": "boot"}


def collect():
    f = option_map.Found()
    seen_boxes = {}

    def boxes():
        if not seen_boxes:
            seen_boxes.update(_py(BOXES))
        return seen_boxes

    def box_of(image_part):
        return next((name for name, image, _ in boxes()["boxes"] if image_part in image), "")

    def system():
        d = _py(SYSTEM)
        for user, id, text in d["units"]:
            kind = id.rsplit(".", 1)[-1]
            ctl = "systemctl --user" if user else "systemctl"
            f.add("system", "systemd.%s%s" % ("user." if user else "", id), "%s %s: %s" % ("Timer" if kind == "timer" else "Service", id.rsplit(".", 1)[0], first(text)),
                  (UNIT_WORDS + (" schedule" if kind == "timer" else "")).split(), ["System", "systemd (user)" if user else "systemd", id],
                  "server_run(\"%s edit|enable|disable|restart %s\"%s)" % (ctl, id, "" if user else ", sudo=true"), tool="server_run", how="systemctl list-unit-files lists it")
        for file, keys in d["files"]:
            name = file.split("/")[-1][:-5]
            for key in keys:
                f.add("system", "system.%s.%s" % (name, key), "System %s: %s" % (name, say(key)), [key], ["System", file, key],
                      "server_run(\"...\", sudo=true) on %s, then restart its service" % file, tool="server_run", how="the file lists it")
        for key in d["ssh"]:
            f.add("system", "ubuntu.sshd." + key, "SSH server: " + say(key), [key, "ssh", "sshd"] + (["allow", "login"] if key.startswith("Permit") else []), ["System", "/etc/ssh/sshd_config", key],
                  "server_run(\"...\", sudo=true) on /etc/ssh/sshd_config, sshd -t, then restart ssh", tool="server_run",
                  needs=["a second open SSH session, so that a mistake doesn't lock you out"], how="the file lists it")
        for key in d["apt"]:
            f.add("system", "apt." + key, "Updates: " + say(key.replace("::", " ")), [key, "apt", "automatic", "upgrade"], ["System", "/etc/apt/apt.conf.d", key],
                  "server_run(\"...\", sudo=true) on the file in /etc/apt/apt.conf.d", tool="server_run", how="a file there names it")
        for key in d["docker"]:
            f.add("system", "docker.daemon." + key, "Docker engine: " + say(key), [key, "daemon"], ["System", "/etc/docker/daemon.json", key],
                  "server_run(\"...\", sudo=true) on daemon.json, then restart docker (stops every container)", tool="server_run", how="daemon.json has it")
        for number, name in d["modes"]:
            f.add("system", "nvidia.power." + name, "Power mode " + name, ["nvpmodel", "watt", "performance"], ["System", "power mode", name],
                  "server_run(\"nvpmodel -m %s\", sudo=true)" % number, tool="server_run", how="/etc/nvpmodel.conf defines it")
        for name in d["profiles"]:
            f.add("system", "nvidia.fan." + name, "Fan profile " + name, ["cooling", "noise", "temperature"], ["System", "/etc/nvfancontrol.conf", name],
                  "server_run(\"...\", sudo=true) on /etc/nvfancontrol.conf, then restart nvfancontrol", tool="server_run", how="nvfancontrol.conf defines it")
        for typ, keys in d["nets"]:
            kind = "Wi-Fi" if "11" in typ else "Ethernet"
            for key in keys:
                f.add("system", "network.%s.%s" % (kind.lower(), key), "Network of the server (%s): %s" % (kind, say(key)), [key, "nmcli", "ip", "address"] + NET_WORDS.get(key, "").split(),
                      ["System", "NetworkManager", "(%s connection)" % kind, key], "server_run(\"nmcli con mod <connection> %s <value>\", sudo=true), then nmcli con up" % key,
                      tool="server_run", needs=ALSO_DNS or ["a way back in if the address changes"], how="nmcli shows it for the active connection")

    def compose():
        for file, service, key, sub in _py(COMPOSE):
            f.add("compose", "compose.%s.%s%s" % (service, key, "." + sub if sub else ""), "Docker compose %s: %s%s" % (service, say(key), " " + sub if sub else ""),
                  [key, sub, "container"], [file, "services", service, key] + ([sub] if sub else []),
                  "server_write_file(\"%s\", <whole file>), then server_run(\"docker compose -f %s up -d\")" % (file, file), tool="server_write_file", how="the compose project has it")
        for name, image, project in boxes()["boxes"]:
            f.add("compose", "container." + name, "Container %s: start, stop, restart, logs" % name, [image.split("/")[-1].split(":")[0], "docker", "reboot"], ["Docker", name],
                  "server_container_action(\"%s\", \"restart\"), server_container_logs(\"%s\")" % (name, name), tool="server_container_action", how="docker ps lists it")
            if not project:
                f.add("compose", "container.%s.recreate" % name, "Container %s: ports, volumes, environment, restart policy" % name, ["docker run", "upgrade", "image", "update"],
                      ["Docker", name, "docker run options"], "server_run(\"docker inspect %s\") shows them; it has no compose file, so a change means removing it and running it again" % name,
                      tool="server_run", how="docker ps shows no compose project for it")

    def pihole():
        box = box_of("pihole/pihole")
        keys, pages, menu, env, cli = _py(PIHOLE, PRE=["docker", "exec", box] if box else [])
        run = "docker exec %s " % box if box else ""
        web = "the Pi-hole web page (%s/admin)" % server.HOST
        at = {}
        for page, title, found in pages:
            for key, expert, group in found:
                at.setdefault(key, (title or page, expert, group))
        for key, text in keys:
            page = at.get(key)
            name = "Pi-hole %s: %s" % (say(key), first(text))
            route = "server_run(\"%spihole-FTL --config %s <value>\")" % (run, key)
            needs = ["it is set by an FTLCONF_ variable of the container, so the web page can't change it: change the variable and recreate the container"] if key in env else []
            words = [key, key.split(".")[-1]] + more(text)
            if page and page[1]:
                label = page[0].replace(" Settings", "")
                f.add("pihole", "pihole." + key, name, words + page[2].split(), [web, "Settings", label, "Expert", page[2]], route, tool="server_run", needs=needs,
                      state="appears_after", after="switching the settings page from Basic to Expert (top right)", chain=["Settings", label, "Basic/Expert switch", page[2]],
                      how="pihole.toml has it, and the page's own source marks it settings-level-expert")
            else:
                f.add("pihole", "pihole." + key, name, words, [web, "Settings", page[0].replace(" Settings", ""), page[2]] if page else [web, "Settings", "All settings", key], route,
                      tool="server_run", needs=needs, how="pihole.toml has it" + (", and the page's source" if page else ""))
        for href, label in menu:
            f.add("pihole", "pihole.page." + re.sub(r"\W+", "-", href), "Pi-hole page: " + label, [href], [web, label], "web page %s/admin/%s" % (server.HOST, href), how="its menu lists it")
        for name, text in cli:
            word = name.split(",")[-1].split("[")[0].split("<")[0]
            f.add("pihole", "pihole.cli." + re.sub(r"\W+", "-", word).strip("-"), "Pi-hole command: " + text, name.replace(",", " ").split(), ["command line", "pihole", name],
                  "server_run(\"%spihole %s\")" % (run, word.strip()), tool="server_run", how="pihole --help lists it")

    def asterisk():
        d = _py(ASTERISK, BOX=server.ASTERISK)
        etc = d["etc"]

        def change(file, module):
            reload = "server_asterisk(\"%s\")" % ("module reload " + module if module else "core reload")
            if etc:
                return "server_write_file(\"%s/%s\", <whole file>), then %s" % (etc, file, reload)
            return "change /etc/asterisk/%s where the container %s takes it from, then %s" % (file, server.ASTERISK, reload)

        seen = set()
        for module, file, obj, key, synopsis, text in d["docs"]:
            id = "asterisk.%s.%s.%s" % (module, obj, key)
            if id in seen:
                continue
            seen |= {id, (file, key)}
            f.add("asterisk", id, "Asterisk %s %s: %s" % (file[:-5], say(key), first(synopsis)), [key, obj] + more(text),
                  ["Asterisk", "/etc/asterisk/" + file, "[section] type=" + obj if file == "pjsip.conf" else "[%s]" % obj, key], change(file, module),
                  tool="server_write_file" if etc else "", how="the running module %s documents it" % module)
        running, there = set(d["running"]), set(d["there"])
        for file, keys in d["files"]:
            base = file[:-5]
            reader = READER.get(base)
            if reader is None:
                reader = next((p + base for p in ("", "res_", "app_", "chan_", "func_", "pbx_") if p + base in there), None)
            if file in SAMPLES or reader is None or (reader and reader not in there):
                continue  # no module on this server reads it
            loaded = not reader or reader in running
            for sec, key in keys:
                sec = sec or "top of the file"
                id = "asterisk.file.%s.%s.%s" % (base, sec, key)
                if (file, key) in seen or id in seen:
                    continue
                seen.add(id)
                f.add("asterisk", id, "Asterisk %s %s" % (base, say(key)), [key, sec], ["Asterisk", "/etc/asterisk/" + file, "[%s]" % sec, key], change(file, reader),
                      tool="server_write_file" if etc else "", state="present" if loaded else "appears_after",
                      after="" if loaded else "loading %s.so (modules.conf, or server_asterisk(\"module load %s.so\"))" % (reader, reader),
                      chain=[] if loaded else ["load = %s.so in modules.conf" % reader, "module load", "%s %s" % (file, key)],
                      how="the file on the server lists it" + ("" if loaded else "; the module is installed but not loaded"))
        for name, text in d["apps"]:
            f.add("asterisk", "asterisk.app." + name, "Asterisk dialplan application %s: %s" % (name, first(text)), [say(name), "dialplan"], ["Asterisk", "/etc/asterisk/extensions.conf", name + "()"],
                  "server_asterisk(\"core show application %s\") for its options; use it in extensions.conf" % name, tool="server_asterisk", how="core show applications lists it")
        for name, text in dict(d["funcs"]).items():
            f.add("asterisk", "asterisk.func." + name, "Asterisk dialplan function %s: %s" % (name, first(text)), [say(name), "dialplan"], ["Asterisk", "/etc/asterisk/extensions.conf", name + "()"],
                  "server_asterisk(\"core show function %s\") for its options; use it in extensions.conf" % name, tool="server_asterisk", how="core show functions lists it")
        for name, text in d["cli"]:
            bare = re.split(r" [\[{<|]", name)[0]
            f.add("asterisk", "asterisk.cli." + bare.replace(" ", "-"), "Asterisk command %s: %s" % (bare, first(text)), ["cli", "console"], ["Asterisk", "command line", bare],
                  "server_asterisk(\"%s\")" % bare, tool="server_asterisk", how="core show help lists it")

    def homebridge():
        box = box_of("homebridge")
        page = "Homebridge (web page on %s)" % server.HOST
        for p in _remote("docker exec %s node -e %s" % (shlex.quote(box), shlex.quote(HOMEBRIDGE))):
            short, title = p["p"].replace("homebridge-", ""), p["alias"]
            path = [page, "Plugins", p["p"], "Plugin Config"]
            route = "web page > Plugins > %s > Plugin Config, or config.json of the container %s, then restart Homebridge" % (p["p"], box)
            f.add("homebridge", "homebridge." + short, "Homebridge plugin %s (%s)" % (title, p["ver"]), [short, "homekit"], path[:3], route, how="installed, with a settings form")
            for key, label, text, where, cond, lst, holds in p["fields"]:
                after, chain = "", []
                keys = re.findall(r"model\.([\w.\[\]]+)", cond)
                if cond and not holds:
                    on = say(keys[0].split(".")[-1]) if keys else cond
                    after = "setting \"%s\" so that the form's own condition holds: %s" % (on, re.sub(r"\s+", " ", cond)[:160])
                    chain = path[1:] + where + [on, label or say(key)]
                elif lst:
                    after, chain = "adding an entry to %s" % lst, path[1:] + ["Add " + lst, label or say(key)]
                f.add("homebridge", "homebridge.%s.%s" % (short, key), "Homebridge %s: %s" % (title, label or say(key.split(".")[-1])), [key.split(".")[-1], "homekit", short] + more(text),
                      path + where + [label or say(key)], route, state="appears_after" if after else "present", after=after, chain=chain,
                      needs=[] if p["set"] else ["the plugin set up once"], how="the plugin's own settings form (config.schema.json) has it")

    f.source("system", system)
    try:
        has = boxes()
    except server.ServerError as e:
        f.failed["containers"] = str(e)[:160]
        return f
    if has["boxes"]:
        f.source("compose", compose)
    if box_of("pihole/pihole") or has["pihole"]:
        f.source("pihole", pihole)
    if server.ASTERISK:
        f.source("asterisk", asterisk)
    if box_of("homebridge"):
        f.source("homebridge", homebridge)
    return f


def check(option):
    """For options put in by hand: {"file": "/path", "has": "text"} or {"container": name, "file": ..., "has": ...}."""
    c = option["check"]
    if not c.get("file") or not c.get("has"):
        return None
    inside = "docker exec %s " % shlex.quote(c["container"]) if c.get("container") else ""
    code, _ = server._run("%sgrep -qF -- %s %s" % (inside, shlex.quote(c["has"]), shlex.quote(c["file"])))
    return {0: True, 1: False}.get(code)
