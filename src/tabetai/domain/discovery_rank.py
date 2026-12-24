"""Compare relative reputation within each source, then diversify close choices."""

import hashlib
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict

from tabetai.domain.awards import implied_quality
from tabetai.domain.cuisines import CUISINES, cuisine_id
from tabetai.domain.ranking import _genre_tokens, _token_category


UNRATED = 0.4  # slightly below the middle: no rating is not proof of a good place
FEW, MANY = 20, 100  # bounds for how many reviews make half of a platform's rating count


def reputation(rows, primary, scales=None):
    """Rank within one platform's list, together with what its ratings mean.

    Rank alone would call the lower half of an already good list poor. `scales`
    has (poor, outstanding) ratings per platform. Without one, rank decides
    alone. Ties share a midrank and sparse evidence shrinks toward neutral.

    A usual restaurant has 1000 reviews on one platform and 20 on another. So review counts
    are measured against the median of their own list, never against another platform's."""
    scales = scales or {}
    groups = defaultdict(list)
    for row in rows:
        groups[row.get("provider") or primary].append(row)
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
            if not value:
                quality = implied_quality(r.get("honours")) or UNRATED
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
                "volume": 0.5 + (count / (count + usual) - 0.5) * min(1, len(counts) / 8) if count else 0.5,
            }


def tie_key(row):
    """Order equal scores by known facts, then by the name alone.

    List position would favour whoever is registered first, answers first or buys the top place."""
    known = sum(
        any(row.get(key) for key in keys)
        for keys in (
            ("rating", "source_rating"),
            ("budget_lunch", "budget_dinner"),
            ("hero_photo_url", "photo_url"),
        )
    )
    name = "".join(unicodedata.normalize("NFKC", row.get("name") or "").casefold().split())
    return -known, hashlib.sha256(name.encode()).hexdigest(), row.get("url") or ""


def diversify(items, row, score, priority, limit):
    """Greedy marginal relevance. Never move a lower eligibility tier above a higher one.

    The input order never matters: `tie_key` settles equal scores."""
    remaining = list(items)
    sources, cuisines = Counter(), Counter()
    result = []

    def labels(item):
        r = row(item)
        tokens = _genre_tokens(r)
        label = tokens[0].split("/")[0].strip() if tokens else ""
        # 中餐, 中華料理 and Chinese are one cuisine, whichever platform wrote it.
        cuisine = cuisine_id(label)
        if cuisine not in CUISINES:
            cuisine = _token_category(label) or label.casefold()
        return r["reputation"]["source"], cuisine

    features = [(priority(item), score(item), *labels(item), tie_key(row(item))) for item in remaining]

    def key(i):
        tier, points, source, cuisine, tie = features[i]
        cost = min(18, 6 * sources[source]) + min(8, 4 * cuisines[cuisine])
        return tier, round(cost - points, 6), tie

    while remaining and len(result) < limit:
        index = min(range(len(remaining)), key=key)
        selected = remaining.pop(index)
        _, _, source, cuisine, _ = features.pop(index)
        sources[source] += 1
        if cuisine:
            cuisines[cuisine] += 1
        result.append(selected)
    return result + remaining
