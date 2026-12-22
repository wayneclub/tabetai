"""Tabetai presentation receipt."""

import base64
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
# rules in red bold, black Maps button, Apple/Google equal-width (Outlook removed),
# notes box. Zero JS. No in-card Cancel/Change buttons (they do not reliably
# trigger); the chat reply buttons under the card are the only triggers.
# All styles inline
# so widget-environment CSS overrides cannot break the layout.

def _apple_ics_text(cal):
    """Resolve the Apple .ics text from calendar fields, or None.

    Apple has no add-event URL, and every in-card JS download is
    dead in the widget: the iOS share sheet has no Calendar option,
    a data: URI href is blocked by the widget iframe, and a JS Blob
    download is blocked too (all real-device verified). The in-card Apple path
    that works is a plain https link to a hosted .ics (apple_url,
    target=_blank) -- real-device verified; scheme links
    (webcal://, ms-outlook://) are blocked by the Muse app's link
    handling (chat links too; a webcal button worked on 2026-12-20
    but no longer does), so never render scheme buttons; this .ics
    text is the file attached under the card, which iOS opens the
    same way, and that attachment is always kept as backup.
    A legacy data: URI supplied by the agent is decoded back to text.
    """
    if cal.get("apple_ics"):
        return cal["apple_ics"]
    if cal.get("apple_ics_path"):
        path = cal["apple_ics_path"]
        if not os.path.isabs(path) and cal.get("_booking_json_dir"):
            path = os.path.join(cal["_booking_json_dir"], path)
        with open(path, encoding="utf-8") as f:
            return f.read()
    apple = cal.get("apple") or ""
    if apple.startswith("data:"):
        payload = apple.split(",", 1)[1] if "," in apple else ""
        if ";base64" in apple.split(",", 1)[0]:
            return base64.b64decode(payload).decode("utf-8")
        return urllib.parse.unquote(payload)
    return None


def _calendar_links(b):
    """Return {apple_ics|apple_url,google}, both or raise.

    Apple button is a plain https link to a hosted .ics
    (apple_url, top-level or calendar.apple_url, target=_blank;
    calendar_feed_url likewise as https): real-device verified
    to open the add-to-calendar flow. Scheme links (webcal://,
    ms-outlook://) are blocked by the Muse app (chat links too;
    webcal worked 2026-12-20, no longer does) -- only https opens.
    The hosted link expires (~48h for Muse file storage), so tell
    the user; the .ics attachment backup always stays.
    In-card JS downloads are all dead in the widget (share sheet has
    no Calendar option, data: URI and Blob downloads blocked --
    real-device verified), so without apple_url the Apple button
    renders as an honest muted state pointing at the .ics file
    attachment under the card, never a dead Blob/data/share button;
    the attachment is always kept as backup. Google is the plain
    https official add link (target=_blank, real-device verified
    working). Outlook button REMOVED (real-device tested
    2026-12-21, do not retest): https outlook links do not open
    the app even in Safari (no universal link), ms-outlook://
    scheme links (direct anchor and JS) are blocked by the Muse
    app, and a hosted redirect-page button did nothing. If the
    user needs Outlook, offer the outlook.live.com web compose
    link in chat, never on the card. A partial calendar still
    fails loudly: Apple data (for the attachment) plus Google
    must both be present.
    The sole exception is calendar_added (a calendar connector already
    created the event), which renders no buttons.
    """
    if b.get("calendar_added"):
        return None
    ev = b.get("calendar_event") or {}
    if ev:
        missing = [k for k in ("title", "start_utc", "end_utc") if not ev.get(k)]
        if missing:
            raise ValueError("calendar_event missing: " + ", ".join(missing))
        title, start, end = ev["title"], ev["start_utc"], ev["end_utc"]
        desc, loc = ev.get("description") or "", ev.get("location") or ""
        uid = ev.get("uid") or (f"{b.get('booking_number')}@tabetai" if b.get("booking_number") else "booking@tabetai")
        esc = lambda x: (str(x).replace("\\", "\\\\").replace(";", "\\;")
                         .replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\n"))
        ics = "\r\n".join([
            "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//tabetai//booking//EN",
            "BEGIN:VEVENT", f"UID:{esc(uid)}", f"DTSTAMP:{start}", f"DTSTART:{start}", f"DTEND:{end}",
            f"SUMMARY:{esc(title)}", f"LOCATION:{esc(loc)}",
            f"DESCRIPTION:{esc(desc)}",
            "BEGIN:VALARM", "TRIGGER:-P1D", "ACTION:DISPLAY",
            f"DESCRIPTION:{esc(title)}", "END:VALARM",
            "BEGIN:VALARM", "TRIGGER:-PT2H", "ACTION:DISPLAY",
            f"DESCRIPTION:{esc(title)}", "END:VALARM",
            "END:VEVENT", "END:VCALENDAR", ""])
        q = urllib.parse.quote
        iso = lambda x: (f"{x[:4]}-{x[4:6]}-{x[6:8]}T{x[9:11]}:{x[11:13]}:{x[13:15]}Z"
                         if re.fullmatch(r"\d{8}T\d{6}Z", x or "") else x)
        feed_url = b.get("calendar_feed_url") or ""
        apple_url = b.get("apple_url") or (b.get("calendar") or {}).get("apple_url") or ""
        return {
            "apple_ics": ics,
            # Apple button: plain https hosted .ics link
            # (target=_blank), real-device verified. Scheme links
            # (webcal://) are blocked by the Muse app -- never
            # convert to webcal. feed_url likewise stays https.
            "apple_url": (feed_url if feed_url.startswith("https://")
                          else apple_url if apple_url.startswith("https://")
                          else None),
            # Google: plain https official add link (verified working
            # on device; needs the user signed in to that account in
            # the opening browser, else Google redirects to sign-in).
            "google": ("https://calendar.google.com/calendar/render"
                       f"?action=TEMPLATE&text={q(title)}"
                       f"&dates={start}%2F{end}"
                       "&stz=Asia%2FTokyo&etz=Asia%2FTokyo"
                       f"&details={q(desc)}&location={q(loc)}"),
            # Outlook removed (tested 2026-12-21, see docstring).
        }
    cal = dict(b.get("calendar") or {})
    cal["_booking_json_dir"] = b.get("_booking_json_dir")
    # Subscription feed is optional advanced only (user decision: the
    # .ics file attachment is the default -- tap it and the add sheet
    # pops up). Only when the user has explicitly set up their own
    # stable private feed URL does Apple link to that feed (https);
    # never ask where to host a feed by default, and real bookings
    # never go in a public repo. Scheme links are blocked by the
    # Muse app, so Apple stays https (never webcal://).
    feed_url = b.get("calendar_feed_url") or cal.get("feed_url") or ""
    if feed_url.startswith("https://"):
        cal["apple"] = feed_url
    apple_ics = _apple_ics_text(cal)
    _au = cal.get("apple_url") or b.get("apple_url") or cal.get("apple") or ""
    apple_url = _au if _au.startswith("https://") else None
    missing = ([] if apple_ics else ["apple_ics"]) + \
        [k for k in ("google",) if not str(cal.get(k) or "").startswith("https://")]
    if missing:
        raise ValueError(
            "success card calendar must include Apple and Google; "
            "missing: " + ", ".join(missing)
            + " (supply calendar_event, or calendar.apple_ics_path/"
              "apple_ics + google, or calendar_added=true)")
    return {"apple_ics": apple_ics, "apple_url": apple_url,
            "google": cal["google"]}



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
    phone, maps_url, notes (list; !!text!! = red bold), and calendar:
    either calendar_event {title,start_utc,end_utc,description,location,uid}
    (generator builds the Apple .ics + Google link), or
    calendar {apple_ics_path|apple_ics,google} with BOTH
    present, or calendar_added=true (connector already added). Default
    calendar handling is Apple + Google buttons (Outlook removed 2026-12-21) on the card. Apple is a
    plain https hosted .ics link (apple_url; calendar_feed_url
    likewise), target=_blank -- real-device verified; scheme
    links (webcal://, ms-outlook://) are blocked by the Muse app
    (webcal worked 2026-12-20, no longer does); hosted link
    expires ~48h, tell the user -- in-card JS downloads are dead in the widget
    (share sheet / data-URI / Blob all blocked, real-device
    verified), so without apple_url Apple renders muted, pointing
    at the .ics attachment under the card, which is always kept as
    backup. Google is the plain https official add link,
    target=_blank.
    Missing calendar data fails loudly."""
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
    cal = _calendar_links(b)
    cal_html = ""
    if cal:
        btn = ('flex:1;text-align:center;border:1px solid var(--c-line);border-radius:12px;'
               'padding:11px 0;font-size:14px;color:var(--c-ink);text-decoration:none;'
               'background:transparent;font-family:inherit;cursor:pointer;'
               'box-sizing:border-box')
        # Both buttons, equal width, all plain https links
        # target=_blank (scheme links webcal:// / ms-outlook:// are
        # blocked by the Muse app, real-device verified). Apple:
        # https hosted .ics; no apple_url -> honest muted state
        # pointing at the attachment below (JS share/data/Blob
        # downloads are all dead in the widget -- never render).
        if cal.get("apple_url"):
            apple_btn = (f'<a href="{_esc(cal["apple_url"])}" '
                         f'target="_blank" rel="noopener" '
                         f'style="{btn}">Apple</a>')
        else:
            apple_btn = (f'<span style="{btn};opacity:.55" '
                         f'title="Apple: use the .ics attachment below">'
                         f'Apple \u2193</span>')
        def cal_link(key, label):
            extra = (' target="_blank" rel="noopener"'
                     if cal[key].startswith(("https://", "http://")) else "")
            return f'<a href="{_esc(cal[key])}"{extra} style="{btn}">{label}</a>'
        links = apple_btn + cal_link("google", "Google")
        # Label + buttons only: no explanatory text under the
        # buttons (no Microsoft 365 twin link, no subscription /
        # attachment / sign-in hints on the card; real-device
        # feedback). Those explanations belong in the chat message.
        cal_html = (f'<div style="font-size:12px;color:var(--c-muted);margin:16px 0 8px">{_t(args, "add_calendar")}</div>'
                    f'<div style="display:flex;gap:8px">{links}</div>'
                    )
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
    out = {"success_html": args.out, "booking_number": b.get("booking_number")}
    cal = _calendar_links(b)
    if cal and cal.get("apple_ics"):
        ics_path = os.path.splitext(args.out)[0] + ".ics"
        with open(ics_path, "w", encoding="utf-8", newline="") as f: f.write(cal["apple_ics"])
        out["apple_ics"] = ics_path
    return out
