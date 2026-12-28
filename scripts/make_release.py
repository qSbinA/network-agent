#!/usr/bin/env python3
"""make_release.py - for the maintainer: makes the files of one release. It publishes nothing.

  python scripts/make_release.py --hashes     write update/shipped.json again, then commit it
  python scripts/make_release.py              build, sign and check the release of VERSION

A release is built from what git has staged, into local/release/<version>/:
  network-agent-<version>.zip          the project
  network-agent-<version>.zip.sha256   its checksum
  network-agent-<version>.zip.sig      the signature that scripts/update.py asks for
  upgrade.py                           scripts/update.py, the one step from v1 and v1.1
Publish all four on a GitHub release with the tag v<version>-public, as a full release: not a draft
and not a prerelease.

The private key stays outside the repository (--key, standard
~/.network-agent-signing/release-key.pem). It needs git and openssl.
"""

import argparse
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update  # noqa: E402

ROOT = update.ROOT
SHIPPED = "update/shipped.json"
NEWS = "update/whatsnew.txt"
KEY = os.path.join(os.path.expanduser("~"), ".network-agent-signing", "release-key.pem")


def stop(text):
    sys.exit("make_release: " + text)


def git(*words, data=None):
    done = subprocess.run(["git", "-c", "core.quotepath=false"] + list(words), cwd=ROOT, input=data, capture_output=True)
    if done.returncode:
        stop("git %s failed: %s" % (words[0], done.stderr.decode("utf-8", "replace").strip()))
    return done.stdout


def blobs(ids):
    """{id: bytes} for git objects."""
    out = io.BytesIO(git("cat-file", "--batch", data="".join(i + "\n" for i in ids).encode()))
    found = {}
    for wanted in ids:
        head = out.readline().split()
        if len(head) != 3:
            stop("git has no object %s" % wanted)
        found[wanted] = out.read(int(head[2]))
        out.read(1)
    return found


def tree(revision=None):
    """{path: (bytes, mode)} of a tag or commit, or of what is staged."""
    words = ["ls-tree", "-r", "-z", revision] if revision else ["ls-files", "-s", "-z"]
    entries = []
    for row in git(*words).decode("utf-8").split("\0"):
        if not row:
            continue
        meta, name = row.split("\t", 1)
        meta = meta.split()
        mode, ident = meta[0], meta[2] if revision else meta[1]
        if mode not in ("100644", "100755"):
            stop("%s is a link or a submodule: a release holds plain files only" % name)
        entries.append((name, ident, 0o755 if mode == "100755" else 0o644))
    content = blobs([i for _, i, _ in entries])
    return {name: (content[ident], mode) for name, ident, mode in entries}


def released():
    """{version: tag} of the releases that git knows."""
    out = {}
    for tag in git("tag", "--list").decode().split():
        found = update.TAG.fullmatch(tag)
        if found:
            out[found.group(1)] = tag
    return out


def hashes_of(files):
    return {name: update.file_hash(content) for name, (content, _) in sorted(files.items()) if name != SHIPPED}


def shipped_list(version, staged):
    """What every version shipped: tagged ones from their tag, the new one from what is staged."""
    versions = update.read_json(os.path.join(ROOT, *SHIPPED.split("/")), {}).get("versions") or {}
    tags = released()
    for old, tag in tags.items():
        versions[old] = hashes_of(tree(tag))
    if version not in tags:
        versions[version] = hashes_of(staged)
    return {v: versions[v] for v in sorted(versions, key=update.number)}


def write_shipped(versions):
    text = json.dumps({"about": "SHA-256 of each shipped file, CRLF read as LF. Written by scripts/make_release.py.",
                       "versions": versions}, indent=1, sort_keys=False) + "\n"
    update.write_bytes(os.path.join(ROOT, *SHIPPED.split("/")), text.encode("utf-8"))
    return text.encode("utf-8")


def case_clash(staged, versions):
    """Two names, now or in an earlier release, that differ only in capitals: (one, other), or None."""
    seen = {}
    for name in [n for files in versions.values() for n in files] + list(staged):
        first = seen.setdefault(name.lower(), name)
        if first != name:
            return first, name
    return None


def openssl():
    found = shutil.which("openssl")
    git_path = shutil.which("git")
    if not found and git_path and os.name == "nt":  # Git for Windows brings one
        base = os.path.dirname(os.path.dirname(git_path))
        found = next((p for p in (os.path.join(base, d, "bin", "openssl.exe") for d in ("mingw64", "usr")) if os.path.isfile(p)), None)
    return found or stop("openssl isn't there")


def sign(key, message):
    public = subprocess.run([openssl(), "rsa", "-in", key, "-noout", "-modulus"], capture_output=True, text=True)
    if public.returncode or int(public.stdout.strip().split("=")[-1] or "0", 16) != update.MODULUS:
        stop("the key at %s isn't the one whose public half scripts/update.py holds" % key)
    done = subprocess.run([openssl(), "dgst", "-sha256", "-sign", key], input=message, capture_output=True)
    if done.returncode:
        stop("openssl couldn't sign")
    return done.stdout


def make_zip(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name in sorted(files):
            content, mode = files[name]
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))  # the same files give the same zip
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)
    return out.getvalue()


def check_output(version, package, checksum, signature):
    """Open the release as a user's updater will, and run the same quick checks on it."""
    update.check_package(version, package, checksum, signature)
    with tempfile.TemporaryDirectory(prefix="network-agent-release-", ignore_cleanup_errors=True) as folder:
        update.ROOT = folder
        try:
            for file, content in zip(update.package_files(version), (package, checksum, signature)):
                update.write_bytes(file, content)
            files, _ = update.open_package(version)
            for name, (content, mode) in files.items():
                update.write_bytes(os.path.join(folder, *name.split("/")), content, mode)
            failed = update.check_install(sorted(files))
        finally:
            update.ROOT = ROOT
    if failed:
        stop("the release fails the quick checks, so every updater would put it back: " + failed)


def main():
    p = argparse.ArgumentParser(prog="make_release.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--hashes", action="store_true", help="only write update/shipped.json")
    p.add_argument("--tag", help="the tag of this release; it has to say what VERSION says")
    p.add_argument("--key", default=KEY)
    p.add_argument("--out", help="default: local/release/<version>")
    a = p.parse_args()

    staged = tree()
    if "VERSION" not in staged:
        stop("no VERSION file is staged")
    version = update.version_line(staged["VERSION"][0].decode("utf-8", "replace"))
    if not version:
        stop('VERSION has to read like "1.2 public"')
    versions = shipped_list(version, staged)
    text = write_shipped(versions)
    if a.hashes:
        print("update/shipped.json lists %s." % ", ".join(versions))
        if version in released():
            print("Note: %s is already released, so its list is the tag's. Set VERSION before the next release." % version)
        return 0

    tag = a.tag or "v%s-public" % version
    if tag != "v%s-public" % version:
        stop("VERSION says %s, so the tag is v%s-public and not %s" % (version, version, tag))
    others = [v for v in set(versions) | set(released()) if v != version]
    if any(update.number(v) >= update.number(version) for v in others):
        stop("%s isn't newer than every release so far (%s)" % (version, ", ".join(sorted(others, key=update.number))))
    tags = released()
    if version in tags and tree(tags[version]) != staged:
        stop("%s is already released, and what is staged differs from it" % version)
    git("diff", "--quiet")  # what isn't staged would be left out unnoticed
    if staged.get(SHIPPED, (b"",))[0] != text:
        stop("update/shipped.json has changed: commit it, then run this again")
    if NEWS not in staged or not update.one_line(staged[NEWS][0].decode("utf-8", "replace")):
        stop("update/whatsnew.txt needs one line: what is new for the user")
    clash = case_clash(staged, versions)
    if clash:
        stop("%s and %s differ only in capitals. Windows and macOS see one file, so no updater could install "
             "this: keep the earlier spelling" % clash)
    for name in staged:
        if update.personal(name) or not update.safe_name(name):
            stop("%s can't be part of a release" % name)

    package = make_zip(staged)
    zip_name, sum_name, sig_name = update.asset_names(version)
    digest = update.hashlib.sha256(package).hexdigest()
    checksum = ("%s  %s\n" % (digest, zip_name)).encode("ascii")
    signature = sign(a.key, update.signed_text(version, digest))
    check_output(version, package, checksum, signature)

    out = os.path.abspath(a.out or os.path.join(ROOT, "local", "release", version))
    for name, content in ((zip_name, package), (sum_name, checksum), (sig_name, signature),
                          ("upgrade.py", staged["scripts/update.py"][0])):
        update.write_bytes(os.path.join(out, name), content)
    print("Release %s is in %s: %d files, %d bytes. Signature and quick checks passed." % (tag, out, len(staged), len(package)))
    print("Nothing was published.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
