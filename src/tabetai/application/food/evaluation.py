"""Run a verified plan against a read-only catalog and rank meal offers.

Eligibility is decided before scoring. Observed item text, general dish
knowledge and unknowns stay distinguishable in every result.
"""

from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
import hashlib
import re
from urllib.error import HTTPError

from tabetai.application.search.discovery import meal_window
from tabetai.application.food.retrieval import SEARCH_BUDGET, FoodError, Request, envelope, verify_plan
from tabetai.domain import food_policy as policy
from tabetai.domain.food_hours import service_window
from tabetai.domain.ranking import _dist, _meal_budget_low, _score_ctx, _score_parts
from tabetai.domain.signals import _online_booking, _service_charge, walk_in_only
from tabetai.domain.taste import cuisines_in, price_band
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
LAST_ORDER_MARGIN = 30
# The shared transport caches these pages, so observations may be this old.
MAX_AGE = {"search": 300, "vacancy": 90, "detail": 43200}


def _meal(context, when):
    if context["meal_period"] != "unknown":
        return MEALS[context["meal_period"]]
    return None if when is None else "lunch" if when.hour < 15 else "dinner"


def _search(catalog, plan, trace):
    """Merge planned searches; a denial stops every later provider call."""
    venues, order, denied, failures = {}, [], False, 0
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
            denied = isinstance(error, HTTPError) and error.code in DENIED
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
                order.append(key)
            entry = venues[key]
            if query["direction_id"] not in entry["directions"]:
                entry["directions"].append(query["direction_id"])
            if query["vacancy_date"]:
                entry["dated"] = True
                entry["row"]["available_times"] = sorted(
                    {*entry["row"]["available_times"], *(row.get("available_times") or [])}
                )
    return venues, order, denied, failures


def _shortlist(venues, directions, ctx, args):
    """Round-robin by direction so one broad search cannot use all lookups."""
    queues = []
    for row in directions:
        keys = [k for k, v in venues.items() if row["id"] in v["directions"]]
        keys.sort(key=lambda k: (-_quality(venues[k]["row"], {}, args, ctx), k))
        queues.append(keys)
    chosen = []
    while any(queues) and len(chosen) < SEARCH_BUDGET["enriched_venues"]:
        for queue in queues:
            while queue and queue[0] in chosen:
                queue.pop(0)
            if queue and len(chosen) < SEARCH_BUDGET["enriched_venues"]:
                chosen.append(queue.pop(0))
    return chosen


def _quality(row, info, args, ctx):
    """Existing quality inputs once, renormalised; no price or preference."""
    parts = _score_parts(row, args, ctx=ctx, info=info)
    weights = {"bayes_rating": 0.35, "reviews_log": 0.10, "recent_reviews": 0.10, "awards": 0.05}
    return sum(parts[k] * w for k, w in weights.items()) / sum(weights.values())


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
                stop = isinstance(error, HTTPError) and error.code in DENIED
                denied = denied or stop
                trace["errors"].append(
                    {
                        "stage": "detail",
                        "venue": key,
                        "code": "provider_denied" if stop else "provider_detail_unavailable",
                    }
                )
    return infos, denied


def _items(info, meal):
    for course in info.get("courses") or []:
        if not (meal and course.get("meal") and course["meal"] != meal):
            yield "course", course.get("name"), course.get("summary"), course.get("price_jpy"), course
    seen = set()
    menus = [("lunch_menu", "lunch"), ("menu", None)]
    for field, serves in menus:
        if serves and meal and serves != meal:
            continue
        for row in info.get(field) or []:
            if (row.get("name"), row.get("price_jpy")) not in seen:
                seen.add((row.get("name"), row.get("price_jpy")))
                yield "menu_item", row.get("name"), row.get("desc"), row.get("price_jpy"), None


def _match(request, direction, text, venue_text):
    """How the offer relates to the direction, strongest evidence first."""
    index = request.index
    names = {name for key in direction["entity_ids"] for _, name in index.entity_names(key)}
    names |= set(direction["search_terms"][:1])  # later terms only widen the search
    names = [n for n in names if len(n) > 1]
    if policy.word_hit(text, names)[0] and not policy.word_hit(text, names)[1]:
        return "item_name"
    return "venue_category" if policy.word_hit(venue_text, names)[0] else "search_result_only"


def _offer_features(request, direction, text, match):
    """Observed item mentions override general knowledge about the dish."""
    dims, entities = [], {}
    observed = sorted(request.index.mentioned(text))

    def take(key, basis):
        features = request.features(key, basis)
        for name, row in features["dims"].items():
            dims.append(
                {
                    "dimension": name,
                    "interval": row["interval"],
                    "claim_id": row["claim_ids"][0],
                    "verified": row["verified"],
                    "basis": basis,
                    "entity": key,
                }
            )
        for name, row in features["entities"].items():
            if name == key and basis == "observed_item":
                entities[name] = {**row, "basis": basis}
            elif name not in entities:
                # Named on the menu proves the item, not the usual recipe.
                entities[name] = {**row, "basis": "general_knowledge"}

    dishes = set(direction["entity_ids"])
    for key in observed:
        if key not in dishes and not key.startswith(("place:", "occasion:", "context_concept:")):
            take(key, "observed_item")
    for key in direction["entity_ids"]:
        take(key, "observed_item" if key in observed else "general_knowledge")
    specific = {}
    for row in dims:  # a named cut or sauce is more specific than its dish
        rank = row["basis"] == "observed_item" and row["entity"] not in dishes
        specific.setdefault(row["dimension"], {}).setdefault(rank, []).append(row)
    chosen = [row for ranks in specific.values() for row in ranks[max(ranks)]]
    for row in chosen:
        if row["entity"] in dishes:
            row["basis"] = "general_knowledge"
    return {"dims": policy.merge_dims(chosen), "entities": entities, "observed": observed}


def _budget(context, price, kind, info, course):
    budget = context["budget"]
    if not budget:
        return "none", None
    cap = budget["amount_jpy"]
    if not budget["per_person"]:
        if not context["party_size"]:
            return "unknown", "party_size_unknown_for_total_budget"
        cap /= context["party_size"]
    if price is None:
        return "unknown", "price_unknown"
    if price > cap:
        return "over", "over_budget"
    if kind != "course":
        return "unknown", "item_price_is_not_meal_total"
    if (
        budget["includes_fees"] is not False
        and _service_charge(info, course).get("has_service_charge") is not False
    ):
        return "unknown", "fees_unknown"
    return "within", None


def _feasibility(request, info, row):
    when, unknowns, flags = request.meal, [], []
    window = service_window(
        info.get("hours"),
        when.weekday() if when else None,
        when.hour * 60 + when.minute if when else None,
        when.date() if when else None,
    )
    if window["status"] == "unknown":
        unknowns.append(window["reason"])
    elif window["minutes_to_last_order"] is None:
        unknowns.append("last_order_not_listed")
    elif window["minutes_to_last_order"] < LAST_ORDER_MARGIN:
        flags.append("near_last_order")
    if request.context["max_travel_minutes"] is not None:
        unknowns.append("travel_time_unknown")
    if request.context["max_wait_minutes"] is not None:
        unknowns.append("wait_time_unknown")
    if request.context.get("departure_deadline"):
        unknowns.append("meal_duration_unknown")
    if _online_booking(info, row) is False:
        flags.append("walk_in_only" if walk_in_only(info) else "walk_in_or_phone_only")
    if (request.context["party_size"] or 0) >= 9:
        flags.append("recommend_phone_first")
    return window, unknowns, flags


def _slot(row, when, party, dated):
    times = row.get("available_times") or []
    if not when or not party:
        return {"status": "unknown", "reason": "date_time_or_party_unknown", "times": []}
    if when.strftime("%H:%M") in times:
        return {"status": "listed_available", "reason": "preliminary_not_reserved", "times": times}
    if times:
        return {"status": "nearby_slots_only", "reason": "exact_time_not_listed", "times": times}
    # Missing listings never mean the venue is full.
    return {"status": "unknown", "reason": "no_slots_listed" if dated else "not_checked", "times": []}


def _build(request, key, entry, info, direction, item, provider, args, ctx, taste):
    kind, name, detail, price, course = item
    row, context = entry["row"], request.context
    text = " ".join(str(t) for t in (name, detail) if t)
    category = (row.get("area_genre") or "").split("/", 1)
    venue_text = " ".join(
        str(t) for t in (row.get("name"), category[1] if len(category) > 1 else "", info.get("cuisine")) if t
    )
    match = _match(request, direction, text, venue_text)
    features = _offer_features(request, direction, text, match)
    wishes = [policy.assess_preference(e, features) for e in request.preferences]
    for wish in wishes:
        if wish["basis"] == "general_knowledge" and wish["outcome"] != "unknown":
            wish["fit"] = 0.5 + (wish["fit"] - 0.5) / 2  # typical recipe, not this kitchen
        if wish["outcome"] != "unknown" and not wish["verified"]:
            wish["fit"] = 0.5 + (wish["fit"] - 0.5) / 2
    limits = []
    for rule in request.constraints:
        result = policy.check_text(rule, text, venue_text)
        for component in features["observed"]:
            for part, feature in request.features(component, "observed_item")["entities"].items():
                names = (
                    " / ".join(n for _, n in request.index.entity_names(part))
                    if part in request.index.entities
                    else ""
                )
                if (
                    result["outcome"] != "conflict"
                    and part != component
                    and names
                    and (part == rule.get("entity_id") or policy.word_hit(names, rule["words"])[0])
                ):
                    result.update(
                        outcome="requires_confirmation",
                        reason="usual_recipe_contains",
                        evidence=part,
                        claim_ids=feature["claim_ids"],
                    )
        limits.append({**result, "hard": rule["hard"]})
    window, unknowns, flags = _feasibility(request, info, row)
    if match == "search_result_only":
        unknowns.append("requested_food_not_confirmed")
    if policy.contains_alcohol(text):
        flags.append("contains_alcohol")  # legal drinking age in Japan is 20
    money, money_reason = _budget(context, price, kind, info, course)
    if money_reason and money == "unknown":
        unknowns.append(money_reason)
    reasons, status = [], "eligible"

    def verdict(new, code, **extra):
        nonlocal status
        order = ("eligible", "requires_confirmation", "infeasible", "conflict")
        reasons.append({"code": code, **extra})
        status = max(status, new, key=order.index)

    for limit in limits:
        if limit["hard"] and limit["outcome"] == "conflict":
            verdict(
                "conflict",
                f"{limit['type']}_conflict",
                target=limit["key"],
                person=limit["person"],
                evidence=limit["evidence"],
                detail=limit["reason"],
            )
        elif limit["hard"]:
            verdict(
                "requires_confirmation",
                f"{limit['type']}_unconfirmed",
                target=limit["key"],
                person=limit["person"],
                detail=limit["reason"],
            )
    for wish in wishes:
        if (
            not wish["hard"]
            or wish["outcome"] == "match"
            and wish["verified"]
            and wish["basis"] == "observed_item"
        ):
            continue
        observed = wish["basis"] == "observed_item"
        verdict(
            "conflict" if wish["outcome"] == "conflict" and observed else "requires_confirmation",
            "hard_preference_conflict" if wish["outcome"] == "conflict" else "hard_preference_unconfirmed",
            target=wish["target"],
            claim_ids=wish["claim_ids"],
            verified=wish["verified"],
        )
    if context["budget"] and context["budget"]["hard"] and money in {"over", "unknown"}:
        verdict(
            "conflict" if money == "over" else "requires_confirmation",
            "over_hard_budget" if money == "over" else "hard_budget_unconfirmed",
            detail=money_reason,
        )
    limited = policy.limited_period(text, request.meal.month if request.meal else None)
    if limited == "out_of_season":
        verdict("requires_confirmation", "seasonal_item_out_of_season", evidence=text[:80])
    elif limited:
        unknowns.append("limited_period_item")
    if window["status"] == "closed":
        verdict("infeasible", window["reason"], evidence=(info.get("hours") or "")[:160])
    slot = _slot(row, request.meal, context["party_size"], entry["dated"])
    # ---- scoring groups, each 0..1 with neutral .5 for the unknown ----
    fits = [dict(w) for w in wishes]
    fits.append(
        {
            "weight": 2.0,
            "outcome": "unknown" if match == "search_result_only" else "match",
            "fit": {"item_name": 1.0, "venue_category": 0.75, "search_result_only": 0.5}[match],
        }
    )
    recent = set(context["recent_meal_ids"])
    eaten = {k for e in direction["entity_ids"] for k in [e, *request.ancestors(e)]}
    if recent & eaten:
        fits.append({"weight": 1.0, "outcome": "conflict", "fit": 0.0})
    disliked = [x for x in limits if not x["hard"] and x["outcome"] == "conflict"]
    fits += [{"weight": 3.0, "outcome": "conflict", "fit": 0.0} for _ in disliked]
    preference, coverage = policy.weighted_fit(fits)
    # One small plate is not the price of a meal; compare meals with meals.
    meal_price = price if kind == "course" else _meal_budget_low(row, args.meal)
    parts = _score_parts(row, args, meal_price, ctx, info)
    if window["status"] == "open":
        opening = 1.0 if (window["minutes_to_last_order"] or 999) >= LAST_ORDER_MARGIN else 0.25
    else:
        opening = 0.5
    practical = (
        parts["distance"]
        + opening
        + {"listed_available": 1.0, "nearby_slots_only": 0.4}.get(slot["status"], 0.5)
    ) / 3
    prices = ctx["prices"]
    value = 1 - sum(p < meal_price for p in prices) / len(prices) if meal_price and prices else 0.5
    if context["budget"]:
        value = 0.8 * {"within": 1.0, "over": 0.0}.get(money, 0.5) + 0.2 * value
    groups = {
        "preference_fit": preference,
        "practical_fit": practical,
        "value_fit": value,
        "quality_prior": _quality(row, info, args, ctx),
        "requested_discovery_fit": 0.5,
    }
    cuisines = cuisines_in(venue_text, name)
    points, learned = taste.bonus(cuisines, price_band(meal_price), features["dims"]) if taste else (0.0, [])
    asked = bool(context.get("craving_entity_ids"))
    if points > 0 and (
        match == "search_result_only" or disliked or any(w["outcome"] == "conflict" for w in wishes)
    ):
        points, learned = 0.0, []  # current intent and dietary memory outrank history
    venue_id = str(row.get("id") or hashlib.sha256(row["url"].encode()).hexdigest()[:12])
    digest = hashlib.sha256(f"{kind}|{name}|{price}".encode()).hexdigest()[:10]
    for wish in wishes:
        if wish["outcome"] != "unknown":
            reasons.append(
                {
                    "code": f"preference_{wish['outcome']}",
                    "intent_path": "/preferences",
                    "target": wish["target"],
                    "claim_ids": wish["claim_ids"],
                    "basis": wish["basis"],
                    "verified": wish["verified"],
                }
            )
        else:
            unknowns.append(f"preference_unknown:{wish['target']}")
    reasons += [
        {"code": "disliked_food_present", "target": x["key"], "evidence": x["evidence"]} for x in disliked
    ]
    if match != "search_result_only":
        reasons.append(
            {
                "code": "matches_direction",
                "intent_path": "/directions",
                "basis": match,
                "direction_id": direction["id"],
            }
        )
    if money == "within":
        reasons.append({"code": "within_budget", "intent_path": "/budget"})
    if slot["status"] == "listed_available":
        reasons.append({"code": "slot_listed", "intent_path": "/meal_at"})
    reasons += learned
    return {
        "offer_id": f"offer:{provider}:{venue_id}:{digest}",
        "venue_key": f"{provider}:{venue_id}",
        "direction_id": direction["id"],
        "status": status,
        "score": round(policy.total_score(groups) + points, 2),
        # An explicit food request is answered before any lookalike.
        "tier": int(bool(disliked)) + int(asked and match == "search_result_only"),
        "score_groups": {k: round(v, 4) for k, v in groups.items()},
        "taste_bonus": points,
        "evidence_coverage": round(coverage, 3),
        "familiar": bool(taste and taste.familiar(cuisines)),
        "features_key": sorted({*direction["entity_ids"], *features["observed"], *cuisines}),
        "venue": {
            "provider": provider,
            "id": row.get("id"),
            "name": row.get("name"),
            "url": row["url"],
            "rating": row.get("rating"),
            "reviews": row.get("reviews"),
            "phone": info.get("telephone"),
            "address": info.get("address"),
            "area_genre": row.get("area_genre"),
            "booking_url": info.get("booking_url"),
            "online_booking": _online_booking(info, row),
        },
        "item": {
            "kind": kind,
            "name": name,
            "price_jpy": price,
            "match_basis": match,
            "mentioned_entity_ids": features["observed"],
            "source_url": (course or {}).get("url") or info.get("menu_url") or row["url"],
        },
        "slot": slot,
        "hours": {**window, "listed_text": (info.get("hours") or None)},
        "restriction_checks": limits,
        "reasons": reasons,
        "flags": flags,
        "unknowns": sorted(set(unknowns)),
        "_course": course,
        "_key": key,
    }


def evaluate(
    index, supplied, *, catalog, as_of, memory=(), taste=None, area_known=None, limit=5, locale="tw"
):
    """Return (result, trace, picked offers, renderer arguments)."""
    plan = verify_plan(index, supplied, memory=memory, area_known=area_known)
    if not plan["queries"]:
        raise FoodError(
            "plan_has_no_searches",
            "This plan does not request a venue search",
            clarification=plan["clarification"],
        )
    context = plan["context"]
    request = Request(index, context, as_of=as_of, memory=memory)
    if request.meal and policy.parse_instant(context["meal_at"]) <= policy.parse_instant(as_of):
        raise FoodError("plan_stale", "The planned meal time has passed; plan again")
    accepted = [d for d in plan["directions"] if d["id"] in plan["accepted_direction_ids"]]
    meal, trace = (
        _meal(context, request.meal),
        {"directory_searches": 0, "enriched_venues": 0, "slot_probes": 0, "errors": [], "skipped": []},
    )
    budget = context["budget"]
    args = Namespace(
        meal=meal or "dinner",
        time=request.meal.strftime("%H:%M") if request.meal else None,
        date=request.meal.date().isoformat() if request.meal else None,
        genre=None,
        budget=int(budget["amount_jpy"]) if budget and budget["per_person"] else None,
        people=context["party_size"],
        lang=context["language"],
        locale=locale,
    )
    venues, order, denied, failures = _search(catalog, plan, trace)
    if failures == len([q for q in plan["queries"]]) or (denied and not venues):
        raise FoodError(
            "provider_unavailable",
            "The restaurant directory could not be read; nothing was inferred",
            errors=trace["errors"],
        )
    ctx = _score_ctx([v["row"] for v in venues.values()], args.meal)
    keys = _shortlist(venues, accepted, ctx, args)
    infos, denied = ({}, True) if denied else _enrich(catalog, keys, venues, locale, meal, trace)
    probe = getattr(catalog, "availability_slots", None)
    offers = []

    def build(key):
        rows = []
        for direction in accepted:
            if direction["id"] not in venues[key]["directions"]:
                continue
            info = infos.get(key, {})
            candidates = list(_items(info, meal))
            low = _meal_budget_low(venues[key]["row"], args.meal)
            made = [
                _build(request, key, venues[key], info, direction, item, plan["provider"], args, ctx, taste)
                for item in candidates
            ]
            named = [o for o in made if o["item"]["match_basis"] == "item_name"]
            if not named:
                whole = _build(
                    request,
                    key,
                    venues[key],
                    info,
                    direction,
                    ("venue", None, None, None, None),
                    plan["provider"],
                    args,
                    ctx,
                    taste,
                )
                whole["item"]["listed_budget_low_jpy"] = low
                named = [whole] + [o for o in made if o["status"] == "conflict"][:3]
            if key not in infos:
                for offer in named:
                    offer["unknowns"].append("provider_detail_unavailable")
            rows += named
        return rows

    for key in keys:
        offers += build(key)
    if context["market"] == "JP" and request.meal and context["party_size"] and probe and not denied:
        ranked = sorted(
            (o for o in offers if o["status"] in {"eligible", "requires_confirmation"}),
            key=lambda o: (o["tier"], -o["score"], o["offer_id"]),
        )
        for key in list(dict.fromkeys(o["_key"] for o in ranked)):
            row = venues[key]["row"]
            if trace["slot_probes"] >= SEARCH_BUDGET["slot_probes"]:
                break
            if (
                row["available_times"]
                or not row.get("id")
                or _online_booking(infos.get(key, {}), row) is False
            ):
                continue
            trace["slot_probes"] += 1
            try:
                row["available_times"] = meal_window(probe(row, args.date, args.people, locale), args.time)
            except (OSError, ValueError) as error:
                stop = isinstance(error, HTTPError) and error.code in DENIED
                trace["errors"].append(
                    {
                        "stage": "slots",
                        "venue": key,
                        "code": "provider_denied" if stop else "provider_unavailable",
                    }
                )
                if stop:
                    break
                continue
            venues[key]["dated"] = True
            offers = [o for o in offers if o["_key"] != key] + build(key)
    unique = {}
    for offer in offers:  # the same item can match two directions
        old = unique.get(offer["offer_id"])
        if not old or (offer["tier"], -offer["score"]) < (old["tier"], -old["score"]):
            unique[offer["offer_id"]] = offer
    groups = {
        s: [o for o in unique.values() if o["status"] == s]
        for s in ("eligible", "requires_confirmation", "infeasible", "conflict")
    }
    broad = len(accepted) > 1
    single = context["intent"] != "compare"
    chosen = policy.select(groups["eligible"], limit, diversify=broad, one_per_venue=single)
    exploration = None
    if taste and chosen and not context.get("craving_entity_ids") and all(o["familiar"] for o in chosen):
        used = {o["venue_key"] for o in chosen[:-1]}
        fresh = [
            o
            for o in groups["eligible"]
            if not o["familiar"] and o["venue_key"] not in used and not o["tier"]
        ]
        if fresh and len(chosen) > 1:  # history must not close off new food
            chosen[-1] = max(fresh, key=lambda o: (o["score"], o["offer_id"]))
            exploration = chosen[-1]["offer_id"]
    conditional = policy.select(groups["requires_confirmation"], limit, diversify=broad, one_per_venue=single)
    names = {o["venue_key"] for o in [*chosen, *conditional]}
    excluded = sorted(
        (o for s in ("conflict", "infeasible") for o in groups[s]),
        key=lambda o: (o["venue_key"] in names, -o["score"], o["offer_id"]),
    )

    def public(offer):
        return {
            k: v
            for k, v in offer.items()
            if not k.startswith("_") and k not in {"features_key", "familiar", "tier"}
        }

    best = chosen[0] if chosen else None
    bookable = next((o for o in chosen if o["slot"]["status"] == "listed_available"), None)
    unknowns = sorted({*request.unknowns, *(u for o in [*chosen, *conditional] for u in o["unknowns"])})
    incomplete = bool(trace["errors"] or trace["skipped"])
    clarification = None
    if not chosen and not conditional:
        codes = sorted(
            {
                r["code"]
                for o in excluded
                for r in o["reasons"]
                if "conflict" in r["code"]
                or "budget" in r["code"]
                or o["status"] == "infeasible"
                and "evidence" in r
            }
        )
        clarification = (
            {"code": "no_feasible_offer", "details": codes}
            if venues
            else {
                "code": "no_venues_found",
                "details": sorted({q["keyword"] for q in plan["queries"]}),
                "hint": "add a broader second search term or another area",
            }
        )
    result = envelope(
        "evaluate",
        index,
        as_of,
        "needs_input" if clarification else "partial" if incomplete or not chosen or unknowns else "ok",
        offers=[public(o) for o in chosen],
        conditional_offers=[public(o) for o in conditional],
        excluded=[
            {k: public(o)[k] for k in ("offer_id", "status", "venue", "item", "reasons")}
            for o in excluded[:20]
        ],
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
        considered=[
            {
                k: o[k]
                for k in (
                    "offer_id",
                    "direction_id",
                    "status",
                    "score",
                    "score_groups",
                    "taste_bonus",
                    "evidence_coverage",
                    "reasons",
                )
            }
            for o in sorted(unique.values(), key=lambda o: o["offer_id"])
        ],
    )
    picked = [
        (o, venues[o["_key"]]["row"], infos.get(o["_key"], {}), o["_course"]) for o in [*chosen, *conditional]
    ]
    return result, trace, picked[:limit], args


def write_cards(result, picked, args, out_dir, render_card):
    """Adapter to the existing card renderer; no second template or ranking."""
    from tabetai.localization.translate import collect_pending, glossary

    records, strings = [], []
    for rank, (offer, row, info, course) in enumerate(picked, 1):
        slots = (
            [
                {
                    "date": args.date,
                    "times": offer["slot"]["times"],
                    "status": "available" if offer["slot"]["times"] else "unknown",
                    "reason": offer["slot"]["reason"],
                }
            ]
            if args.date
            else []
        )
        path = out_dir / f"food-card-{rank}.html"
        shown = course or (
            {"name": offer["item"]["name"], "price_jpy": offer["item"]["price_jpy"]}
            if offer["item"]["name"] and offer["item"]["price_jpy"]
            else None
        )
        path.write_text(render_card(rank, row, info, shown, args, "", None, slots), encoding="utf-8")
        strings += [(offer["item"]["name"], "menu_item")] + [
            (x.get("title"), "review_title") for x in (info.get("reviews_recent") or [])[:3]
        ]
        records.append(
            {
                "rank": rank,
                "offer_id": offer["offer_id"],
                "eligibility": offer["status"],
                "name": row.get("name"),
                "url": row["url"],
                "rating": row.get("rating"),
                "reviews": row.get("reviews"),
                "price_jpy": offer["item"]["price_jpy"],
                "plan": offer["item"]["name"],
                "recommended_plan": offer["item"]["name"],
                "booking_plan_default": "seat_only",
                "available_times": offer["slot"]["times"],
                "availability_7d": slots,
                "score": max(0, min(100, offer["score"])),
                "online_booking": offer["venue"]["online_booking"],
                "booking_url": info.get("booking_url"),
                "address": info.get("address"),
                "phone": info.get("telephone"),
                "distance_m": _dist(row),
                "station": re.split(r"[/ ]", row.get("area_genre") or "")[0],
                "hero_photo_url": info.get("hero_photo_url") or row.get("photo_url"),
                "card_html": str(path),
            }
        )
    pending, stats = collect_pending([s for s in strings if s[0]], args.lang)
    return (
        {
            "stage": "full",
            "query": {
                "lang": args.lang,
                "date": args.date,
                "time": args.time,
                "people": args.people,
                "budget": args.budget,
            },
            "restaurants": records,
            "more_restaurants": [],
            "translation": stats,
        },
        {"lang": args.lang, "glossary": glossary(args.lang), "stats": stats, "strings": pending},
    )
