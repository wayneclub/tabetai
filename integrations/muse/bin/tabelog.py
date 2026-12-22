#!/usr/bin/env python3
"""Launcher: put the bundled lib/ on sys.path and run the CLI.

This file ships in the repo so installing the skill is plain file
copying only — nobody has to write code during install.
"""
import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib")
)
from tabetai.entry import main

if __name__ == "__main__":
    main()
