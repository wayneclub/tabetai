"""Tabetai presentation common."""

import html as htmlmod
import re

from tabetai.localization.i18n import _lang, _normalize_place, _t
from tabetai.localization.translate import parse_access, render_access, place_label
from tabetai.domain.ranking import _dist
from tabetai.domain.signals.offers import walk_in_only


def _esc(x): return htmlmod.escape(str(x or ""), quote=True)


def _no_booking_text(args, venue):
    """Queue there, or only no booking online: the user acts on them differently."""
    return _t(args, "walk_in_only" if walk_in_only(venue) else "no_online_booking")


def _tel_html(phone):
    """Phone as a tappable tel: link (opens the phone dialer). Japanese
    numbers are normalized to +81 so dialing works from abroad; display
    text stays as listed. Underlined so it reads as a link."""
    if not phone: return None
    digits = re.sub(r"[^0-9+]", "", str(phone))
    if len(re.sub(r"[^0-9]", "", digits)) < 7: return None  # not a number (e.g. "unknown, awaiting info"): omit the row
    if digits.startswith("0"): digits = "+81" + digits[1:]
    return (f'<a href="tel:{_esc(digits)}" style="color:inherit;'
            f'text-decoration:underline;text-underline-offset:3px">{_esc(phone)}</a>')


def _markup_summary(text):
    """Review-summary markup: **strength** = bold + pale-yellow highlighter (lower
    half), !!weakness!! = soft red bold (no underline). Escape first, then span."""
    t = _esc(text)
    t = re.sub(r"!!(.+?)!!", r'<span class="hl-warn">\1</span>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r'<span class="hl-good">\1</span>', t)
    return t


def _walk_text(args, meters):
    return _t(args, "walk", n=max(1, round(meters / 80)))  # 80m is about 1 minute, so 143m is about a 2-minute walk


def _station_walk(args, r):
    base = place_label(r, _lang(args))
    d = _dist(r)
    base = re.sub(r"\s*\d+\s*m\b", "", base).strip()
    return f"{base} {_walk_text(args, d)}" if d else base


_WALK_SVG = ('<svg width="14" height="14" style="width:14px;height:14px;flex:0 0 auto;display:block" viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 5.5a2 2 0 1 0-2-2 2 2 0 0 0 2 2zM9.8 8.9 7 23h2.1l1.8-8 2.1 2v6h2v-7.5l-2.2-2.1.6-3A7.3 7.3 0 0 0 19 13v-2a5.3 5.3 0 0 1-4.3-2.4l-1-1.6a2 2 0 0 0-1.7-1 2 2 0 0 0-1.2.4L6 9.6V15h2V11l1.8-2.1z"/></svg>')

_DOUBLE_STAR_SVG = (
    '<svg width="13" height="13" style="width:13px;height:13px;flex:0 0 auto;opacity:.9" '
    'viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
    '<path d="M9.5 3.5l1.6 4.7 4.9 1.6-4.9 1.6-1.6 4.7-1.6-4.7-4.9-1.6 4.9-1.6zm'
    '9 9.5l.8 2.4 2.4.8-2.4.8-.8 2.4-.8-2.4-2.4-.8 2.4-.8z"/></svg>'
)


def face_svg(kind):
    """Shared uniform 14px grey stroke smiley/frown icon for pros/cons pill rows."""
    mouth = "M8 14.5c1 1.2 2.4 1.8 4 1.8s3-.6 4-1.8" if kind == "smile" else "M8 16.5c1-1.2 2.4-1.8 4-1.8s3 .6 4 1.8"
    return (
        '<svg width="14" height="14" style="flex:0 0 auto;color:var(--c-muted)" '
        'viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" '
        f'stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/>'
        f'<path d="M8.5 10h.01M15.5 10h.01{mouth}"/></svg>'
    )


def time_period_key(hhmm):
    """Classify a HH:MM clock time into a neutral time-of-day bucket key."""
    m = re.match(r"^\s*(\d{1,2}):(\d{2})", str(hhmm or ""))
    if not m:
        return None
    mins = int(m.group(1)) * 60 + int(m.group(2))
    if mins < 5 * 60:
        return "dawn"
    if mins < 11 * 60:
        return "morning"
    if mins < 14 * 60:
        return "midday"
    if mins < 17 * 60:
        return "afternoon"
    if mins < 21 * 60:
        return "evening"
    return "latenight"


_FIRE_SVG = ('<svg width="14" height="14" style="width:14px;height:14px;flex:0 0 auto;display:block" viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5.67s.74 2.65.74 4.8c0 2.06-1.35 3.73-3.41 3.73-2.07 0-3.63-1.67-3.63-3.73l.03-.36C5.21 7.51 4 10.62 4 14c0 4.42 3.58 8 8 8s8-3.58 8-8C20 8.61 17.41 3.8 13.5.67zM11.71 19c-1.78 0-3.22-1.4-3.22-3.14 0-1.62 1.05-2.76 2.81-3.12 1.77-.36 3.6-1.21 4.62-2.58.39 1.29.59 2.65.59 4.04 0 2.65-2.15 4.8-4.8 4.8z"/></svg>')
_MEDAL_SVG = ('<svg width="18" height="18" style="width:18px;height:18px;flex:0 0 auto;display:block" viewBox="0 0 24 24" aria-hidden="true">'
              '<path fill="#c2410c" d="M8.2 2h3.1L12 7.4 10.4 9zM15.8 2h-3.1L12 7.4 13.6 9z"/>'
              '<circle cx="12" cy="15" r="6.4" fill="#f5b301" stroke="#b45309" stroke-width="1.4"/>'
              '<path fill="#fff7e0" d="m12 11.2 1.16 2.35 2.6.38-1.88 1.83.44 2.59L12 17.13l-2.32 1.22.44-2.59-1.88-1.83 2.6-.38z"/></svg>')


def _reviews_plus(n):
    """Compact review count: round down to hundreds with + (800->800+, 547->500+,
    284->200+); under 100 shows the exact number."""
    return f"{n//100*100}+" if n and n >= 100 else str(n or "")


def _station_walk_html(args, r):
    base = place_label(r, _lang(args))
    d = _dist(r)
    if not d: return _esc(base)
    mins = max(1, round(d/80))
    far = " far" if mins > 20 else ""  # walks over 20 minutes are shown in red
    return (f'{_esc(base)} <span class="walkic{far}" style="display:inline-flex;align-items:center;gap:3px;white-space:nowrap" title="{_esc(_walk_text(args, d))}">{_WALK_SVG}'
            f'{_esc(_t(args, "walk_short", n=mins))}</span>')


def _access_walk(args, access):
    if not access: return access
    if parse_access(access):  # structured: route/station/exit/minutes via template
        return render_access(access, _lang(args))
    access = _normalize_place(access, _lang(args))
    access = re.sub(r"\s*(?:距离|距離)[^。]*?\d+\s*(?:米|m|メートル)", "", access)
    access = re.sub(r"(\d+)\s*(?:米|メートル|m\b)", lambda m: _walk_text(args, int(m.group(1))), access)
    return access.strip()


def _service_charge_note(args, svc):
    """The same text on its own, where no row label says what it is."""
    text = _service_charge_text(args, svc)
    label = _t(args, "service_charge")
    named = any(it["type"] != "service" for it in svc["items"]) or len(svc["items"]) > 1
    return text if named else f"{label} {text}"


def _service_charge_text(args, svc):
    """Card info-row text: percent/amount note; explicit none shows "none";
    unobtainable shows confirm-at-booking."""
    if svc["has_service_charge"] is None: return _t(args, "avail_tbc")
    if not svc["has_service_charge"]: return _t(args, "svc_none")
    parts = []
    for it in svc["items"]:
        label = _t(args, it["label_key"])
        if it["percent"] is not None:
            v = f"{it['percent']:g}%"
        elif it["amount_jpy"]:
            v = f"¥{it['amount_jpy']:,}" + (_t(args, "per_person") if it["per_person"] else "")
        else:
            v = _t(args, "avail_tbc")
        if it["conditional"]:
            v += _t(args, "svc_conditional")
        parts.append(f"{label} {v}" if it["type"] != "service" or len(svc["items"]) > 1 else v)
    return "；".join(parts)


_YEN = r"(?:(?:JPY\s*|[¥￥])?(\d[\d,]*)\s*円?)"
_BAND = re.compile(rf"{_YEN}?\s*(?:([-–~～〜])\s*{_YEN}?)?")


def price_label(text):
    """One price or range in a form that fits a narrow cell, or None when the text is something else.

    The edges of a range drop their one yen: 8,000 to 9,999 reads ¥8k–10k."""
    found = _BAND.fullmatch((text or "").strip())
    if not found or not (found[1] or found[3]):
        return None
    low, high = (int(x.replace(",", "")) if x else 0 for x in (found[1], found[3]))
    if not found[2]:
        return f"¥{low:,}"

    def short(yen):
        yen += {99: 1, 1: -1}.get(yen % 100, 0)
        return f"{yen / 1000:g}k" if yen >= 1000 and yen % 100 == 0 else f"{yen:,}"

    if not low:
        return f"～¥{short(high)}" if high else None
    return f"¥{short(low)}–{short(high)}" if high else f"¥{short(low)}～"
