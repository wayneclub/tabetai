"""Run public provider checks and report bounded menu evidence to the learning Worker."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen

import check_official_menus as official
from check_platform_apis import PROBES
from food_market_audit import CASES, EXPANSION, trial

BASE = "https://tabetai-learn.throbbing-morning-8c2b.workers.dev"
ROOT = Path(__file__).resolve().parents[1]


def panel():
    for market in ("TW", "US", "KR", "CA"):
        primary = CASES[market]
        for case in [primary] + [(area, term, primary[2], pattern)
                                 for area, term, pattern in EXPANSION.get(market, ())]:
            for action in ("search", "recommend"):
                yield f"{market}/{case[1]}/{action}", (market, action, case)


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


def run():
    claim = call("/claim", {})
    if not claim.get("lease"):
        print("No pending panel")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "result.json"
        probe = subprocess.run([sys.executable, "tools/check_platform_apis.py", "--json", str(path)],
                               cwd=ROOT, timeout=600, env={k: v for k, v in os.environ.items() if k != "LEARN_KEY"})
        states = {k: v[0] for k, v in json.loads(path.read_text()).items()}
    results = {}
    for key, args in panel():
        results[key] = trial(*args, collect=evidence)
        print(key, results[key].get("menu_titles", "error"), flush=True)
    result = call("/complete", dict(day=claim["day"], lease=claim["lease"], providers=states,
                                    quality=results, menus=menus(claim["prior"])))
    print(json.dumps(result, ensure_ascii=False))
    return int(bool(probe.returncode or result["errors"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", action="store_true")
    if parser.parse_args().manifest:
        print(json.dumps(manifest(), ensure_ascii=False, indent=2))
    else:
        sys.exit(run())
