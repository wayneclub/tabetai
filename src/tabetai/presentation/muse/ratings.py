"""Which ratings a card shows. Scales differ: an unnamed rating is Tabelog's, and any other one carries its platform."""
from typing import NamedTuple

from tabetai.presentation.muse.common import _esc, _t

MAIN = "Tabelog"
GOOGLE = "Google"
NAVER = "Naver"
KAKAO = "Kakao"
CATCHTABLE = "Catchtable"
YELP = "Yelp"


class Rating(NamedTuple):
    platform: str
    value: float
    reviews: int | None

    def __str__(self):
        return f"★ {self.value}" if self.platform == MAIN else f"{self.platform} ★ {self.value}"

    @property
    def counted(self):
        """With the platform always named, for the list that opens."""
        return f"{self.platform} ★ {self.value}" + (f" ({self.reviews:,})" if self.reviews else "")


def home(row, provider_names=None):
    """The platform whose rating leads this place. Outside Japan there is no Tabelog to miss."""
    provider = row.get("rating_source") or row.get("provider")
    if provider == "google_maps":
        return GOOGLE
    if provider == "naver":
        return NAVER
    if provider == "kakao":
        return KAKAO
    if provider == "catchtable":
        return CATCHTABLE
    if provider == "yelp":
        return YELP
    if provider == "wongnai":
        return "Wongnai"
    if provider == "openrice":
        return "OpenRice"
    if provider and row.get("market", "JP") != "JP":
        return (provider_names or {}).get(provider, provider)
    return MAIN


def ratings(row, provider_names=None, google=None):
    """The main platform's rating first, then the others in the order they were found, Google last."""
    def read(provider, value, reviews):
        label = {"tabelog": MAIN, "google_maps": GOOGLE}.get(provider)
        return Rating(label or (provider_names or {}).get(provider, provider), value, reviews)

    google = google or row.get("google") or {}
    # `rating` is on the main scale; a seller's own number is kept in `source_rating`.
    origin = row.get("rating_source") or row.get("provider") or ""
    found = [Rating(home(row, provider_names), row.get("rating"), row.get("reviews")),
             read(origin, row.get("source_rating"), row.get("source_reviews"))]
    for other in row.get("also_on") or []:
        found.append(read(other.get("rating_source") or other["provider"], other.get("rating"), other.get("reviews")))
    found.append(Rating(GOOGLE, google.get("rating"), google.get("reviews")))
    seen = {}
    for rating in found:
        if rating.value:
            seen.setdefault(rating.platform, rating)
    if row.get("rating_source") == "google_maps" and google.get("rating"):
        seen[GOOGLE] = found[-1]
    return sorted(seen.values(), key=lambda r: r.platform != MAIN)


def missing_text(args, unrated, main=MAIN):
    if main != MAIN:
        return _t(args, "no_rating_at_all")  # the other texts name Tabelog
    return _t(args, "no_rating_yet" if unrated else "no_rating")


def rating_cell(args, shown):
    """The name of the rating cell."""
    return shown[0].platform if shown and shown[0].platform != MAIN else _t(args, "stat_rating")


def rating_list(args, shown, unrated=False, linked=None, main=MAIN):
    """Every platform's rating, closed until tapped. Empty when the card already shows all there is.

    `linked` gives a platform's own HTML."""
    if not shown or [r.platform for r in shown] == [main]:
        return ""
    lines = [] if main != MAIN or shown[0].platform == main else [_esc(missing_text(args, unrated))]
    lines += [(linked or {}).get(r.platform) or _esc(r.counted) for r in shown]
    rows = "".join(f'<div style="padding:3px 0;overflow-wrap:anywhere">{x}</div>' for x in lines)
    return ('<details class="ratemore" style="font-size:12px;line-height:1.5;color:var(--c-muted)">'
            '<summary style="display:flex;align-items:center;gap:4px;list-style:none;cursor:pointer;background:transparent;'
            f'color:inherit;padding:9px 0;font-size:12px;font-weight:700">{_esc(_t(args, "all_ratings"))}'
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></summary>'
            f'<div style="padding-bottom:4px">{rows}</div></details>')
