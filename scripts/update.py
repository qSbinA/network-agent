#!/usr/bin/env python3
"""update.py - keeps Network Agent up to date.

New code comes from the published releases of one repository, github.com/qSbinA/network-agent, and
from nowhere else. No setting changes that. A release is installed only when its signature matches
the key below. It replaces the project's own files and never your settings, passwords, map, logs or
the connectors you or the agent built.

  python scripts/update.py             look now and install, and say what happened
  python scripts/update.py --off       no automatic updates
  python scripts/update.py --on        automatic updates again (the standard)
  python scripts/update.py --status    how things stand (--json for a program)
  python scripts/update.py --undo      back to the version before the last update
  python scripts/update.py --renew     build again what a new version needs, if that couldn't be done

The session hooks use --session-start and --session-end.

This file is also published with each release as upgrade.py, the one step from v1 and v1.1: saved
as local/upgrade.py in your folder and run once. So it needs nothing but Python's standard library.
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

sys.dont_write_bytecode = True

# ---------- where releases come from, and whose signature counts ----------
# These are fixed in this file on purpose. Nothing reads them from a setting or the environment.
REPO = "qSbinA/network-agent"
API = "https://api.github.com/repos/%s/releases?per_page=100" % REPO
DOWNLOADS = "https://github.com/%s/releases/download/" % REPO
SCHEME = "https"
HOSTS = ("api.github.com", "github.com", "objects.githubusercontent.com",
         "release-assets.githubusercontent.com", "codeload.github.com")
PORTS = (None, 443)

# The public half of the signing key (RSA, 3072 bits).
MODULUS = int(
    "B184F8D3B66AF331AB1410C9172049C9DDA138F944A3337F7C87FA1CE32BD476343DAE87BA8B21136DC31BED7EE86F1B"
    "9E63C8B17281E012367E63AE8A8DA47BD6CE29A43AD82DE23133D10F4DE11304C6F43710256C550806E1A1D6EC663722"
    "C3DF9E857F9D1D481FE0BB2C5451C982D1DE3066B4AB86DAA143BACD1B223888B8107030A7BFD54C070B5331C55857BF"
    "0F82B12F244AFA8880BEBA4295561D4068911D90B060807288E4B3F0E4FBB343DC7976D7380AA2DFE7A66C61036A62AE"
    "1038DE0B6E9EC4DC6194467F66D793150AF400FB9EB8E9DF70A39D8C45DC533C33E992FD613E2D257C3B4667F4859CBD"
    "345C85F117C788959D03B8FFD6D79A8E8BC3FC5810486EDF169060690CC30273CF077D476BF382800A20A1536AE51F6C"
    "676A6CBE9F191F343D355CE084539EEF2391FA0105AEC17590DAA64FB07844722002CB3BC7F5C417F446604FF8405C61"
    "AF42A7137949FF6E4A8B667228C6B7CCC9EDCBA7854966F590E3ADDA35FF13237CEF3F8DA0915A9BFC5BA5527813F4CD", 16)
EXPONENT = 65537
# A signature made with that key over KNOWN_TEXT: proof that this computer's check works.
KNOWN_TEXT = b"Network Agent known answer\n"
KNOWN_SIGNATURE = bytes.fromhex(
    "2e8ecf03782688f73ae3832eab9c966e334e10c235fd5b4dc121d883fe5722b05ca89a9a0fb1fbf1615993932cca112a"
    "439d40c086ec7f21dd1845b6b1e6320986ded1eae5b7cf6101bbc7751a430798d0dc4e42f3f9273726c6dc221c7a826f"
    "fc0769253689a167ae8bddc5509360618c41f08fe1418db40f6083e53bd7adfd0abbc82e78050d1b28512c37ea74bceb"
    "a2924d7e0fabe187641f4d1555b38daeadcc632894b92628ed3957eac256f534e3e5b486bd9a6730323549ee51cf5507"
    "754ac60dde37bdbbfc56c897c80d1a40ef40d780b9ccafc2c5f44ab43dd3a806afc02a3fa5d054496bf65bd9d3cdc6f7"
    "5f4047dc53d4a221fcd950ed01d4dcd9a025edfbbe795a101f3e18ad2b27b182a2b7301fb94e49f2b49f30c9ae522b14"
    "b75a46f05b8c46b76dda2803a2ab39bcea778c80ca63b55d6132164c83ac660ec8e203b7b01e5eefa323d699d32b73e7"
    "31d82dbd338706a38175e94d7153fe9e5fe4141f055f0040d8298bc36496a8240944264c01bdac0460c501a8468b2a55")

# ---------- limits ----------
DAY = 24 * 3600
MAX_LIST, MAX_ZIP, MAX_NOTE = 4 * 1024 * 1024, 20 * 1024 * 1024, 4096
MAX_FILES, MAX_FILE, MAX_TOTAL, MAX_RATIO = 2000, 8 * 1024 * 1024, 60 * 1024 * 1024, 120
TIMEOUT, DOWNLOAD_SECONDS, CHECK_SECONDS = 20, 600, 90
NEEDS_PYTHON = (3, 12)
SHIPPED = "update/shipped.json"  # what each version shipped

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)  # this file is in scripts/, or in local/ as upgrade.py
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}
QUIET = "NETWORK_AGENT_UPDATING"  # set while an update checks itself: the hooks then leave updating alone


class Refused(Exception):
    """A release, or a state of this folder, that nothing may be installed from."""


class Blocked(Exception):
    """Something in this folder stands in the way. The release itself may be fine."""


class Offline(Exception):
    """GitHub didn't answer as expected. Try another day."""


def path(*parts):
    return os.path.join(ROOT, *parts)


def work(*parts):
    return path("local", "update", *parts)


# ---------- small files ----------
def read_json(file, empty):
    try:
        with open(file, encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return empty
    return data if isinstance(data, type(empty)) else empty


def write_bytes(file, data, mode=None):
    """Write a file in one step: it is the old one or the new one, never half of one."""
    os.makedirs(os.path.dirname(file), exist_ok=True)
    temporary = "%s.%d.new" % (file, os.getpid())
    with open(temporary, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if mode and os.name != "nt":
        os.chmod(temporary, mode)
    try:
        if os.name == "nt" and os.path.isfile(file) and not os.access(file, os.W_OK):
            os.chmod(file, stat.S_IWRITE)
        for attempt in range(5):  # on Windows a virus scanner can hold a file for a moment
            try:
                os.replace(temporary, file)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.2 * (attempt + 1))
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def write_json(file, data):
    write_bytes(file, (json.dumps(data, indent=1) + "\n").encode("utf-8"))


def read_bytes(file):
    with open(file, "rb") as f:
        return f.read()


def remove_tree(folder):
    def writable(remove, target, _):
        try:
            os.chmod(target, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            remove(target)
        except OSError:
            pass
    if os.path.islink(folder):
        os.remove(folder)
    elif os.path.isdir(folder):
        shutil.rmtree(folder, onerror=writable)


# ---------- locks ----------
@contextlib.contextmanager
def lock(name, wait=0.0):
    """True while this process holds the lock. The system frees it when a process dies."""
    os.makedirs(work(), exist_ok=True)
    handle = open(work(name + ".lock"), "a+b")
    held, end = False, time.time() + wait
    try:
        while not held:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = True
            except OSError:
                if time.time() >= end:
                    break
                time.sleep(0.05)
        yield held
    finally:
        if held and os.name == "nt":
            import msvcrt
            handle.seek(0)
            with contextlib.suppress(OSError):
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        handle.close()


# ---------- state (local/update.json) ----------
def state():
    return read_json(path("local", "update.json"), {})


def change_state(**values):
    """Set values in local/update.json; None removes one."""
    with lock("state", 5):
        data = state()
        for key, value in values.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        write_json(path("local", "update.json"), data)
    return data


def automatic():
    """On unless the user switched it off."""
    return state().get("off") is not True


# ---------- versions ----------
TAG = re.compile(r"v(\d{1,4}(?:\.\d{1,4}){0,3})-public")


def number(text):
    """'1.1' -> (1, 1, 0, 0)."""
    parts = [int(p) for p in str(text).split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def version_line(text):
    found = re.match(r"(\d{1,4}(?:\.\d{1,4}){0,3}) public\s*$", text.split("\n", 1)[0].strip("\ufeff \r"))
    return found.group(1) if found else None


def installed():
    try:
        with open(path("VERSION"), encoding="utf-8-sig") as f:
            return version_line(f.readline())
    except (OSError, UnicodeError):
        return None


def skipped():
    return [v for v in state().get("skipped") or [] if isinstance(v, str)]


def wanted(version, current=None):
    """True for a release that may be installed: newer than what is here, and not one that failed."""
    current = current or installed()
    return bool(current and version and re.fullmatch(r"\d{1,4}(\.\d{1,4}){0,3}", version)
                and number(version) > number(current) and version not in skipped())


# ---------- signature ----------
def signed_text(version, digest):
    """What a release's signature is over. The version is part of it, so that an older signed package can't
    be offered again as a newer one."""
    return ("Network Agent release\nversion: %s\nsha256: %s\n" % (version, digest)).encode("ascii")


def verifies(message, signature):
    """RSA PKCS#1 v1.5 with SHA-256. The whole block is built and compared; nothing in it is parsed."""
    size = (MODULUS.bit_length() + 7) // 8
    if len(signature) != size:
        return False
    value = int.from_bytes(signature, "big")
    if value >= MODULUS:
        return False
    digest = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(message).digest()
    expected = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
    return pow(value, EXPONENT, MODULUS).to_bytes(size, "big") == expected


def can_verify():
    try:
        wrong = KNOWN_SIGNATURE[:-1] + bytes([KNOWN_SIGNATURE[-1] ^ 1])
        return (MODULUS.bit_length() >= 3072 and verifies(KNOWN_TEXT, KNOWN_SIGNATURE)
                and not verifies(KNOWN_TEXT, wrong) and not verifies(KNOWN_TEXT + b".", KNOWN_SIGNATURE))
    except Exception:
        return False


def only_tell():
    """Why this folder only hears about a new release and installs nothing, or None."""
    if os.path.lexists(path(".git")):
        return "This folder is a git checkout, so nothing was installed: update it with git."
    if not can_verify():
        return "This computer can't check signatures, so nothing was installed: see github.com/%s/releases." % REPO
    if sys.version_info < NEEDS_PYTHON:
        return "It needs Python %d.%d or newer, so nothing was installed." % NEEDS_PYTHON
    return None


# ---------- GitHub ----------
def check_url(url):
    """Only HTTPS to GitHub's own hosts. Every address, redirects included, goes through here."""
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        raise Refused("not an address: %r" % url[:100])
    if (parts.scheme != SCHEME or parts.hostname not in HOSTS or port not in PORTS
            or parts.username is not None or parts.password is not None or "\\" in url):
        raise Refused("an address that isn't GitHub over HTTPS: %s://%s" % (parts.scheme, parts.netloc[:100]))
    return url


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        check_url(new_url)
        return super().redirect_request(request, fp, code, message, headers, new_url)


def tls():
    context = ssl.create_default_context()
    # A Python from python.org on a Mac has no certificates of its own; the system's file is there.
    if sys.platform == "darwin" and not context.cert_store_stats().get("x509_ca") and os.path.isfile("/etc/ssl/cert.pem"):
        context.load_verify_locations("/etc/ssl/cert.pem")
    return context


def fetch(url, limit, seconds):
    """The body of one address, at most `limit` bytes and `seconds` long."""
    check_url(url)
    end = time.time() + seconds
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=tls()), Redirects())
    request = urllib.request.Request(url, headers={"User-Agent": "network-agent-updater", "Accept": "*/*"})
    try:
        with opener.open(request, timeout=min(TIMEOUT, seconds)) as answer:
            check_url(answer.geturl())
            chunks, size = [], 0
            while True:
                chunk = answer.read1(65536)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise Refused("a download larger than %d bytes" % limit)
                if time.time() > end:
                    raise Offline("the download took too long")
                chunks.append(chunk)
            length = answer.headers.get("Content-Length")
            if length and length.isdigit() and int(length) != size:
                raise Offline("the download stopped early")
    except (Refused, Offline):
        raise
    except Exception as error:  # no network, a refusal by GitHub, a broken connection
        raise Offline("%s: %s" % (type(error).__name__, str(getattr(error, "reason", error))[:200]))
    return b"".join(chunks)


def asset_names(version):
    name = "network-agent-%s.zip" % version
    return name, name + ".sha256", name + ".sig"


def newest_release():
    """(version, tag) of the newest published release that is newer than this folder, or None.
    Drafts, prereleases, other tags and releases without all three files don't count."""
    try:
        releases = json.loads(fetch(API, MAX_LIST, TIMEOUT).decode("utf-8"))
    except ValueError:
        raise Offline("GitHub's list of releases can't be read")
    if not isinstance(releases, list):
        raise Offline("GitHub's list of releases can't be read")
    current, found = installed(), []
    for release in releases:
        if not isinstance(release, dict) or release.get("draft") is not False or release.get("prerelease") is not False:
            continue
        tag = TAG.fullmatch(str(release.get("tag_name")))
        if not tag or not wanted(tag.group(1), current):
            continue
        assets = release.get("assets")
        there = {a.get("name") for a in assets if isinstance(a, dict)} if isinstance(assets, list) else set()
        if there.issuperset(asset_names(tag.group(1))):
            found.append((number(tag.group(1)), tag.group(1), tag.group(0)))
    return max(found)[1:] if found else None


def package_files(version):
    zip_name, sum_name, sig_name = asset_names(version)
    return work("download", zip_name), work("download", sum_name), work("download", sig_name)


def download(version, tag):
    """Fetch the three files of one release into local/update/download/, and check them."""
    deadline = time.time() + DOWNLOAD_SECONDS
    data = []
    for name, limit in zip(asset_names(version), (MAX_ZIP, MAX_NOTE, MAX_NOTE)):
        left = deadline - time.time()
        if left <= 0:
            raise Offline("the download took too long")
        data.append(fetch(DOWNLOADS + urllib.parse.quote(tag) + "/" + name, limit, left))
    check_package(version, *data)
    remove_tree(work("download"))
    for file, content in zip(package_files(version), data):
        write_bytes(file, content)


def check_package(version, package, checksum, signature):
    """The checksum and the signature. Raises Refused."""
    digest = hashlib.sha256(package).hexdigest()
    words = checksum.decode("ascii", "replace").split()
    if not words or words[0].lower() != digest:
        raise Refused("its SHA-256 checksum is wrong")
    if not can_verify() or not verifies(signed_text(version, digest), signature):
        raise Refused("its signature is wrong")


# ---------- the archive ----------
# Places that are the user's. No package may hold a file in one of them.
PERSONAL_FILES = (".env", ".mcp.json", "claude.local.md", "memory.md", ".claude/settings.local.json")
PERSONAL_FOLDERS = ("local", "network", "connectors/active", "connectors/mine", ".claude/worktrees")
DEVICE_NAMES = re.compile(r"(con|prn|aux|nul|com\d|lpt\d|conin\$|conout\$)(\..*)?")


def personal(name):
    low = name.lower()
    parts = low.split("/")
    return (low in PERSONAL_FILES or any(low == f or low.startswith(f + "/") for f in PERSONAL_FOLDERS)
            or ".git" in parts or "__pycache__" in parts or low.startswith(".claude/agent-memory")
            or parts[-1].startswith(".env") and low != ".env.example")


def safe_name(name):
    """A plain relative path that means the same file on Windows, macOS and Linux."""
    if not name or len(name) > 200 or name.startswith("/"):
        return False
    for part in name.split("/"):
        if (not re.fullmatch(r"[A-Za-z0-9 ._()+,=@\[\]{}~#!'&$-]+", part) or part in (".", "..")
                or part != part.strip() or part.endswith(".") or re.search(r"~\d", part)
                or DEVICE_NAMES.fullmatch(part.lower())):
            return False
    return True


def read_package(data):
    """{path: (bytes, file mode)} of the zip. Refuses the whole package for any entry that isn't a plain
    project file, and for an absurd size."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        entries = archive.infolist()
        if len(entries) > MAX_FILES:
            raise Refused("it holds more than %d files" % MAX_FILES)
        files, seen, folders, total = {}, set(), set(), 0
        for entry in entries:
            name = entry.orig_filename
            kind = stat.S_IFMT(entry.external_attr >> 16)
            if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise Refused("it holds a link or a special file: %r" % name[:100])
            is_folder = name.endswith("/")
            bare = name[:-1] if is_folder else name
            if not safe_name(bare) or entry.filename != name:
                raise Refused("it holds a path that isn't allowed: %r" % name[:100])
            if is_folder:
                if entry.file_size:
                    raise Refused("it holds a folder with content: %r" % name[:100])
                continue
            if personal(bare):
                raise Refused("it would write into a personal place: %r" % name[:100])
            if entry.flag_bits & 1 or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise Refused("it holds a file that is encrypted or packed in an unknown way")
            total += entry.file_size
            if entry.file_size > MAX_FILE or total > MAX_TOTAL:
                raise Refused("its files are absurdly large")
            if entry.file_size > 100_000 and entry.file_size > MAX_RATIO * max(entry.compress_size, 1):
                raise Refused("it holds a file packed absurdly small")
            low = bare.lower()
            if low in seen or low in folders:
                raise Refused("it holds two files with the same name: %r" % name[:100])
            seen.add(low)
            parts = low.split("/")
            for i in range(1, len(parts)):
                folder = "/".join(parts[:i])
                if folder in seen:
                    raise Refused("it holds a file and a folder with the same name: %r" % name[:100])
                folders.add(folder)
            with archive.open(entry) as f:
                content = f.read(entry.file_size + 1)
            if len(content) != entry.file_size:
                raise Refused("a file in it isn't the size it says")
            files[bare] = (content, 0o755 if (entry.external_attr >> 16) & 0o111 else 0o644)
        return files
    except Refused:
        raise
    except Exception as error:
        raise Refused("it can't be unpacked (%s)" % type(error).__name__)


def one_line(text, limit=200):
    line = next((l.strip() for l in text.splitlines() if l.strip()), "")
    return re.sub(r"[^ -~]", "", line)[:limit]


def file_hash(data):
    """SHA-256 with CRLF line endings read as LF."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def open_package(version):
    """The verified, unpacked package in local/update/download/, checked again at the moment of use."""
    try:
        package, checksum, signature = (read_bytes(f) for f in package_files(version))
    except OSError:
        raise Offline("the downloaded package isn't there")
    check_package(version, package, checksum, signature)
    files = read_package(package)
    needed = ("VERSION", "scripts/update.py", "update/shipped.json", "update/whatsnew.txt", "CLAUDE.md")
    if any(n not in files for n in needed):
        raise Refused("it isn't a Network Agent package")
    if version_line(files["VERSION"][0].decode("utf-8", "replace")) != version:
        raise Refused("its VERSION isn't the one of its release")
    try:
        shipped = json.loads(files["update/shipped.json"][0].decode("utf-8"))["versions"]
        shipped = {str(v): dict(f) for v, f in shipped.items()}
        for v in shipped:
            number(v)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Refused("its list of shipped files can't be read")
    return files, shipped


# ---------- the plan ----------
def target_of(name):
    """The place of a project path in this folder. Refuses a way that leads out of the folder or, through a
    link, into a personal place."""
    target = path(*name.split("/"))
    root = os.path.realpath(ROOT)
    parent = os.path.realpath(os.path.dirname(target))
    try:
        inside = os.path.relpath(parent, root).replace(os.sep, "/")
    except ValueError:
        inside = ".."
    if inside == ".." or inside.startswith("../") or (inside != "." and personal(inside + "/x")
                                                   and not name.startswith("connectors/active/")):
        raise Blocked("%s is a link in your folder that leads elsewhere" % os.path.dirname(name))
    if os.path.isdir(target) and not os.path.islink(target):
        raise Blocked("%s is a folder here and a file in the release" % name)
    walk = os.path.dirname(target)
    while len(walk) > len(ROOT):
        if os.path.lexists(walk) and not os.path.isdir(walk):
            raise Blocked("%s is a file here and a folder in the release" % os.path.relpath(walk, ROOT))
        walk = os.path.dirname(walk)
    return target


def current_bytes(target):
    return read_bytes(target) if os.path.isfile(target) else None


def own_connectors(shipped, current, new):
    """Folders in connectors/archive/ that no version up to this one shipped: the user's own."""
    older = [v for v in shipped if number(v) <= number(current)] or [v for v in shipped if number(v) < number(new)]
    known = {f.split("/")[2].lower() for v in older for f in shipped[v]
             if f.startswith("connectors/archive/") and f.count("/") > 2}
    archive = path("connectors", "archive")
    if not known or not os.path.isdir(archive):
        return []
    return sorted(n for n in os.listdir(archive)
                  if n.lower() not in known and n != "__pycache__" and os.path.isdir(os.path.join(archive, n)))


def make_plan(version, files, shipped):
    """What an install does: {"moves": [(from, to)], "write": {path: (bytes, mode)}, "delete": [paths],
    "save": [paths], "renew": [connector names]}. Changes nothing."""
    current = installed()
    hashes = {}
    for names in shipped.values():
        for name, digest in names.items():
            hashes.setdefault(name, set()).add(digest)
    plan = {"moves": [], "write": {}, "delete": [], "save": [], "renew": []}
    mine = own_connectors(shipped, current, version)
    for name in mine:
        source, target = "connectors/archive/" + name, "connectors/mine/" + name
        if os.path.lexists(path(*target.split("/"))):
            raise Blocked("connectors/mine/%s and your own connectors/archive/%s are both there: rename one" % (name, name))
        plan["moves"].append((source, target))
    moved = {s.lower() for s, _ in plan["moves"]}

    def is_moved(name):
        return "/".join(name.lower().split("/")[:3]) in moved

    for name, (content, mode) in sorted(files.items()):
        target = target_of(name)
        there = None if is_moved(name) else current_bytes(target)
        if there == content:
            continue
        plan["write"][name] = (content, mode)
        if name != SHIPPED and there is not None and file_hash(there) not in hashes.get(name, set()) | {file_hash(content)}:
            plan["save"].append(name)
    for name in sorted(shipped.get(current, {})):
        # A file this version no longer has goes, but only while it is still as it was shipped.
        if name in files or not safe_name(name) or personal(name) or is_moved(name):
            continue
        there = current_bytes(target_of(name))
        if there is not None and file_hash(there) in hashes.get(name, set()):
            plan["delete"].append(name)

    active = path("connectors", "active")
    for name in sorted(os.listdir(active)) if os.path.isdir(active) else []:
        prefix = "connectors/archive/%s/" % name
        new = {f[len(prefix):]: v for f, v in files.items() if f.startswith(prefix)}
        # A connector of the user's own, built or changed under the same name, comes first and stays as it is.
        if not new or name in mine or os.path.isfile(path("connectors", "mine", name, "connector.json")):
            continue
        renewed = False
        for rest, (content, mode) in sorted(new.items()):
            copy = "connectors/active/%s/%s" % (name, rest)
            there = current_bytes(target_of(copy))
            if there == content:
                continue
            plan["write"][copy] = (content, mode)
            renewed = True
            if there is not None and file_hash(there) not in hashes.get(prefix + rest, set()) | {file_hash(content)}:
                plan["save"].append(copy)
        if renewed:
            plan["renew"].append(name)
    return plan


# ---------- install, roll back, undo ----------
JOURNAL, LAST = "journal.json", "last.json"
UPDATER = "scripts/update.py"
# Written before anything else, so that a stopped install is put back at the next start, also after v1.1.
FIRST = (UPDATER, "hooks/session_start.py")
HALF = ("Network Agent couldn't be fully put back to the old version, because a file is in use. Close programs that "
        "have files of this folder open; the next session finishes it.")


def saved_folder(version):
    base = path("local", "saved", "%s-before-%s" % (time.strftime("%Y-%m-%d"), version))
    folder, i = base, 1
    while os.path.exists(folder):
        i += 1
        folder = "%s-%d" % (base, i)
    return folder


def keep_copy(folder, name, content):
    write_bytes(os.path.join(folder, *name.split("/")), content)


def restore(journal):
    """Put the old version back from the backup. Safe to run again after being stopped."""
    backup = work("backup", journal["backup"])
    unmoved = tuple(s.lower() + "/" for s, t in journal["moves"] if not os.path.lexists(path(*t.split("/"))))
    failed = []  # a file that another program holds: everything else is put back, then this is raised

    def take_away(name):
        target = path(*name.split("/"))
        if os.path.isfile(target):
            os.remove(target)
        folder = os.path.dirname(target)
        while len(folder) > len(ROOT) and os.path.isdir(folder) and set(os.listdir(folder)) <= {"__pycache__"}:
            remove_tree(folder)
            folder = os.path.dirname(folder)

    def put_back(name, mode):
        content = read_bytes(os.path.join(backup, *name.split("/")))
        if current_bytes(path(*name.split("/"))) != content:  # one that never changed needs no writing
            write_bytes(path(*name.split("/")), content, mode)

    def move_back(source, target):
        source, target = path(*source.split("/")), path(*target.split("/"))
        if os.path.isdir(target) and not os.path.exists(source):
            os.makedirs(os.path.dirname(source), exist_ok=True)
            os.rename(target, source)

    def attempt(step, *words):
        try:
            step(*words)
        except OSError as error:
            failed.append(error)

    # The updater itself goes last: while it is there, a stopped restore can still be finished.
    for name in sorted(journal["added"], key=lambda n: n == UPDATER):
        if not name.lower().startswith(unmoved):  # a folder never moved is still the user's own
            attempt(take_away, name)
    for name, mode in journal["replaced"].items():
        attempt(put_back, name, mode)
    for source, target in journal["moves"]:
        attempt(move_back, source, target)
    if failed:
        raise failed[0]


def half_done():
    """True while an install is neither finished nor fully taken back."""
    return os.path.exists(work(JOURNAL))


def recover():
    """An install or an undo that was stopped halfway is finished or taken back. Under the update lock."""
    journal = read_json(work(JOURNAL), {})
    if not journal:
        return None
    restore(journal)
    os.remove(work(JOURNAL))
    if journal.get("undo"):
        return None
    count_attempt(journal.get("to"))
    return journal.get("to")


def count_attempt(version):
    """A release that was stopped or couldn't be written three times is left alone."""
    attempts = dict(state().get("attempts") or {})
    attempts[version] = attempts.get(version, 0) + 1
    change_state(attempts=attempts)
    if attempts[version] >= 3 and version not in skipped():
        change_state(skipped=skipped() + [version], ready=None)


def check_install(names):
    """The quick checks, on a copy of the project files as they are now on disk, with no settings. Returns
    None when all pass, else what failed."""
    with tempfile.TemporaryDirectory(prefix="network-agent-check-", ignore_cleanup_errors=True) as copy:
        for name in names:
            target = os.path.join(copy, *name.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(path(*name.split("/")), target)
        env = {k: v for k, v in os.environ.items() if k not in ("HOME_AGENT_REPO", "PYTHONPATH")}
        env.update({QUIET: "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "HOME_AGENT_REPO": copy,
                    "CLAUDE_PROJECT_DIR": copy})
        checks = (
            ("every Python file compiles", ["-m", "compileall", "-q", "."], ""),
            ("every connector is complete", ["connectors/validate.py"], ""),
            ("the startup check runs", ["scripts/startup_check.py"], "STARTUP CHECK"),
            ("the session hook runs", ["hooks/session_start.py"], "session context"),
            # a release whose updater can't check signatures could never be followed by a repaired one
            ("the updater works", ["scripts/update.py", "--status", "--json"], '"only_tell": null'),
        )
        for label, words, expected in checks:
            try:
                done = subprocess.run([sys.executable] + words, cwd=copy, env=env, capture_output=True,
                                      input=b'{"source": "startup"}', timeout=CHECK_SECONDS, **NO_WINDOW)
            except (OSError, subprocess.TimeoutExpired) as error:
                return "%s (%s)" % (label, type(error).__name__)
            if done.returncode or expected.encode() not in done.stdout:
                return "%s (ended with %d: %s)" % (label, done.returncode,
                                                   one_line((done.stdout + done.stderr).decode("utf-8", "replace")[-400:]))
    return None


def apply(version):
    """Install the downloaded release. The caller holds the update lock and has run recover().
    Returns a dict about what was done. Raises Refused (a bad release), Blocked (this folder) or
    OSError (put back)."""
    reason = only_tell()
    if reason:
        raise Blocked(reason)
    if not wanted(version):
        raise Blocked("it isn't newer than what is here, or it failed here before")
    old = installed()
    files, shipped = open_package(version)
    plan = make_plan(version, files, shipped)
    note = one_line(files["update/whatsnew.txt"][0].decode("utf-8", "replace"))

    saved = None
    for name in plan["save"]:
        saved = saved or saved_folder(version)
        keep_copy(saved, name, read_bytes(path(*name.split("/"))))

    # The backup, then the journal, then the first change.
    if read_json(work(LAST), {}).get("backup") == old:
        os.remove(work(LAST))  # that backup is about to be written again
    remove_tree(work("backup", old))
    journal = {"from": old, "to": version, "backup": old, "added": [], "replaced": {},
               "moves": [list(m) for m in plan["moves"]], "files": sorted(files)}
    for name in list(plan["write"]) + plan["delete"]:
        target = path(*name.split("/"))
        in_moved = any(name.lower().startswith(s.lower() + "/") for s, _ in plan["moves"])
        if os.path.isfile(target) and not in_moved:
            keep_copy(work("backup", old), name, read_bytes(target))
            journal["replaced"][name] = stat.S_IMODE(os.stat(target).st_mode)
        else:
            journal["added"].append(name)
    write_json(work(JOURNAL), journal)

    def put(name):
        content, mode = plan["write"][name]
        write_bytes(path(*name.split("/")), content, mode)

    try:
        for name in FIRST:
            if name in plan["write"]:
                put(name)
        for source, target in plan["moves"]:
            os.makedirs(os.path.dirname(path(*target.split("/"))), exist_ok=True)
            os.rename(path(*source.split("/")), path(*target.split("/")))
        for name in plan["delete"]:
            os.remove(path(*name.split("/")))
        # VERSION last: until then the folder still says that it is the old one.
        for name in sorted(plan["write"], key=lambda n: (n == "VERSION", n)):
            if name not in FIRST:
                put(name)
        failed = check_install(sorted(files))
    except BaseException:
        restore(journal)
        os.remove(work(JOURNAL))
        raise
    if failed:
        restore(journal)
        os.remove(work(JOURNAL))
        change_state(skipped=skipped() + [version], ready=None,
                     notice="Network Agent %s failed its checks here, so %s was put back and %s is skipped."
                            % (version, old, version))
        remove_tree(work("download"))
        raise Refused("it failed a quick check, so %s was put back: %s" % (old, failed))

    journal["new"] = {n: file_hash(c) for n, (c, _) in plan["write"].items()}
    write_json(work(LAST), journal)
    os.remove(work(JOURNAL))
    remove_tree(work("download"))
    for name in os.listdir(work("backup")) if os.path.isdir(work("backup")) else []:
        if name != old:
            remove_tree(work("backup", name))
    where = os.path.relpath(saved, ROOT).replace(os.sep, "/") if saved else None
    notice = "Network Agent is now %s. %s" % (version, note)
    if where:
        notice += " Your changed files are saved in %s/." % where
    change_state(ready=None, attempts=None, tell=None, notice=notice, rebuild=rebuilds() or None,
                 last={"from": old, "to": version, "at": time.strftime("%Y-%m-%d %H:%M")})
    return {"from": old, "to": version, "notice": notice, "saved": where, "saved_files": plan["save"],
            "renewed": plan["renew"], "moved": [t for _, t in plan["moves"]]}


def undo():
    """Back to the version before the last update. The caller holds the update lock."""
    recover()
    last = read_json(work(LAST), {})
    if not last or installed() != last.get("to"):
        return None
    saved = None
    for name, digest in last.get("new", {}).items():  # changed since the update: keep it
        there = current_bytes(path(*name.split("/")))
        if there is not None and file_hash(there) != digest:
            saved = saved or saved_folder("undo")
            keep_copy(saved, name, there)
    change_state(skipped=sorted(set(skipped() + [last["to"]])), ready=None, notice=None, attempts=None, last=None)
    write_json(work(JOURNAL), dict(last, undo=True))
    restore(last)
    os.remove(work(JOURNAL))
    os.remove(work(LAST))
    change_state(rebuild=rebuilds() or None)
    return {"from": last["to"], "to": last["from"],
            "saved": os.path.relpath(saved, ROOT).replace(os.sep, "/") if saved else None}


# ---------- environments of switched-on connectors ----------
def wanted_environment(name):
    """The `requires` that local/venvs/<name>/ should be built from, or None when nobody says."""
    if name == "reach":  # the library for SSH, from setup/setup_lib.py
        try:
            with open(path("setup", "setup_lib.py"), encoding="utf-8") as f:
                found = re.search(r'^REACH_NEEDS = \{"python": "([\d.]+)", "packages": \[([^\]]*)\]\}', f.read(), re.M)
        except OSError:
            return None
        return {"python": found.group(1), "packages": re.findall(r'"([^"]+)"', found.group(2))} if found else None
    requires = read_json(path("connectors", "active", name, "connector.json"), {}).get("requires")
    return requires if isinstance(requires, dict) else None


def rebuilds():
    """The environments that exist and were built from something else than what is wanted now."""
    folder, out = path("local", "venvs"), []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not re.fullmatch(r"[a-z0-9-]+", name):
            continue
        needs = wanted_environment(name)
        built = read_json(os.path.join(folder, name, "requires.json"), {})
        built.pop("folder", None)
        if needs and built != needs:
            out.append(name)
    return out


REBUILD = """import sys
sys.path.insert(0, sys.argv[1])
import setup_lib as lib
lib.build_venv(sys.argv[2], {"python": sys.argv[3], "packages": sys.argv[4:]}, "python scripts/update.py --renew")
"""


def heal_environments():
    """A rebuild that was stopped left the working environment beside the new one, as <name>.old. Put it back
    unless the new one was finished (only then it has its requires.json)."""
    folder = path("local", "venvs")
    for entry in os.listdir(folder) if os.path.isdir(folder) else []:
        if not entry.endswith(".old"):
            continue
        aside, current = os.path.join(folder, entry), os.path.join(folder, entry[:-4])
        if os.path.isfile(os.path.join(current, "requires.json")):
            remove_tree(aside)
            continue
        with contextlib.suppress(OSError):
            remove_tree(current)
            os.rename(aside, current)


def renew(loud=False):
    """Build those environments again. The old one is put back when that fails, so nothing is lost."""
    with lock("renew") as held:
        if not held:
            return rebuilds()
        heal_environments()
        left = []
        for name in rebuilds():
            needs = wanted_environment(name)
            folder, aside = path("local", "venvs", name), path("local", "venvs", name + ".old")
            remove_tree(aside)
            try:
                os.rename(folder, aside)  # fails on Windows while a session still uses it
            except OSError:
                left.append(name)
                continue
            if loud:
                print("Building what the new %s needs. This can take a few minutes ..." % name, flush=True)
            try:
                done = subprocess.run([sys.executable, "-c", REBUILD, path("setup"), name, needs["python"]] + needs["packages"],
                                      capture_output=True, timeout=2700, stdin=subprocess.DEVNULL, cwd=ROOT,
                                      env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"), **NO_WINDOW)
                good = not done.returncode and name not in rebuilds() and os.path.isdir(folder)
            except (OSError, subprocess.TimeoutExpired):
                good = False
            if good:
                remove_tree(aside)
            else:
                remove_tree(folder)
                os.rename(aside, folder)
                left.append(name)
        change_state(rebuild=left or None)
        return left


def in_background(*words):
    """Start this file again, detached, so that nobody waits for it."""
    command = [sys.executable, os.path.abspath(__file__)] + list(words)
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "cwd": ROOT}
    if os.name != "nt":
        subprocess.Popen(command, start_new_session=True, **quiet)
        return
    flags = 0x08000000 | 0x00000200  # no window, its own group
    try:
        subprocess.Popen(command, creationflags=flags | 0x01000000, **quiet)  # and outside the caller's job
    except OSError:
        subprocess.Popen(command, creationflags=flags, **quiet)


# ---------- other sessions in this folder ----------
SKIP_PARENTS = re.compile(r"(sh|bash|dash|zsh|cmd|powershell|pwsh|py|python[\d.]*w?|timeout|env)(\.exe)?", re.I)


def process_table():
    """{pid: (parent pid, program name)}; {} where it can't be read."""
    table = {}
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class Entry(ctypes.Structure):
                _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                            ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                            ("parent", wintypes.DWORD), ("priority", ctypes.c_long), ("flags", wintypes.DWORD),
                            ("name", ctypes.c_wchar * 260)]
            kernel = ctypes.WinDLL("kernel32")
            kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
            for function in (kernel.Process32FirstW, kernel.Process32NextW):
                function.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel.CreateToolhelp32Snapshot(2, 0)
            entry = Entry(size=ctypes.sizeof(Entry))
            more = kernel.Process32FirstW(handle, ctypes.byref(entry))
            while more:
                table[entry.pid] = (entry.parent, entry.name)
                more = kernel.Process32NextW(handle, ctypes.byref(entry))
            kernel.CloseHandle(handle)
        elif os.path.isdir("/proc/1"):
            for pid in os.listdir("/proc"):
                if pid.isdigit():
                    with contextlib.suppress(OSError):
                        with open("/proc/%s/stat" % pid, encoding="utf-8", errors="replace") as f:
                            text = f.read()
                        name = text[text.index("(") + 1:text.rindex(")")]
                        table[int(pid)] = (int(text[text.rindex(")") + 2:].split()[1]), name)
        else:
            done = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,comm="], capture_output=True, text=True, timeout=5)
            for line in done.stdout.splitlines():
                words = line.split(None, 2)
                if len(words) == 3:
                    table[int(words[0])] = (int(words[1]), os.path.basename(words[2]).lstrip("-"))
    except Exception:
        return {}
    return table


def session_process():
    """The process id of the program that runs this hook: the first parent that is no shell and no Python."""
    table, pid, seen = process_table(), os.getpid(), set()
    while pid in table and pid not in seen:
        seen.add(pid)
        parent = table[pid][0]
        if parent not in table or parent <= 1:
            return None
        if not SKIP_PARENTS.fullmatch(table[parent][1]):
            return parent
        pid = parent
    return None


def alive(pid):
    if os.name == "nt":  # os.kill would end the process here
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5  # there, but another user's
        code = ctypes.c_ulong()
        kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        kernel.CloseHandle(ctypes.c_void_p(handle))
        return code.value == 259
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def mark_file(session):
    return work("sessions", hashlib.sha256(str(session).encode("utf-8", "replace")).hexdigest()[:32] + ".json")


def mark(session):
    """Note that this session is open here. Returns its mark's file."""
    mine = mark_file(session)
    write_json(mine, {"pid": session_process()})
    return mine


def other_sessions(mine):
    """How many other sessions look open. A mark goes when its session ends, or when its process is gone.
    Without a process id it counts for a day."""
    folder, count = work("sessions"), 0
    for name in os.listdir(folder) if os.path.isdir(folder) else []:
        file = os.path.join(folder, name)
        if file == mine or not name.endswith(".json"):
            continue
        try:
            age = time.time() - os.path.getmtime(file)
        except OSError:
            continue
        pid = read_json(file, {}).get("pid")
        if (alive(pid) and age < 30 * DAY) if isinstance(pid, int) and pid > 1 else age < DAY:
            count += 1
        else:
            with contextlib.suppress(OSError):
                os.remove(file)
    return count


# ---------- the look ----------
def look():
    """Find a newer release and fetch it. Returns its version, or None. Raises Offline and Refused."""
    release = newest_release()
    if not release:
        change_state(available=None, ready=None, tell=None)
        return None
    version, tag = release
    change_state(available=version)
    reason = only_tell()
    if reason:
        told = state().get("tell") or {}
        change_state(tell={"version": version, "why": reason,
                           "told": told.get("told", 0) if told.get("version") == version else 0})
        return version
    if state().get("ready") != version or not all(os.path.isfile(f) for f in package_files(version)):
        download(version, tag)
    change_state(ready=version, tell=None)
    return version


def background_look():
    with lock("look") as held:
        if not held or not automatic():
            return
        try:
            look()
        except Offline:
            pass  # silent: another day
        except Refused as error:
            release = state().get("available")
            change_state(ready=None, notice="Network Agent %s was not installed: %s." % (release or "update", error)
                         if release else None, error=str(error)[:300])
            remove_tree(work("download"))


def session_start(event):
    """What the SessionStart hook does. Returns at most one line to show."""
    source = event.get("source") or "startup"
    if os.environ.get(QUIET) or installed() is None:
        return ""
    mine = mark(event.get("session_id") or "unknown")
    real_start = source == "startup"
    line = ""
    with lock("update") as held:
        if held:
            try:
                line = at_start(mine, real_start)
            except OSError as error:
                line = HALF if half_done() else "Network Agent's updater couldn't write in this folder (%s)." % type(error).__name__
    if automatic() and abs(time.time() - state().get("checked", 0)) >= DAY:  # any kind of start may look
        change_state(checked=int(time.time()))
        in_background("--background-look")
    if not real_start:
        return one_line(line, 500)
    now = state()
    if now.get("notice"):
        line = now["notice"]
        if now.get("rebuild"):
            line += (" Being renewed in the background: %s. A connector that is missing now is back in your next session."
                     % ", ".join(now["rebuild"]))
        change_state(notice=None)
    elif not line and automatic():
        tell = now.get("tell") or {}
        if tell and wanted(tell.get("version")) and time.time() - tell.get("told", 0) >= DAY:
            line = "Network Agent %s is out. %s" % (tell["version"], tell["why"])
            change_state(tell=dict(tell, told=int(time.time())))
    return one_line(line, 500)


def at_start(mine, real_start):
    """The part of a session start that needs the update lock. Returns a line, or ""."""
    stopped = recover()
    if stopped:  # another try at the next start, not in this one
        return "An update to Network Agent %s was interrupted, so the old version was put back." % stopped
    line = ""
    if not real_start or other_sessions(mine):
        return line
    ready = state().get("ready")
    if ready and automatic() and not only_tell():
        if not wanted(ready):
            change_state(ready=None)
            return line
        try:
            apply(ready)
            line = ""
        except Refused as error:
            if ready not in skipped():  # a failed quick check has already said so
                change_state(skipped=skipped() + [ready], ready=None,
                             notice="Network Agent %s was not installed: %s." % (ready, error))
                remove_tree(work("download"))
        except (Blocked, Offline) as error:
            return "Network Agent %s wasn't installed: %s. Nothing changed." % (ready, error)
        except OSError as error:
            count_attempt(ready)
            if half_done():
                return HALF
            return ("Network Agent %s couldn't be written (%s), so the old version stays."
                    % (ready, type(error).__name__))
    if state().get("rebuild"):
        in_background("--background-renew")
    return line


def session_end(event):
    with contextlib.suppress(OSError):
        os.remove(mark_file(event.get("session_id") or "unknown"))


# ---------- by hand ----------
def update_now():
    """The person asked: look and install now, and say everything."""
    current = installed()
    if current is None:
        print("This isn't the Network Agent folder: there is no VERSION file beside %s." % os.path.basename(HERE))
        return 1
    with lock("update", 30) as held:
        if not held:
            print("Another update is running in this folder. Try again in a minute.")
            return 1
        try:
            if recover():
                print("An update had been interrupted: the old version was put back first.")
        except OSError:
            print(HALF)
            return 1
        current = installed()
        try:
            release = newest_release()
            if not release:
                print("Network Agent %s is up to date." % current)
                if skipped():
                    print("Skipped, because it failed here or you undid it: %s" % ", ".join(skipped()))
                return 0
            version, tag = release
            reason = only_tell()
            if reason:
                print("Network Agent %s is out; this folder has %s. %s" % (version, current, reason))
                return 1
            print("Downloading Network Agent %s from github.com/%s ..." % (version, REPO), flush=True)
            download(version, tag)
            print("Checksum and signature are right. Installing over %s ..." % current, flush=True)
            done = apply(version)
        except Offline as error:
            print("GitHub can't be reached, so nothing changed (%s)." % error)
            return 1
        except (Refused, Blocked) as error:
            print("Nothing was installed: %s." % str(error).rstrip("."))
            change_state(notice=None)
            return 1
        except OSError as error:
            print(HALF if half_done() else "The update couldn't be written, so the old version was put back (%s)." % error)
            return 1
    print(done["notice"])
    for name in done["saved_files"]:
        print("  you had changed %s: your copy is in %s/%s" % (name, done["saved"], name))
    for name in done["moved"]:
        print("  your own connector moved to %s, where updates leave it alone" % name)
    for name in done["renewed"]:
        print("  renewed the switched-on connector %s; its settings stay" % name)
    left = renew(loud=True)
    if left:
        print("  Not yet rebuilt: %s. Close Claude Code, then run: python scripts/update.py --renew" % ", ".join(left))
    print("Start a new session in this folder. Claude Code may ask again whether you trust it.")
    print("From now on it updates itself. To stop that: python scripts/update.py --off")
    change_state(notice=None)
    return 0


def status():
    now = state()
    last = read_json(work(LAST), {})
    return {"version": installed(), "on": automatic(), "source": "github.com/%s" % REPO,
            "checked": time.strftime("%Y-%m-%d %H:%M", time.localtime(now["checked"])) if now.get("checked") else None,
            "available": now.get("available") if wanted(now.get("available")) else None,
            "ready": now.get("ready") if wanted(now.get("ready")) else None,
            "only_tell": only_tell(), "skipped": skipped(), "last": now.get("last"),
            "undo": last.get("from") if last and last.get("to") == installed() else None,
            "rebuild": now.get("rebuild") or []}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="update.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = parser.add_mutually_exclusive_group()
    for name in ("on", "off", "status", "undo", "renew", "session-start", "session-end"):
        what.add_argument("--" + name, action="store_true")
    for name in ("background-look", "background-renew"):
        what.add_argument("--" + name, action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--json", action="store_true")
    a = parser.parse_args(argv)

    if a.session_start or a.session_end:  # a hook: never fails a session
        try:
            event = {}
            if sys.stdin and not sys.stdin.isatty():
                event = json.loads(sys.stdin.buffer.read(65536).decode("utf-8", "replace") or "{}")
            event = event if isinstance(event, dict) else {}
            if a.session_end:
                session_end(event)
            else:
                line = session_start(event)
                if line:
                    print(line)
        except Exception as error:
            with contextlib.suppress(Exception):
                change_state(error="%s: %s" % (type(error).__name__, str(error)[:200]))
        return 0
    if a.background_look:
        background_look()
        return 0
    if a.background_renew:
        renew()
        return 0
    if a.on or a.off:
        change_state(off=True if a.off else None, checked=None, ready=None if a.off else state().get("ready"))
        print("Automatic updates are %s." % ("off. To switch them on again: python scripts/update.py --on" if a.off else
              "on: a new release of github.com/%s is installed at the start of a session" % REPO))
        return 0
    if a.status:
        now = status()
        if a.json:
            print(json.dumps(now))
            return 0
        print("Network Agent %s. Automatic updates: %s, from %s." % (now["version"], "on" if now["on"] else "off", now["source"]))
        for key, label in (("checked", "Last look"), ("ready", "Installs at the next start"), ("available", "Newest release"),
                           ("only_tell", "Only tells"), ("undo", "--undo goes back to")):
            if now[key]:
                print("  %s: %s" % (label, now[key]))
        for key, label in (("skipped", "Skipped"), ("rebuild", "To rebuild (--renew)")):
            if now[key]:
                print("  %s: %s" % (label, ", ".join(now[key])))
        return 0
    if a.undo:
        with lock("update", 30) as held:
            try:
                done = undo() if held else None
            except OSError:
                print(HALF)
                return 1
        if not done:
            print("There is nothing to go back to." if held else "Another update is running. Try again in a minute.")
            return 1
        print("Back at Network Agent %s. %s is skipped from now on." % (done["to"], done["from"]))
        if done["saved"]:
            print("Files changed since that update are saved in %s/." % done["saved"])
        left = renew(loud=True)
        if left:
            print("Not yet rebuilt: %s. Close Claude Code, then run: python scripts/update.py --renew" % ", ".join(left))
        return 0
    if a.renew:
        left = renew(loud=True)
        print("Everything is built." if not left else
              "Not yet rebuilt: %s. Close Claude Code and run this again." % ", ".join(left))
        return 1 if left else 0
    return update_now()


if __name__ == "__main__":
    sys.exit(main())
