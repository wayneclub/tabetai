"""Tabetai availability."""


from tabetai.application.discovery import classify_slot, preview
from tabetai.ports.catalog import SearchQuery, VenueCatalog


def vacancy(args, *, catalog: VenueCatalog):
    """Look for the selected venue and time; absence is not proof of no seats."""
    from datetime import date

    date.fromisoformat(args.date)
    name = args.name
    target_id = args.id or catalog.restaurant_id(args.url or "")
    if not name and not args.url:
        raise ValueError("vacancy needs --name or --url; an id alone cannot resolve a name")
    matches = []
    try:
        if not name:
            info = catalog.detail(args.url, args.locale)
            name = info.get("name")
            if not name:
                raise ValueError("restaurant name could not be resolved")
        query = SearchQuery(area=args.area, keyword=name, vacancy_date=args.date,
                            vacancy_time=args.time, people=args.people, locale=args.locale)
        rows = catalog.search(query)
        if target_id:
            matches = [r for r in rows if r.get("id") == target_id]
            status, reason = classify_slot(matches, args.time)
        else:
            matches = rows
            status, reason = "unknown", "venue_id_missing"
    except (OSError, ValueError):
        status, reason = "unknown", "provider_error"
    result = {"name": name, "id": target_id, "date": args.date, "time": args.time,
              "people": args.people, "available": status == "available", "matches": matches,
              "availability_status": status, "availability_reason": reason,
              "booking_url": catalog.booking_link(args.url, args.locale) if args.url else None,
              "note": "A missing match, nearby slot, or failed check is not proof of no seats. "
                      "Actual slots and courses are confirmed on the official booking page."}
    if args.people and args.people >= 9:
        from tabetai.domain.values import large_party_feedback
        _slots = [t for row in matches for t in row.get("available_times") or []]
        result["large_party"] = large_party_feedback(args.people, _slots)
    days = getattr(args, "days", 1)
    if days > 1:
        first_times = sorted({t for row in matches for t in row.get("available_times") or []}) if target_id else []
        first_status = "available" if first_times else status
        result["availability_7d"] = [
            {"date": args.date, "times": first_times, "status": first_status,
             "reason": None if first_times else reason}]
        if name and target_id and reason != "provider_error":
            # Start tomorrow; never repeat the request just made.
            from datetime import timedelta
            tomorrow = (date.fromisoformat(args.date) + timedelta(days=1)).isoformat()
            result["availability_7d"] += preview(
                catalog, {"name": name, "id": target_id},
                SearchQuery(area=args.area, vacancy_date=tomorrow, vacancy_time=args.time,
                            people=args.people, locale=args.locale), days - 1)
    return result
