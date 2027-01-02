"""Run a verified plan against a read-only catalog and rank meal offers."""

from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError

from tabetai.application.food.offers import STATUSES, build_offer, listed_items, quality
from tabetai.application.food.planning import SEARCH_BUDGET, verify_plan
from tabetai.application.food.request import FoodError, Request, envelope
from tabetai.application.search.discovery import meal_window
from tabetai.domain import food_policy as policy
from tabetai.domain.food import parse_instant
from tabetai.domain.ranking import _meal_budget_low, _score_ctx
from tabetai.domain.signals import _online_booking
from tabetai.ports.catalog import SearchQuery

DENIED = {401, 403, 429}
MEALS = {
    "lunch": "lunch",
    "breakfast": "lunch",
    "afternoon": "lunch",
    "dinner": "dinner",
    "late_night": "dinner",
    "after_midnight": "dinner",
}
# The shared transport caches these pages, so observations may be this old.
MAX_AGE = {"search": 300, "vacancy": 90, "detail": 43200}
TRACED = (
    "offer_id",
    "direction_id",
    "status",
    "score",
    "score_groups",
    "taste_bonus",
    "evidence_coverage",
    "reasons",
)


def _listed_meal(request):
    """The menu a restaurant lists for this meal, or None when the time is unknown."""
    period, when = request.context["meal_period"], request.meal
    if period != "unknown":
        return MEALS[period]
    return None if when is None else "lunch" if when.hour < 15 else "dinner"


def _denied(error):
    return isinstance(error, HTTPError) and error.code in DENIED


def _search(catalog, plan, trace):
    """Merge planned searches; a denial stops every later provider call."""
    venues, denied, failures = {}, False, 0
    for query in plan["queries"]:
        if denied:
            trace["skipped"].append({"code": "provider_denied", "direction_id": query["direction_id"]})
            continue
        fields = {k: v for k, v in query.items() if k != "direction_id"}
        trace["directory_searches"] += 1
        try:
            rows = list(catalog.search(SearchQuery(**fields)))[: query["limit"]]
        except (OSError, ValueError) as error:
            failures += 1
            denied = _denied(error)
            trace["errors"].append(
                {
                    "stage": "search",
                    "direction_id": query["direction_id"],
                    "code": "provider_denied" if denied else "provider_unavailable",
                }
            )
            continue
        for row in rows:
            key = str(row.get("id") or row["url"])
            if key not in venues:
                if len(venues) >= SEARCH_BUDGET["venue_rows"]:
                    trace["skipped"].append(
                        {"code": "venue_row_budget", "direction_id": query["direction_id"]}
                    )
                    break
                # Undated rows carry no slot evidence for this meal.
                venues[key] = {"row": {**row, "available_times": []}, "directions": [], "dated": False}
            entry = venues[key]
            if query["direction_id"] not in entry["directions"]:
                entry["directions"].append(query["direction_id"])
            if query["vacancy_date"]:
                entry["dated"] = True
                entry["row"]["available_times"] = sorted(
                    {*entry["row"]["available_times"], *(row.get("available_times") or [])}
                )
    return venues, denied, failures


def _shortlist(venues, directions, ctx, args):
    """Round-robin by direction so one broad search cannot use all lookups."""
    queues = []
    for row in directions:
        keys = [k for k, v in venues.items() if row["id"] in v["directions"]]
        keys.sort(key=lambda k: (-quality(venues[k]["row"], {}, args, ctx), k))
        queues.append(keys)
    chosen = []
    while any(queues) and len(chosen) < SEARCH_BUDGET["enriched_venues"]:
        for queue in queues:
            while queue and queue[0] in chosen:
                queue.pop(0)
            if queue and len(chosen) < SEARCH_BUDGET["enriched_venues"]:
                chosen.append(queue.pop(0))
    return chosen


def _enrich(catalog, keys, venues, locale, meal, trace):
    infos, denied = {}, False

    def one(key):
        try:
            return (
                key,
                catalog.enrich(
                    venues[key]["row"], locale, include_gallery=False, meal=meal, menu_mode="always"
                ),
                None,
            )
        except Exception as error:  # one malformed page must not hide the others
            return key, None, error

    for start in range(0, len(keys), 4):
        batch = keys[start : start + 4]
        if denied:
            trace["skipped"] += [{"code": "provider_denied", "venue": k} for k in batch]
            continue
        with ThreadPoolExecutor(max_workers=4) as pool:
            for key, info, error in pool.map(one, batch):
                trace["enriched_venues"] += 1
                if error is None:
                    infos[key] = info
                    continue
                stop = _denied(error)
                denied = denied or stop
                trace["errors"].append(
                    {
                        "stage": "detail",
                        "venue": key,
                        "code": "provider_denied" if stop else "provider_detail_unavailable",
                    }
                )
    return infos, denied


def _venue_offers(request, key, entry, info, accepted, provider, args, ctx, taste):
    """The offers of one restaurant: its items that name the food, or the restaurant as a whole."""
    rows = []
    for direction in accepted:
        if direction["id"] not in entry["directions"]:
            continue

        def build(item):
            return build_offer(request, key, entry, info or {}, direction, item, provider, args, ctx, taste)

        made = [build(item) for item in listed_items(info or {}, _listed_meal(request))]
        named = [o for o in made if o["item"]["match_basis"] == "item_name"]
        if not named:
            whole = build(("venue", None, None, None, None))
            whole["item"]["listed_budget_low_jpy"] = _meal_budget_low(entry["row"], args.meal)
            named = [whole] + [o for o in made if o["status"] == "conflict"][:3]
        if info is None:
            for offer in named:
                offer["unknowns"].append("provider_detail_unavailable")
        rows += named
    return rows


def _probe_slots(catalog, offers, venues, infos, args, locale, trace, build):
    """Ask for the free times of the best offers. A denial stops every later call."""
    ranked = sorted(
        (o for o in offers if o["status"] in {"eligible", "requires_confirmation"}),
        key=lambda o: (o["tier"], -o["score"], o["offer_id"]),
    )
    for key in dict.fromkeys(o["_key"] for o in ranked):
        row = venues[key]["row"]
        if trace["slot_probes"] >= SEARCH_BUDGET["slot_probes"]:
            break
        if row["available_times"] or not row.get("id") or _online_booking(infos.get(key, {}), row) is False:
            continue
        trace["slot_probes"] += 1
        try:
            found = catalog.availability_slots(row, args.date, args.people, locale)
            row["available_times"] = meal_window(found, args.time)
        except (OSError, ValueError) as error:
            stop = _denied(error)
            trace["errors"].append(
                {"stage": "slots", "venue": key, "code": "provider_denied" if stop else "provider_unavailable"}
            )
            if stop:
                break
            continue
        venues[key]["dated"] = True
        offers = [o for o in offers if o["_key"] != key] + build(key)
    return offers


def _explore(chosen, eligible, taste, context):
    """Swap the last pick for a new kind of food when history chose them all. Returns its offer id."""
    if not taste or len(chosen) < 2 or context.get("craving_entity_ids") or not all(o["familiar"] for o in chosen):
        return None
    used = {o["venue_key"] for o in chosen[:-1]}
    fresh = [o for o in eligible if not o["familiar"] and o["venue_key"] not in used and not o["tier"]]
    if not fresh:
        return None
    chosen[-1] = max(fresh, key=lambda o: (o["score"], o["offer_id"]))
    return chosen[-1]["offer_id"]


def _nothing_found(venues, excluded, plan):
    if not venues:
        return {
            "code": "no_venues_found",
            "details": sorted({q["keyword"] for q in plan["queries"]}),
            "hint": "add a broader second search term or another area",
        }
    codes = {
        r["code"]
        for o in excluded
        for r in o["reasons"]
        if "conflict" in r["code"] or "budget" in r["code"] or o["status"] == "infeasible" and "evidence" in r
    }
    return {"code": "no_feasible_offer", "details": sorted(codes)}


def _public(offer):
    return {
        k: v for k, v in offer.items() if not k.startswith("_") and k not in {"features_key", "familiar", "tier"}
    }


def _arguments(request, locale):
    """The meal in the form the shared ranking and card renderer read."""
    context, meal = request.context, request.meal
    budget = context["budget"]
    return Namespace(
        meal=_listed_meal(request) or "dinner",
        time=meal.strftime("%H:%M") if meal else None,
        date=meal.date().isoformat() if meal else None,
        genre=None,
        budget=int(budget["amount_jpy"]) if budget and budget["per_person"] else None,
        people=context["party_size"],
        lang=context["language"],
        locale=locale,
    )


def evaluate(
    index, supplied, *, catalog, as_of, memory=(), taste=None, area_known=None, limit=5, locale="tw"
):
    """Return (result, trace, picked offers, renderer arguments)."""
    if not hasattr(index, "entities") or not hasattr(index, "by_subject"):
        raise FoodError("corpus_missing", "Legacy offer evaluation requires a validated JSON corpus; use recommend --meal-context for reviewed SQLite context", fallback="recommend")
    plan = verify_plan(index, supplied, memory=memory, area_known=area_known)
    if not plan["queries"]:
        raise FoodError(
            "plan_has_no_searches",
            "This plan does not request a venue search",
            clarification=plan["clarification"],
        )
    context = plan["context"]
    request = Request(index, context, as_of=as_of, memory=memory)
    if request.meal and parse_instant(context["meal_at"]) <= parse_instant(as_of):
        raise FoodError("plan_stale", "The planned meal time has passed; plan again")
    accepted = [d for d in plan["directions"] if d["id"] in plan["accepted_direction_ids"]]
    trace = {"directory_searches": 0, "enriched_venues": 0, "slot_probes": 0, "errors": [], "skipped": []}
    args = _arguments(request, locale)
    venues, denied, failures = _search(catalog, plan, trace)
    if failures == len(plan["queries"]) or (denied and not venues):
        raise FoodError(
            "provider_unavailable",
            "The restaurant directory could not be read; nothing was inferred",
            errors=trace["errors"],
        )
    ctx = _score_ctx([v["row"] for v in venues.values()], args.meal)
    keys = _shortlist(venues, accepted, ctx, args)
    infos, denied = (
        ({}, True) if denied else _enrich(catalog, keys, venues, locale, _listed_meal(request), trace)
    )

    def build(key):
        return _venue_offers(
            request, key, venues[key], infos.get(key), accepted, plan["provider"], args, ctx, taste
        )

    offers = [offer for key in keys for offer in build(key)]
    can_probe = hasattr(catalog, "availability_slots") and not denied
    if context["market"] == "JP" and request.meal and context["party_size"] and can_probe:
        offers = _probe_slots(catalog, offers, venues, infos, args, locale, trace, build)
    unique = {}
    for offer in offers:  # the same item can match two directions
        old = unique.get(offer["offer_id"])
        if not old or (offer["tier"], -offer["score"]) < (old["tier"], -old["score"]):
            unique[offer["offer_id"]] = offer
    groups = {s: [o for o in unique.values() if o["status"] == s] for s in STATUSES}
    spread = {"diversify": len(accepted) > 1, "one_per_venue": context["intent"] != "compare"}
    chosen = policy.select(groups["eligible"], limit, **spread)
    exploration = _explore(chosen, groups["eligible"], taste, context)
    conditional = policy.select(groups["requires_confirmation"], limit, **spread)
    names = {o["venue_key"] for o in [*chosen, *conditional]}
    excluded = sorted(
        (o for s in ("conflict", "infeasible") for o in groups[s]),
        key=lambda o: (o["venue_key"] in names, -o["score"], o["offer_id"]),
    )
    best = chosen[0] if chosen else None
    bookable = next((o for o in chosen if o["slot"]["status"] == "listed_available"), None)
    unknowns = sorted({*request.unknowns, *(u for o in [*chosen, *conditional] for u in o["unknowns"])})
    incomplete = bool(trace["errors"] or trace["skipped"])
    clarification = None if chosen or conditional else _nothing_found(venues, excluded, plan)
    result = envelope(
        "evaluate",
        index,
        as_of,
        "needs_input" if clarification else "partial" if incomplete or not chosen or unknowns else "ok",
        offers=[_public(o) for o in chosen],
        conditional_offers=[_public(o) for o in conditional],
        excluded=[{k: o[k] for k in ("offer_id", "status", "venue", "item", "reasons")} for o in excluded[:20]],
        pick=best["offer_id"] if best else None,
        bookable_alternative=bookable["offer_id"] if bookable and bookable is not best else None,
        exploration_pick=exploration,
        clarification=clarification,
        unknowns=unknowns,
        warnings=plan["warnings"],
        personalization="taste_profile_and_feedback"
        if taste and taste.profile
        else "feedback_only"
        if taste
        else "current_information_only",
        coverage={
            "venues_found": len(venues),
            "venues_enriched": len(infos),
            "venue_enrichment": "complete" if len(infos) == len(keys) else "partial",
            "venues_not_enriched": len(venues) - len(infos),
            "excluded_total": len(excluded),
        },
        budget={
            "used": {k: trace[k] for k in ("directory_searches", "enriched_venues", "slot_probes")},
            "limits": dict(SEARCH_BUDGET),
        },
        observation={"observed_at": as_of, "may_be_cached_seconds": dict(MAX_AGE)},
    )
    trace.update(
        policy_version=policy.POLICY_VERSION,
        corpus_hash=index.digest,
        score_weights=policy.SCORE_GROUPS,
        diversity_penalty=policy.DIVERSITY_PENALTY,
        considered=[{k: o[k] for k in TRACED} for o in sorted(unique.values(), key=lambda o: o["offer_id"])],
    )
    picked = [
        (o, venues[o["_key"]]["row"], infos.get(o["_key"], {}), o["_course"]) for o in [*chosen, *conditional]
    ]
    return result, trace, picked[:limit], args
