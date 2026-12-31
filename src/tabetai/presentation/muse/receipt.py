"""Tabetai presentation receipt."""

import json
import os
import re
import urllib.parse

from tabetai.domain.platforms import DEFAULT, MAP_SOURCE, country_maps, facts
from tabetai.domain.booking_points import points
from tabetai.localization.i18n import _t
from tabetai.presentation.muse.assets import CARD_CSS, platform_logo_html, render_template
from tabetai.presentation.muse.common import COPY_SCRIPT, _beside, address_html, _esc, _tel_html, copy_button, icon, share_button, venue_title


# ---------- booking receipt card (fixed template; never hand-write it) ----------
# One shell for four states: booked (default), requested, changed and cancelled. The state sets the colour of
# the line under the head and of its dot. The card has no button that changes a booking: that is asked in chat.

_KANA = re.compile(r"[\u3040-\u30fa\u30fc-\u30ff\u31f0-\u31ff]")  # ・ exempt
_JP_WORDS = re.compile(r"混雜|混雑|時間制|小時制|予約|キャンセル|コース|席のみ|名様|食べ頃|\d+\s*品")

_STATES = ("booked", "requested", "changed", "cancelled")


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


_DIRECT_LABELS = {
    "zenchef": "Zenchef",
    "covermanager": "CoverManager",
    "dish": "DISH",
    "resdiary": "ResDiary",
    "resty": "Resty",
    "toreta": "Toreta",
}


def _booked_on(args, b, labels):
    """The platform that holds the booking, because a change or cancellation happens there."""
    if b.get("provider") == "official_site":
        return _t(args, "official_site")
    provider = b.get("provider")
    return (labels or {}).get(provider) or _DIRECT_LABELS.get(provider)


def _money_icon(text):
    """A yen sign beside euros would name the wrong money."""
    return "yen" if re.search(r"(?<!CN)[¥￥]|円|日圓|JPY", str(text or "")) else "bill"


def _row(args, mark, key, value, kind="", *, wrap="break-word"):
    """One line of the card, or None without a value. Layout is inline, because the widget can override classes."""
    if not value:
        return None
    return (
        '<div style="display:flex;align-items:flex-start;gap:12px;padding:6px 0;width:100%;box-sizing:border-box">'
        f'<span class="rlbl" style="display:flex;align-items:flex-start;gap:6px;flex:0 0 84px;overflow-wrap:anywhere">{icon(mark, 14)}'
        f'<span>{_esc(_t(args, key))}</span></span>'
        f'<b class="rval {kind}" style="flex:1 1 auto;min-width:0;text-align:left;line-height:1.45;overflow-wrap:anywhere;word-break:{wrap}">'
        + value.replace("\n", "<br>") + "</b></div>"
    )


def _changed(old, new, between):
    """The new value, after the old one when it differs."""
    if old and new and str(old) != str(new):
        return f'<span class="r-old">{_esc(old)}</span>{between}{_esc(new)}'
    return _esc(new or old) if new or old else ""


def _emphasis(text):
    marked = re.sub(r"!!(.+?)!!", r"<b>\1</b>", _esc(text))
    return re.sub(r"\*\*(.+?)\*\*", r'<b class="gold">\1</b>', marked)


def _listed(value):
    return [value] if isinstance(value, str) else list(value or ())


def _maps(args, b, maps_url):
    """Map links: the two that work everywhere, then the ones people use in the country of the place."""
    query = urllib.parse.quote(" ".join(filter(None, (b.get("name"), b.get("address")))))
    links = [(facts(MAP_SOURCE).rating, maps_url), ("Apple", f"https://maps.apple.com/?q={query}")]
    links += [(name, address.format(q=query)) for name, address in country_maps(b.get("market"), b.get("phone"))]
    return '<div class="map-dock">' + "".join(
        f'<a href="{_esc(url)}" target="_blank" rel="noopener">{icon("pin", 14)}<span>{_esc(_t(args, "map_app", name=name))}</span></a>'
        for name, url in links) + "</div>"


def _head(args, b, state):
    name, number = b.get("name") or "", b.get("booking_number")
    main, other = venue_title(args, name, b.get("venue_alias"))
    name = main
    gloss = [b.get("name_gloss") or other, f'★ {b["rating"]}' if b.get("rating") else None]
    if state == "cancelled" and b.get("cancelled_at"):
        gloss.append(f'{_t(args, "cancelled_at")} {b["cancelled_at"]}')
    gloss = " · ".join(filter(None, gloss))
    photo = ""
    if b.get("photo_url"):
        photo = (f'<div role="img" style="position:absolute;inset:0;background-image:url(\'{_esc(b["photo_url"])}\');'
                 'background-size:cover;background-position:center"></div><div class="rcpt-shade"></div>')
    share = ""
    if state != "cancelled":  # the booking number stays with the guest
        visit = " · ".join(str(b[key]) for key in ("datetime", "party_seat", "address") if b.get(key))
        share = share_button(args, name, f"{name} · {visit}", b.get("maps_url") or "")
    numbered = (f'<span class="rcpt-num-wrap"><span class="rcpt-num-lbl">{_esc(_t(args, "booking_number"))}</span>'
                f'<span class="rcpt-num">{_esc(number)}</span>{copy_button(args, number, _t(args, "booking_number"))}</span>') if number else ""
    return (
        f'<div class="rcpt-head {state}">{photo}<div class="rcpt-in">'
        f'<div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px"><div style="min-width:0">'
        f'<h2 class="rcpt-name">{_esc(name)}</h2>' + (f'<div class="rcpt-gloss">{_esc(gloss)}</div>' if gloss else "")
        + f'</div>{share}</div><div class="rcpt-divider"></div><div class="rcpt-num-row">'
        f'<span class="rcpt-status {state}"><span class="pdot"></span>{_esc(_t(args, state))}</span>{numbered}</div></div></div>'
    )


def render_success_card(args, b, labels=None):
    """Render booking receipt HTML for booked / requested / changed / cancelled states.

    `b` is the booking dict with localized values. For changed bookings,
    optional `old_datetime` and `old_party_seat` show before the new value.
    For cancelled bookings, optional `cancelled_at`, `cancellation_fee`, and
    `refund_note` are shown above the original booking details.
    Optional `photo_url` is a photo of the place behind the head.
    """
    _check_translated(args, b)
    state = b.get("status") if b.get("status") in _STATES else "booked"
    cancelled = state == "cancelled"
    maps_url = b.get("maps_url") or ("https://maps.google.com/?q=" + urllib.parse.quote_plus(
        " ".join(filter(None, (b.get("name"), b.get("address"))))))

    platform = _booked_on(args, b, labels)
    if platform:
        logo = "" if b["provider"] == "official_site" else platform_logo_html(b["provider"], platform, size=18)
        platform = f'<span style="display:inline-flex;align-items:center;gap:6px">{logo}<span>{_esc(platform)}</span></span>'
    contact = " · ".join(str(x).strip() for x in (b.get("guest_phone"), b.get("guest_email")) if x and str(x).strip())
    earned = v_points_earned(b)
    old = b if state == "changed" else {}
    fee = b.get("cancellation_fee") if cancelled else None
    address, phone = b.get("address"), b.get("phone")
    text = lambda key: _esc(b[key]) if b.get(key) else ""

    groups = [
        [
            _row(args, _money_icon(fee), "cancellation_fee", _esc(fee) if fee else "", "warn" if re.search(r"[1-9]", str(fee)) else "good"),
            _row(args, "info", "refund_note", text("refund_note") if cancelled else ""),
        ],
        [
            _row(args, "calendar", "was_booked" if cancelled else "date_time", _changed(old.get("old_datetime"), b.get("datetime"), "<br>"),
                 "dim" if cancelled else "b", wrap="keep-all"),
            _row(args, "users", "party_seat", _changed(old.get("old_party_seat"), b.get("party_seat"), " → "),
                 "dim" if cancelled else "key"),
            _row(args, "out", "booked_on", platform),
            _row(args, "user", "booker", text("booker_name")),
            _row(args, "phone", "contact", _esc(contact) if contact else ""),
        ],
        [
            _row(args, "utensils", "course", text("course")),
            _row(args, _money_icon(b.get("total")), "total", text("total"), "key"),
            _row(args, "card", "deposit", text("deposit")),
            _row(args, "gift", "v_points_earned", _esc(_t(args, "v_points_earned_value", points=earned)) if earned else "", "good"),
        ],
        [
            _row(args, "shield", "cancellation_policy", text("cancellation"), "" if cancelled else "warn"),
            _row(args, "calendar", "change_policy", "" if cancelled else text("change_policy"), "warn"),
            _row(args, "info", "service_charge", text("service_charge")),
            _row(args, "alert", "rules", "；".join(_esc(x) for x in _listed(b.get("house_rules"))), "warn"),
            _row(args, "clock", "dining_time", text("dining_duration")),
        ],
        [
            _row(args, "pin", "address", address_html(args, address, maps_url, display=b.get("address_display"))),
            _row(args, "phone", "phone", _beside(_tel_html(phone), copy_button(args, phone, _t(args, "phone"))) if phone else ""),
        ],
    ]
    details = '<div class="rdash"></div>'.join("".join(filter(None, rows)) for rows in groups if any(rows))
    notes = ""
    if b.get("notes"):
        title = {"changed": "notes_changed", "cancelled": "notes_cancelled"}.get(state, "notes")
        items = "".join(f"<li>{_emphasis(note)}</li>" for note in _listed(b["notes"]))
        notes = f'<div class="r-notes"><div class="r-notes-h">{icon("info")}{_esc(_t(args, title))}</div><ul>{items}</ul></div>'
    return render_template("receipt.html", card_css=CARD_CSS, head=_head(args, b, state), details=details,
                           maps="" if cancelled else _maps(args, b, maps_url), notes=notes, copy_script=COPY_SCRIPT)


def _from_summary(b, path):
    """Fill what the booking leaves out from the recommendation of the same page: photo, rating, address and phone."""
    with open(path, encoding="utf-8") as f: summary = json.load(f)
    rows = (summary.get("restaurants") or []) + (summary.get("more_restaurants") or [])
    row = next((r for r in rows if b.get("url") and r.get("url") == b["url"]), None)
    if not row:
        return
    place = row.get("place") or {}
    for key, value in (("photo_url", row.get("hero_photo_url")), ("rating", row.get("rating")), ("market", row.get("market")),
                       ("address", row.get("address") or place.get("address")), ("phone", place.get("telephone") or place.get("phone"))):
        if value and not b.get(key):
            b[key] = value
    if b.get("address") == row.get("address") and row.get("address_display"):
        b["address_display"] = row["address_display"]


def success_card(args, owner=None, labels=None):
    """Write booking-success-card.html from a booking JSON file."""
    with open(args.booking_json, encoding="utf-8") as f: b = json.load(f)
    b.setdefault("_booking_json_dir", os.path.dirname(os.path.abspath(args.booking_json)))
    b["provider"] = b.get("provider") or (owner(b.get("url")) if owner else None)
    if getattr(args, "summary", None):
        _from_summary(b, args.summary)
    html = render_success_card(args, b, labels)
    with open(args.out, "w", encoding="utf-8") as f: f.write(html)
    return {"success_html": args.out, "booking_number": b.get("booking_number")}
