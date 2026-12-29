#!/usr/bin/env python3
"""Re-read the restaurants' own menu pages and confirm the dish titles we cite.

Usage: python3 tools/check_official_menus.py --live

One plain GET per known page. A refused, changed or empty page is reported and never
retried. Nothing is saved, and observation dates are renewed by hand after review.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.providers.menu_evidence import official_titles
from tabetai.providers.official_menu import parse_items


def read(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Tabetai/2.0"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read(4_000_000).decode("utf-8", "replace")


def check(page, fetch=read):
    """Return the item count and the cited titles that the page no longer names."""
    url, (layout, titles) = page
    try:
        names = [item["name"].casefold() for item in parse_items(fetch(url), layout)]
    except OSError as exc:
        return url, 0, titles, type(exc).__name__
    return url, len(names), [t for t in titles if not any(t.casefold() in name for name in names)], None


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", required=True, action="store_true")
    parser.parse_args(arguments)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(check, official_titles().items()))
    for url, count, missing, error in results:
        print("FAIL" if missing else "ok", count, url, error or "", missing or "")
    return int(any(missing for _, _, missing, _ in results))


if __name__ == "__main__":
    sys.exit(main())
