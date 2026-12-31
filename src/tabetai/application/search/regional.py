"""Bounded food discovery. A source establishes locality, a live category establishes supply."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event, Lock
from time import sleep

from tabetai.application.search.discovery import discover_pages
from tabetai.application.search.dish import listed_as
from tabetai.domain.cuisines import WIDER
from tabetai.domain.regional import FoodIntent, titled_after
from tabetai.storage.food_catalog import food_catalog
from tabetai.storage.food_index import fold


def _other_lists(query, scope):
    """The cuisine's food intent, and what to change in the query for each list read beside the main one."""
    features, aliases, facts = food_catalog()
    sources = {f["category"]: f["source"] for f in facts
               if scope == f["scope"] or scope.startswith(f["scope"] + "/")}
    intent = FoodIntent(query.genre, features, aliases, sources, fold, titled_after(query.genre, query.market, fold))
    # One broad sample for every scope, never a curated replacement lookup.
    # The third read can probe a high-affinity category or supply unrestricted
    # originals for a date. Keep each read on the exact same geographic path.
    # Few shops name a cuisine that has no category of its own, so its wider kind is read instead of the whole area.
    searches = [{"genre": WIDER.get(query.genre)}]
    if query.dish:
        # Shops named after the dish, whatever cuisine they are filed under.
        searches.append({"genre": None, "keyword": query.dish[0]})
    elif not query.vacancy_date:
        probe = intent.probe(prefer_local=True)
        if probe:
            searches.append({"genre": probe})
    return intent, searches


def _scope(catalog, area):
    """The part of a guide that `area` is in. A catalog without such parts covers any area, and has no regional food on file."""
    find = getattr(catalog, "area_scope", None)
    return find(area) if find else area and f"{getattr(catalog, 'name', 'area')}/{area}"


def prewarm_lists(catalog, query):
    """Read every list an undated recommendation will need, so its cache is ready."""
    scope = _scope(catalog, query.area)
    lists = [{}]
    if scope and query.genre and not query.keyword:
        lists += _other_lists(query, scope)[1]
    with ThreadPoolExecutor(max_workers=3) as executor:
        # The requested cuisine must succeed. The other lists are read again if they fail.
        futures = [executor.submit(catalog.search, replace(query, **change)) for change in lists]
        futures[0].result()
    return len(lists)


def discover_with_region(catalog, query, plan, strict_rows, buffer_rows, args, ayce, on_primary=None, instead=None):
    """`instead(error)` says whether other sources can answer when the requested list fails."""
    # An unrestricted Muse request already has its area sample. No cuisine probes.
    # Outside Japan a word without a cuisine (steakhouse, brunch) is the search itself.
    broad = (getattr(args, "muse_once", False) and not query.genre and (not query.dish or query.market != "JP"))
    # A diet or a wish changes the order later, not where to look.
    enabled = (getattr(args, "regional_alternatives", False) and plan.shortlist
               and (query.genre or broad) and query.area and not query.keyword and plan.output_count == args.limit)
    scope = _scope(catalog, query.area) if enabled else None
    if not scope:
        try:
            rows, history = discover_pages(catalog, query, plan, strict_rows,
                                           require_menu_filter=ayce != "any", buffer_rows=buffer_rows)
        except (OSError, ValueError) as error:
            if not (instead and instead(error)):
                raise
            rows, history = [], [{"page": 1, "received": 0, "stop_reason": "failed"}]
        return rows, history, None, [], None

    intent, searches = (FoodIntent("any", {}, {}, {}), []) if broad else _other_lists(query, scope)
    # Read all lists together. The others end while detail pages are still loading, so
    # waiting for them costs little, and only they hold alternatives and unclear labels.
    local, failures = [], []
    with ThreadPoolExecutor(max_workers=3) as executor:
        # The requested cuisine goes first: its rows can start detail reads early.
        primary = executor.submit(discover_pages, catalog, query, plan if getattr(args, "skip_urls", None) else replace(plan, page_limit=1),
                                  strict_rows, buffer_rows=buffer_rows)
        def later(change):
            # The gate holds these anyway. Yield so the primary list takes its first slot.
            sleep(0.03)
            found = catalog.search(replace(query, **change))
            if change.get("genre"):
                # The platform settled that these serve the other cuisine, not the asked one.
                found = [{k: v for k, v in row.items() if k not in ("genre_listed", "word_listed")} for row in found]
            return found

        futures = [(change.get("keyword") or change["genre"] or "area", executor.submit(later, change))
                   for change in searches]
        try:
            rows, history = primary.result()
        except (OSError, ValueError) as error:
            if not (instead and instead(error)):
                raise
            rows, history = [], [{"page": 1, "received": 0, "stop_reason": "failed"}]
        if on_primary and not broad:
            on_primary(intent, rows)
        for label, future in futures:
            try:
                local.extend(future.result())
            except (OSError, ValueError):
                failures.append(label)
    for row in rows + local:
        if listed_as(row, query.dish):
            row["dish_rank"] = 0 if intent.matches(row) else 1
            row["dish_listed"] = True
    # Keep direct matches found on any list. Preserve primary slot evidence.
    seen = {(r.get("provider"), r.get("id") or r["url"]) for r in rows}
    for row in local:
        key = (row.get("provider"), row.get("id") or row["url"])
        if key not in seen and intent.matches(row):
            rows.append(row)
            seen.add(key)
    report = {"scope": scope, "suggestion_only": True, "requested": query.genre,
              "queries": [label for label, _ in futures], "unavailable": failures,
              "received": len(local), "primary_page_limit": 1}
    return rows, history, intent, local, report


def choose_batch(primary, alternatives, limit, intent, selector, show=None, least=None, *, budget_fields=None):
    """Give the host all eligible choices. Only original rows can reach enrichment.

    With `show`, the host ranks up to `limit`, at least `least`, and the first
    `show` appear at once."""
    rows, seen, batch = [], set(), []
    fields = ("name", "area_genre", "rating", "reviews", "provider", "budget_lunch", "budget_dinner",
              "available_times", "category_evidence", "over_budget", "award")
    for row in primary + alternatives:
        key = (row.get("provider"), row.get("id") or row["url"])
        if key in seen:
            continue
        seen.add(key)
        dish = "unclear" if row.get("category_unclear") else row.get("regional_dish") or intent.requested
        batch.append(dict({k: row[k] for k in fields if row.get(k) not in (None, "", "-", [])},
                          id=len(rows), category=dish))
        if budget_fields:
            batch[-1].pop("over_budget", None)
            batch[-1].update(budget_fields(row))
        rows.append(row)
    if not rows:
        raise ValueError("No eligible candidates")
    count = min(limit, len(rows))
    split = {} if show is None else {"show": min(show, count), "least": min(least or show, count)}
    categories = {r["category"] for r in batch} - {"unclear"} | {intent.requested}
    ids = selector({"count": count, **split, "candidates": batch,
                    "traits": {k: sorted(intent.features.get(k, ())) for k in sorted(categories)},
                    "regional_sources": intent.sources})
    if not (isinstance(ids, list) and split.get("least", count) <= len(ids) <= count
            and all(type(i) is int and 0 <= i < len(rows) for i in ids)
            and len(set(ids)) == len(ids)):
        raise ValueError("Expected distinct candidate IDs from this batch")
    return [rows[i] for i in ids], "host"


def strong(row):
    return (row.get("rating") or 0) >= 3.4 and (row.get("reviews") or 0) >= 80


def likely_rows(primary, options):
    # Strong originals first. For sparse categories include sourced alternatives.
    originals = sorted(primary, key=lambda r: (strong(r), r["rating"], r["reviews"]), reverse=True)
    alternatives = [r for r in options if strong(r)]
    preferred = [r for r in originals if strong(r)]
    if len(preferred) < 2:
        preferred = originals[:2]
    guesses = {r["url"]: r for r in preferred + alternatives + originals + options}
    return list(guesses.values())


def select_with_prefetch(primary, options, limit, intent, selector, fetch, budget):
    """Overlap a bounded set of detail reads with the host. Never speculate on media."""

    guesses = likely_rows(primary, options)
    stop = Event()
    lock = Lock()
    started = set()

    def read(row):
        # Immediate decisions need no speculative calls.
        if stop.wait(0.15):
            return None
        with lock:
            if stop.is_set():
                return None
            started.add(row["url"])
        return fetch(row)

    futures = {}
    executor = ThreadPoolExecutor(max_workers=4)
    try:
        for row in guesses[:min(limit, budget, 4)]:
            futures[row["url"]] = executor.submit(read, row)
        selected, mode = choose_batch(primary, options, limit, intent, selector)
    finally:
        with lock:
            stop.set()
        executor.shutdown(wait=False, cancel_futures=True)
    hits = {r["url"]: futures[r["url"]] for r in selected if r["url"] in started}
    return selected, mode, hits, len(started)
