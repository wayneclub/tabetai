"""Provider-independent candidate discovery and slot classification."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta

from tabetai.domain.values import utc_now_iso
from tabetai.ports.catalog import Catalog, SearchQuery


def candidate_pool(catalog: Catalog, query: SearchQuery, minimum: int) -> list[dict]:
    """Merge vacancy-filtered rows with the unfiltered top-rated pool.

    The vacancy filter alone silently drops the best restaurants when
    their target slot is full/unlisted (e.g. Shinjuku yakiniku's top
    rated Ushigoro 3.66 has 17:00/17:30 but no 19:00, so a 19:00
    vacancy-only pool topped out at 3.56 and looked low-rated).
    Unfiltered rows carry no slot evidence (available_times cleared,
    availability unknown = neutral, nearest slots probed later), so
    top places still appear with an honest slot note instead of
    vanishing. Both searches run concurrently through the shared client.
    """
    rows, _ = _read_lists(catalog, query, ("slots", "all") if query.vacancy_date else ("all",))
    return rows


def _read_lists(catalog, query, active, failures=None):
    """Track pagination independently for dated and unrestricted lists."""
    def read(source):
        q = query if source == "slots" else replace(query, vacancy_date=None, vacancy_time=None)
        try:
            search_page = getattr(catalog, "search_page", None)
            if callable(search_page):
                rows, more = search_page(q)
            else:
                rows, more = catalog.search(q), None
            return list(rows), more, None
        except (OSError, ValueError) as error:
            return [], False, error

    if len(active) == 1:
        results = [read(active[0])]
    else:
        with ThreadPoolExecutor(max_workers=2) as ex:
            results = list(ex.map(read, active))
    if not query.vacancy_date:
        rows, more, error = results[0]
        if error:
            raise error
        return rows, active if more is not False else []
    merged, following = {}, []
    for source, (rows, more, error) in zip(active, results):
        if error and failures is not None:
            failures.append(source)
        if more is not False:
            following.append(source)
        for row in rows:
            if source == "all" and query.vacancy_date:
                row = {**row, "available_times": []}
            merged.setdefault(row.get("id") or row["url"], row)
    if not merged:
        for _, _, error in results:
            if error:
                raise error
    return list(merged.values()), following


def discover_pages(catalog, query, plan, filter_rows, *, require_menu_filter=False, buffer_rows=None):
    """Fetch each page once. Only unique, strictly matching rows count toward stopping."""
    venues, history = {}, []
    active = ["slots", "all"] if query.vacancy_date else ["all"]
    for page in range(1, plan.page_limit + 1):
        failed = []
        batch, active = _read_lists(catalog, replace(query, start_page=page), active, failed)
        for row in batch:
            key = row.get("id") or row["url"]
            previous = venues.get(key)
            if previous is None:
                venues[key] = row
            elif row.get("available_times"):
                times = (previous.get("available_times") or []) + row["available_times"]
                venues[key] = {**previous, "available_times": sorted(set(times))}
        eligible = filter_rows(venues.values())
        exact = sum(classify_slot([row], query.vacancy_time)[0] == "available"
                    for row in eligible) if query.vacancy_date else None
        fitting = sum(plan.price_tier(row) == 0 for row in eligible)
        history.append({"page": page, "received": len(batch), "unique": len(venues),
                        "eligible": len(eligible), "within_budget": fitting, "matching_slots": exact})
        if failed:
            history[-1]["failed_lists"] = failed
        buffered = buffer_rows(venues.values()) if buffer_rows else eligible
        history[-1]["within_tolerance"] = len(buffered)
        reason = None
        if not require_menu_filter and len(eligible) >= plan.candidate_count and fitting >= plan.output_count:
            reason = "enough_matches"
        elif not active:
            reason = "last_page"
        elif (not require_menu_filter and len(buffered) >= plan.candidate_count
              and sum(plan.price_tier(row) == 0 for row in buffered) >= plan.output_count):
            reason = "within_tolerance"
        elif page == plan.page_limit:
            reason = "page_limit"
        if reason:
            history[-1]["stop_reason"] = reason
            break
    return list(venues.values()), history


def meal_window(times, clock):
    """Keep slots in the queried meal half-day (lunch <15:00 <= dinner):
    the vacancy API returns the whole day, and lunch chips on a dinner
    card are noise. No clock = no filtering."""
    if not clock:
        return list(times)
    if clock < "15:00":
        return [t for t in times if t < "15:00"]
    return [t for t in times if t >= "15:00"]


def unread_reason(error):
    """Why nothing was read: the provider's own reason when it gives one."""
    found = (getattr(error, "payload", None) or {}).get("reason")
    return found if found in ("no_area", "times_not_shown", "no_online_booking") else "provider_error"


def unread_state(error):
    """The status and the reason of a day whose times could not be read."""
    reason = unread_reason(error)
    return "unsupported" if reason == "no_online_booking" else "unknown", reason


def classify_slot(matches: list[dict], clock: str | None) -> tuple[str, str | None]:
    """A filtered search is evidence of a match, never proof of no seats."""
    times = {time for row in matches for time in row.get("available_times") or []}
    if clock and clock in times:
        return "available", None
    if times:
        return ("unknown", "nearby_slots_only") if clock else ("available", None)
    return "unknown", "slots_not_listed" if matches else "no_matching_result"


def preview(catalog: Catalog, venue: dict, query: SearchQuery, days: int, *,
            seed: bool = True, probe: bool = True) -> list[dict]:
    if not query.vacancy_date:
        return []
    start = date.fromisoformat(query.vacancy_date)

    def one(offset):
        day = (start + timedelta(days=offset)).isoformat()
        # The rstLst list only shows a window around the queried time, so its
        # slots undercount. Use them as a seed/fallback, never as the answer.
        seed_times = (venue.get("available_times") or []) if offset == 0 and seed else []
        if not probe:
            return {"date": day, "times": seed_times,
                    "status": "available" if seed_times else "unknown",
                    "reason": None if seed_times else "not_checked"}
        if venue.get("id") and getattr(catalog, "availability_slots", None):
            day_statuses = venue.get("_day_statuses")
            if isinstance(day_statuses, dict) and day.replace("-", "") in day_statuses:
                # Batch status verified against find_vacancy: 0/3/4 return no slots.
                if day_statuses[day.replace("-", "")] in (0, 3, 4):
                    return {"date": day, "times": seed_times,
                            "status": "available" if seed_times else "unknown",
                            "reason": None if seed_times else "no_slots_listed"}
            # official vacancy JSON API: one tiny response per day, and the
            # authoritative, complete slot set. An empty answer is not proof
            # the restaurant is full (it stays unknown, never "sold out") and
            # falls back to any slot the list itself showed.
            try:
                hour = {"time": query.vacancy_time} if query.vacancy_time and getattr(catalog, "times_near_hour", False) else {}
                slots = catalog.availability_slots(venue, day, query.people, query.locale, **hour)
                times = meal_window([slot["time"] if isinstance(slot, dict) else slot for slot in slots], query.vacancy_time)
                stamp = utc_now_iso() if times else venue.get("checked_at")
                times = times or seed_times
                return {"date": day, "times": times, **({"checked_at":stamp} if stamp else {}),
                        "status": "available" if times else "unknown",
                        "reason": None if times else "no_slots_listed"}
            except (OSError, ValueError) as error:
                if seed_times:
                    return {"date": day, "times": seed_times, "status": "available", "reason": None}
                status, reason = unread_state(error)
                return {"date": day, "times": [], "status": status, "reason": reason}
        if seed_times:
            return {"date": day, "times": seed_times, "status": "available", "reason": None}
        if not venue.get("id"):
            return {"date": day, "times": [], "status": "unknown", "reason": "venue_id_missing"}
        try:
            rows = catalog.search(replace(query, keyword=venue["name"], genre=None,
                                          vacancy_date=day, pages=1, limit=20))
            matches = [row for row in rows if row.get("id") == venue["id"]]
            times = sorted({time for row in matches for time in row.get("available_times") or []})
            status, reason = classify_slot(matches, None)
            return {"date": day, "times": times, "status": status, "reason": reason}
        except (OSError, ValueError):
            return {"date": day, "times": [], "status": "unknown", "reason": "provider_error"}

    # each day is an independent search: run them concurrently, keep order
    with ThreadPoolExecutor(max_workers=min(days, 7)) as ex:
        return list(ex.map(one, range(days)))
