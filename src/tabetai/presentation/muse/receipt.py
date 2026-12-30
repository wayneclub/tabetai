"""Tabetai presentation receipt."""

import json
import os
import re
import urllib.parse

from tabetai.domain.platforms import DEFAULT
from tabetai.domain.booking_points import points
from tabetai.localization.i18n import _t
from tabetai.presentation.muse.assets import CARD_CSS, platform_logo_html, render_template
from tabetai.presentation.muse.common import _esc, _tel_html


# ---------- booking receipt card (fixed template; never hand-write it) ----------
# Supports four states sharing one Obsidian × Champagne Gold receipt shell:
#   - "booked"    (default): champagne bottom border + 已確認
#   - "requested"          : neutral slate bottom border + 待確認
#   - "changed"            : amber bottom border + 已變更 + inline strikethrough diff
#   - "cancelled"          : crimson bottom border + 已取消 + strikethrough venue name
# Zero JS. No in-card Cancel/Change buttons (chat reply buttons are the only triggers).
# All styles inline so widget-environment CSS overrides cannot break the layout.

_KANA = re.compile(r"[\u3040-\u30fa\u30fc-\u30ff\u31f0-\u31ff]")  # ・ exempt
_JP_WORDS = re.compile(r"混雜|混雑|時間制|小時制|予約|キャンセル|コース|席のみ|名様|食べ頃|\d+\s*品")

_STATUS_STYLE = {
    "booked": ("var(--c-accent)", "#d4b16a", "booked", ""),
    "requested": ("var(--c-muted)", "#cfd6e2", "requested", ""),
    "changed": ("#c9973e", "#e5b869", "changed", ""),
    "cancelled": ("#b42318", "#f97066", "cancelled", "text-decoration:line-through;opacity:.72;"),
}
_STATUS_FALLBACK = {
    "booked": "Booking confirmed",
    "requested": "Pending confirmation",
    "changed": "Booking changed",
    "cancelled": "Booking cancelled",
}
_LABEL_FALLBACK = {
    "zh-TW": {"changed": "已變更", "cancelled": "已取消", "cancelled_at": "取消時間",
              "cancellation_fee": "取消費", "refund_note": "退款說明", "contact": "聯絡方式"},
    "zh-CN": {"changed": "已变更", "cancelled": "已取消", "cancelled_at": "取消时间",
              "cancellation_fee": "取消费", "refund_note": "退款说明", "contact": "联系方式"},
    "ja": {"changed": "予約変更完了", "cancelled": "予約キャンセル完了", "cancelled_at": "キャンセル日時",
           "cancellation_fee": "キャンセル料", "refund_note": "返金について", "contact": "連絡先"},
    "ko": {"changed": "예약 변경 완료", "cancelled": "예약 취소 완료", "cancelled_at": "취소 일시",
           "cancellation_fee": "취소 수수료", "refund_note": "환불 안내", "contact": "연락처"},
    "en": {"changed": "Booking changed", "cancelled": "Booking cancelled", "cancelled_at": "Cancelled at",
           "cancellation_fee": "Cancellation fee", "refund_note": "Refund", "contact": "Contact"},
}


def _label(args, key):
    try:
        return _t(args, key)
    except KeyError:
        lang = getattr(args, "lang", None) or "en"
        return _LABEL_FALLBACK.get(lang, _LABEL_FALLBACK["en"]).get(key, _STATUS_FALLBACK.get(key, key))


def _check_translated(args, b):
    """Receipt values must be fully in the user's language.

    Proper nouns are exempt (restaurant name, address, phone, booking
    number, maps URL); every other visible field with kana residue means
    the agent forgot the batch translation -- fail loudly. Japanese UI is exempt.
    """
    if getattr(args, "lang", None) == "ja":
        return
    fields = ("name_gloss", "datetime", "old_datetime", "party_seat", "old_party_seat",
              "course", "total", "deposit", "cancellation", "cancellation_fee",
              "refund_note", "change_policy", "service_charge", "dining_duration")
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
    """V points earned for this booking, or None when unknown/ineligible."""
    if b.get("status") == "cancelled":
        return None
    if b.get("provider") not in (None, DEFAULT):
        return None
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
    return points(DEFAULT, party, m.group(0))["amount"]


def _booked_on(args, b, labels):
    """The platform that holds the booking, because a change or cancellation happens there."""
    if b.get("provider") == "official_site":
        return _t(args, "official_site")
    return (labels or {}).get(b.get("provider"))


def _diff_html(old_val, new_val):
    if old_val and new_val and str(old_val) != str(new_val):
        return (f'<span style="color:var(--c-muted);font-weight:500;'
                f'text-decoration:line-through;margin-right:6px">{_esc(old_val)}</span>'
                f'<span style="color:var(--c-muted);margin-right:6px">→</span>'
                f'<span>{_esc(new_val)}</span>')
    return _esc(new_val or old_val)


def render_success_card(args, b, labels=None):
    """Render booking receipt HTML for booked / requested / changed / cancelled states.

    `b` is the booking dict with localized values. For changed bookings,
    optional `old_datetime` and `old_party_seat` render inline strikethrough diffs.
    For cancelled bookings, optional `cancelled_at`, `cancellation_fee`, and
    `refund_note` are rendered cleanly above the original booking details.
    """
    _check_translated(args, b)
    status = b.get("status") if b.get("status") in _STATUS_STYLE else "booked"
    accent_border, status_color, status_key, title_style = _STATUS_STYLE[status]
    status_label = _label(args, status_key)

    row_base = (
        'display:flex;justify-content:space-between;align-items:flex-start;'
        'gap:16px;padding:9px 0;border-bottom:1px solid var(--c-line-soft);font-size:14px;'
        'line-height:1.55;box-sizing:border-box;width:100%'
    )

    def info_row(label, value_html, wrap="break-word"):
        if not value_html:
            return None
        value_html = value_html.replace("\n", "<br>")
        return (label, value_html, wrap)

    red = lambda x: f'<span style="color:var(--c-bad);font-weight:700">{_esc(x)}</span>'
    maps_url = b.get("maps_url") or ("https://maps.google.com/?q=" +
        urllib.parse.quote_plus(b.get("name") or ""))

    provider_name = _booked_on(args, b, labels)
    provider_html = ""
    if provider_name:
        logo = "" if b["provider"] == "official_site" else platform_logo_html(b["provider"], provider_name, size=18)
        provider_html = (f'<span style="display:inline-flex;align-items:center;gap:6px;'
                         f'justify-content:flex-end">{logo}<span>{_esc(provider_name)}</span></span>')

    guest_contact = " · ".join(
        str(x).strip() for x in (b.get("guest_phone"), b.get("guest_email")) if x and str(x).strip()
    )
    raw_rows = [
        info_row(_label(args, "cancelled_at"), _esc(b.get("cancelled_at")), wrap="keep-all")
        if status == "cancelled" else None,
        info_row(_label(args, "cancellation_fee"),
                 red(b["cancellation_fee"]) if b.get("cancellation_fee") else "")
        if status == "cancelled" else None,
        info_row(_label(args, "refund_note"), _esc(b.get("refund_note")))
        if status == "cancelled" else None,
        info_row(_t(args, "date_time"),
                 _diff_html(b.get("old_datetime"), b.get("datetime"))
                 if status == "changed" else _esc(b.get("datetime")),
                 wrap="keep-all"),
        info_row(_t(args, "party_seat"),
                 _diff_html(b.get("old_party_seat"), b.get("party_seat"))
                 if status == "changed" else _esc(b.get("party_seat"))),
        info_row(_t(args, "booked_on"), provider_html),
        info_row(_t(args, "booker"), _esc(b.get("booker_name"))),
        info_row(_label(args, "contact"), _esc(guest_contact)) if guest_contact else None,
        info_row(_t(args, "course"), _esc(b.get("course"))),
        info_row(_t(args, "total"), _esc(b.get("total"))),
        info_row(_t(args, "deposit"), _esc(b.get("deposit"))),
        info_row(_t(args, "v_points_earned"),
                 _esc(_t(args, "v_points_earned_value", points=v_points_earned(b)))
                 if v_points_earned(b) else ""),
        info_row(_t(args, "cancellation_policy"),
                 red(b["cancellation"]) if b.get("cancellation") and status != "cancelled" else _esc(b.get("cancellation")) if b.get("cancellation") else ""),
        info_row(_t(args, "change_policy"),
                 red(b["change_policy"]) if b.get("change_policy") and status != "cancelled" else ""),
        info_row(_t(args, "service_charge"),
                 red(b["service_charge"]) if b.get("service_charge") else ""),
        info_row(_t(args, "rules"),
                 "；".join(red(x) for x in ([b["house_rules"]] if isinstance(b.get("house_rules"), str) else (b.get("house_rules") or [])))),
        info_row(_t(args, "dining_time"), _esc(b.get("dining_duration"))),
        info_row(_t(args, "address"),
                 f'<a href="{_esc(maps_url)}" target="_blank" style="color:var(--c-ink);text-decoration:underline;text-underline-offset:3px">{_esc(b.get("address"))}</a>'
                 if b.get("address") else ""),
        info_row(_t(args, "phone"), _tel_html(b.get("phone")) or ""),
    ]
    valid_rows = [r for r in raw_rows if r]
    rows_html = ""
    for i, (label, value_html, wrap) in enumerate(valid_rows):
        st = row_base.replace("border-bottom:1px solid var(--c-line-soft);", "") if i == len(valid_rows) - 1 else row_base
        rows_html += (
            f'<div style="{st}"><span style="color:var(--c-muted);flex:0 0 84px;'
            f'overflow-wrap:anywhere;font-size:13px">{_esc(label)}</span>'
            f'<b style="flex:1 1 auto;min-width:0;text-align:right;'
            f'overflow-wrap:anywhere;word-break:{wrap}">{value_html}</b></div>'
        )

    notes_html = ""
    if b.get("notes"):
        items = "<br>".join("・" + re.sub(r"!!(.+?)!!",
            r'<span style="color:var(--c-bad);font-weight:700">\1</span>',
            re.sub(r"\*\*(.+?)\*\*",
            r'<span style="font-weight:800;background:linear-gradient(transparent 58%,var(--c-hl) 58%)">\1</span>',
            _esc(n))) for n in ([b["notes"]] if isinstance(b["notes"], str) else b["notes"]))
        notes_html = (f'<div style="background:var(--c-soft);border-left:2px solid {accent_border};'
                      f'padding:10px 12px;margin:12px -16px -14px;font-size:12px;'
                      f'color:var(--c-ink);line-height:1.7">'
                      f'<b style="color:var(--c-muted);letter-spacing:.04em">{_esc(_t(args, "notes"))}</b>'
                      f'<br>{items}</div>')

    gloss = " ・ ".join(x for x in [b.get("name_gloss"),
                     (f'★ {b["rating"]}' if b.get("rating") else None)] if x)
    badge = ""
    if b.get("booking_number"):
        badge = (f'<span style="margin-left:auto;font-size:13.5px;font-weight:800;'
                 f'letter-spacing:.06em;font-variant-numeric:tabular-nums;white-space:nowrap;'
                 f'color:#f6f4ef">{_esc(b["booking_number"])}</span>')

    map_button = ""
    if status != "cancelled":
        map_button = (
            f'<a href="{_esc(maps_url)}" target="_blank" rel="noopener" '
            f'style="display:flex;align-items:center;justify-content:center;gap:6px;'
            f'margin-top:12px;padding:11px 14px;border-radius:10px;'
            f'background:var(--c-btn-bg);color:var(--c-btn-fg);font-size:13.5px;'
            f'font-weight:750;text-decoration:none;box-sizing:border-box;width:100%">'
            f'{_esc(_t(args, "maps_open"))}</a>'
        )

    return render_template("receipt.html",
        card_css=CARD_CSS,
        accent_border=accent_border,
        booking_badge=badge,
        status_class=status if status != "booked" else "",
        status_label=_esc(status_label),
        title_style=title_style,
        venue_name=_esc(b.get('name')),
        venue_gloss=f'<div style="font-size:13px;margin-top:5px;color:#cfd6e2">{_esc(gloss)}</div>' if gloss else '',
        details=rows_html,
        map_button=map_button,
        notes=notes_html,
    )


def success_card(args, owner=None, labels=None):
    """Write booking-success-card.html from a booking JSON file."""
    with open(args.booking_json, encoding="utf-8") as f: b = json.load(f)
    b.setdefault("_booking_json_dir", os.path.dirname(os.path.abspath(args.booking_json)))
    b["provider"] = b.get("provider") or (owner(b.get("url")) if owner else None)
    html = render_success_card(args, b, labels)
    with open(args.out, "w", encoding="utf-8") as f: f.write(html)
    return {"success_html": args.out, "booking_number": b.get("booking_number")}
