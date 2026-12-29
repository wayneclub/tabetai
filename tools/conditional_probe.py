"""CLI-only trial. Wait until the normal top five are known before launching a single read."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import atexit
import json
import sys
import time

if __package__:
    from . import review_probes as probe
else:
    import review_probes as probe


def evidence(items, priority):
    ranks = [priority(x)[-1] for x in items[:5]]
    return ranks.count(0) if len(ranks) == 5 and all(type(x) is int for x in ranks) else None


def instrument(cap=None):
    from tabetai.cli import main
    traffic = probe.Traffic()
    traffic.install()
    discover = probe.recommendation.discover
    shipped = probe.enrichment.order_candidates
    state = {}
    audit = dict(cap=cap, requests=0, ms=0, status="no_ranking")

    def report():
        audit.update(requests=sum(traffic.calls.values()),
                     drain_ms=round(1000 * (time.monotonic() - audit.pop("main_end")), 1))
        print(json.dumps({"probes": audit}), file=sys.stderr)

    # Count reads that continue after the ranking deadline during interpreter shutdown.
    atexit.register(report)

    def trace(run):
        slate = discover(run)
        state.update(run=run, slate=slate)
        return slate

    def rank(args, items, row, score, priority, limit, **kwargs):
        order = shipped(args, items, row, score, priority, limit, **kwargs)
        top = order[:5]
        n = evidence(top, priority)
        secondary = [row(x) for x in top if probe.source(row(x)) != state["slate"].primary_name]
        audit.update(before=n, status="inactive", secondary=len(secondary),
                     secondary_low=sum(0 < probe.count(r) < 100 for r in secondary),
                     secondary_unknown=sum(not probe.count(r) for r in secondary))
        if not args.genre or n is None or any(x[1].get("_enrich_failed") for x in top):
            return order
        if n >= 3 or cap == 0:
            audit.update(status="sufficient" if n >= 3 else "control")
            return order
        run, slate = state["run"], state["slate"]
        _, options, _ = probe.choose(run, slate, (slate.primary_name,))
        seen = {row(x)["url"] for x in order}
        candidate = next((r for r in options if r["url"] not in seen and
                          probe.source(r) == slate.primary_name), None)
        if not candidate:
            audit.update(status="no_option")
            return order
        # Reuse the live assessor, including price and cuisine semantics, without a runtime hook.
        scope = sys._getframe(2).f_locals
        if scope.get("candidates") is not slate or "_assess" not in scope:
            raise RuntimeError("The pilot requires the current enrich() assessment scope")
        assess = scope["_assess"]
        r = dict(candidate)
        audit.update(provider=probe.source(r), count=probe.count(r), rating=r.get("rating"))
        reader = slate.reader
        original = reader._load_page

        def load(x):
            if x is not r:
                return original(x)
            page = run.catalog.of(probe.source(x)).detail(x["url"], args.locale)
            if not page:
                raise ValueError("Empty detail")
            return {**x, **page}

        def read():
            try:
                return traffic.track(reader.read)(r)
            finally:
                reader._load_page = original

        reader._load_page = load
        start = time.monotonic()
        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(read)
        try:
            info = future.result(timeout=None if cap is None else cap / 1000)
        except TimeoutError:
            audit.update(status="timeout")
            return order
        finally:
            executor.shutdown(wait=False)
            audit.update(ms=round((time.monotonic()-start)*1000, 1))
        if info.get("_enrich_failed") or not traffic.calls[r["url"]]:
            audit.update(status="failed")
            return order
        new = assess(r, info)
        pool = probe.enrichment.distinct(order + [new], shown=scope["shown"])
        if len(pool) != len(order)+1:
            audit.update(status="duplicate")
            return order
        result = shipped(args, pool, row, score, priority, limit)
        audit.update(status="read", after=evidence(result, priority), entered=new in result[:5],
                     first=result[0] == new, food=priority(new)[-1],
                     delta=round(sum(map(score, result[:5]))-sum(map(score, top)), 2))
        return result

    probe.recommendation.discover = trace
    probe.enrichment.order_candidates = rank
    try:
        main()
    finally:
        audit["main_end"] = time.monotonic()
