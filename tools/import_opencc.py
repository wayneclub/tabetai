#!/usr/bin/env python3
"""Turn OpenCC's TSCharacters.txt into the table that `to_simplified` reads.

Download the file from a tagged release of github.com/BYVoid/OpenCC, then run:
python3 tools/import_opencc.py --version ver.X.Y.Z TSCharacters.txt
"""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src/tabetai/localization/locale/traditional-simplified.txt"
HEADER = """\
# Traditional and simplified characters, in pairs. Written by tools/import_opencc.py: do not edit.
# From data/dictionary/TSCharacters.txt of OpenCC {version} (sha256 {digest}).
# Copyright OpenCC contributors, Apache License 2.0: see opencc-license.txt.
# Changed: only the first choice is kept, without characters that phones often cannot show.
"""


def pairs(text):
    """The first choice of every character that changes. Characters outside the basic plane lack fonts."""
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        traditional, choices = line.split("\t")
        simplified = choices.split()[0]
        if len(traditional) == len(simplified) == 1 and traditional != simplified and max(traditional, simplified) <= "\uffff":
            yield traditional + simplified


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    raw = args.file.read_bytes()
    found = list(pairs(raw.decode("utf-8")))
    lines = ["".join(found[n:n + 40]) for n in range(0, len(found), 40)]
    OUT.write_text(HEADER.format(version=args.version, digest=sha256(raw).hexdigest()) + "\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(found)} pairs in {OUT.name}")


if __name__ == "__main__":
    main()
