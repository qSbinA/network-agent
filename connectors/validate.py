#!/usr/bin/env python3
"""Check every connector manifest.

  python connectors/validate.py                 every connector in connectors/archive/
  python connectors/validate.py <name> ...      only these
  python connectors/validate.py <path> ...      a connector folder or a connector.json anywhere

Exit code 0 when all are good, 1 when one is not.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "common"))
import manifest  # noqa: E402


def folder_of(argument):
    path = Path(argument)
    if path.name == "connector.json":
        return path.resolve().parent
    if path.is_dir() and (path / "connector.json").exists():
        return path.resolve()
    return manifest.connector_dir(argument, "archive")


def main(argv):
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__.strip())
        return 0
    try:
        if argv:
            folders = [folder_of(a) for a in argv]
        else:
            archive = HERE / "archive"
            folders = sorted(p for p in archive.iterdir() if p.is_dir())
    except (manifest.ManifestError, OSError) as e:
        print("ERROR: %s" % e)
        return 1

    bad, core = 0, []
    for folder in folders:
        try:
            data = manifest.load(folder)
            errors = manifest.check(data, folder)
            if data.get("core") is True:
                core.append(folder.name)
        except manifest.ManifestError as e:
            errors = [str(e)]
        if errors:
            bad += 1
            print("FAIL  %s" % folder.name)
            for error in errors:
                print("      - %s" % error)
        else:
            print("ok    %s" % folder.name)
    if not argv and len(core) != 1:
        bad += 1
        print("FAIL  exactly one connector must have core true, found: %s"
              % (", ".join(core) or "none"))
    good = "all good" if not bad else "%d problem(s)" % bad
    print("%d connector(s) checked, %s" % (len(folders), good))
    return 1 if bad or not folders else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
