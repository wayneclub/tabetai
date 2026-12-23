"""Bounded food discovery. A source establishes locality, a live category establishes supply."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event, Lock

from tabetai.application.discovery import discover_pages
from tabetai.domain.regional import FoodIntent
from tabetai.storage.food_catalog import food_catalog


def discover_with_region(catalog, query, plan, strict_rows, buffer_rows, args, ayce, on_primary=None):
    enabled = (getattr(args, "regional_alternatives", False) and plan.shortlist
               and query.genre and query.area and not query.keyword and plan.output_count == args.limit)
    scope = getattr(catalog, "area_scope", lambda _: None)(query.area) if enabled else None
    if not scope:
        rows, history = discover_pages(catalog, query, plan, strict_rows,
                                       require_menu_filter=ayce != "any", buffer_rows=buffer_rows)
        return rows, history, None, [], None

    features, aliases, facts = food_catalog()
    sources = {f["category"]: f["source"] for f in facts
               if scope == f["scope"] or scope.startswith(f["scope"] + "/")}
    intent = FoodIntent(query.genre, features, aliases, sources)
    # One broad sample for every scope, never a curated replacement lookup.
    # The third read can probe a high-affinity category or supply unrestricted
    # originals for a date. Keep each read on the exact same geographic path.
    searches = [None]
    if not query.vacancy_date:
        probe = intent.probe(prefer_local=True)
        if probe:
            searches.append(probe)
    # Run the requested cuisine first; only probe fallback lists when it is sparse.
    rows, history = discover_pages(catalog, query, replace(plan, page_limit=1),
                                   strict_rows, buffer_rows=buffer_rows)
    if on_primary:
        on_primary(intent, rows)
    local, failures = [], []
    enough_primary = len(strict_rows(rows)) >= plan.target_count
    if enough_primary:
        ran_queries = []
    else:
        ran_queries = [genre or "area" for genre in searches]
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [(genre, executor.submit(catalog.search, replace(query, genre=genre)))
                       for genre in searches]
            for genre, future in futures:
                try:
                    local.extend(future.result())
                except (OSError, ValueError):
                    failures.append(genre or "area")
    # Keep direct matches found on any list. Preserve primary slot evidence.
    seen = {r.get("id") or r["url"] for r in rows}
    for row in local:
        key = row.get("id") or row["url"]
        if key not in seen and intent.matches(row):
            rows.append(row)
            seen.add(key)
    report = {"scope": scope, "suggestion_only": True, "requested": query.genre,
              "queries": ran_queries, "unavailable": failures,
              "received": len(local), "primary_page_limit": 1}
    if enough_primary:
        report["skipped"] = "primary_sufficient"
    return rows, history, intent, local, report


def choose_batch(primary, alternatives, limit, intent, selector, show=None, least=None):
    """Give the host all eligible choices. Only original rows can reach enrichment.

    With `show`, the host ranks up to `limit`, at least `least`, and the first
    `show` appear at once."""
    rows, seen, batch = [], set(), []
    fields = ("name", "area_genre", "rating", "reviews", "budget_lunch", "budget_dinner",
              "available_times", "category_evidence", "over_budget",
              "holiday", "tags", "award", "pr_title")
    for row in primary + alternatives:
        key = row.get("id") or row["url"]
        if key in seen:
            continue
        seen.add(key)
        dish = "unclear" if row.get("category_unclear") else row.get("regional_dish") or intent.requested
        batch.append(dict({k: row[k] for k in fields if row.get(k) is not None},
                          id=len(rows), category=dish))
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
