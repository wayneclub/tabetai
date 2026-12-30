"""Render favorite comparisons without reading or writing user state."""
import re

from tabetai.domain.platforms import DEFAULT
from tabetai.localization.i18n import _lang, _normalize_place, _t, _translate_text
from tabetai.localization.translate import render_station, translate_dish_cached
from tabetai.presentation.muse.assets import CARD_CSS, render_template
from tabetai.presentation.muse.common import _esc, _markup_summary, _no_booking_text, market_currency, money_label, venue_title
from tabetai.presentation.muse.options import rating_label


def _near(place, args):
    """The nearest station. Only Tabelog's list names one: elsewhere this is a district, and "Mission District Station" is not a place."""
    name = place.get("station") or ""
    return render_station(name, _lang(args)) if name and (place.get("provider") or DEFAULT) == DEFAULT else name


def render_favorites(args, favs, provider_names=None):
    def cell(x): return f"<td>{x}</td>"
    rows = [(_t(args, "fav_rating"), [_esc(rating_label(x, provider_names) or "★ -") for x in favs]),
            (_t(args, "fav_price"), [f"¥{x['price_jpy']:,}" if x.get("price_jpy") else _esc(money_label(x.get("price_text"), market_currency(args)) or x.get("price_text") or "-") for x in favs]),
            (_t(args, "fav_plan"), [_esc(translate_dish_cached(x.get("plan"), _lang(args)) or "-") for x in favs]),
            (_t(args, "fav_distance"), [f"{_esc(_near(x, args))} {_t(args, 'walk', n=max(1, round(x['distance_m'] / 80)))}" if x.get("distance_m") else _esc(_near(x, args) or "-") for x in favs]),
            (_t(args, "fav_bookable"), [_no_booking_text(args, x) if x.get("online_booking") is False else "; ".join(f"{a['date'][5:].replace('-','/')} {'・'.join(a['times'][:3])}" for a in (x.get("availability_7d") or [])[:3] if a.get("times")) or ", ".join((x.get("available_times") or [])[:3]) or _t(args, "avail_tbc") for x in favs]),
            (_t(args, "fav_summary"), [_markup_summary(_translate_text(x.get("review_summary") or "-", _lang(args))) for x in favs])]
    # Empty-section rule: a row with no information for any favorite is omitted.
    rows = [(k, vs) for k, vs in rows if any(str(v).strip() not in ("", "-", "★ -") for v in vs)]
    def heading(x):
        main, other = venue_title(args, x.get("name"), x.get("venue_alias"))
        return (f'<th><a href="{_esc(x.get("url"))}">{_esc(main)}</a>'
                + (f'<div data-source-label style="font-size:12px;font-weight:500;color:var(--c-muted)">{_esc(other)}</div>' if other else "")
                + "</th>")
    head = "".join(heading(x) for x in favs)
    body = "".join(f"<tr><th>{k}</th>" + "".join(cell(v) for v in vs) + "</tr>" for k, vs in rows)
    html = render_template("favorites.html",
        card_css=CARD_CSS,
        title=_t(args, 'fav_title'),
        heading_cells=head,
        rows=body,
    )
    return html
