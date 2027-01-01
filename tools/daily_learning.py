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
    for market in CASES:
        primary = CASES[market]
        for case in [primary] + [(area, term, primary[2], pattern)
                                 for area, term, pattern in EXPANSION.get(market, ())]:
            for action in ("search", "recommend"):
                yield f"{market}/{case[1]}/{action}", (market, action, case)


def leased_panel(claim):
    """Only send exactly the cases understood by the Worker granting the lease."""
    cases = dict(panel())
    # Before claim advertised the manifest, the deployed Worker accepted 46 cases.
    legacy = {key for key in cases if tuple(key.split("/")[:2]) not in {
        ("JP", "ラーメン"), ("JP", "焼鳥"), ("US", "burger"), ("TW", "滷肉飯")}}
    advertised = claim.get("cases")
    if advertised is None:
        wanted = legacy
    elif (not isinstance(advertised, list) or any(not isinstance(key, str) for key in advertised)
          or len(set(advertised)) != len(advertised) or set(advertised) not in (legacy, set(cases))):
        raise ValueError("Incompatible learning panel")
    else:
        wanted = set(advertised)
    return {key: case for key, case in cases.items() if key in wanted}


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


def run():
    claim = call("/claim", {})
    if not claim.get("lease"):
        print("No pending panel")
        return 0
    planned = leased_panel(claim)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "result.json"
        probe = subprocess.run([sys.executable, "tools/check_platform_apis.py", "--json", str(path)],
                               cwd=ROOT, timeout=600, env={k: v for k, v in os.environ.items() if k != "LEARN_KEY"})
        states = {k: v[0] for k, v in json.loads(path.read_text()).items()}
    # Keep the two actions for a market sequential and overlap distinct markets only.
    def audit(market):
        group = {}
        for key, args in planned.items():
            if args[0] == market:
                group[key] = trial(*args, collect=evidence)
                print(key, group[key].get("menu_titles", "error"), flush=True)
        return group

    with ThreadPoolExecutor(3) as workers:
        results = {k: v for group in workers.map(audit, CASES) for k, v in group.items()}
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
