"""Plain-HTTP booking pre-checks against Tabelog's official booking flow.

Verified 2026-12-22 against the live inbound (tw/en) flow:

- Availability is a public JSON API (no login, no CSRF):
  ``/{locale}/booking/calendar/initial_vacancy``,
  ``find_vacancy_date_with_status``, ``find_vacancy_member_by_date`` and
  ``find_vacancy`` (params: rst_id, svd=YYYYMMDD, svps, plan_id,
  seat_only=true). ``find_vacancy`` returns bookable times, each with the
  exact booking-form URL for that slot.
- The booking form itself is server-rendered HTML:
  ``/{locale}/booking/form_course/new?member=&plan=none&rcd=&visit_date=
  &visit_time=`` lists seat-only + courses with plan ids and the free-
  cancellation deadline, unauthenticated. Choosing one leads to
  ``form_mail_auth_entries/new`` (email verification-code login/signup
  forms, Rails ``authenticity_token`` CSRF) for the inbound flow, or to
  SSO (POST account.tabelog.com/auth/<provider>/begin, OmniAuth) for a
  Tabelog account.
- Submission is NOT done here. After auth the flow requires a payment
  card (inbound bookings charge the ¥440/person system fee; card entry
  and 3D Secure are the user's, on official pages), and the Japanese
  site drops plain-HTTP clients entirely (connection closed; Cloudflare
  ``__cf_bm`` bot management is present on tabelog.com). A session
  cookie from the user's own browser is not exportable to this CLI; an
  explicitly provided cookie (same handling as points.py) only lets the
  pre-check report whether that session is still logged in.

So: everything up to the final confirmation is plain HTTP and fast;
the form is filled in and submitted in Muse's browser after the final confirmation; login and card/3D stay with the user, opened
directly at the prefilled form URL instead of clicking through modals.
"""
import html
import json
import re
import urllib.parse
from argparse import Namespace
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from tabetai.domain.signals.offers import _online_booking, walk_in_only
from tabetai.domain.values import large_party_feedback  # re-exported
from tabetai.ports.catalog import SUPPORTED_LOCALES as LOCALES
from tabetai.providers.accounts.points import _cookie_header
from tabetai.providers.transport.cooldown import optional, refusal

BASE = "https://tabelog.com"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
MAX_BYTES = 4 * 1024 * 1024


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _get(url, cookie=None, accept="text/html"):
    """GET an official tabelog.com URL; returns (status, location, text)."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname != "tabelog.com":
        raise ValueError("Only official HTTPS Tabelog URLs are supported.")
    headers = {"User-Agent": UA, "Accept": accept, "Accept-Language": "ja"}
    if cookie:
        headers["Cookie"] = cookie
    opener = build_opener(_NoRedirect())
    try:
        with opener.open(Request(url, headers=headers), timeout=25) as res:
            return res.status, None, res.read(MAX_BYTES).decode("utf-8", "ignore")
    except HTTPError as exc:
        exc.close()
        if exc.code in (301, 302, 303, 307, 308):
            return exc.code, exc.headers.get("Location"), ""
        raise


def _calendar(locale, action, params):
    query = urllib.parse.urlencode({k: v for k, v in params.items()
                                    if v is not None})
    status, _, text = _get(f"{BASE}/{locale}/booking/calendar/{action}?{query}",
                           accept="application/json")
    if status != 200:
        raise OSError(f"Tabelog vacancy API returned {status}")
    return json.loads(text)


def vacancy_slots(rst_id, date, people, locale="tw", plan_id=None,
                  seat_only=True):
    """Bookable times for one date/party size, each with its form URL."""
    params = {"rst_id": rst_id, "svd": date.replace("-", ""),
              "svps": people, "plan_id": plan_id}
    if seat_only and not plan_id:
        params["seat_only"] = "true"
    data = _calendar(locale, "find_vacancy", params)
    selection = data.get("selection") or {}
    rows = selection.values() if isinstance(selection, dict) else selection
    slots = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("time"):
            continue
        url = row.get("url") or ""
        slots.append({"time": row["time"],
                      "form_url": urllib.parse.urljoin(BASE, url) if url else None})
    return sorted(slots, key=lambda s: s["time"])


def vacancy_dates(rst_id, locale="tw", plan_id=None, seat_only=True):
    """Per-date status for the window: 0 full, 1 and 2 bookable, 3 closed that day, 4 past the deadline."""
    params = {"rst_id": rst_id, "plan_id": plan_id}
    if seat_only and not plan_id:
        params["seat_only"] = "true"
    data = _calendar(locale, "find_vacancy_date_with_status", params)
    out = []
    for row in data.get("list") or []:
        out.append({"date": f"{row['year']:04d}-{row['month']:02d}-{row['day']:02d}",
                    "available": row.get("available") in (1, 2),
                    "status": row.get("available")})
    return out


_FREE_TEXT = re.compile(r'<[^>]+class="[^"]*cancel-free__(title|text)\b[^"]*"[^>]*>(.*?)</', re.S)
_SAME_DAY = re.compile(r"即使當天|即使当天|same[- ]day|당일에도|ในวันเดียวกัน", re.I)
_SEAT_LABEL = re.compile(r"座位|seat|좌석|ที่นั่ง", re.I)
_MONTHS = {name: n % 12 + 1 for n, name in enumerate((
    "january february march april may june july august september october november december "
    "มกราคม กุมภาพันธ์ มีนาคม เมษายน พฤษภาคม มิถุนายน กรกฎาคม สิงหาคม กันยายน ตุลาคม พฤศจิกายน ธันวาคม").split())}


def _deadline(text):
    """`2027-01-12 05:59 JST` from the way each language of the site writes it, or None."""
    clock = re.search(r"(\d{1,2}):(\d{2})", text)
    found = re.search(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", text)
    if found:
        year, month, day = map(int, found.groups())
    else:
        named = re.search(r"([^\W\d]+) (\d{1,2}), (\d{4})", text)
        thai = re.search(r"(\d{1,2}) (\S+) (\d{4})", text)
        name, day, year = named.groups() if named else (thai[2], thai[1], thai[3]) if thai else ("", 0, 0)
        month, day, year = _MONTHS.get(name.lower()), int(day), int(year)
    if not clock or not month:
        return None
    hour = int(clock[1])
    if re.search(r"下午|오후|\bPM\b", text) and hour < 12:
        hour += 12
    elif re.search(r"上午|오전|\bAM\b", text) and hour == 12:
        hour = 0
    return f"{year:04d}-{month:02d}-{day:02d} {hour:02d}:{clock[2]} JST"


def free_cancellation(page, plans):
    """Until when seats alone and courses can be cancelled for free. They often differ.

    None when the form says nothing: the time may have passed, or the shop left it out."""
    found = {}
    for part, text in _FREE_TEXT.findall(page):
        text = html.unescape(re.sub(r"<[^>]+>", " ", text)).strip()
        until = "no_fee_even_same_day" if _SAME_DAY.search(text) else _deadline(text)
        if not until:
            continue
        if part == "text":
            found["seat_only" if _SEAT_LABEL.search(text.partition(":")[0]) else "course"] = until
        else:  # one time for everything on this form
            found.update({"seat_only" if plan["seat_only"] else "course": until for plan in plans})
    return found or None


def parse_form_course(page, course=False):
    """Course choices + free-cancellation deadlines from form_course/new. `course`: one is being booked."""
    plans = []
    for m in re.finditer(r'form_mail_auth_entries/new\?([^"\']+)', page):
        q = dict(urllib.parse.parse_qsl(html.unescape(m.group(1))))
        plan_id = q.get("plan_id")
        if plan_id and plan_id not in {p["plan_id"] for p in plans}:
            plans.append({"plan_id": plan_id,
                          "seat_only": plan_id == "SEAT_ONLY"})
    free = free_cancellation(page, plans)
    seat_only = any(p["seat_only"] for p in plans)
    return {"plans": plans, "free_cancellation": free,
            "free_cancellation_deadline": (free or {}).get("course" if course or not seat_only else "seat_only"),
            "seat_only_offered": seat_only}


def form_precheck(form_url, cookie=None, course=False):
    """GET the slot's form page; report plans/deadline/auth state.

    Never submits anything. With the user's own session cookie it also
    reports whether the next step still asks for email auth.
    """
    status, location, page = _get(form_url, cookie=cookie)
    if status in (301, 302, 303, 307, 308):
        return {"form_status": status, "redirect": location,
                "login_required": bool(location and "/account/login" in location)}
    result = parse_form_course(page, course)
    result["form_status"] = status
    # The auth step: mail-auth forms mean no usable logged-in session.
    auth_url = None
    m = re.search(r'href="([^"]*form_mail_auth_entries/new[^"]*)"', page)
    if m:
        auth_url = urllib.parse.urljoin(BASE, html.unescape(m.group(1)))
    result["auth_url"] = auth_url
    result["login_required"] = auth_url is not None
    return result



def booking_check(args):
    """CLI entry: `booking-check --url/--id --date [--time] --people`."""
    from tabetai.providers.adapters import tabelog
    rst_id = getattr(args, "id", None) or tabelog.rst_id(getattr(args, "url", "") or "")
    if not rst_id:
        raise ValueError("booking-check needs --url or --id")
    locale = getattr(args, "locale", "tw")
    if locale not in LOCALES:
        locale = "tw"
    people = getattr(args, "people", 2) or 2
    plan_id = getattr(args, "plan_id", None)

    def unknown(state, reason):
        return {
            "rst_id": rst_id,
            "date": args.date,
            "people": people,
            "time": getattr(args, "time", None),
            "plan_id": plan_id,
            "slots": [],
            "slot_available": None,
            "availability_status": state,
            "reason": reason,
            "form_url": None,
        }

    def not_online(venue):
        """Why this place has no online seats at all, or None when it may simply be full."""
        if walk_in_only(venue):
            return unknown("unsupported", "walk_in_only")
        if _online_booking(venue) is False:
            return unknown("unsupported", "reservation_policy_excludes_booking")
        # Its page takes bookings but offers none here, and its calendar is empty: by phone.
        entry = venue.get("online_booking", True)
        return unknown("unsupported", "online_booking_closed") if entry is None and venue.get("reservation_policy") else None

    venue = getattr(args, "venue", None)  # the page, when the caller has read it
    if venue and not plan_id and _online_booking(venue) is False:
        return not_online(venue)

    def empty_calendar():
        """An empty calendar also belongs to places without online booking. Their own page tells them apart."""
        url = getattr(args, "url", None)
        page = venue
        if not page and url and not plan_id:
            page = optional(lambda: tabelog.detail(Namespace(url=url, locale=locale)), None)[0]
        return not_online(page) if page and not plan_id else None

    try:
        slots = vacancy_slots(rst_id, args.date, people, locale, plan_id)
    except HTTPError as error:
        if error.code != 400:
            raise
        return empty_calendar() or unknown("failed", "calendar_http_400")
    wanted = getattr(args, "time", None)

    def at(rows):
        return next((s for s in rows if s["time"] == wanted), None) if wanted else None

    slot, course_required = at(slots), False
    if not plan_id and not (slot if wanted else slots):
        # Seats without a course come first. No such seat does not mean full: many places sell courses only.
        try:
            with_course = vacancy_slots(rst_id, args.date, people, locale, seat_only=False)
        except HTTPError as error:
            if error.code != 400:
                raise
            return unknown("failed", "calendar_http_400")
        if at(with_course) if wanted else with_course:
            slots, slot, course_required = with_course, at(with_course), True
    result = {
        "rst_id": rst_id, "date": args.date, "time": wanted,
        "people": people, "plan_id": plan_id,
        "slots": slots,
        "slot_available": bool(slot) if wanted else None,
        **({"course_required": True} if course_required else {}),
        "form_url": (slot or {}).get("form_url"),
        "note": ("Plain-HTTP pre-check only: nothing was booked. Auth "
                 "(SSO/email code), card/3D Secure and the final submit "
                 "happen in the browser at form_url, after the one final confirmation. The user does only login and card."),
    }
    feedback = large_party_feedback(people, slots)
    if feedback:
        result["large_party"] = feedback
    if slot and slot.get("form_url"):
        cookie = _cookie_header(
            getattr(args, "cookie_file", None), cookie_stdin=getattr(args, "cookie_stdin", False)
        )
        try:
            form = form_precheck(slot["form_url"], cookie or None,
                                 course=course_required or bool(plan_id and plan_id != "SEAT_ONLY"))
        except (OSError, ValueError):  # the last request, so even a refusal cannot undo the seat already read
            form = {}
            result["read_failed"] = ["form"]
        result["form"] = {**form, "guest_booking_supported": True}  # on the Japanese site
    elif wanted or not slots:
        try:
            days = vacancy_dates(rst_id, locale, plan_id)
            open_days = [d for d in days if d["available"]]
            if not slots and days and args.date > max(d["date"] for d in days):
                # A shop that sells courses only has no open day in the calendar of seats.
                open_days = open_days if plan_id else open_days or [
                    d for d in vacancy_dates(rst_id, locale, seat_only=False) if d["available"]]
                if open_days:
                    state = optional(lambda: tabelog.after_calendar(rst_id, args.date, locale), None)[0]
                    if state != "sold_out":
                        return {**result, "slot_available": None, "availability_status": state or "not_checked",
                                "nearby_dates": open_days[-7:]}
            if wanted:
                result["nearby_dates"] = open_days[:7]
        except (OSError, ValueError) as error:
            if refusal(error)[0]:
                raise
            result["read_failed"] = ["nearby_dates"]
    if not slots and not result.get("nearby_dates"):
        return empty_calendar() or result
    if getattr(args, "calendar", False):  # one more request, only for a card that draws the week
        states, _ = optional(lambda: tabelog.calendar_states(rst_id, locale), {})
        if states:
            result["day_states"] = states
    return result
