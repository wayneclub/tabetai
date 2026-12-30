"""The platforms that can take one visit, side by side. Display only: the choice is a chat option."""

from tabetai.localization.i18n import _t
from tabetai.presentation.muse.assets import CARD_CSS, platform_logo_html, render_template
from tabetai.presentation.muse.common import _esc


def _points(args, earned):
    if not earned:
        return None
    key = "seller_points" if earned["amount"] else "seller_points_unknown"
    text = _t(args, key, name=earned["name"], n=earned["amount"])
    return text + _t(args, "seller_some_shops") if earned["some_shops_only"] else text


def _state_pill(state_text, is_request):
    """Distinct colour-coded availability status pill (green = instant/open, amber = request)."""
    if is_request:
        style = (
            "background:var(--c-warn-bg);color:var(--c-warn);"
            "border:.5px solid rgba(217,119,6,.36)"
        )
    else:
        style = (
            "background:rgba(24,121,78,.10);color:var(--c-good);"
            "border:.5px solid rgba(24,121,78,.32)"
        )
    return (
        f'<span style="display:inline-flex;align-items:center;gap:4px;flex:0 0 auto;'
        f'min-height:22px;padding:0 9px;border-radius:999px;font-size:12px;font-weight:700;'
        f'line-height:1;white-space:nowrap;box-sizing:border-box;{style}">'
        f'{_esc(state_text)}</span>'
    )


def _row(args, found, choice, label, is_last=False):
    is_request = bool(choice.get("request"))
    if is_request:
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
    lines = "".join(
        f'<div style="font-size:12.5px;line-height:1.55;color:var(--c-muted);overflow-wrap:anywhere">{_esc(fact)}</div>'
        for fact in facts if fact
    )
    logo = platform_logo_html(choice.get("provider") or "", label, size=22)
    border = "" if is_last else "border-bottom:1px solid var(--c-line-soft);"
    meta_block = f'<div style="margin-top:6px;padding-left:30px">{lines}</div>' if lines else ""
    return (
        f'<div style="padding:12px 16px;{border}box-sizing:border-box;width:100%">'
        f'<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;width:100%">'
        f'<div style="display:flex;align-items:center;gap:8px;min-width:0;flex:1 1 auto">'
        f'{logo}'
        f'<b style="font-size:14.5px;line-height:1.35;color:var(--c-ink);min-width:0;overflow-wrap:anywhere">{_esc(label)}</b>'
        f'</div>'
        f'{_state_pill(state, is_request)}'
        f'</div>{meta_block}</div>'
    )


def render_sellers(args, found, labels):
    """`found` is a platform comparison with its `choices`."""
    choices = found["choices"]
    rows = "".join(
        _row(args, found, choice, labels.get(choice["provider"], choice["provider"]), is_last=(i == len(choices) - 1))
        for i, choice in enumerate(choices)
    )
    closed_items = "".join(
        f'<div style="font-size:12px;line-height:1.55;color:var(--c-muted)">'
        f'{_esc(_t(args, "seller_not_open" if until else "seller_not_open_day", name=labels.get(name, name), date=until))}</div>'
        for name, until in (found.get("not_open_yet") or {}).items()
    )
    closed = (
        f'<div style="padding:10px 16px 12px;border-top:1px dashed var(--c-line-soft);background:var(--c-soft)">{closed_items}</div>'
        if closed_items else ""
    )
    visit = " ".join(str(part) for part in (found["date"], found.get("time"), _t(args, "people", n=found["people"])) if part)
    return render_template("sellers.html", card_css=CARD_CSS, title=_esc(_t(args, "sellers_title")),
                           venue_name=_esc(found["venue"].get("name")), visit=_esc(visit), rows=rows, closed=closed)


def write_sellers(args, found, labels, path):
    """Write the card when there are at least two platforms to choose from. Returns its path or None."""
    if len(found["choices"]) < 2:
        return None
    path.write_text(render_sellers(args, found, labels), encoding="utf-8")
    return str(path)
