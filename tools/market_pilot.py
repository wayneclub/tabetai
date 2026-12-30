"""Explicit read-only city trials. Print aggregates, never restaurant payloads."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.application.recommendation.candidates import DEFAULT_RATING, DEFAULT_REVIEWS
from tabetai.domain.cuisines import cuisine_id
from tabetai.providers.markets import route
from tabetai.providers.transport.cooldown import Cooldown, pause_dir

CASES = {"San José": ("CR", "San José, Costa Rica"), "Prague": ("CZ", "Prague"),
         "Guatemala City": ("GT", "Guatemala City"), "Budapest": ("HU", "Budapest"),
         "Kuala Lumpur": ("MY", "Kuala Lumpur"), "Lima": ("PE", "Lima, Peru"),
         "Warsaw": ("PL", "Warsaw"), "Doha": ("QA", "Doha"),
         "Tokyo prefecture": ("JP", "東京"), "Chiang Mai": ("TH", "Chiang Mai"),
         "Tokyo": ("JP", "銀座"), "Osaka": ("JP", "梅田"), "New York": ("US", "New York"),
         "Los Angeles": ("US", "Los Angeles"), "Taipei": ("TW", "Taipei"), "Seoul": ("KR", "Seoul"),
         "London": ("GB", "London"), "Sydney": ("AU", "Sydney"), "Paris": ("FR", "Paris"),
         "Hong Kong": ("HK", "Hong Kong"), "Singapore": ("SG", "Singapore"), "Bangkok": ("TH", "Bangkok"),
         "Toronto": ("CA", "Toronto"), "Shanghai": ("CN", "Shanghai"),
         "Madrid": ("ES", "Madrid"), "Rome": ("IT", "Rome")}


def rating_summary(rows, primary):
    """Aggregate the comparison pool, never addresses, names, ids or URLs."""
    from statistics import median
    groups = {}
    for row in rows:
        groups.setdefault(row.get("provider") or primary, []).append(row["reputation"])
    result = {}
    for provider, values in groups.items():
        ratings = [v["rating"] for v in values if v["rating"]]
        counts = [v["reviews"] for v in values if v["reviews"] is not None]
        positions = [v["standing"] for v in values if v["standing"] is not None]
        result[provider] = dict(
            origins=dict(Counter(v["rating_source"] for v in values)),
            rows=len(values), rated=len(ratings), reviews_known=len(counts),
            median_rating=median(ratings) if ratings else None,
            median_reviews=median(counts) if counts else None,
            scaled=len(positions), below=sum(x < 0 for x in positions), above=sum(x > 1 for x in positions),
            pass_default=sum((v["rating"] or 0) >= DEFAULT_RATING and
                             (v["reviews"] or 0) >= DEFAULT_REVIEWS for v in values),
        )
    return result


def origin_effect(rows, primary, scales):
    """Measure the change from grouping by catalog on a copy of the same observations."""
    from tabetai.domain.discovery_rank import reputation
    feeds = {r["rating_source"] for r in rows
             if r.get("rating_source") and r["rating_source"] != (r.get("provider") or primary)}
    if not feeds:
        return {}
    old = [dict(r) for r in rows]
    for r in old:
        r.pop("rating_source", None)
    reputation(old, primary, scales)
    changes = {}
    for before, after in zip(old, rows):
        if after["reputation"]["rating_source"] not in feeds:
            continue
        delta = after["reputation"]["quality"] - before["reputation"]["quality"]
        changes.setdefault(after.get("provider") or primary, []).append(delta)
    return {p: dict(n=len(ds), mean_delta=round(sum(ds)/len(ds), 5),
                    mean_abs=round(sum(map(abs, ds))/len(ds), 5), max_abs=round(max(map(abs, ds)), 5))
            for p, ds in changes.items()}


def instrument():
    """Compare ordering on the same admitted rows. Do not issue additional provider reads."""
    from tabetai.application.recommendation import enrichment
    from tabetai.domain.ranking import _genre_tokens
    from tabetai.cli import main
    from tabetai.application.recommendation import candidates
    from tabetai.domain.discovery_rank import variation

    original = candidates.reputation
    initial_context = candidates._score_ctx
    initial_order = candidates.diversify
    shipped = enrichment.order_candidates

    def capture(rows, primary, scales=None):
        original(rows, primary, scales)
        print(json.dumps({"ratings": rating_summary(rows, primary)}), file=sys.stderr)
        print(json.dumps({"origin_effect": origin_effect(rows, primary, scales)}), file=sys.stderr)

    def primary_context(rows, meal):
        # The first context uses pool_all before the default ladder filters competitors.
        counts = dict(total=len(rows), rated=sum(bool(r.get("rating")) for r in rows),
                      pass_rating=sum((r.get("rating") or 0) >= DEFAULT_RATING for r in rows),
                      pass_default=sum((r.get("rating") or 0) >= DEFAULT_RATING and
                                       (r.get("reviews") or 0) >= DEFAULT_REVIEWS for r in rows))
        print(json.dumps({"primary_pool": counts}), file=sys.stderr)
        candidates._score_ctx = initial_context
        return initial_context(rows, meal)

    def compare(items, row, score, priority, limit, selected, fixed):
        audit = {}
        first = [row(x)["url"] for x in selected[:5]]
        for mode in ("shipped", "off", "bounded"):
            report = {}
            order = selected if mode == "shipped" else variation(
                items, row, score, priority, limit, mode=mode, fixed=fixed, report=report)
            top = order[:5]
            labels = [(_genre_tokens(row(x)) or [None])[0] for x in top]
            ids = [row(x)["url"] for x in top]
            audit[mode] = dict(n=len(items), changed=sum(a != b for a, b in zip(first, ids)),
                               styles=len({cuisine_id(k) for k in labels if k}), known=sum(map(bool, labels)),
                               overlap=len(set(first) & set(ids)), same_first=first[:1] == ids[:1],
                               points=round(sum(map(score, top))/len(top), 3) if top else None,
                               dimensions=report.get("dimensions", []))
        return audit

    def listing(items, row, score, priority, limit):
        items = list(items)
        selected = initial_order(items, row, score, priority, limit)
        if not any(row(x).get("rival") for x in items):
            fixed = {"style"} if "--genre" in sys.argv else set()
            audit = compare(items, row, score, priority, limit, selected, fixed)
            print(json.dumps({"listing_pair": audit}), file=sys.stderr)
        return selected

    def trace(args, items, row, score, priority, limit, **kwargs):
        items = list(items)
        selected = shipped(args, items, row, score, priority, limit, **kwargs)
        fixed = {"style"} if args.genre else set()
        audit = compare(items, row, score, priority, limit, selected, fixed)
        print(json.dumps({"pair": audit}), file=sys.stderr)
        return selected

    candidates.reputation = capture
    candidates._score_ctx = primary_context
    candidates.diversify = listing
    enrichment.order_candidates = trace
    main()


def summarize(data):
    discovery = data.get("discovery", {})
    coverage = discovery.get("coverage", {})
    rows = data.get("restaurants", [])
    labels = [(r.get("genre_tokens") or [None])[0] for r in rows]
    return dict(directory=coverage.get("directory_only", {}) | {k:v["directory"] for k,v in coverage.get("slots",{}).items() if "directory" in v},
                seconds=data.get("elapsed_s"), stages=data.get("timings_s"), cards=len(rows),
                labels=len({cuisine_id(label) or label.casefold() for label in labels if label}),
                unknown=labels.count(None), sources=dict(Counter(r.get("provider") for r in rows)),
                slots={k: v["state"] for k,v in coverage.get("slots",{}).items()},
                coverage=[coverage.get(k) for k in ("current","usable","nonempty","eligible")],
                added=discovery.get("additional_listings"), media=data.get("delivery_metrics"),
                operations=data.get("operations",{}), limits=data.get("limited",{}).get("status"),
                distinct=len({(r.get("provider"),r.get("url")) for r in rows}))


def failure_summary(result, exit_code, providers):
    """Keep only known categories. Error messages may contain private URLs."""
    status = result.get("status")
    if type(status) is not int or not 400 <= status <= 599:
        status = None
    message = (str(result.get("reason", "")) + " " + str(result.get("error", ""))).casefold()
    category = "failed"
    if status in (401, 403, 429):
        category = "refused"
    elif status:
        category = "http"
    else:
        for label, tokens in (
            ("timeout", ("timed out", "timeout")),
            ("transport", ("connection", "ssl", "dns", "urlopen", "network")),
            ("empty", ("no results", "no restaurants", "no matches", "no candidates")),
            ("decode", ("invalid json", "expecting value", "decode")),
            ("validation", ("invalid", "required", "unsupported")),
        ):
            if any(token in message for token in tokens):
                category = label
                break
    provider = result.get("provider")
    return dict(error=category, status=status, exit=exit_code,
                provider=provider if provider in providers else None)


def measure(city, genre=None, photos=None, paired=False, pool=False, trials=False, details=False, probes=False, preferred=(), conditional=False, cap=None, p0=False, prices=False, bounds=False, stability=False):
    probes = probes or conditional or p0 or prices or bounds or stability
    market, area = CASES[city]
    providers = route(market, "discover").direct
    base = dict(city=city, market=market, genre=genre, planned=list(providers))
    primary = Cooldown(providers[0])
    if primary.remaining() or primary.refused():
        return dict(base, error="cooldown")
    env = {k:v for k,v in os.environ.items() if not k.startswith("TABETAI_") and "COOKIE" not in k.upper()}
    env.update(PYTHONPATH=str(ROOT / "src"), TABETAI_NO_CACHE="1", TABETAI_GOOGLE="0")
    if pool:
        env["TABETAI_NO_CACHE"] = "0"
        env["TABETAI_PAUSE_DIR"] = pause_dir()  # the empty cache must not hide a real request limit
    with tempfile.TemporaryDirectory() as folder:
        if pool:
            env["TABETAI_CACHE_DIR"] = folder + "/empty-cache"
        cmd = [sys.executable,"-B","-c","from tabetai.cli import main; main()","recommend",
               "--market",market,"--area",area,"--also","all","--limit","5","--backup-limit","0",
               "--prefetch-limit","0","--search-pages","1","--availability-days","1","--out-dir",folder]
        if paired or trials or details or probes:
            env["PYTHONPATH"] += os.pathsep + str(ROOT / "tools")
            module = "ranking_trials" if trials or details else "market_pilot"
            if probes:
                module = "review_probes"
            call = "instrument(details=True)" if details else "instrument()"
            if probes and preferred:
                call = f"instrument(preferred={tuple(preferred)!r})"
            if conditional:
                module, call = "conditional_probe", f"instrument(cap={cap!r})"
            if p0:
                module = "p0_trials"
            if prices:
                module = "price_trials"
            if stability:
                call = f"instrument(stability={stability!r})"
            if bounds or stability:
                module = "price_bounds_trials"
            cmd[3] = f"from {module} import instrument; {call}"
        if genre:
            cmd.extend(["--genre", genre])
        if photos is not None:
            cmd.extend(["--embed-images","--photos",str(photos),"--with-compare"])
        start = time.monotonic()
        try:
            proc = subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=75)
        except subprocess.TimeoutExpired:
            return dict(base,error="timeout")
        base["wall"] = round(time.monotonic()-start,3)
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            return dict(base,error="invalid_output",exit=proc.returncode)
        if proc.returncode or "error" in result:
            return dict(base, **failure_summary(result, proc.returncode, providers))
        if paired or trials or details or probes:
            for line in proc.stderr.splitlines():
                for key in ("probes", "detail_trials", "listing_trials", "final_trials", "ratings", "primary_pool", "listing_pair", "pair", "origin_effect"):
                    if line.startswith('{"' + key + '":'):
                        base[key] = json.loads(line)[key]
            base["threshold"] = [result.get(k) for k in ("rating_threshold_used", "reviews_threshold_used")]
            base["partner_ratings"] = dict(Counter(
                entry["provider"] for row in result.get("restaurants", [])
                for entry in row.get("also_on", []) if entry.get("rating")))
        media = result.get("media") or {}
        base.update(photos=photos, images=[c["embedded"] for c in media.get("cards",[])],
                    image_errors=media.get("failed_images"), origin_bytes=media.get("source_bytes"))
        return dict(base,**summarize(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cities",nargs="+",choices=CASES)
    parser.add_argument("--genre")
    parser.add_argument("--photos",type=int,choices=(0,1))
    comparison = parser.add_mutually_exclusive_group()
    comparison.add_argument("--paired", action="store_true")
    comparison.add_argument("--trials", action="store_true", help="Isolate review gates and platform penalties")
    comparison.add_argument("--detail-trials", action="store_true", help="Read the union of both top fives")
    comparison.add_argument("--review-probes", action="store_true", help="Read up to two lower-count challengers")
    comparison.add_argument("--hybrid", dest="stability", action="store_const", const="hybrid", help="Audit sparse price references with a held-out sample")
    comparison.add_argument("--detail-prices", dest="stability", action="store_const", const="detail", help="Replay verified numeric detail prices")
    comparison.add_argument("--references", dest="stability", action="store_const", const="references", help="Replay fixed, dynamic and leave-one-out price references")
    comparison.add_argument("--confidence", dest="stability", action="store_const", const="confidence", help="Compare three price signals and shocks")
    comparison.add_argument("--stability", action="store_true", help="Delete one price reference at a time")
    comparison.add_argument("--bounds", action="store_true", help="Vary open bounds and missing spend separately")
    comparison.add_argument("--prices", action="store_true", help="Compare normalized local restaurant budgets")
    comparison.add_argument("--p0", action="store_true", help="Isolate count, price and admission changes")
    comparison.add_argument("--conditional", action="store_true", help="Try one TH/HK primary after a weak five")
    parser.add_argument("--cap-ms", type=int, help="Conditional wait in ms, 0 for control")
    parser.add_argument("--probe-first", action="append", default=[], metavar="PROVIDER",
                        help="Prioritize a source in a separate coverage check")
    parser.add_argument("--pool",action="store_true")
    args = parser.parse_args()
    if args.conditional and (not args.genre or any(CASES[c][0] not in ("TH", "HK") for c in args.cities)):
        parser.error("--conditional needs a genre and TH/HK areas")
    if args.cap_ms is not None and (not args.conditional or args.cap_ms < 0):
        parser.error("--cap-ms needs --conditional and a nonnegative value")
    if args.probe_first and not args.review_probes:
        parser.error("--probe-first requires --review-probes")
    paused = set()
    for city in args.cities:
        market = CASES[city][0]
        channels = set(route(market,"discover").direct + route(market,"partners").direct)
        if paused & channels:
            print(json.dumps(dict(city=city,error="previous_refusal")),flush=True)
            continue
        result = measure(city,args.genre,args.photos,args.paired,args.pool,args.trials,args.detail_trials,args.review_probes,args.probe_first,args.conditional,args.cap_ms,args.p0,args.prices,args.bounds,args.stability)
        print(json.dumps(result),flush=True)
        if result.get("status") in (401,403,429) or result.get("limits") in (401,403,429):
            paused.update(channels)
        for name, state in result.get("slots",{}).items():
            if state in ("refused","paused","limited"):
                paused.add(name)
        time.sleep(1)
