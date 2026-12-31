"""Tabetai availability."""


from tabetai.application.search.discovery import classify_slot, preview, unread_reason
from tabetai.domain.signals.offers import _online_booking, walk_in_only
from tabetai.ports.catalog import SearchQuery, VenueCatalog


def _no_area(error):
    return unread_reason(error) == "no_area"


def vacancy(args, *, catalog: VenueCatalog):
    """Look for the selected venue and time; absence is not proof of no seats."""
    from datetime import date

    date.fromisoformat(args.date)
    name = args.name
    target_id = args.id or catalog.restaurant_id(args.url or "")
    if not name and not args.url:
        raise ValueError("vacancy needs --name or --url; an id alone cannot resolve a name")
    if not getattr(catalog, "supports_direct_lookup", True):
        return {
            "name": name,
            "id": target_id,
            "date": args.date,
            "time": args.time,
            "people": args.people,
            "available": False,
            "matches": [],
            "availability_status": "unsupported",
            "availability_reason": getattr(catalog, "unsupported_reason", "credentials_missing"),
            "booking_url": catalog.booking_link(args.url, args.locale) if args.url else None,
            "note": "Direct lookup is unsupported without authorized API credentials. "
                    "Actual slots and courses are confirmed on the official booking page.",
        }
    matches, info = [], {}
    try:
        if not name:
            info = catalog.detail(args.url, args.locale)
            name = info.get("name")
            if not name:
                raise ValueError("restaurant name could not be resolved")
        query = SearchQuery(area=args.area, destination=getattr(args, "destination", None), keyword=name, vacancy_date=args.date,
                            vacancy_time=args.time, people=args.people, locale=args.locale)
        # A list without times adds nothing about a known place.
        if callable(getattr(catalog, "search", None)) and not (target_id and not getattr(catalog, "search_shows_times", True)):
            searched = True
            try:
                rows = catalog.search(query)
            except ValueError as error:
                # A known restaurant needs no area: ask it directly below.
                if not (target_id and _no_area(error)):
                    raise
                rows, searched = [], False
        else:
            rows, searched = [], False
        if target_id:
            matches = [r for r in rows if r.get("id") == target_id]
            if not matches and callable(getattr(catalog, "availability_slots", None)):
                direct_slots = catalog.availability_slots(
                    {"id": target_id, "url": args.url},
                    args.date,
                    args.people,
                    args.locale,
                )
                if direct_slots or not searched:
                    matches = [{
                        "id": target_id,
                        "name": name,
                        "url": args.url,
                        "available_times": direct_slots,
                    }]
            status, reason = classify_slot(matches, args.time)
        else:
            matches = rows
            status, reason = "unknown", "venue_id_missing"
    except (OSError, ValueError) as error:
        if target_id and callable(getattr(catalog, "availability_slots", None)):
            try:
                direct_slots = catalog.availability_slots(
                    {"id": target_id, "url": args.url},
                    args.date,
                    args.people,
                    args.locale,
                )
                if direct_slots:
                    matches = [{
                        "id": target_id,
                        "name": name,
                        "url": args.url,
                        "available_times": direct_slots,
                    }]
                    status, reason = classify_slot(matches, args.time)
                else:
                    status, reason = "unknown", "provider_error"
            except (OSError, ValueError) as unread:
                status, reason = "unknown", unread_reason(unread)
        else:
            status, reason = "unknown", unread_reason(error)
    if status == "available" and getattr(catalog, "slots_ignore_party", False):
        status, reason = "unknown", "party_size_not_checked"
    if not matches and _online_booking(info) is False:
        # The shop's own page settles it: asking again, or another day, finds nothing.
        status, reason = "unsupported", "walk_in_only" if walk_in_only(info) else "no_online_booking"
    result = {"name": name, "id": target_id, "date": args.date, "time": args.time,
              "people": args.people, "available": status == "available", "matches": matches,
              "availability_status": status, "availability_reason": reason,
              "booking_url": catalog.booking_link(args.url, args.locale) if args.url else None,
              "note": "A missing match, nearby slot, or failed check is not proof of no seats. "
                      "Actual slots and courses are confirmed on the official booking page."}
    if reason == "party_size_not_checked":
        result["note"] = f"These are booking times of the restaurant, not checked for {args.people} people. Confirm on the booking page."
    if args.people and args.people >= 9:
        from tabetai.domain.values import large_party_feedback
        _slots = [t for row in matches for t in row.get("available_times") or []]
        result["large_party"] = large_party_feedback(args.people, _slots)
    days = getattr(args, "days", 1)
    if days > 1:
        first_times = sorted({t for row in matches for t in row.get("available_times") or []}) if target_id else []
        first_status = "available" if first_times and reason != "party_size_not_checked" else status
        result["availability_7d"] = [
            {"date": args.date, "times": first_times, "status": first_status,
             "reason": None if first_times else reason}]
        if name and target_id and status != "unsupported" and reason not in ("provider_error", "times_not_shown"):
            # Start tomorrow; never repeat the request just made.
            from datetime import timedelta
            tomorrow = (date.fromisoformat(args.date) + timedelta(days=1)).isoformat()
            result["availability_7d"] += preview(
                catalog, {"name": name, "id": target_id},
                SearchQuery(area=args.area, destination=getattr(args, "destination", None), vacancy_date=tomorrow, vacancy_time=args.time,
                            people=args.people, locale=args.locale), days - 1)
    return result
