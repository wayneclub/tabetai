"""Points a platform gives for a booking. For the user's choice of platform only, never for ranking."""

import re

from tabetai.domain.platforms import facts


def points(provider, people, time):
    """What a logged-in booking earns, or None without a known programme.

    `amount` is None when only the platform's own booking page can tell. A guest earns nothing anywhere."""
    policy = facts(provider)
    if not policy.points:
        return None
    amount, hour = None, re.match(r"(\d{1,2}):\d{2}", str(time or ""))
    if policy.per_person and hour and people:
        start, end, early, other = policy.per_person
        amount = int(people) * (early if start <= int(hour[1]) < end else other)
    return {"name": policy.points, "amount": amount, "some_shops_only": policy.some_shops}
