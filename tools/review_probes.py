"""Shadow lower-count detail reads in a short-lived market_pilot subprocess."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from dataclasses import replace
import http.client
import json
import sys
import time

from tabetai.application import recommendation
from tabetai.application.recommendation import enrichment
from tabetai.domain.discovery_rank import diversify, reputation
from tabetai.domain.ranking import _score
from tabetai.providers.transport.cooldown import Cooldown
if __package__:
    from .ranking_trials import count, metrics, source
else:
    from ranking_trials import count, metrics, source


LIST_ONLY = {"ifoodie", "wongnai", "openrice", "tripadvisor", "resy"}


class Traffic:
    """Count only work descended from a candidate read, including nested pool submissions."""
    def __init__(self):
        self.owner = ContextVar("owner", default=None)
        self.calls = Counter()
        self.ends = {}

    def install(self):
        from curl_cffi import Curl
        submit = ThreadPoolExecutor.submit

        def dispatch(pool, func, /, *args, **kwargs):
            owner = self.owner.get()
            if owner is None:
                return submit(pool, func, *args, **kwargs)

            def task():
                token = self.owner.set(owner)
                try:
                    return func(*args, **kwargs)
                finally:
                    self.owner.reset(token)
            return submit(pool, task)

        def watch(method):
            def call(*args, **kwargs):
                owner = self.owner.get()
                if owner is not None:
                    self.calls[owner] += 1
                return method(*args, **kwargs)
            return call
        ThreadPoolExecutor.submit = dispatch
        Curl.perform = watch(Curl.perform)
        http.client.HTTPConnection.putrequest = watch(http.client.HTTPConnection.putrequest)

    def track(self, read):
        def timed(row):
            key = row["url"]
            token = self.owner.set(key)
            try:
                return read(row)
            finally:
                self.ends[key] = time.monotonic()
                self.owner.reset(token)
        return timed


def choose(run, slate, preferred=()):
    """Keep the existing five. Rank only distinct 20–99 alternatives within the observed star floor."""
    base = slate.pool[:5]
    known = {r["url"] for r in slate.pool}
    rating = slate.summary["rating_threshold_used"]
    extra = [dict(r) for r in slate.pool_all if r["url"] not in known
             and (r.get("rating") or 0) >= rating and 20 <= count(r) < 100]
    if extra:
        reputation([dict(r) for r in slate.pool] + extra, slate.primary_name, run.others.scales)
    rest = slate.pool[5:] + extra
    eligible = [r for r in rest if 20 <= count(r) < 100 and not r.get("diet_listed")]
    options = []
    seen = {r["url"] for r in base}
    for r in sorted(eligible, key=lambda x: (source(x) not in preferred, slate.tier(x), -_score(x, run.args, ctx=slate.ctx))):
        if len(options) == 2:
            break
        cooldown = Cooldown(source(r))
        if r["url"] not in seen and not cooldown.remaining() and not cooldown.refused():
            options.append(r)
            seen.add(r["url"])
    return base, options, dict(eligible=dict(Counter(map(source, eligible))),
                               unknown=dict(Counter(source(r) for r in rest if not count(r))),
                               restored=sum(r["url"] not in known for r in options))


def compete(base, options, items, row, score, priority, traffic):
    """Use a common post-detail pool. Refuse comparisons with missing baseline evidence."""
    records = {row(x)["url"]: x for x in items if not x[1].get("_enrich_failed")}
    keys = [r["url"] for r in base]
    original = [records[k] for k in keys if k in records]
    complete = len(original) == 5 and all(k in traffic.ends for k in keys)
    result = dict(complete=complete, base_readable=len(original), arms={})
    ranked = diversify(original, row, score, priority, 5)
    for n in range(len(options)+1):
        trials = options[:n]
        urls = [r["url"] for r in trials]
        ready = [records[k] for k in urls if k in records and traffic.calls[k]]
        after = diversify(original + ready, row, score, priority, 5)[:5]
        arm = dict(reads=n, providers=list(map(source, trials)), readable=len(ready),
                   requests=sum(traffic.calls[k] for k in urls))
        if complete and all(u in traffic.ends for u in urls):
            arm["tail_ms"] = round(1000*(max(traffic.ends[k] for k in keys+urls)-max(traffic.ends[k] for k in keys)))
            before = sorted(map(priority, original))
            tiers = sorted(map(priority, after))
            arm.update(metrics(after, ranked, row, score), tier_change=(tiers < before)-(tiers > before),
                       prices=sum(bool(x[3]) for x in after), menu=sum(type(v) is int and v == 0 for v in (priority(x)[-1] for x in after)))
        result["arms"][n] = arm
    return result


def instrument(preferred=()):
    from tabetai.cli import main
    tracker = Traffic()
    tracker.install()
    discover = recommendation.discover
    shipped = enrichment.order_candidates
    state = {}

    def trace(run):
        slate = discover(run)
        base, options, audit = choose(run, slate, preferred)
        audit["preferred"] = list(preferred)
        state.update(base=base, options=options, audit=audit)
        urls = {r["url"] for r in options}
        slate.pool = base + options + [r for r in slate.pool[5:] if r["url"] not in urls]
        slate.plan = replace(slate.plan, candidate_count=max(len(base)+len(options), slate.plan.candidate_count))
        load = slate.reader._load_page

        def detail(r):
            if r["url"] in urls and source(r) in LIST_ONLY:
                page = run.catalog.of(source(r)).detail(r["url"], run.args.locale)
                if not page:
                    raise ValueError("Empty detail")
                return {**r, **page}
            return load(r)

        slate.reader._load_page = detail
        slate.reader.read = tracker.track(slate.reader.read)
        return slate

    def final(args, items, row, score, priority, limit, **kwargs):
        items = list(items)
        order = shipped(args, items, row, score, priority, limit, **kwargs)
        report = compete(state["base"], state["options"], items, row, score, priority, tracker)
        print(json.dumps({"probes": dict(report, **state["audit"])}), file=sys.stderr)
        return order

    recommendation.discover = trace
    enrichment.order_candidates = final
    main()
