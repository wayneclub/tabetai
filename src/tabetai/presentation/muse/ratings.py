"""Which ratings a card shows. Scales differ: an unnamed rating is Tabelog's, and any other one carries its platform."""
from typing import NamedTuple

from tabetai.domain.platforms import DEFAULT, MAP_SOURCE, facts, five_point
from tabetai.presentation.muse.common import _t

MAIN = facts(DEFAULT).rating
GOOGLE = facts(MAP_SOURCE).rating


class Rating(NamedTuple):
    platform: str
    value: float
    reviews: int | None
    provider: str = ""

    @property
    def text(self):
        """The number as shown. A scale other than five is named, because the ratings beside it are out of five."""
        top = facts(self.provider).rating_max
        return f"{self.value:.2f}" if top == 5 else f"{self.value:g}/{top}"

    @property
    def of_five(self):
        return five_point(self.provider, self.value)

    def __str__(self):
        shown = self.value if facts(self.provider).rating_max == 5 else self.text
        return f"★ {shown}" if self.platform == MAIN else f"{self.platform} ★ {shown}"


def home(row, provider_names=None):
    """The platform whose rating leads this place. Outside Japan there is no Tabelog to miss."""
    provider = row.get("rating_source") or row.get("provider")
    if provider != DEFAULT and (label := facts(provider).rating):
        return label
    if provider and row.get("market", "JP") != "JP":
        return (provider_names or {}).get(provider, provider)
    return MAIN


def ratings(row, provider_names=None, google=None):
    """The main platform's rating first, then the others in the order they were found, Google last."""
    def read(provider, value, reviews):
        label = facts(provider).rating
        return Rating(label or (provider_names or {}).get(provider, provider), value, reviews, provider)

    google = google or row.get("google") or {}
    # `rating` is on the main scale; a seller's own number is kept in `source_rating`.
    origin = row.get("rating_source") or row.get("provider") or ""
    main = home(row, provider_names)
    found = [Rating(main, row.get("rating"), row.get("reviews"), DEFAULT if main == MAIN else origin),
             read(origin, row.get("source_rating"), row.get("source_reviews"))]
    for other in row.get("also_on") or []:
        found.append(read(other.get("rating_source") or other["provider"], other.get("rating"), other.get("reviews")))
    found.append(Rating(GOOGLE, google.get("rating"), google.get("reviews"), MAP_SOURCE))
    seen = {}
    for rating in found:
        if rating.value:
            seen.setdefault(rating.provider or rating.platform, rating)
    if row.get("rating_source") == MAP_SOURCE and google.get("rating"):
        seen[MAP_SOURCE] = found[-1]
    return sorted(seen.values(), key=lambda r: r.platform != MAIN)


def missing_text(args, unrated, main=MAIN):
    if main != MAIN:
        return _t(args, "no_rating_at_all")  # the other texts name Tabelog
    return _t(args, "no_rating_yet" if unrated else "no_rating")


def rating_cell(args, shown):
    """The name of the rating cell."""
    return shown[0].platform if shown and shown[0].platform != MAIN else _t(args, "stat_rating")


def distribution_notes(args, distributions):
    """Show measured extremes, never an inference about the authors."""
    for item in distributions:
        signal = item.get("signal")
        if signal not in ("split", "concentrated"):
            continue
        provider = item["source"]
        profile = facts(provider)
        label = profile.rating or profile.badge or provider.replace("_", " ").title()
        yield _t(args, "distribution_" + signal, source=label, n=item["n"],
                 count=item["counts"][-1], maximum=item["maximum"])
