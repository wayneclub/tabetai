"""Compare relative reputation within each source, then diversify close choices."""

import hashlib
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict

from tabetai.domain.awards import implied_quality
from tabetai.domain.cuisines import CUISINES, cuisine_id
from tabetai.domain.ranking import _genre_tokens, _token_category
from tabetai.domain.venue import brand


UNRATED = 0.4  # slightly below the middle: no rating is not proof of a good place
FEW, MANY = 20, 100  # bounds for how many reviews make half of a platform's rating count


def reputation(rows, primary, scales=None):
    """Rank within one original rating feed, including syndicated observations.

    Rank alone would call the lower half of an already good list poor. `scales`
    has (poor, outstanding) ratings per platform. Without one, rank decides
    alone. Ties share a midrank and sparse evidence shrinks toward neutral.

    A usual restaurant has 1000 reviews on one platform and 20 on another. So review counts
    are measured against the median of their own list, never against another platform's."""
    scales = scales or {}
    groups = defaultdict(list)
    for row in rows:
        groups[row.get("rating_source") or row.get("provider") or primary].append(row)
    for source, group in groups.items():

        def rating(r):
            return r.get("rating") or r.get("source_rating")

        def reviews(r):
            return r.get("reviews") if r.get("reviews") is not None else r.get("source_reviews")

        ratings = sorted(rating(r) for r in group if rating(r))
        counts = sorted(reviews(r) for r in group if reviews(r))
        usual = max(FEW, counts[len(counts) // 2]) if counts else MANY
        for r in group:
            value, count = rating(r), reviews(r)
            rank = 0.5
            if value and ratings:
                rank = (bisect_left(ratings, value) + bisect_right(ratings, value)) / (2 * len(ratings))
            confidence = (count or 0) / ((count or 0) + min(MANY, usual))
            # Very small result sets cannot establish a reliable percentile.
            quality = 0.5 + (rank - 0.5) * confidence * min(1, len(ratings) / 8)
            standing = None
            if not value:
                quality = implied_quality(r.get("honours")) or UNRATED
            elif source in scales:
                low, high = scales[source]
                standing = (value - low) / (high - low)
                quality = (quality + 0.5 + (min(1, max(0, standing)) - 0.5) * confidence) / 2
            r["reputation"] = {
                # Discovery diversity counts catalogs, even when two publish the same rating feed.
                "source": r.get("provider") or primary,
                "rating_source": source,
                "rated_sample": len(ratings),
                "rating": value,
                "reviews": count,
                "standing": standing,  # 0 is poor and 1 outstanding on its own platform, and it may pass both
                "quality": quality,
                "volume": 0.5 + (count / (count + usual) - 0.5) * min(1, len(counts) / 8) if count else 0.5,
            }


def tie_key(row):
    """Order equal scores by known facts, then by the name alone.

    List position would favour whoever is registered first, answers first or buys the top place."""
    known = sum(
        any(row.get(key) for key in keys)
        for keys in (
            ("rating", "source_rating"),
            ("hero_photo_url", "photo_url"),
        )
    )
    name = "".join(unicodedata.normalize("NFKC", row.get("name") or "").casefold().split())
    return -known, hashlib.sha256(name.encode()).hexdigest(), row.get("url") or ""


BRANCH_STEP = 15  # points a further branch of a chain loses, so other restaurants of its kind come first
MOST_BRANCHES = 2


def branches_last(items, row, tier):
    """Sorted `items`, with further branches of a chain at the end of their own tier."""
    seen, places = set(), {}
    for item in items:
        chain, level = brand(row(item).get("name")), tier(item)
        first, further = places.setdefault(level, ([], []))
        (further if chain and chain in seen else first).append(item)
        seen.add(chain)
    return [item for first, further in places.values() for item in first + further]


def diversify(items, row, score, priority, limit, *, platform_step=6):
    """Greedy marginal relevance. Never move a lower eligibility tier above a higher one, but for a third branch of a chain.

    The input order never matters: `tie_key` settles equal scores."""
    remaining = list(items)
    features = diversity_features(remaining, row, score, priority)
    return order_features(remaining, features, limit, platform_step=platform_step)


def diversity_features(remaining, row, score, priority):
    """Collect the ranking inputs before the first greedy selection."""
    def labels(item):
        r = row(item)
        tokens = _genre_tokens(r)
        label = tokens[0].split("/")[0].strip() if tokens else ""
        # 中餐, 中華料理 and Chinese are one cuisine, whichever platform wrote it.
        cuisine = cuisine_id(label)
        if cuisine not in CUISINES:
            cuisine = _token_category(label) or label.casefold()
        return r["reputation"]["source"], cuisine

    return [(priority(item), score(item), *labels(item), brand(row(item).get("name")), tie_key(row(item))) for item in remaining]


def order_features(remaining, features, limit, *, platform_step=6):
    """Consume parallel lists of candidates and comparison keys."""
    sources, cuisines, brands = Counter(), Counter(), Counter()
    result = []

    def key(i):
        tier, points, source, cuisine, chain, tie = features[i]
        cost = platform_step * min(3, sources[source]) + min(8, 4 * cuisines[cuisine]) + (BRANCH_STEP if brands[chain] else 0)
        # Two branches of a chain are a choice. A third waits behind every other place, even one with a free table.
        return bool(chain) and brands[chain] >= MOST_BRANCHES, tier, round(cost - points, 6), tie

    while remaining and len(result) < limit:
        index = min(range(len(remaining)), key=key)
        selected = remaining.pop(index)
        _, _, source, cuisine, chain, _ = features.pop(index)
        sources[source] += 1
        if chain:
            brands[chain] += 1
        if cuisine:
            cuisines[cuisine] += 1
        result.append(selected)
    return result + remaining


def variation(items, row, score, priority, limit, *, fixed=(), mode="bounded", report=None):
    """Trial alternative to the shipped penalties. Scores are on the existing point scale."""
    if mode == "shipped":
        return diversify(items, row, score, priority, limit)
    if mode not in ("off", "bounded"):
        raise ValueError("Unknown variation trial")
    weights = {"chain": 3, "style": 2, "price_band": 1, "neighborhood": 1}
    def evidence(r):
        values = {k: r.get(k) for k in weights}
        values["style"] = values["style"] or r.get("dining_style") or r.get("cuisine")
        if not values["style"] and (tokens := _genre_tokens(r)):
            category = cuisine_id(tokens[0])
            if category in CUISINES:
                values["style"] = category
        return {k: unicodedata.normalize("NFKC", v).strip().casefold()
                for k, v in values.items() if isinstance(v, str) and v.strip()}
    pool = [(priority(x), score(x), evidence(row(x)), str(row(x).get("branch_id") or ""), tie_key(row(x)), x)
            for x in items]
    missing = {k: sum(k not in entry[2] for entry in pool) for k in weights}
    enabled = [k for k in weights if k not in fixed and missing[k] * 5 <= len(pool)] if mode == "bounded" else []
    if report is not None:
        report.update(mode=mode, missing=missing, dimensions=enabled, candidates=len(pool))
    counts = {k: Counter() for k in enabled}
    def cost(entry):
        tier, utility, tags, branch, tie, _ = entry
        # Unknown evidence must not make a restaurant appear more distinctive.
        penalty = sum(weights[k] * min(2, counts[k][tags[k]] if k in tags else max(counts[k].values(), default=0))
                      for k in enabled)
        return tier, round(min(6, penalty) - utility, 6), branch, tie
    picked = []
    while pool and len(picked) < limit:
        best = pool.pop(min(range(len(pool)), key=lambda i: cost(pool[i])))
        for k in enabled:
            if k in best[2]:
                counts[k][best[2][k]] += 1
        picked.append(best[-1])
    return picked + [entry[-1] for entry in pool]
