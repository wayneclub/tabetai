"""Run public provider checks and submit aggregate-only daily panel counts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import check_official_menus as official
from check_platform_apis import PROBES
from food_market_audit import CASES, EXPANSION, trial

BASE = "https://tabetai-learn.throbbing-morning-8c2b.workers.dev"
ROOT = Path(__file__).resolve().parents[1]


def panel():
    for market in CASES:
        primary = CASES[market]
        for case in [primary] + [(area, term, primary[2], pattern)
                                 for area, term, pattern in EXPANSION.get(market, ())]:
            for action in ("search", "recommend"):
                yield f"{market}/{case[1]}/{action}", (market, action, case)


def leased_panel(claim):
    """Require the exact aggregate-only contract before spending upstream requests."""
    cases = dict(panel())
    def same(values, expected):
        return (isinstance(values, list) and all(isinstance(key, str) for key in values)
                and len(values) == len(expected) and set(values) == set(expected))
    if (claim.get("aggregate_only") is not True or not same(claim.get("cases"), cases)
            or not same(claim.get("providers"), PROBES) or claim.get("sources") != []
            or claim.get("prior") != {} or not isinstance(claim.get("day"), str)
            or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", claim["day"])
            or not isinstance(claim.get("lease"), str) or not 1 <= len(claim["lease"]) <= 100):
        raise ValueError("Incompatible aggregate-only learning panel")
    return cases


def manifest():
    return {"providers": sorted(PROBES), "cases": list(dict(panel())),
            "sources": sorted(official.official_titles())}


def menu(page, prior):
    url, (layout, expected) = page
    try:
        items = official.parse_items(official.read(url), layout)
    except (OSError, ValueError):
        return {"error": "unavailable"}
    titles = sorted({item["name"] for item in items}, key=lambda s: (s.casefold(), s))
    if not titles or not all(any(official.matches_title(t, name.casefold()) for name in titles)
                             for t in expected):
        return {"error": "review"}
    digest = hashlib.sha256(json.dumps(titles, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return {"digest": digest} if prior == digest else {"digest": digest, "titles": titles}


def menus(prior):
    pages = list(official.official_titles().items())
    with ThreadPoolExecutor(3) as pool:
        return dict(zip((p[0] for p in pages), pool.map(lambda p: menu(p, prior.get(p[0])), pages)))


def call(path, payload):
    req = Request(BASE + path, json.dumps(payload).encode(), headers={
        "User-Agent": "Tabetai-Learn/1.0", "Authorization": "Bearer " + os.environ["LEARN_KEY"], "Content-Type": "application/json"})
    with urlopen(req, timeout=45) as response:
        return json.load(response)


def evidence(market, data, case):
    """Only retain public branch IDs and item titles from the fixed panel."""
    rows = (data.get("restaurants") or data.get("results") or [])[:5]
    candidates = []
    for rank, row in enumerate(rows, 1):
        if row.get("link_status") not in (None, "", "verified"):
            continue
        provider = row.get("provider") or data.get("provider")
        ident = str(row.get("id") or (row.get("place") or {}).get("id") or "")
        if provider not in PROBES or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", ident):
            continue
        match = row.get("food_match") or {}
        basis = match.get("basis")
        title = match.get("item")
        entry = {"provider": provider, "id": ident, "rank": rank}
        if (basis in ("item", "menu", "delivery_item", "pickup_item") and isinstance(title, str)
                and 1 < len(title) <= 150 and re.search(case[3], title, re.I)):
            entry.update(title=title, basis=basis)
        elif basis not in (None, "unverified", "listing", "base_item"):
            entry["protected"] = True
        candidates.append(entry)
    return {"branches": candidates}


COUNTERS = ("count", "menu_titles", "base", "delivery", "options", "location", "distinct_urls")


def aggregate(row):
    """Only bounded, internally consistent counts; a malformed trial stays failed."""
    if not isinstance(row, dict) or row.get("error"):
        return {"error": "trial_failed"}
    count = row.get("count")
    if (type(count) is not int or not 0 <= count <= 5
            or any(type(row.get(key)) is not int or not 0 <= row[key] <= count for key in COUNTERS)
            or row["delivery"] > row["menu_titles"]
            or row["menu_titles"] + row["base"] + row["options"] > count):
        return {"error": "trial_failed"}
    clean = {key: row[key] for key in COUNTERS}
    seconds = row.get("seconds")
    if type(seconds) in (int, float) and math.isfinite(seconds) and seconds >= 0:
        clean["seconds"] = seconds
    if isinstance(row.get("provider"), str) and row["provider"] in PROBES:
        clean["provider"] = row["provider"]
    return clean


def run():
    claim = call("/claim", {})
    if not isinstance(claim, dict):
        print("Invalid learning lease", file=sys.stderr)
        return 1
    if claim.get("pending") is False and not claim.get("lease"):
        print("No pending panel")
        return 0
    try:
        planned = leased_panel(claim)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "result.json"
        probe = subprocess.run([sys.executable, "tools/check_platform_apis.py", "--json", str(path)],
                               cwd=ROOT, timeout=600, env={k: v for k, v in os.environ.items() if k != "LEARN_KEY"})
        raw = json.loads(path.read_text())
        if (not isinstance(raw, dict) or set(raw) != set(PROBES)
                or any(not isinstance(row, list) or len(row) != 2
                       or row[0] not in ("ok", "changed", "blocked", "timeout") for row in raw.values())):
            print("Invalid platform probe report", file=sys.stderr)
            return 1
        states = {k: v[0] for k, v in raw.items()}
    # Keep the two actions for a market sequential and overlap distinct markets only.
    def audit(market):
        group = {}
        for key, args in planned.items():
            if args[0] == market:
                group[key] = aggregate(trial(*args))
                print(key, group[key].get("menu_titles", "error"), flush=True)
        return group

    with ThreadPoolExecutor(3) as workers:
        results = {k: v for group in workers.map(audit, CASES) for k, v in group.items()}
    try:
        result = call("/complete", dict(day=claim["day"], lease=claim["lease"], providers=states,
                                        quality=results, menus={}))
    except HTTPError as error:
        print(f"Learning report rejected: HTTP {error.code}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return int(bool(probe.returncode or result["errors"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", action="store_true")
    if parser.parse_args().manifest:
        print(json.dumps(manifest(), ensure_ascii=False, indent=2))
    else:
        sys.exit(run())
