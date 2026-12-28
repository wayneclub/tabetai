"""Which ratings a card shows. Scales differ, so a rating never appears without its platform."""
from typing import NamedTuple

from tabetai.presentation.muse.common import _esc, _t

MAIN = "Tabelog"
GOOGLE = "Google"


class Rating(NamedTuple):
    platform: str
    value: float
    reviews: int | None

    def __str__(self):
        return f"{self.platform} ★ {self.value}"

    @property
    def counted(self):
        return f"{self} ({self.reviews:,})" if self.reviews else str(self)


def ratings(row, provider_names=None, google=None):
    """The main platform's rating first, then the others in the order they were found, Google last."""
    def read(provider, value, reviews):
        return Rating(MAIN if provider == "tabelog" else (provider_names or {}).get(provider, provider), value, reviews)

    google = google or row.get("google") or {}
    # `rating` is on the main scale; a seller's own number is kept in `source_rating`.
    found = [read("tabelog", row.get("rating"), row.get("reviews")),
             read(row.get("provider") or "", row.get("source_rating"), row.get("source_reviews")),
             *(read(x["provider"], x.get("rating"), x.get("reviews")) for x in row.get("also_on") or []),
             Rating(GOOGLE, google.get("rating"), google.get("reviews"))]
    seen = {}
    for rating in found:
        if rating.value:
            seen.setdefault(rating.platform, rating)
    return sorted(seen.values(), key=lambda r: r.platform != MAIN)


def missing_text(args, unrated):
    return _t(args, "no_rating_yet" if unrated else "no_rating")


def rating_note(args, shown, unrated=False):
    """The line under the numbers: the other platforms, and that the main one has no rating."""
    parts = [r.counted for r in shown[1:]]
    if not shown or shown[0].platform != MAIN:
        parts.append(missing_text(args, unrated))
    if not parts:
        return ""
    return ('<div style="margin-top:6px;font-size:12px;line-height:1.5;color:var(--c-muted);overflow-wrap:anywhere">'
            + _esc(" · ".join(parts)) + "</div>")
