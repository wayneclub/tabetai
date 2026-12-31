"""Opt-in listing snapshots and offline review-signal sensitivity experiments.

Run in a dedicated subprocess. Store only per-search ordinal keys, never names,
links, text, reviewer identifiers, addresses or persistent venue keys.
"""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.domain.discovery_rank import diversity_features, order_features, reputation
from tabetai.domain.ranking import _score, _score_ctx
from tabetai.providers.registry import rating_scales


def replay(rows, mode="baseline", affected=()):
    if mode not in ("baseline", "fixed", "shrink"):
        raise ValueError(mode)
    features = []
    for i, row in enumerate(rows):
        score = row["points"]
        if i in affected:
            if mode == "fixed":
                score -= 2
            elif mode == "shrink":
                score = row["shrunk"]
        features.append((row["tier"], score, row["provider"], row["cuisine"], row["chain"], row["tie"]))
    return order_features(list(range(len(rows))), features, 5)[:5]


def snapshot(rows, points, priority):
    features = diversity_features(rows, lambda r: r, points, priority)
    ties = {key: i for i, key in enumerate(sorted(set(f[-1] for f in features)))}
    cuisines, chains = {}, {}
    result = []
    for r, (tier, score, provider, cuisine, chain, tie) in zip(rows, features):
        rep = r["reputation"]
        q = rep["quality"]
        # Reduce only above-neutral rating evidence. Do not reward low ratings.
        reduced = dict(rep, quality=q - .25 * max(0, q - .5))
        alt = points(dict(r, reputation=reduced)) if rep.get("rating") else score
        feed = rep["rating_source"]
        audit = (r.get("review_integrity") or {}).get(feed) or r.get("_review_stats") or {}
        result.append(dict(provider=provider, feed=feed, points=score, shrunk=alt, tier=tier,
                           rating=rep.get("rating"), reviews=rep.get("reviews"), quality=q,
                           cuisine=cuisines.setdefault(cuisine, len(cuisines)+1) if cuisine else 0,
                           chain=chains.setdefault(chain, len(chains)+1) if chain else 0,
                           tie=ties[tie], signals=audit.get("signals", []), observed=bool(audit)))
    return result


def historical(data):
    """Reconstruct only the fields present in archived first pages. No inferred venue identity."""
    market = data["market"]
    raw, unique = [], {}
    for batch in data["batches"]:
        if batch["extra"]:
            continue
        for r in batch["rows"]:
            key = r["key"]
            raw.append(dict(provider=batch["source"], local=key, rating=r.get("rating"),
                            reviews=r.get("reviews"), category=r["category"]))
            unique.setdefault(key, dict(provider=batch["source"], name="", url=str(key),
                                        rating=r.get("rating"), reviews=r.get("reviews"),
                                        area_genre="area / c"+str(r["category"])))
    rows = list(unique.values())
    reputation(rows, "", rating_scales())
    args = SimpleNamespace(market=market, time=None, meal="dinner", budget=None, genre=None)
    ctx = _score_ctx(rows, "dinner")
    slate = snapshot(rows, lambda r: _score(r, args, ctx=ctx), lambda r: 0)
    return dict(market=market, origin="archive", retrieved=raw, candidates=slate, baseline=replay(slate))


def capture(path):
    """Intercept the CLI's actual mixed shortlist before any detail-based reranking."""
    from tabetai.application.recommendation import candidates
    from tabetai.cli import main
    cls = candidates._Discovery
    original, mix, before = candidates.diversify, cls.mix, cls.filter_pool
    state, keys = {}, {}

    def local(r):
        key = r.get("url") or id(r)
        return keys.setdefault(key, len(keys))

    def pre(self):
        state.update(market=self.market, origin="live", retrieved=[])
        def record(rows):
            state["retrieved"].extend(dict(local=local(r), provider=r.get("provider") or self.primary_name,
                                           rating=r.get("rating") or r.get("source_rating"),
                                           reviews=r.get("reviews") if r.get("reviews") is not None
                                           else r.get("source_reviews")) for r in rows)
        record(self.pool_all)
        if self.others:
            get = self.others.new_places

            def extra(*args, **kwargs):
                found = list(get(*args, **kwargs))
                state["secondary"] = [dict(local=local(r), provider=r.get("provider"), rating=r.get("source_rating"),
                                           reviews=r.get("source_reviews")) for r in found]
                return found
            self.others.new_places = extra
        return before(self)

    def trace(self, rows):
        def record(items, row, score, priority, limit):
            ordered = original(items, row, score, priority, limit)
            if not any(r.get("rival") for r in items) and items:
                slate = snapshot(items, score, priority)
                for entry, r in zip(slate, items):
                    entry["local"] = local(r)
                ids = {id(r): i for i, r in enumerate(items)}
                state.update(candidates=slate, baseline=[ids[id(r)] for r in ordered[:5]])
            return ordered
        candidates.diversify = record
        try:
            return mix(self, rows)
        finally:
            candidates.diversify = original

    execute = cls.execute

    def stop(self):
        result = execute(self)
        state["eligible_count"] = len(result.pool)
        if not state.get("candidates") and result.pool:
            state["single_order"] = [local(r) for r in result.pool]
            if all(r.get("reputation") for r in result.pool):
                entries = snapshot(result.pool, lambda r: -self.list_rank(r), self.tier)
                state["single"] = entries
        if state.get("candidates"):
            state["pool_order"] = [local(r) for r in result.pool[:5]]
        Path(path).write_text(json.dumps(state))
        raise SystemExit(0)

    cls.filter_pool, cls.mix, cls.execute = pre, trace, stop
    main()
