"""The platforms that can take one visit, side by side. Display only: the choice is a chat option."""

import re

from tabetai.domain.seat_days import best_of, week_from
from tabetai.localization.i18n import _t, _weekday
from tabetai.presentation.muse.assets import CARD_CSS, platform_logo_html, render_template
from tabetai.presentation.muse.common import _esc, cancel_terms, day_strip, icon, venue_title


_TIMES = 8  # start times of a platform on the card


def _points(args, earned):
    if not earned:
        return None
    key = "seller_points" if earned["amount"] else "seller_points_unknown"
    text = _t(args, key, name=earned["name"], n=earned["amount"])
    return text + _t(args, "seller_some_shops") if earned["some_shops_only"] else text


def _slot_times(found, provider):
    """The times this platform listed, as HH:MM. A row can be a time or a record with one."""
    rows = ((found.get("providers") or {}).get(provider) or {}).get("slots") or ()
    times = (row.get("time") if isinstance(row, dict) else row for row in rows)
    return sorted({t for t in times if isinstance(t, str) and re.fullmatch(r"\d{2}:\d{2}", t)})


def _row(args, found, choice, label):
    provider, wanted = choice["provider"], found.get("time")
    free, login = choice.get("free_until"), choice.get("login_required")
    earned = _points(args, choice.get("points"))
    times = _slot_times(found, provider)
    if wanted in times and len(times) > _TIMES:  # the asked one must not be off the edge of the card
        first = max(0, min(times.index(wanted) - 2, len(times) - _TIMES))
        times = times[first:first + _TIMES]
    if choice.get("request"):
        state = _pill(_t(args, "seller_request"), "caution")
    elif choice.get("day_only"):
        state = _pill(_t(args, "seller_day_only", t=wanted, name=label), "caution")
    elif times and (not wanted or wanted in times):
        state = ""  # the times below say it
    else:
        state = _pill(_t(args, "bookable", t=wanted) if wanted else _t(args, "seller_day"), "veg")
    pills = state + "".join(_pill(text, kind) for text, kind in (
        (earned, "gold-line"),
        (_t(args, "seller_course") if choice.get("course_required") else None, "caution"),
        (None if login is None else _t(args, "seller_login" if login else "seller_guest"), "tag"),
    ) if text)
    chips = "".join(f'<span class="avchip{" sel" if t == wanted else ""}">{t}</span>' for t in times)
    terms = [_esc(_t(args, "seller_free", when=free))] if free else []
    terms += cancel_terms(args, choice.get("cancellation"))
    if not terms:
        terms.append(_esc(_t(args, "seller_terms")))
    return (
        f'<div class="sell-row"><div class="sell-top" style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 8px">'
        f'<span class="sell-brand">{platform_logo_html(provider, label, size=22)}<span>{_esc(label)}</span></span>'
        f'<span class="sell-facts" style="display:flex;flex-wrap:wrap;gap:5px">{pills}</span></div>'
        + (f'<div class="avchips">{chips}</div>' if chips else "")
        + f'<div class="sell-note">{icon("info")}<span><b>{_esc(_t(args, "cancel_terms"))}</b> · {" · ".join(terms)}</span></div></div>'
    )


def _pill(text, kind):
    return f'<span class="pill {kind}">{_esc(text)}</span>'


def _week(args, found):
    """The week from the visit, by the calendars of the platforms that show one. Nothing when none does."""
    known = best_of(row.get("day_states") or {} for row in (found.get("providers") or {}).values())
    if known.get(found["date"]) not in ("open", "few") and any(_slot_times(found, choice["provider"]) for choice in found["choices"]):
        known[found["date"]] = "open"  # a time on sale says more than a calendar that ends before the visit
    states = {day: known.get(day) for day in week_from(found["date"])}
    if sum(state is not None for day, state in states.items() if day != found["date"]) < 1:
        return ""
    return f'<div class="sell-week">{day_strip(args, states, found["date"])}</div>'


_DIRECT_LABELS = {
    "zenchef": "Zenchef",
    "covermanager": "CoverManager",
    "dish": "DISH",
    "resdiary": "ResDiary",
    "resty": "Resty",
    "toreta": "Toreta",
}


def render_sellers(args, found, labels):
    """`found` is a platform comparison with its `choices`."""
    all_labels = {**_DIRECT_LABELS, **(labels or {})}
    rows = "".join(_row(args, found, choice, all_labels.get(choice["provider"], choice["provider"])) for choice in found["choices"])
    closed = "".join(
        f'<div class="sell-note">{icon("calendar")}<span>'
        f'{_esc(_t(args, "seller_not_open" if until else "seller_not_open_day", name=all_labels.get(name, name), date=until))}</span></div>'
        for name, until in (found.get("not_open_yet") or {}).items()
    )
    day = f'{found["date"].replace("-", "/")} ({_weekday(args, found["date"])})'
    main, other = venue_title(args, found["venue"].get("name"), found["venue"].get("venue_alias"))
    return render_template("sellers.html", card_css=CARD_CSS,
                           venue_name=_esc(main) + (f'<div data-source-label style="font-size:12px;font-weight:500;color:var(--c-muted)">{_esc(other)}</div>' if other else ""),
                           visit=_esc(" ".join(filter(None, (day, found.get("time"))))), people_icon=icon("users", 14),
                           people=_esc(_t(args, "people", n=found["people"])), week=_week(args, found), rows=rows, closed=closed)


def write_sellers(args, found, labels, path):
    """Write the card when there are at least two platforms to choose from. Returns its path or None."""
    if len(found["choices"]) < 2:
        return None
    path.write_text(render_sellers(args, found, labels), encoding="utf-8")
    return str(path)
