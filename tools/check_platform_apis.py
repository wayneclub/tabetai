#!/usr/bin/env python3
"""Ask every platform for one live search and one restaurant, and report the ones whose replies changed.

Usage: python3 tools/check_platform_apis.py [--source DIR] [--json FILE] [platform ...]

`--source` checks the code of another checkout with the probes of this one. `--json` saves the results.

The unit tests read saved replies, so only this check notices that a platform changed its API or page.
It only reads. `.github/workflows/platform-apis.yml` runs it every day. The exit code is 1 when a
platform failed or lost a field. A platform that refuses this machine (401, 403, 429) or needs a key is
listed as `blocked` and does not fail the run: GitHub's addresses are refused more often than a user's.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]
# Where to search, and the fields that at least one row must still have. `name` and `url` are always needed.
PROBES = {
    "sevenrooms": ("US", "https://www.sevenrooms.com/reservations/bourbonsteaknashville", ("address", "geo", "hero_photo_urls")),
    "tabelog": ("JP", "銀座", ("rating", "reviews")),
    "tablecheck": ("JP", "銀座", ("address", "geo", "budget_dinner")),
    "ikyu": ("JP", "銀座", ("rating", "reviews")),
    "hotpepper": ("JP", "銀座", ("geo", "budget_dinner")),
    "omakase": ("JP", "東京", ("genre",)),
    "opentable": ("US", "New York", ("rating", "reviews")),
    "yelp": ("US", "New York", ("rating", "reviews")),
    "google_maps": ("JP", "銀座", ("rating",)),
    "resy": ("US", "New York", ("rating",)),
    "inline": ("TW", "台北", ("rating", "reviews", "address")),
    "tripadvisor": ("US", "New York", ("rating", "reviews")),
    "ifoodie": ("TW", "台北", ("rating",)),
    "naver": ("KR", "강남", ("reviews",)),
    "kakao": ("KR", "강남", ("rating", "reviews")),
    "catchtable": ("KR", "강남", ("rating",)),
    "wongnai": ("TH", "Bangkok", ("rating",)),
    "openrice": ("HK", "Central", ("rating",)),
    "eatigo": ("SG", "Singapore", ("rating", "geo")),
    "hungry_hub": ("TH", "Bangkok", ("rating", "reviews", "address")),
    "chope": ("SG", "Singapore", ("rating", "reviews", "address")),
    "grab_dineout": ("SG", "Singapore", ("rating", "reviews")),
    "thefork": ("FR", "Paris", ("rating", "reviews")),
    "reztoran": ("TR", "Istanbul", ("rating", "reviews")),
    "eatapp": ("AE", "Dubai", ("area", "photo_url")),
    "zomato": ("AE", "Dubai", ("rating", "reviews")),
}
# An unsorted Ikyu search reads only suggested names. A sorted one uses its restaurant API.
SORT = {"ikyu": "rating"}
RETRY_AFTER = 20


def missing(rows: list[dict], fields: tuple[str, ...]) -> list[str]:
    return [name for name in ("name", "url", *fields) if not any(row.get(name) for row in rows)]


def probe(provider, market: str, area: str, fields: tuple[str, ...]) -> str:
    """What is wrong with the platform's replies. Empty when nothing is."""
    from tabetai.ports.catalog import SearchQuery

    catalog = provider.catalog()
    if provider.name == "sevenrooms":
        # This platform only accepts a known branch link.
        lost = missing([catalog.detail(area, "en") or {}], fields)
        return "detail lost " + ", ".join(lost) if lost else ""
    rows = catalog.search(SearchQuery(area=area, market=market, limit=10, sort=SORT.get(provider.name)))
    if not rows:
        return "search found nothing"
    if lost := missing(rows, fields):
        return f"search lost {', '.join(lost)}"
    url = next(row["url"] for row in rows if row.get("url"))
    return "" if (catalog.detail(url, "tw") or {}).get("name") else f"detail lost name: {url}"


def check(provider) -> tuple[str, str]:
    """`ok`, `blocked`, `timeout` or `changed`, and why. A failure counts only when it happens twice."""
    from tabetai.providers.transport.cooldown import refusal

    if provider.name not in PROBES:
        return "changed", "no probe: add one to PROBES"
    problem = ""
    for attempt in range(2):
        if attempt:
            time.sleep(RETRY_AFTER)
        state = "changed"
        try:
            problem = probe(provider, *PROBES[provider.name])
        except Exception as error:  # Any crash on a live reply is what this check looks for.
            status = refusal(error)[0]
            if status:
                return "blocked", f"HTTP {status}"
            if "API_KEY" in str(error):
                return "blocked", "needs a key"
            if isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError):
                state = "timeout"
            problem = f"{type(error).__name__}: {error}"
        if not problem:
            return "ok", ""
    return state, " ".join(problem.split())[:300]


def main(arguments: list[str], results_file: Path | None = None) -> int:
    from tabetai.providers.registry import _PROVIDERS

    if unknown := [name for name in arguments if name not in _PROVIDERS]:
        print(f"no such platform: {', '.join(unknown)}", file=sys.stderr)
        return 2
    providers = [_PROVIDERS[name] for name in arguments or _PROVIDERS]
    lines, failed, results = [], False, {}
    with ThreadPoolExecutor(6) as pool:
        for provider, (state, reason) in zip(providers, pool.map(check, providers)):
            failed |= state in {"changed", "timeout"}
            results[provider.name] = [state, reason]
            lines.append(f"| {provider.name} | {state} | {reason.replace('|', '/')} |")
            print(f"{state:8} {provider.name:13} {reason}", flush=True)
    if results_file:
        results_file.write_text(json.dumps(results), encoding="utf-8")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as out:
            out.write("\n".join(["| Platform | Result | Reason |", "| --- | --- | --- |", *lines, ""]))
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("platforms", nargs="*", metavar="platform")
    parser.add_argument("--source", type=Path, default=ROOT, help="the checkout whose code is checked")
    parser.add_argument("--json", type=Path, help="where to save the results")
    options = parser.parse_args()
    sys.path.insert(0, str(options.source.resolve() / "src"))
    from tabetai.providers.transport.cooldown import pause_dir

    # A saved page would hide a change. Pauses that a platform asked for stay in force.
    os.environ["TABETAI_PAUSE_DIR"] = str(pause_dir())
    with TemporaryDirectory(prefix="tabetai-live-", ignore_cleanup_errors=True) as cache:
        os.environ["TABETAI_CACHE_DIR"] = cache
        code = main(options.platforms, options.json)
    sys.exit(code)
