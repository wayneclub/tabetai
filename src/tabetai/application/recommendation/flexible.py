"""Bounded native directory leads, separate from food proof and ranking."""

from urllib.parse import urlsplit

from tabetai.application.integration.combined import identity
from tabetai.domain.closing_dates import shut_by_name
from tabetai.domain.platforms import DEFAULT, meets
from tabetai.domain.regional import meal_compatible
from tabetai.domain.spend import budget_observation, with_detail_price
from tabetai.domain.venue import same_place
from tabetai.ports.read_errors import refusal

from .alternatives import MAX_ALTERNATIVES
from .context import _existing_constraints, _source, _genre_evidence
from tabetai.domain.context_evidence import branch_locality

MAX_NEW_BRANCHES = 5
READ_ERRORS = (OSError, ValueError, RuntimeError)


def _refused(error):
    return bool(refusal(error)[0] or
                (getattr(error, "payload", None) or {}).get("status") in (401, 403, 429))


def _same(left, right):
    return (left.get("url") and left["url"] == right.get("url") or
            left.get("provider") == right.get("provider") and left.get("id") and
            str(left["id"]) == str(right.get("id")) or same_place(left, right) is True)


def _source_row(row, source, catalog, owner):
    if not isinstance(row, dict) or not row.get("name") or not row.get("id"):
        return None
    if (row.get("provider") or DEFAULT) != source or shut_by_name(row["name"]):
        return None
    try:
        url = urlsplit(row["url"])
        if url.scheme != "https" or not url.hostname or url.username is not None or url.port not in (None, 443):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    branch_id = getattr(catalog, "restaurant_id", None)
    if (not callable(owner) or owner(row["url"]) != source or not callable(branch_id)
            or str(branch_id(row["url"]) or "") != str(row["id"])):
        return None
    return {**row, "provider": source}


def _qualifies(row, info, query, args, summary, course=None):
    """Check explicit gates without interpreting unknown spend as affordable."""
    if (not info or str(info.get("id") or "") != str(row["id"]) or not _source(row, info)
            or info.get("_source_profile_verified") is False or shut_by_name(info.get("name"))):
        return False
    for key in ("min_rating", "min_reviews"):
        cutoff = getattr(args, key, None)
        if cutoff is None:
            cutoff = summary.get({"min_rating": "rating_threshold_used", "min_reviews": "reviews_threshold_used"}[key])
        if cutoff is None:
            continue
        if key == "min_rating" and not meets(row["provider"], row.get("rating"), cutoff):
            return False
        if key == "min_reviews" and (row.get("reviews") or 0) < cutoff:
            return False
    limits = [record.get("booking_limits") or {} for record in (row, info)]
    if query.people and any(query.people < (v.get("min_people") or 1) or
                            query.people > (v.get("max_people") or query.people) for v in limits):
        return False
    meal = query.meal or (("lunch" if query.vacancy_time < "15:00" else "dinner")
                          if query.vacancy_time else None)
    if not meal_compatible(row, meal, info):
        return False
    if query.budget_max:
        # Without a meal there is no basis for applying only a cheaper lunch
        # price. An unpriced or too-expensive dinner is not within budget.
        for period in ((meal,) if meal else ("lunch", "dinner")):
            price_row = with_detail_price(row, info, query.market, period)
            _, amount = budget_observation(price_row, period, query.market, query.budget_max, course)
            if amount is None or amount > query.budget_max:
                return False
    return True


def _blocked(catalog, source, run, candidates):
    recorded = run.others.report().get(source) if run.others else None
    history = candidates.summary["discovery"].get("page_history") or ()
    pause = getattr(run.others, "context_pause", None)
    return bool(getattr(catalog, "refused", None) or getattr(catalog, "blocked_status", None)
                or callable(pause) and pause(source)
                or recorded in ("limited", "paused", "refused", "failed", "missing")
                or any(p.get("stop_reason") == "failed" or p.get("failed_lists") for p in history)
                or any(_refused(e) for e in candidates.reader.causes.values()))


def _directory_capable(catalog):
    return all(callable(getattr(catalog, operation, None))
               for operation in ("context_directory_page", "context_lead_detail"))


def _directory_route(run, candidates, audit):
    """Keep a capable primary, or select one already connected discovery reader by policy order."""
    primary = candidates.primary_name
    main = run.catalog.of(primary) if callable(getattr(run.catalog, "of", None)) else run.catalog

    def pick(name, catalog, reason):
        audit.update(directory_provider=name, source_selection=reason)
        return name, catalog

    # This is capability dispatch, never recovery from a refused or failed source.
    prior_stop = getattr(run.others, "context_prior_stop", None)
    previous = prior_stop(primary) if callable(prior_stop) else None
    if previous or _blocked(main, primary, run, candidates):
        audit.update(status="source_unavailable", blocked_provider=previous or primary)
        return
    if _directory_capable(main):
        return pick(primary, main, "primary")
    peers = getattr(run.others, "context_peers", None)
    if not getattr(run.args, "explicit_provider", False) and callable(peers):
        for name, catalog, state in peers():
            if name == primary:
                continue
            # A refusal that prevented construction is not license to try a different reader.
            if catalog is not None and not _directory_capable(catalog):
                continue
            if catalog is None or state not in ("ok", "shared") or _blocked(catalog, name, run, candidates):
                audit.update(status="source_unavailable", blocked_provider=name)
                return
            return pick(name, catalog, "connected_discovery")
    audit["status"] = "unsupported_provider"


def _constrained(run, ranker, args, query):
    return (not ranker.scope or _existing_constraints(args) or query.keyword or query.dish
            or getattr(args, "strict_named_food", False) or run.selector or run.chosen
            or getattr(args, "confirmed_only", False)
            or (args.available_only and not (query.vacancy_date and query.vacancy_time and query.people))
            or query.vacancy_time and not query.vacancy_date)


def eligible_same_pool(run, candidates, row, info, course):
    """Apply the same guest gates even when the source already returned a lead."""
    ranker = run.context_ranker
    query = getattr(ranker, "ordinary_query", None)
    if query is None or _constrained(run, ranker, run.args, query):
        return False
    source = row.get("provider") or DEFAULT
    catalog = run.catalog.of(source) if callable(getattr(run.catalog, "of", None)) else run.catalog
    if _blocked(catalog, source, run, candidates):
        return False
    checked = _source_row(row, source, catalog, getattr(run, "source_owner", None))
    return checked is not None and _qualifies(checked, info, query, run.args, candidates.summary, course)


def distinct_same_pool(strict, items):
    """An alias or a repeat listing cannot occupy both a verified card and a lead."""
    seen = [{**identity(row, info), "url": row["url"]} for row, info, *_ in strict]
    found = []
    for lead, row, info in items:
        branch = {**identity(row, info), "url": row["url"]}
        if not any(_same(branch, previous) for previous in seen):
            seen.append(branch)
            found.append(lead)
        if len(found) == MAX_ALTERNATIVES:
            break
    return found


def complete_leads(run, candidates, selection, confirmed):
    """One optional directory operation and at most five distinct new branches.

    Never run a second recommendation: ordinary rows never enter the ranked
    pool, card writer, compare, picks, host slate, regional or partner search.
    Diagnostics count logical adapter operations, not internal HTTP requests.
    """
    ranker, args = run.context_ranker, run.args
    query = getattr(ranker, "ordinary_query", None)
    if not ranker.flexible or not ranker.selected or ranker.selection_source != "chosen_direction" or not query:
        return
    leads = selection.context_alternatives
    room = max(0, min(MAX_ALTERNATIVES, args.limit - confirmed) - len(leads))
    audit = {"status": "already_full", "primary_provider": candidates.primary_name,
             "directory_provider": None, "source_selection": "none",
             "directory_calls": 0, "listing_rows": 0, "detail_checks": 0,
             "slot_checks": 0, "accepted": 0, "same_pool_leads": len(leads), "excluded": {}}
    candidates.summary["discovery"]["context_fallback"] = audit
    if not room:
        return
    if _constrained(run, ranker, args, query):
        audit["status"] = "constraints_unverified"
        return
    selected = _directory_route(run, candidates, audit)
    if selected is None:
        return
    source, catalog = selected
    primary = candidates.primary_name
    main = run.catalog.of(primary) if callable(getattr(run.catalog, "of", None)) else run.catalog

    def blocked():
        return (_blocked(catalog, source, run, candidates) or
                source != primary and _blocked(main, primary, run, candidates))

    def excluded(reason):
        counts = audit["excluded"]
        counts[reason] = counts.get(reason, 0) + 1

    # Even target listings filtered *before* enrichment must not be re-read
    # as a different branch or shown twice. Include canonical URLs, IDs and
    # corroborated cross-provider identities.
    seen = [dict(r, provider=r.get("provider") or primary) for r in candidates.pool_all
            if isinstance(r, dict) and r.get("name")]
    seen.extend(dict(r) for r in (getattr(args, "shown_places", None) or ()) if isinstance(r, dict))
    skipped = set(getattr(args, "skip_urls", None) or ())
    audit["status"] = "checked"
    try:
        audit["directory_calls"] = 1
        rows = catalog.context_directory_page(query)
        audit["listing_rows"] = len(rows)
        for raw in rows:
            if audit["detail_checks"] >= MAX_NEW_BRANCHES or audit["accepted"] >= room:
                break
            if blocked():
                audit["status"] = "source_unavailable"
                break
            row = _source_row(raw, source, catalog, getattr(run, "source_owner", None))
            if not row or row["url"] in skipped or any(_same(row, other) for other in seen):
                excluded("ineligible_or_duplicate_listing")
                continue
            # Slots from an ordinary (or stale) listing never constitute fresh
            # branch/date/time/party evidence. Use hours for a visit, or the
            # exact provider slot if availability was requested.
            row["available_times"] = []
            seen.append(row)
            audit["detail_checks"] += 1
            try:
                info = catalog.context_lead_detail(row, query.locale)
                if not isinstance(info, dict) or not _qualifies(row, info, query, args, candidates.summary):
                    excluded("request_gate_failed")
                    continue
                locality = branch_locality(row, info, ranker.resolver, query.market)
                if locality.reason != "matched_source_locality" or ranker.scope not in locality.regions:
                    excluded("source_locality_unconfirmed")
                    continue
                if not _genre_evidence(row, info, ranker.required_genre):
                    excluded("requested_genre_unverified")
                    continue
                observed = {**identity(row, info), "url": row["url"]}
                if any(_same(observed, other) for other in seen[:-1]):
                    excluded("duplicate_branch")
                    continue
                seen[-1] = observed
                if args.available_only:
                    lookup = getattr(catalog, "availability_slots", None)
                    if (not callable(lookup) or info.get("online_booking") is False
                            or row.get("online_booking") is False):
                        excluded("requested_slot_unverified")
                        continue
                    audit["slot_checks"] += 1
                    kw = {"time": query.vacancy_time} if getattr(catalog, "times_near_hour", False) else {}
                    slots = lookup(row, query.vacancy_date, query.people, query.locale, **kw)
                    times = {v.get("time") if isinstance(v, dict) else v for v in slots or ()}
                    if query.vacancy_time not in times:
                        excluded("requested_slot_unverified")
                        continue
                    row["available_times"] = [query.vacancy_time]
                if lead := ranker.general_alternative(row, info):
                    leads.append(lead)
                    audit["accepted"] += 1
                else:
                    excluded("branch_locality_genre_or_visit_unverified")
            except READ_ERRORS as exc:
                if _refused(exc):
                    audit["status"] = "source_unavailable"
                    break
                excluded("detail_unavailable")
    except READ_ERRORS:
        audit["status"] = "source_unavailable"
    if blocked():
        audit["status"] = "source_unavailable"
    if audit["status"] == "source_unavailable":
        # Discard partial output from the failed operation.
        del leads[audit["same_pool_leads"]:]
        audit["accepted"] = 0
