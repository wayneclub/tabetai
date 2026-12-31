#!/usr/bin/env python3
"""Fail when runtime code imports a third-party package missing from requirements.txt.

Scans src/ and integrations/ (the code that ships in the skill bundle) for
absolute imports, drops the standard library and Tabetai's own package, and
compares the rest with requirements.txt. Also fails on stale entries that
nothing imports any more, so the list cannot silently rot in either
direction. Run after adding or removing an import:

    python3 tools/check_requirements.py
"""
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = ("src", "integrations")
# Import name -> distribution name, where they differ beyond _/- spelling.
DIST_NAMES = {"curl_cffi": "curl-cffi", "PIL": "pillow"}


def imported_top_levels():
    tops = {}
    for name in SCAN_DIRS:
        for path in sorted((ROOT / name).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                modules = []
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    modules = [node.module]
                for module in modules:
                    top = module.split(".")[0]
                    if top != "tabetai" and top not in sys.stdlib_module_names:
                        tops.setdefault(top, []).append(
                            f"{path.relative_to(ROOT)}:{node.lineno}")
    return tops


def requirement_names():
    names = set()
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        match = re.match(r"([A-Za-z0-9_.-]+)", line)
        if match:
            names.add(match.group(1).lower().replace("_", "-"))
    return names


def main():
    imports = imported_top_levels()
    listed = requirement_names()
    needed = {DIST_NAMES.get(top, top.replace("_", "-")).lower(): top for top in imports}
    problems = []
    for dist, top in sorted(needed.items()):
        if dist not in listed:
            problems.append(
                f"missing from requirements.txt: {dist} "
                f"(imported as {top} in {', '.join(imports[top])})")
    for dist in sorted(listed - set(needed)):
        problems.append(f"stale in requirements.txt, nothing imports it: {dist}")
    if problems:
        print("\n".join(problems))
        return 1
    print(f"requirements.txt OK: {', '.join(sorted(listed)) or '(no third-party packages)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
