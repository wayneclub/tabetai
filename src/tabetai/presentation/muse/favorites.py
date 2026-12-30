"""Render favorite comparisons without reading or writing user state."""
import re

from tabetai.localization.i18n import _lang, _normalize_place, _t, _translate_text
from tabetai.localization.translate import render_station, translate_dish_cached
from tabetai.presentation.muse.assets import CARD_CSS, render_template
from tabetai.domain.platforms import PLATFORMS
from tabetai.presentation.muse.common import _esc, _markup_summary, _no_booking_text, foreign_price, price_label
from tabetai.presentation.muse.ratings import ratings

_NAMES = {name: look.rating or look.badge or name for name, look in PLATFORMS.items()}


def _rating(x):
    """The leading rating. One that is not Tabelog's says whose it is."""
    return _esc(str(next(iter(ratings(x, _NAMES)), "★ -")))


def _price(x):
    if x.get("price_jpy"):
        return f"¥{x['price_jpy']:,}"
    return _esc(price_label(x.get("price_text")) or foreign_price(x.get("price_text")) or "-")


def render_favorites(args, favs):
    def cell(x): return f"<td>{x}</td>"
    rows = [(_t(args, "fav_rating"), [_rating(x) for x in favs]),
            (_t(args, "fav_price"), [_price(x) for x in favs]),
            (_t(args, "fav_plan"), [_esc(translate_dish_cached(x.get("plan"), _lang(args)) or "-") for x in favs]),
            (_t(args, "fav_distance"), [f"{_esc(render_station(x.get('station') or '', _lang(args)))} {_t(args, 'walk', n=max(1, round(x['distance_m'] / 80)))}" if x.get("distance_m") else _esc(render_station(x.get("station") or "-", _lang(args))) for x in favs]),
            (_t(args, "fav_bookable"), [_no_booking_text(args, x) if x.get("online_booking") is False else "; ".join(f"{a['date'][5:].replace('-','/')} {'・'.join(a['times'][:3])}" for a in (x.get("availability_7d") or [])[:3] if a.get("times")) or ", ".join((x.get("available_times") or [])[:3]) or _t(args, "avail_tbc") for x in favs]),
            (_t(args, "fav_summary"), [_markup_summary(_translate_text(x.get("review_summary") or "-", _lang(args))) for x in favs])]
    # Empty-section rule: a row with no information for any favorite is omitted.
    rows = [(k, vs) for k, vs in rows if any(str(v).strip() not in ("", "-", "★ -") for v in vs)]
    head = "".join(f'<th><a href="{_esc(x.get("url"))}">{_esc(x.get("name"))}</a></th>' for x in favs)
    body = "".join(f"<tr><th>{k}</th>" + "".join(cell(v) for v in vs) + "</tr>" for k, vs in rows)
    html = render_template("favorites.html",
        card_css=CARD_CSS,
        title=_t(args, 'fav_title'),
        heading_cells=head,
        rows=body,
    )
    return html
