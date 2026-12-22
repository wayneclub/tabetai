"""Provider-independent candidate discovery and slot classification."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta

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
    if not query.vacancy_date:
        return list(catalog.search(query))
    errors = []
    def _safe(q):
        try:
            return list(catalog.search(q))
        except (OSError, ValueError) as e:
            errors.append(e)
            return []
    with ThreadPoolExecutor(max_workers=2) as ex:
        f_vac = ex.submit(_safe, query)
        f_all = ex.submit(_safe, replace(query, vacancy_date=None, vacancy_time=None))
        rows, extra = f_vac.result(), f_all.result()
    if errors and not rows and not extra:
        raise errors[0]  # provider failure is not an empty result (403 = hard stop)
    if not rows:
        rows, extra = extra, []
    seen = {r.get("id") or r["url"] for r in rows}
    for row in extra:
        key = row.get("id") or row["url"]
        if key not in seen:
            rows.append({**row, "available_times": []})
            seen.add(key)
    return rows


def meal_window(times, clock):
    """Keep slots in the queried meal half-day (lunch <15:00 <= dinner):
    the vacancy API returns the whole day, and lunch chips on a dinner
    card are noise. No clock = no filtering."""
    if not clock:
        return list(times)
    if clock < "15:00":
        return [t for t in times if t < "15:00"]
    return [t for t in times if t >= "15:00"]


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
        times = (venue.get("available_times") or []) if offset == 0 and seed else []
        reason = None
        if times:
            status = "available"
        elif not probe or not venue.get("id"):
            status, reason = "unknown", "not_checked" if not probe else "venue_id_missing"
        elif getattr(catalog, "availability_slots", None):
            # official vacancy JSON API: one tiny response per day instead
            # of a full search page. Empty means no seat-only slots listed;
            # that is not proof the restaurant is full (course-only plans
            # may still book), so it stays unknown, never "sold out".
            try:
                times = meal_window(catalog.availability_slots(
                    venue, day, query.people, query.locale), query.vacancy_time)
                status, reason = (("available", None) if times
                                  else ("unknown", "no_slots_listed"))
            except (OSError, ValueError):
                status, reason = "unknown", "provider_error"
        else:
            try:
                rows = catalog.search(replace(query, keyword=venue["name"], genre=None,
                                              vacancy_date=day, pages=1, limit=20))
                matches = [row for row in rows if row.get("id") == venue["id"]]
                times = sorted({time for row in matches for time in row.get("available_times") or []})
                status, reason = classify_slot(matches, None)
            except (OSError, ValueError):
                status, reason = "unknown", "provider_error"
        return {"date": day, "times": times, "status": status, "reason": reason}

    # each day is an independent search: run them concurrently, keep order
    with ThreadPoolExecutor(max_workers=min(days, 7)) as ex:
        return list(ex.map(one, range(days)))
