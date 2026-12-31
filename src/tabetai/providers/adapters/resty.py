"""EBICA booking pages and their Resty (EPARK) twins, which restaurants link from their own sites.

Read-only. The page's confirm button already sends the guest's details, so nothing here goes near it."""

import json
import re
from contextlib import contextmanager
from urllib.parse import urlencode

from tabetai.domain.values import clean_html, utc_now_iso
from tabetai.domain.venue import proven_by_contact
from tabetai.providers.transport.cooldown import Cooldown, refusal
from tabetai.providers.transport.errors import status_error
from tabetai.providers.transport.plain import fetch as plain_fetch

# (system, kind of page, site, shop). Old resebook.jp links redirect to resty.jp and keep both numbers.
LINK = re.compile(r"//(?:booking|reserve)\.(resty|resebook|ebica)\.jp(?::\d+)?/"
                  r"[^\"'\s<>]*?(?<![a-z_])(search|vacant|plan_search)/(\w+)/(\d+)")
PAGE = "https://booking.{}.jp/webrsv/{}/{}/{}"
SEATS = "https://ebicaapi-for-booking.ebica.jp/booking/v2_1/stocks?"


@contextmanager
def _limits():
    """Stop after a refusal, also in the next command."""
    pause = Cooldown("resty")
    if pause.remaining() or pause.refused():
        raise status_error("", 429 if pause.remaining() else 403, "Waiting after a recent refusal")
    try:
        yield
    except Exception as error:
        status, asked = refusal(error)
        if status == 429:
            pause.start(asked)
        elif status:
            pause.refuse()
        raise


def form_url(ref, day=None, time=None, people=None):
    """The booking page with the visit in its link. Only a `search` page fills in the date and time.

    None has a working value for the number of children."""
    host, kind, site, number = ref
    page = PAGE.format("ebica" if host == "ebica" else "resty", kind, site, number)
    query = {k: v for k, v in (("date", day), ("time", time), ("adults", people)) if v}
    return page + ("?" + urlencode(query) if query else "")


def _records(page):
    """The objects in the page's data, one level deep. Every value is a position in one flat list."""
    found = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    data = json.loads(found[1]) if found else []
    for item in data:
        if isinstance(item, dict):
            yield {k: data[v] for k, v in item.items() if type(v) is int and 0 <= v < len(data)}


def _text(html):
    lines = (clean_html(line) for line in re.split(r"<br\s*/?>|\n", html or ""))
    return "\n".join(line for line in lines if line)[:1500]


def shop(ref, fetch=plain_fetch):
    """What the booking page says about its restaurant and whom it accepts."""
    with _limits():
        records = list(_records(fetch(form_url(ref))))

    def having(*keys):
        return next((r for r in records if all(r.get(k) not in (None, "") for k in keys)), {})

    info, rules, period = having("shopname", "telno"), having("maxpersonnum"), having("mindate", "maxdate")
    if not info:
        raise ValueError("The booking page has an unknown format")
    return {
        "name": info["shopname"], "telephone": info["telno"], "address": info.get("address"),
        "party": [rules.get("minpersonnum"), rules.get("maxpersonnum")],
        "dates": [period.get("mindate"), period.get("maxdate")],
        "seats": list(dict.fromkeys(r["sheetctnamewebrsv"] for r in records if r.get("sheetctnamewebrsv"))),
        "house_rules": _text(having("noticefromshop").get("noticefromshop") or having("book_notice").get("book_notice")),
    }


def seats(ref, day, fetch=plain_fetch):
    """{party size: {time: sets left}}. `/booking/v2/times` only lists opening times, so it is never used."""
    with _limits():
        answer = json.loads(fetch(SEATS + urlencode({"shop_id": ref[-1], "reservation_date": day})))
    try:
        return {int(row["headcount"]): {str(t["time"]): int(t["sets"]) for t in row["times"]} for row in answer["stocks"]}
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("The seat list has an unknown format") from error


def check(link, place, args, fetch=plain_fetch):
    """The state of one visit at a booking page. None when it is another restaurant's."""
    ref, people, wanted = link["ref"], args.people, args.time
    page = shop(ref, fetch)
    by = proven_by_contact(place, page)
    if not by:
        return None
    answer = {
        "phone": page["telephone"], "party": page["party"], "dates": page["dates"], "seats": page["seats"],
        "match": {"by": by, "name": page["name"], "address": page["address"], "phone": page["telephone"]},
        "house_rules": page["house_rules"],
    }
    (least, most), (first, last) = page["party"], page["dates"]
    if least and people < least or most and people > most:
        return {**answer, "state": "unsupported_party"}
    if first and args.date < first or last and args.date > last:
        return {**answer, "state": "not_bookable_that_day"}
    parties = seats(ref, args.date, fetch)
    if parties and people not in parties:
        return {**answer, "state": "unsupported_party"}
    times = parties.get(people)
    if not times:
        return {**answer, "state": "not_bookable_that_day"}
    answer["checked_at"] = utc_now_iso()
    free = sorted(time for time, sets in times.items() if sets > 0)
    if not free:
        return {**answer, "state": "unavailable"}
    exact = wanted in free
    return {
        **answer, "state": "exact_available" if exact else "nearby_available" if wanted else "day_available",
        "slots": [{"time": time, "form_url": form_url(ref, args.date, time, people)} for time in free],
        "form_url": form_url(ref, args.date, wanted if exact else None, people),
        "guest_booking": True,
        "account_required": False,
        "prefilled": ["date", "time", "people"] if ref[1] == "search" else ["people"],
    }
