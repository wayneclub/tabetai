#!/usr/bin/env python3
"""Stop a release whose platforms work worse than in the last one.

Usage: python3 tools/compare_platforms.py LAST_RELEASE_CHECKOUT

It asks every platform with this code. Those that fail with changed data or repeated timeouts are asked again with the code of the last
release. When that fails too, the platform itself changed or is down, and the release may go on.
When only this code fails, twice, the exit code is 1. A platform that refuses this machine is not compared.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def ask(source: Path, platforms: list[str]) -> dict[str, list[str]]:
    """The state and reason of each platform with the code in `source`. No names means all of them."""
    with TemporaryDirectory() as folder:
        results = Path(folder) / "results.json"
        # Its exit code only repeats the results. Without the file it crashed.
        subprocess.run([sys.executable, str(ROOT / "tools/check_platform_apis.py"), "--source", str(source),
                        "--json", str(results), *platforms], stdout=sys.stderr, check=False)
        if not results.exists():
            raise RuntimeError(f"The platform check did not finish for {source}")
        return json.loads(results.read_text(encoding="utf-8"))


def names(source: Path) -> set[str]:
    code = "from tabetai.providers.registry import names; print(*names())"
    return set(subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(source.resolve() / "src")},
                              check=True, capture_output=True, text=True).stdout.split())


def failures(results: dict[str, list[str]]) -> list[str]:
    return [name for name, (state, _) in results.items() if state in {"changed", "timeout"}]


def worse(last: Path, *, ask=ask, names=names) -> dict[str, str]:
    """The platforms that fail only with the new code, and why."""
    failing = failures(ask(ROOT, []))
    if not failing:
        return {}
    # A platform that the last release does not have must work before it is released.
    known = [name for name in failing if name in names(last)]
    before = ask(last, known) if known else {}
    suspects = [name for name in failing if name not in before or before[name][0] == "ok"]
    if not suspects:
        return {}
    again = ask(ROOT, suspects)
    return {name: again[name][1] for name in failures(again)}


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    problems = worse(Path(arguments[0]))
    for name, reason in problems.items():
        print(f"- {name} fails, and the last release does not have this problem: {reason}")
    if not problems:
        print("No platform works worse than in the last release.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
