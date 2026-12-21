#!/usr/bin/env python3
"""Install Tabetai directly as a Muse custom skill (new src layout).

Usage (from a checkout of wayneclub/tabetai):
    python3 tools/install_muse_skill.py
    python3 tools/install_muse_skill.py --dest ~/workspace/custom-skills/tabelog-booking

Builds the Muse bundle in a staging directory, verifies the launcher runs,
then swaps it into the destination. User data files in the destination
(favorites/waitlist/bookings/calendar state) are preserved.
"""
from argparse import ArgumentParser
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns, move, rmtree
import subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[1]
PRESERVE = ("favorites.json", "waitlist.json", "bookings.json")

def main() -> None:
    p = ArgumentParser(description=__doc__)
    p.add_argument("--dest", type=Path, default=Path.home()/"workspace/custom-skills/tabelog-booking")
    args = p.parse_args(); dest = args.dest.expanduser()
    with tempfile.TemporaryDirectory() as td:
        stage = Path(td)/"bundle"
        subprocess.run([sys.executable, str(ROOT/"tools/build_skill_bundle.py"),
                        "--host", "muse", str(stage)], check=True)
        subprocess.run([sys.executable, str(stage/"bin/tabelog.py"), "--help"],
                       check=True, capture_output=True)
        saved = {}
        if dest.exists():
            for name in PRESERVE:
                f = dest/name
                if f.exists(): saved[name] = f.read_bytes()
            rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        move(str(stage), str(dest))
        for name, data in saved.items(): (dest/name).write_bytes(data)
    print(f"Installed Tabetai skill to {dest}")
    print(f"Verify: python3 {dest}/bin/tabelog.py --help")

if __name__ == "__main__":
    main()
