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


def rating_note(args, shown, unrated=False, linked=None):
    """What stands under the numbers: the other platforms, and that the main one has no rating.

    One other rating fits the line; more fold into a list that opens. `linked` gives a platform's own HTML."""
    others = [(linked or {}).get(r.platform) or _esc(r.counted) for r in shown[1:]]
    missing = [] if shown and shown[0].platform == MAIN else [_esc(missing_text(args, unrated))]
    line = " · ".join(missing if len(others) > 1 else others + missing)
    html = (f'<div style="margin-top:6px;font-size:12px;line-height:1.5;color:var(--c-muted);overflow-wrap:anywhere">{line}</div>'
            if line else "")
    if len(others) > 1:
        rows = "".join(f'<div style="padding:3px 0;overflow-wrap:anywhere">{x}</div>' for x in others)
        html += ('<details class="ratemore" style="font-size:12px;line-height:1.5;color:var(--c-muted)">'
                 '<summary style="display:flex;align-items:center;gap:4px;list-style:none;cursor:pointer;background:transparent;'
                 f'color:inherit;padding:9px 0;font-size:12px;font-weight:700">{_esc(_t(args, "other_ratings", n=len(others)))}'
                 '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" '
                 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></summary>'
                 f'<div style="padding-bottom:4px">{rows}</div></details>')
    return html
