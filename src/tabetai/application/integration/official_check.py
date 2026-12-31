"""Seats on the restaurant's own site, after the platforms had none. Reads only, never submits."""

from argparse import Namespace

from tabetai.application.integration.venue_lookup import linked_match
from tabetai.domain.values import utc_now_iso
from tabetai.domain.venue import proven_by_contact, same_place
from tabetai.domain.venue_data import seats

NOTE = ("Pre-check only: nothing was booked. Show the house rules in the one final confirmation. After the user "
        "approves it, open form_url, fill it in and submit once. "
        "Seats are valid for 90 seconds.")
FREE = ("exact_available", "nearby_available", "day_available")
# A page of the right branch that says less than another one.
_ORDER = (*FREE, "unavailable", "not_bookable_that_day", "unsupported_party", "seats_not_read")


def _stopped(error):
    return {401: "refused", 403: "refused", 429: "paused"}.get(getattr(error, "code", None), "failed")


def _proven(place, page):
    return same_place(place, page) is True or bool(proven_by_contact(place, page))


def platform_reader(catalog, check):
    """Read a platform page the site links to. The page proves the restaurant before its seats are asked."""

    def read(link, place, args):
        matched = linked_match(place, catalog(), link["url"], args.locale, _proven)
        if not matched:
            return None
        started = utc_now_iso()
        checked = {"checked_at": started, **check(Namespace(
            url=link["url"], date=args.date, time=args.time, people=args.people, locale=args.locale, plan_id=None))}
        seen = seats(checked, date=args.date, people=args.people, time=args.time, as_of=utc_now_iso())
        state = seen["state"] if seen["state"] in _ORDER else "seats_not_read"
        times = seen.get("times", ())
        return {
            "state": state, "url": link["url"], "checked_at": started,
            "slots": [slot for slot in checked.get("slots") or [] if slot.get("time") in times],
            "form_url": checked.get("form_url") or link["url"],
            "match": {"by": "page", **{k: matched.get(k) for k in ("name", "address")}, "phone": matched.get("telephone")},
            **{k: checked[k] for k in ("to_confirm", "course_required") if checked.get(k)},
            **{k: checked[k] for k in ("guest_booking", "account_required") if k in checked},
        }

    return read


def beside_platforms(args, place, asked, *, find, readers):
    """(seats on the booking pages of the site, {platform: its page}) for a comparison that asks the platforms itself.

    `asked` platforms are not read here. The page that the site gives may find one that its search did not."""
    links = find(place["official_url"], place)
    own = {**links, "read": [link for link in links["read"] if link["system"] not in asked]}
    answer = official_check(args, place=place, find=lambda *_: own, readers=readers)
    if links["read"] and not own["read"] and not answer.get("system"):
        answer["state"] = "only_platforms"  # they answer for themselves
    return answer, {link["system"]: link["url"] for link in links["read"] if link["system"] in asked}


def official_check(args, *, place, find, readers):
    """`place` is the picked restaurant's own page on a platform.

    `find` lists the booking pages its site links to, and `readers` read them by system."""
    args = Namespace(**{**vars(args), "people": args.people or 2})
    url = place.get("official_url")
    answer = {"source": "official_site", "name": place.get("name"), "date": args.date, "time": args.time,
              "people": args.people, "official_url": url, "phone": place.get("telephone"), "slots": []}
    if not url:
        return {**answer, "state": "no_official_site", "slot_available": None}
    found, stopped, settled = [], None, set()
    try:
        links = find(url, place)
    except (OSError, RuntimeError, ValueError) as error:
        return {**answer, "state": _stopped(error), "slot_available": None, "error": str(error)}
    for link in links["read"]:
        if link["system"] in settled:
            continue
        if any(read["state"] == "exact_available" and read["system"] in settled for read in found):
            break
        try:
            read = readers[link["system"]](link, place, args)
        except (OSError, RuntimeError, ValueError) as error:
            stopped = stopped or {"state": _stopped(error), "system": link["system"], "error": str(error)}
            continue
        # A widget that does not say whose it is belongs to this branch only when the site gives one of them.
        if not read or link.get("tied") and read["match"]["by"] == "official_site":
            continue
        # A second shop at the same address makes the address worthless, so its other pages are read too.
        if read["match"]["by"] != "address":
            settled.add(link["system"])
            found = [other for other in found if other["system"] != link["system"]]
        found.append({"system": link["system"], **read})
    pages = [read["system"] for read in found]
    found = [read for read in found if pages.count(read["system"]) == 1]
    found += [{"system": link["system"], "state": "seats_not_read", "form_url": link["url"],
               "match": {"by": "only restaurant on the site"}} for link in links["open"]]
    found.sort(key=lambda read: _ORDER.index(read["state"]))
    if not found:
        return {**answer, **(stopped or {"state": "branch_not_proven" if links["seen"] else "no_booking_page"}),
                "slot_available": None}
    best, *others = found
    known = best["state"] in (*FREE, "unavailable")
    return {
        **answer, **{k: v for k, v in best.items() if v is not None}, "phone": best.get("phone") or answer["phone"],
        "slot_available": best["state"] == "exact_available" if args.time and known else None,
        **({"others": [{k: read[k] for k in ("system", "state", "form_url") if read.get(k)} for read in others]} if others else {}),
        **({"stopped": stopped} if stopped else {}),
        "note": NOTE,
    }
