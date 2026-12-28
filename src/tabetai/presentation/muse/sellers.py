"""The platforms that can take one visit, side by side. Display only: the choice is a chat option."""

from tabetai.localization.i18n import _t
from tabetai.presentation.muse.assets import CARD_CSS, render_template
from tabetai.presentation.muse.common import _esc


def _points(args, earned):
    if not earned:
        return None
    key = "seller_points" if earned["amount"] else "seller_points_unknown"
    text = _t(args, key, name=earned["name"], n=earned["amount"])
    return text + _t(args, "seller_some_shops") if earned["some_shops_only"] else text


def _row(args, found, choice, label):
    if choice["request"]:
        state = _t(args, "seller_request")
    else:
        state = _t(args, "bookable", t=found["time"]) if found.get("time") else _t(args, "seller_day")
    free, login = choice.get("free_until"), choice.get("login_required")
    facts = [
        _t(args, "seller_course") if choice.get("course_required") else None,
        _points(args, choice.get("points")),
        None if login is None else _t(args, "seller_login" if login else "seller_guest"),
        _t(args, "seller_free", when=free) if free else _t(args, "seller_terms"),
    ]
    lines = "".join(f'<div style="font-size:13px;line-height:1.6;color:var(--c-muted);overflow-wrap:anywhere">{_esc(fact)}</div>'
                    for fact in facts if fact)
    color = "var(--c-warn)" if choice["request"] else "var(--c-ink)"
    return ('<div style="padding:12px 0;border-bottom:1px solid var(--c-line)">'
            '<div style="display:flex;justify-content:space-between;gap:12px;font-size:15px;line-height:1.5;margin-bottom:2px">'
            f'<b style="min-width:0;overflow-wrap:anywhere">{_esc(label)}</b>'
            f'<b style="text-align:right;color:{color}">{_esc(state)}</b></div>{lines}</div>')


def render_sellers(args, found, labels):
    """`found` is a platform comparison with its `choices`."""
    rows = "".join(_row(args, found, choice, labels.get(choice["provider"], choice["provider"])) for choice in found["choices"])
    closed = "".join(
        f'<div style="font-size:12px;line-height:1.6;color:var(--c-muted);margin-top:10px">'
        f'{_esc(_t(args, "seller_not_open" if until else "seller_not_open_day", name=labels.get(name, name), date=until))}</div>'
        for name, until in (found.get("not_open_yet") or {}).items())
    visit = " ".join(str(part) for part in (found["date"], found.get("time"), _t(args, "people", n=found["people"])) if part)
    return render_template("sellers.html", card_css=CARD_CSS, title=_esc(_t(args, "sellers_title")),
                           venue_name=_esc(found["venue"].get("name")), visit=_esc(visit), rows=rows, closed=closed)


def write_sellers(args, found, labels, path):
    """Write the card when there are at least two platforms to choose from. Returns its path or None."""
    if len(found["choices"]) < 2:
        return None
    path.write_text(render_sellers(args, found, labels), encoding="utf-8")
    return str(path)
