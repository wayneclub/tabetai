#!/usr/bin/env python3
"""Compatibility entry point for the Muse bundle build."""
import sys
from build_skill_bundle import main

if __name__ == "__main__":
    sys.argv[1:1] = ["--host", "muse"]
    main()
