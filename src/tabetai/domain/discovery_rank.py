"""Compare relative reputation within each source, then diversify close choices."""

import math
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict

from tabetai.domain.ranking import _genre_tokens, _token_category


UNRATED = 0.4  # slightly below the middle: no rating is not proof of a good place


def reputation(rows, primary, scales=None):
    """Rank within one platform's list, together with what its ratings mean.

    Rank alone would call the lower half of an already good list poor. `scales`
    has (poor, outstanding) ratings per platform. Without one, rank decides
    alone. Ties share a midrank and sparse evidence shrinks toward neutral."""
    scales = scales or {}
    groups = defaultdict(list)
    for row in rows:
        groups[row.get("provider") or primary].append(row)
    for source, group in groups.items():

        def rating(r):
            return r.get("rating") or r.get("source_rating")

        ratings = sorted(rating(r) for r in group if rating(r))
        for r in group:
            value = rating(r)
            count = r.get("reviews") if r.get("reviews") is not None else r.get("source_reviews")
            rank = 0.5
            if value and ratings:
                rank = (bisect_left(ratings, value) + bisect_right(ratings, value)) / (2 * len(ratings))
            confidence = (count or 0) / ((count or 0) + 100)
            # Very small result sets cannot establish a reliable percentile.
            quality = 0.5 + (rank - 0.5) * confidence * min(1, len(ratings) / 8)
            if not value:
                quality = UNRATED
            elif source in scales:
                low, high = scales[source]
                standing = min(1, max(0, (value - low) / (high - low)))
                quality = (quality + 0.5 + (standing - 0.5) * confidence) / 2
            r["reputation"] = {
                "source": source,
                "rated_sample": len(ratings),
                "rating": value,
                "reviews": count,
                "quality": quality,
                "volume": min(1, math.log1p(max(0, count)) / math.log1p(1000)) if count is not None else 0.5,
            }


def diversify(items, row, score, priority, limit):
    """Greedy marginal relevance. Never move a lower eligibility tier above a higher one."""
    remaining = list(items)
    sources, cuisines = Counter(), Counter()
    result = []

    def labels(item):
        r = row(item)
        tokens = _genre_tokens(r)
        label = tokens[0].split("/")[0].strip() if tokens else ""
        cuisine = _token_category(label) or label.casefold()
        return r["reputation"]["source"], cuisine

    features = [(priority(item), score(item), *labels(item)) for item in remaining]

    def key(i):
        tier, points, source, cuisine = features[i]
        cost = min(18, 6 * sources[source]) + min(8, 4 * cuisines[cuisine])
        return tier, cost - points

    while remaining and len(result) < limit:
        index = min(range(len(remaining)), key=key)
        selected = remaining.pop(index)
        _, _, source, cuisine = features.pop(index)
        sources[source] += 1
        if cuisine:
            cuisines[cuisine] += 1
        result.append(selected)
    return result + remaining
