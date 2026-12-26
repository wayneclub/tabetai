"""Points a platform gives for a booking. For the user's choice of platform only, never for ranking."""

import re

# Per person: (from, before, points) for the early hours, then the points at any other time.
_PER_PERSON = {"tabelog": (6, 16, 10, 50), "hotpepper": (7, 15, 10, 50)}
_NAMES = {"tabelog": "V Point", "hotpepper": "Ponta / d Point", "ikyu": "一休 / PayPay", "tablecheck": "TC Points"}
_SOME_SHOPS = {"tabelog", "tablecheck"}


def points(provider, people, time):
    """What a logged-in booking earns, or None without a known programme.

    `amount` is None when only the platform's own booking page can tell. A guest earns nothing anywhere."""
    if provider not in _NAMES:
        return None
    amount, hour = None, re.match(r"(\d{1,2}):\d{2}", str(time or ""))
    if provider in _PER_PERSON and hour and people:
        start, end, early, other = _PER_PERSON[provider]
        amount = int(people) * (early if start <= int(hour[1]) < end else other)
    return {"name": _NAMES[provider], "amount": amount, "some_shops_only": provider in _SOME_SHOPS}
