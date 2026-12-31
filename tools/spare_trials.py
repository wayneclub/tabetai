"""Read-only experiment inside a single CLI process. Persist aggregate results only."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
import os
import sys
from pathlib import Path
from time import monotonic

from tabetai.application import recommendation
from tabetai.application.recommendation import review_stats
from tabetai.application.recommendation.reading import Reader
from tabetai.application.recommendation.preparation import PARTNER_S
if __package__:
    from .review_probes import Traffic
else:
    from review_probes import Traffic


def eligible(pool, busy, market):
    """Keep initial ranks and skip scheduled, known and unkeyed rows."""
    seen = set()
    for rank, row in enumerate(pool[:10], 1):
        key = review_stats._path(market, row)
        if not key or key in seen:
            continue
        seen.add(key)
        if rank > 5 and row["url"] not in busy and not row.get("_review_stats"):
            yield rank, row


def measurable(stats):
    return sum((stats.get("long_texts", 0) >= 3, stats.get("known_history", 0) >= 10,
                stats.get("votes", 0) >= 100, "week" in stats))


def instrument(output, arm, seed):
    from tabetai.cli import main

    if arm not in (0, 1, 2):
        raise ValueError(arm)
    market = Path(output).stem
    traffic = Traffic()
    traffic.install()
    key = review_stats._path
    review_stats._path = lambda m, r: (Path(seed) / m / p.name if (p := key(m, r)) else None)
    # Freeze initial cache contents and record new evidence separately.
    started = monotonic()
    warm = {}
    busy = set()
    normal = Reader.read
    prepare = recommendation.prepare
    discover = recommendation.discover
    observed = {}
    store = review_stats.remember
    review_stats.save = lambda path, data, **kw: observed.update({path: data["stats"]})
    review_stats.remember = lambda *a, **kw: None

    def track(self, row):
        busy.add(row["url"])
        return normal(self, row)

    def trace(run):
        slate = discover(run)
        warm["pool"] = list(slate.pool)
        return slate

    def experiment(run, slate, selection):
        pool = warm["pool"]
        reader = slate.reader
        busy.update(reader._started)
        busy.update(reader.details)
        busy.update(r["url"] for r, *_ in selection.enriched)
        targets = list(eligible(pool, busy, market))[:arm]
        probe_pool = ThreadPoolExecutor(max_workers=2)
        before = [x[0]["url"] for x in selection.enriched[:5]]
        start = monotonic()

        def read(row):
            source = row.get("provider") or slate.primary_name
            catalog = reader._catalog(source)
            try:
                short = getattr(catalog, "enrich_shortlist", None)
                info = short(row, run.args.locale) if callable(short) else None
                if info is None or info.get("_detail_deferred"):
                    info = catalog.enrich(row, run.args.locale, include_gallery=False, menu_mode="quick")
                store(market, row, info)
                return "failed" if info.get("_enrich_failed") else "ok"
            except Exception as error:
                return type(error).__name__

        jobs = [probe_pool.submit(traffic.track(read), deepcopy(r)) for _, r in targets]
        cards = prepare(run, slate, selection)
        end = monotonic()
        probe_pool.shutdown(wait=True)
        done = monotonic()
        entries = []
        for (rank, r), job in zip(targets, jobs):
            url = r["url"]
            stats = observed.get(review_stats._path(market, r), {})
            entries.append(dict(rank=rank, provider=r.get("provider") or slate.primary_name,
                                status=job.result(), requests=traffic.calls[url],
                                ms=round((traffic.ends[url]-start)*1000, 2),
                                on_time=traffic.ends[url] <= end, stats=bool(stats),
                                checks=measurable(stats), flags=len(stats.get("signals", []))))
        result = dict(market=market, arm=arm, size=len(pool), prepare_ms=round((end-start)*1000, 2),
                      total_ms=round((end-started)*1000, 2), drain_ms=round((done-end)*1000, 2),
                      stable=before == [x[0]["url"] for x in selection.enriched[:5]],
                      selected=len(before), probes=entries,
                      cards=len(cards.emitted),
                      reviews=sum(bool(info.get("reviews_recent")) for info, *_ in cards.prefetched),
                      photos=sum(bool(gallery) for _, gallery, _ in cards.prefetched),
                      order_kept=before == [x[0]["url"] for x in cards.emitted],
                      ready=sum(not info.get("_enrich_failed") for info, *_ in cards.prefetched),
                      pool=[dict(provider=r.get("provider") or slate.primary_name, known=bool(r.get("_review_stats")),
                                 checks=measurable(r.get("_review_stats") or {}), busy=r["url"] in busy)
                            for r in pool])
        # Ephemeral identifiers correlate repeated searches within a panel only.
        if secret := os.environ.get("SPARE_PANEL_KEY"):
            def token(row):
                path = key(market, row)
                if path:
                    return hashlib.blake2s(path.name.encode(), key=bytes.fromhex(secret), digest_size=12).hexdigest()
            result["ids"] = [token(row) for row in pool]
            result["top"] = [token(item[0]) for item in cards.emitted]
        Path(output).write_text(json.dumps(result))
        raise SystemExit(0)

    Reader.read = track
    recommendation.discover = trace
    recommendation.prepare = experiment
    main()


def outcome(data, arm):
    """Paired prefix on the same pool and preparation window. No credit for late returns."""
    if not 0 <= arm <= data["arm"]:
        raise ValueError(arm)
    window = min(data["prepare_ms"], PARTNER_S * 1000)
    trials = [dict(p, on_time=p["on_time"] and p["ms"] <= window) for p in data["probes"][:arm]]
    rows = data["pool"][5:10]
    ready = [p for p in trials if p["on_time"] and p["stats"]]
    return dict(market=data["market"], arm=arm, size=data["size"], range_size=len(rows),
                attempts=len(trials), requests=sum(p["requests"] for p in trials),
                late_requests=sum(p["requests"] for p in trials if not p["on_time"]),
                finished=sum(p["on_time"] for p in trials),
                window_ms=window, late_stats=sum(p["stats"] and not p["on_time"] for p in trials),
                existing=sum(r["known"] for r in rows), gained=len(ready),
                existing_eligible=sum(r["checks"] >= 2 for r in rows),
                gained_eligible=sum(p["checks"] >= 2 for p in ready),
                multi_flag=sum(p["flags"] >= 2 for p in ready),
                exposed_tail_ms=round(max([0]+[p["ms"]-data["prepare_ms"] for p in trials]), 2))


def panel_rows(folder):
    """Compare independent real executions and project reuse only onto later searches."""
    roots = [folder / "panel" / str(a) for a in range(3)]
    common = set.intersection(*(set(p.name for p in root.glob("??.json")) for root in roots))
    for name in sorted(common):
        runs = [json.loads((root / name).read_text()) for root in roots]
        order = json.loads((folder / "panel" / "orders.json").read_text())[runs[0]["market"]]
        for run in runs:
            run["sequence"] = order.index(run["arm"])
        base = runs[0]
        for arm, data in enumerate(runs):
            row = outcome(data, arm)
            row.update({k: data.get(k) for k in ("total_ms", "wall_ms", "drain_ms", "cards", "ready",
                                                 "photos", "reviews", "order_kept")})
            for k in ("total_ms", "wall_ms"):
                if data.get(k) and base.get(k):
                    row["delta_" + k] = round(data[k] - base[k], 2)
                else:
                    row["delta_" + k] = None
            row["top_overlap"] = len(set(base["top"]).intersection(data["top"]) - {None})
            later = [run for run in runs if run["sequence"] > data["sequence"]]
            row["sequence"] = data["sequence"]
            hits = {data["ids"][p["rank"]-1] for p in data["probes"]
                    if p["stats"] and p["on_time"] and p["ms"] <= row["window_ms"]} - {None}
            row["followable"] = len(hits) if later else 0
            for part in ("ids", "top"):
                row["seen_again_" + part] = len(hits & set().union(*(r[part] for r in later)))
            yield row


def summarize(folder):
    from collections import Counter, defaultdict
    import csv
    from statistics import median, quantiles
    from tabetai.domain.platforms import PLATFORMS

    def write(name, records):
        with (folder / (name + ".csv")).open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(records[0]))
            writer.writeheader()
            writer.writerows(records)

    data = [json.loads(p.read_text()) for p in sorted((folder/"runs").glob("??.json"))]
    rows = []
    sources = defaultdict(Counter)
    totals = []
    for arm in (0, 1, 2):
        group = [outcome(d, arm) for d in data]
        rows.extend(group)
        for d in data:
            for r in d["pool"][5:10]:
                sources[arm, r["provider"]].update(n=1, known=int(r["known"]), eligible=int(r["checks"] >= 2))
            for p in d["probes"][:arm]:
                ok = p["on_time"] and p["ms"] <= PARTNER_S * 1000 and p["stats"]
                sources[arm, p["provider"]].update(attempts=1, requests=p["requests"], gained=int(ok),
                                                     useful=int(ok and p["checks"] >= 2))
        counts = {k: sum(r[k] for r in group) for k in group[0]
                  if k not in ("market", "arm", "exposed_tail_ms", "window_ms")}
        times = [r["exposed_tail_ms"] for r in group]
        totals.append(dict(arm=arm, cases=len(group), **counts, overrun=sum(t > 0 for t in times),
                           median_tail_ms=median(times), p95_tail_ms=quantiles(times,n=20,method="inclusive")[-1]))
    write("markets", rows)
    write("totals", totals)
    result = []
    for (arm, p) in ((a, p) for a in range(3) for p in sorted(PLATFORMS)):
        c = sources[arm,p]
        result.append(dict(arm=arm, provider=p, candidates=c["n"], known=c["known"], attempts=c["attempts"],
                           requests=c["requests"], gained=c["gained"], useful=c["useful"],
                           coverage=(c["known"]+c["gained"])/c["n"] if c["n"] else None,
                           eligible=(c["eligible"]+c["useful"])/c["n"] if c["n"] else None))
    write("platforms", result)
    if panel := list(panel_rows(folder)):
        write("panel", panel)


if __name__ == "__main__":
    summarize(Path(sys.argv[1]))
