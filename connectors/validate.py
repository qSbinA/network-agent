#!/usr/bin/env python3
"""Check every connector manifest.

  python connectors/validate.py                 every connector in connectors/archive/
  python connectors/validate.py <name> ...      only these
  python connectors/validate.py <path> ...      a connector folder or a connector.json anywhere

Exit code 0 when all are good, 1 when one is not.
"""
import ast
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "common"))
import manifest  # noqa: E402


def names_in(file):
    """(does it call option_map.attach, the names of its functions), read as code: a comment or a text doesn't count."""
    try:
        tree = ast.parse(file.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return False, set()
    attaches = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "attach"
                   and isinstance(n.func.value, ast.Name) and n.func.value.id == "option_map" for n in ast.walk(tree))
    return attaches, {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def both_tools(folder, data):
    """Every connector has find_option and refresh_map: its own server attaches them, and an outside package names the
    companion that serves them."""
    if data.get("kind") == "upstream":
        if not data.get("companion"):
            return ["find_option and refresh_map are missing: name the \"companion\" connector that serves them for this package"]
        companion = manifest.connector_dir(data["companion"], "archive")
        files = [companion / ("map_%s.py" % folder.name.replace("-", "_")), companion / "server.py"]
        if not files[0].is_file() or not files[1].is_file():
            return ["the companion %s has no map_%s.py" % (data["companion"], folder.name.replace("-", "_"))]
        if not {"find_option", "refresh_map"} <= names_in(files[1])[1]:
            return ["the companion %s has not both find_option and refresh_map" % data["companion"]]
        return []
    server = folder / (data.get("start", {}).get("args") or ["server.py"])[0]
    attaches, defined = names_in(server)
    if attaches or {"find_option", "refresh_map"} <= defined:
        return []
    return ["find_option and refresh_map are missing: add option_map.attach(mcp, \"%s\") before mcp.run()" % folder.name]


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
            folders = sorted(p for where in ("archive", "mine") if (HERE / where).is_dir()
                             for p in (HERE / where).iterdir() if p.is_dir() and p.name not in ("tools", "__pycache__"))
    except (manifest.ManifestError, OSError) as e:
        print("ERROR: %s" % e)
        return 1

    bad, core = 0, []
    for folder in folders:
        try:
            data = manifest.load(folder)
            errors = manifest.check(data, folder)
            if not errors:
                errors = both_tools(folder, data)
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
