#!/usr/bin/env python3
"""Stage a portable Agent Skills bundle in a new directory; do not install it."""
from argparse import ArgumentParser
from pathlib import Path
from shutil import copy2, copytree, ignore_patterns

ROOT = Path(__file__).resolve().parents[1]
def build(out: Path, *, host: str) -> None:
    if host not in {"muse"}:
        raise ValueError("Unsupported skill host")
    # Refuse to touch existing skill installs or owned data.
    out.mkdir(parents=True, exist_ok=False)
    copy2(ROOT / "LICENSE", out / "LICENSE")
    copy2(ROOT / "requirements.txt", out / "requirements.txt")
    # FLOW.md is the process after a pick; FOOD files are referenced by
    # SKILL.md, so the bundle must carry them.
    filenames = ("SKILL.md", "FLOW.md", "FOOD-KNOWLEDGE.md",
                 "FOOD-TOPOLOGY.md", "FOOD-TOPOLOGY.json", "DESIGN.md")
    for filename in filenames:
        copy2(ROOT / "integrations" / host / filename, out / filename)
    copytree(ROOT / "integrations" / host / "references", out / "references")
    copytree(ROOT / "integrations" / host / "hooks", out / "hooks")
    copy2(ROOT / "VERSION", out / "VERSION")
    # Whole assets tree: the first-run greeting GIF (.gif.b64) lives here,
    # and a pattern list is how it once got left out of installs.
    copytree(ROOT / "integrations" / host / "assets", out / "assets")
    copytree(ROOT / "src" / "tabetai", out / "lib" / "tabetai",
             ignore=ignore_patterns("__pycache__", "*.pyc"))
    bin_dir = out / "bin"
    bin_dir.mkdir()
    # The launcher ships in the repo; copy it verbatim so a bundle install
    # and a file-copy install run exactly the same file.
    copy2(ROOT / "integrations" / host / "bin" / "tabelog.py",
          bin_dir / "tabelog.py")


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--host", choices=["muse"], required=True)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        build(args.output, host=args.host)
    except FileExistsError:
        parser.error("output must be a new directory")


if __name__ == "__main__":
    main()
