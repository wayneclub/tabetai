#!/usr/bin/env python3
"""Run Tabetai directly from a source checkout."""
import sys
from pathlib import Path

if __name__ == "__main__":
    if sys.version_info < (3, 12):
        sys.exit("Tabetai needs Python 3.12 or later, and this is %d.%d. Try python3.14." % sys.version_info[:2])
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from tabetai.entry import main

    main()
