"""Judge one menu item at one restaurant: eligibility first, then its score.

Observed item text, general dish knowledge and unknowns stay distinguishable.
"""

import hashlib

from tabetai.domain import food_policy as policy
from tabetai.domain.food_hours import service_window
from tabetai.domain.ranking import _meal_budget_low, _score_parts
from tabetai.domain.signals import _online_booking, _service_charge, walk_in_only
from tabetai.domain.taste import cuisines_in, price_band

LAST_ORDER_MARGIN = 30


def quality(row, info, args, ctx):
    """Existing quality inputs once, renormalised; no price or preference."""
    parts = _score_parts(row, args, ctx=ctx, info=info)
    weights = {"bayes_rating": 0.35, "reviews_log": 0.10, "recent_reviews": 0.10, "awards": 0.05}
    return sum(parts[k] * w for k, w in weights.items()) / sum(weights.values())


def listed_items(info, meal):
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
        row.get("destination") or row.get("market") or getattr(request, "market", None),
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


STATUSES = ("eligible", "requires_confirmation", "infeasible", "conflict")  # the worst finding decides


class _Verdict:
    def __init__(self):
        self.status, self.reasons = "eligible", []

    def add(self, status, code, **extra):
        self.reasons.append({"code": code, **extra})
        self.status = max(self.status, status, key=STATUSES.index)


def _wishes(request, features):
    """How the item meets each preference. Weak evidence counts half."""
    wishes = [policy.assess_preference(e, features) for e in request.preferences]
    for wish in wishes:
        if wish["outcome"] == "unknown":
            continue
        if wish["basis"] == "general_knowledge":
            wish["fit"] = 0.5 + (wish["fit"] - 0.5) / 2  # typical recipe, not this kitchen
        if not wish["verified"]:
            wish["fit"] = 0.5 + (wish["fit"] - 0.5) / 2
    return wishes


def _limits(request, features, text, venue_text):
    """Each restriction against the listed text and the usual recipe of what it names."""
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
    return limits


def _screen(verdict, limits, wishes):
    """Restrictions and hard preferences come before any score."""
    for limit in limits:
        if not limit["hard"]:
            continue
        about = {"target": limit["key"], "person": limit["person"]}
        if limit["outcome"] == "conflict":
            verdict.add(
                "conflict",
                f"{limit['type']}_conflict",
                **about,
                evidence=limit["evidence"],
                detail=limit["reason"],
            )
        else:
            verdict.add("requires_confirmation", f"{limit['type']}_unconfirmed", **about, detail=limit["reason"])
    for wish in wishes:
        observed, conflict = wish["basis"] == "observed_item", wish["outcome"] == "conflict"
        if not wish["hard"] or wish["outcome"] == "match" and wish["verified"] and observed:
            continue
        verdict.add(
            "conflict" if conflict and observed else "requires_confirmation",
            "hard_preference_conflict" if conflict else "hard_preference_unconfirmed",
            target=wish["target"],
            claim_ids=wish["claim_ids"],
            verified=wish["verified"],
        )


def _preference_fit(request, direction, match, wishes, disliked):
    fits = [dict(w) for w in wishes]
    fits.append(
        {
            "weight": 2.0,
            "outcome": "unknown" if match == "search_result_only" else "match",
            "fit": {"item_name": 1.0, "venue_category": 0.75, "search_result_only": 0.5}[match],
        }
    )
    eaten = {k for e in direction["entity_ids"] for k in [e, *request.ancestors(e)]}
    if set(request.context["recent_meal_ids"]) & eaten:
        fits.append({"weight": 1.0, "outcome": "conflict", "fit": 0.0})
    fits += [{"weight": 3.0, "outcome": "conflict", "fit": 0.0} for _ in disliked]
    return policy.weighted_fit(fits)


def _score_groups(preference, context, row, info, args, ctx, *, meal_price, money, window, slot):
    """Scoring groups, each 0..1 with neutral .5 for the unknown."""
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
    return {
        "preference_fit": preference,
        "practical_fit": practical,
        "value_fit": value,
        "quality_prior": quality(row, info, args, ctx),
        "requested_discovery_fit": 0.5,
    }


def _explain(wishes, disliked, match, direction, money, slot):
    """(reasons, unknowns) that did not decide eligibility."""
    reasons, unknowns = [], []
    for wish in wishes:
        if wish["outcome"] == "unknown":
            unknowns.append(f"preference_unknown:{wish['target']}")
            continue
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
    return reasons, unknowns


def build_offer(request, key, entry, info, direction, item, provider, args, ctx, taste):
    kind, name, detail, price, course = item
    row, context = entry["row"], request.context
    text = " ".join(str(t) for t in (name, detail) if t)
    category = (row.get("area_genre") or "").split("/", 1)
    venue_text = " ".join(
        str(t) for t in (row.get("name"), category[1] if len(category) > 1 else "", info.get("cuisine")) if t
    )
    match = _match(request, direction, text, venue_text)
    features = _offer_features(request, direction, text, match)
    wishes, limits = _wishes(request, features), _limits(request, features, text, venue_text)
    disliked = [x for x in limits if not x["hard"] and x["outcome"] == "conflict"]
    window, unknowns, flags = _feasibility(request, info, row)
    if match == "search_result_only":
        unknowns.append("requested_food_not_confirmed")
    if policy.contains_alcohol(text):
        flags.append("contains_alcohol")  # legal drinking age in Japan is 20
    money, money_reason = _budget(context, price, kind, info, course)
    if money_reason and money == "unknown":
        unknowns.append(money_reason)
    verdict = _Verdict()
    _screen(verdict, limits, wishes)
    if context["budget"] and context["budget"]["hard"] and money in {"over", "unknown"}:
        verdict.add(
            "conflict" if money == "over" else "requires_confirmation",
            "over_hard_budget" if money == "over" else "hard_budget_unconfirmed",
            detail=money_reason,
        )
    limited = policy.limited_period(text, request.meal.month if request.meal else None)
    if limited == "out_of_season":
        verdict.add("requires_confirmation", "seasonal_item_out_of_season", evidence=text[:80])
    elif limited:
        unknowns.append("limited_period_item")
    if window["status"] == "closed":
        verdict.add("infeasible", window["reason"], evidence=(info.get("hours") or "")[:160])
    slot = _slot(row, request.meal, context["party_size"], entry["dated"])
    preference, coverage = _preference_fit(request, direction, match, wishes, disliked)
    # One small plate is not the price of a meal; compare meals with meals.
    meal_price = price if kind == "course" else _meal_budget_low(row, args.meal)
    groups = _score_groups(
        preference, context, row, info, args, ctx, meal_price=meal_price, money=money, window=window, slot=slot
    )
    cuisines = cuisines_in(venue_text, name)
    points, learned = taste.bonus(cuisines, price_band(meal_price), features["dims"]) if taste else (0.0, [])
    if points > 0 and (
        match == "search_result_only" or disliked or any(w["outcome"] == "conflict" for w in wishes)
    ):
        points, learned = 0.0, []  # current intent and dietary memory outrank history
    explained, more_unknowns = _explain(wishes, disliked, match, direction, money, slot)
    asked = bool(context.get("craving_entity_ids"))
    venue_id = str(row.get("id") or hashlib.sha256(row["url"].encode()).hexdigest()[:12])
    digest = hashlib.sha256(f"{kind}|{name}|{price}".encode()).hexdigest()[:10]
    return {
        "offer_id": f"offer:{provider}:{venue_id}:{digest}",
        "venue_key": f"{provider}:{venue_id}",
        "direction_id": direction["id"],
        "status": verdict.status,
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
        "reasons": [*verdict.reasons, *explained, *learned],
        "flags": flags,
        "unknowns": sorted({*unknowns, *more_unknowns}),
        "_course": course,
        "_key": key,
    }
