"""Tabetai presentation receipt."""

import json
import os
import re
import urllib.parse

from tabetai.localization.i18n import _t
from tabetai.presentation.muse.assets import CARD_CSS, render_template
from tabetai.presentation.muse.common import _esc, _tel_html


# ---------- booking-success card (fixed template; never hand-write it) ----------
# Design: see integrations/muse/DESIGN.md. Gradient deep-green header, info rows
# label-left / value-right uniformly, cancellation + service charge + house
# rules in red bold, black Maps button, device-calendar status line,
# notes box. Zero JS. No in-card Cancel/Change buttons (they do not reliably
# trigger); the chat reply buttons under the card are the only triggers.
# All styles inline
# so widget-environment CSS overrides cannot break the layout.

_KANA = re.compile(r"[\u3040-\u30fa\u30fc-\u30ff\u31f0-\u31ff]")  # ・ exempt
# Japanese kanji words that are not Chinese/Korean/English wording and
# must not reach the card half-translated (混雜時2小時制 is Japanese,
# not Chinese: 客滿時限 2 小時). Glossary carries the equivalents.
_JP_WORDS = re.compile(r"混雜|混雑|時間制|小時制|予約|キャンセル|コース|席のみ|名様|食べ頃|\d+\s*品")  # \d+品 = Japanese dish counter (15品 -> 15道)


def _check_translated(args, b):
    """Success-card values must be fully in the user's language.

    Proper nouns are exempt (restaurant name, address, phone, booking
    number, maps URL); every other visible field (course, party/seating,
    cancellation/change policy, notes, ...) with kana residue means the
    agent forgot the batch translation -- fail loudly instead of shipping
    a half-translated card (e.g. たべごろ套餐). Japanese UI is exempt.
    """
    if getattr(args, "lang", None) == "ja":
        return
    fields = ("name_gloss", "datetime", "party_seat", "course", "total",
              "deposit", "cancellation", "change_policy", "service_charge",
              "dining_duration")
    bad = [f for f in fields if b.get(f) and
           (_KANA.search(str(b[f])) or _JP_WORDS.search(str(b[f])))]
    for f in ("house_rules", "notes"):
        _v = b.get(f) or []
        if isinstance(_v, str): _v = [_v]
        if any(_KANA.search(str(x)) or _JP_WORDS.search(str(x)) for x in _v):
            bad.append(f)
    if bad:
        raise ValueError(
            "success card has untranslated Japanese in: "
            + ", ".join(bad)
            + "; translate course/policy/notes into the user language first "
              "(originals stay in the summary for verification)")


def v_points_earned(b):
    """V points earned for this booking, or None when unknown/ineligible.

    Tabelog official guide: at restaurants marked Vpoint earn (or
    earn-and-redeem), an online booking that is honoured earns
    50 points per person for dinner, 10 per person for lunch
    (arrival 06:00-15:59), credited about 9 days after the visit.
    Half is Tabelog-limited points when a V-point card is
    registered, all of it when not. An explicit v_points_earned
    from the booking confirmation page always wins; otherwise
    compute only when eligibility, party size, and visit time are
    all known -- never invent points for ineligible restaurants.
    """
    explicit = b.get("v_points_earned")
    if isinstance(explicit, (int, float)) and explicit > 0:
        return int(explicit)
    if not b.get("v_points_earn_eligible"):
        return None
    party = b.get("party_size")
    if not isinstance(party, (int, float)) or party <= 0:
        return None
    when = str(b.get("visit_time") or b.get("datetime") or "")
    m = re.search(r"(\d{1,2}):(\d{2})", when)
    if not m:
        return None
    hour = int(m.group(1))
    per_person = 10 if 6 <= hour < 16 else 50
    return per_person * int(party)


def render_success_card(args, b):
    """b = booking dict (values already localized by the agent):
    name, name_gloss, rating, datetime, party_seat, course, total, deposit,
    booking_number, booker_name, cancellation, change_policy,
    service_charge,
    house_rules (list of localized strings), dining_duration, address,
    phone, maps_url, notes (list; !!text!! = red bold), and calendar
    state: calendar_added=true (+ calendar_name) when the agent
    created the event in the paired-device calendar -- the ONLY
    calendar path (Wayne 2026-12-22: no .ics/Google/subscription
    fallback, less to maintain; no paired device or calendar
    permission off = no calendar event, card prompts the user to
    pair the device / enable calendar permission in Muse Settings
    > Devices, then the agent can add it). No calendar buttons.
    """
    _check_translated(args, b)
    row = ('display:flex;justify-content:space-between;align-items:flex-start;'
           'gap:16px;padding:9px 0;border-bottom:1px solid var(--c-line);font-size:14px;'
           'line-height:1.55;box-sizing:border-box;width:100%')
    def info_row(label, value_html, last=False):
        if not value_html: return ""
        st = row.replace("border-bottom:1px solid var(--c-line);", "") if last else row
        # Every row aligns the same way: label left, value right-aligned,
        # including long values (cancellation/change policy, address,
        # course). Long values wrap inside the right column; they never
        # stack left-aligned under the label, which looked inconsistent
        # next to right-aligned short rows (real-device feedback). The
        # label keeps a fixed flex basis so it is never squeezed, and
        # explicit newlines break lines (e.g. cancellation split per
        # deadline, each line right-aligned).
        value_html = value_html.replace("\n", "<br>")
        return (f'<div style="{st}"><span style="color:var(--c-muted);flex:0 0 84px;'
                f'overflow-wrap:anywhere">{_esc(label)}</span>'
                f'<b style="flex:1 1 auto;min-width:0;text-align:right;'
                f'overflow-wrap:anywhere;word-break:break-word">{value_html}</b></div>')
    red = lambda x: f'<span style="color:var(--c-bad);font-weight:700">{_esc(x)}</span>'
    maps_url = b.get("maps_url") or ("https://maps.google.com/?q=" +
        urllib.parse.quote_plus(b.get("name") or ""))
    rows = "".join([
        info_row(_t(args, "date_time"), _esc(b.get("datetime"))),
        info_row(_t(args, "party_seat"), _esc(b.get("party_seat"))),
        info_row(_t(args, "booker"), _esc(b.get("booker_name"))),
        info_row(_t(args, "course"), _esc(b.get("course"))),
        info_row(_t(args, "total"), _esc(b.get("total"))),
        info_row(_t(args, "deposit"), _esc(b.get("deposit"))),
        info_row(_t(args, "v_points_earned"),
                 _esc(_t(args, "v_points_earned_value").format(points=v_points_earned(b)))
                 if v_points_earned(b) else ""),
        info_row(_t(args, "cancellation_policy"),
                 red(b["cancellation"]) if b.get("cancellation") else ""),
        info_row(_t(args, "change_policy"),
                 red(b["change_policy"]) if b.get("change_policy") else ""),
        info_row(_t(args, "service_charge"),
                 red(b["service_charge"]) if b.get("service_charge") else ""),
        info_row(_t(args, "rules"),
                 "；".join(red(x) for x in ([b["house_rules"]] if isinstance(b.get("house_rules"), str) else (b.get("house_rules") or [])))),
        info_row(_t(args, "dining_time"), _esc(b.get("dining_duration"))),
        info_row(_t(args, "address"),
                 f'<a href="{_esc(maps_url)}" target="_blank" style="color:var(--c-ink);text-decoration:underline;text-underline-offset:3px">{_esc(b.get("address"))}</a>'
                 if b.get("address") else ""),
        info_row(_t(args, "phone"), _tel_html(b.get("phone")) or "", last=True),
    ])
    # Device calendar only: status line, no buttons, no .ics.
    if b.get("calendar_added"):
        cal_text = _t(args, "calendar_added")
        if b.get("calendar_name"):
            cal_text += "：" + str(b["calendar_name"]) if getattr(args, "lang", "") != "en" else ": " + str(b["calendar_name"])
        cal_style = "color:var(--c-accent)"
    else:
        cal_text = _t(args, "calendar_not_added")
        cal_style = "color:var(--c-bad)"
    cal_html = (f'<div style="font-size:12px;{cal_style};margin:16px 0 8px;line-height:1.6">'
                f'{_esc(cal_text)}</div>')
    notes_html = ""
    if b.get("notes"):
        items = "<br>".join("・" + re.sub(r"!!(.+?)!!",
            r'<span style="color:var(--c-bad);font-weight:700">\1</span>',
            re.sub(r"\*\*(.+?)\*\*",
            r'<span style="font-weight:800;background:linear-gradient(transparent 58%,var(--c-hl) 58%)">\1</span>',
            _esc(n))) for n in ([b["notes"]] if isinstance(b["notes"], str) else b["notes"]))
        notes_html = (f'<div style="background:var(--c-accent-bg);border:1px solid var(--c-line);border-radius:12px;padding:12px;'
                      f'margin-top:16px;font-size:12px;color:var(--c-ink);line-height:1.7">'
                      f'{_t(args, "notes")}<br>{items}</div>')
    gloss = " ・ ".join(x for x in [b.get("name_gloss"),
                     (f'★ {b["rating"]}' if b.get("rating") else None)] if x)
    badge = ""
    if b.get("booking_number"):
        # Number only, no label text: the label squeezed the badge and
        # truncated the number on device. No max-width/ellipsis either;
        # the full number always shows (nowrap, header reserves space).
        badge = (f'<div style="position:absolute;top:14px;right:14px;'
                 f'text-align:right;background:rgba(255,255,255,.16);'
                 f'border:1px solid rgba(255,255,255,.35);border-radius:999px;'
                 f'padding:4px 10px;font-size:12px;line-height:1.35;'
                 f'white-space:nowrap">'
                 f'<b style="letter-spacing:.5px">{_esc(b["booking_number"])}</b></div>')
    return render_template("receipt.html",
        card_css=CARD_CSS,
        booking_badge=badge,
        status_label=_t(args, 'booked'),
        venue_name=_esc(b.get('name')),
        venue_gloss=f'<div style="font-size:14px;margin-top:6px;opacity:.92">{_esc(gloss)}</div>' if gloss else '',
        details=rows,
        map_url=_esc(maps_url),
        map_label=_t(args, 'maps_open'),
        calendar=cal_html,
        notes=notes_html,
    )


def success_card(args):
    """Write booking-success-card.html from a booking JSON file (see
    render_success_card for fields). The agent fills values only; the
    template/CSS is fixed here and in integrations/muse/DESIGN.md."""
    with open(args.booking_json, encoding="utf-8") as f: b = json.load(f)
    b.setdefault("_booking_json_dir", os.path.dirname(os.path.abspath(args.booking_json)))
    html = render_success_card(args, b)
    with open(args.out, "w", encoding="utf-8") as f: f.write(html)
    return {"success_html": args.out, "booking_number": b.get("booking_number"),
            "calendar_added": bool(b.get("calendar_added"))}
