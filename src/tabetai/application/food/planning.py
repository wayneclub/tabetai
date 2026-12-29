"""Turn the host's food directions into bounded provider searches. Nothing here calls out."""

from datetime import timedelta

from tabetai.domain.platforms import DEFAULT
from tabetai.application.food.request import FoodError, Request, alternatives, envelope, judge
from tabetai.domain import food_policy as policy
from tabetai.domain.food import parse_instant
from tabetai.storage.food_index import relation
from tabetai.storage.food_knowledge import canonical, upgrade, validate_record

SEARCH_BUDGET = {"directory_searches": 3, "venue_rows": 60, "enriched_venues": 12, "slot_probes": 5}


def _directions(request, directions):
    index, accepted, rejected = request.index, [], []
    if not isinstance(directions, list) or not 1 <= len(directions) <= 4:
        raise FoodError("invalid_directions", "Provide one to four directions")
    issues, seen = [], set()
    for number, row in enumerate(directions):
        here = f"/{number}"
        problems = [{**i, "path": here + i["path"]} for i in validate_record("direction", row)]
        if not problems:
            if row["id"] in seen:
                problems.append({"path": here + "/id", "code": "duplicate_id", "message": row["id"]})
            seen.add(row["id"])
            problems += [
                {"path": here + "/entity_ids", "code": "unknown_entity", "message": key}
                for key in row["entity_ids"]
                if key not in index.entities
            ]
            allowed = set(row["entity_ids"])
            for key in row["entity_ids"]:
                if key in index.entities:
                    allowed |= set(request.features(key)["entities"])
            for key in row["claim_ids"]:
                claim = index.claims.get(key)
                if not claim:
                    problems.append({"path": here + "/claim_ids", "code": "unknown_claim", "message": key})
                elif claim["subject"] not in allowed and claim["value"].get("entity_id") not in allowed:
                    problems.append({"path": here + "/claim_ids", "code": "unrelated_claim", "message": key})
            for path in row["intent_paths"]:
                if policy._pointer(request.context, path) in (None, [], "unknown"):
                    problems.append(
                        {"path": here + "/intent_paths", "code": "empty_intent_path", "message": path}
                    )
        issues += problems
    if issues:
        raise FoodError(
            "invalid_directions", "Directions reference missing or unrelated evidence", issues=issues[:20]
        )
    for row in directions:
        blocked = [
            {**p, "entity_id": key} for key in row["entity_ids"] for p in judge(request, key)["pruned"]
        ]
        if blocked:
            rejected.append(
                {
                    "direction_id": row["id"],
                    "reasons": blocked,
                    "alternatives": [a for key in row["entity_ids"] for a in alternatives(request, key)][:4],
                }
            )
        else:
            accepted.append(upgrade("direction", row))
    return accepted, rejected, [upgrade("direction", row) for row in directions]


def plan(index, context, directions, *, as_of, area=None, area_known=None, memory=(), provider=DEFAULT):
    """Turn host directions into bounded provider queries; never calls out."""
    request = Request(index, context, as_of=as_of, memory=memory)
    if request.meal and parse_instant(context["meal_at"]) <= parse_instant(as_of):
        raise FoodError(
            "invalid_context",
            "Meal time is already past at the destination",
            issues=[{"path": "/meal_at", "code": "in_past", "message": context["meal_at"]}],
        )
    context = request.context
    market = context["market"]
    accepted, rejected, directions = _directions(request, directions)
    destination = index.entities.get(context["destination_id"])
    from tabetai.domain.market_food import BUNDLED
    language = BUNDLED.markets.get(market, {}).get("language", "en")

    def local_name(entity):
        labels = entity["labels"]
        return labels.get(language) or labels.get("en") or next(filter(None, labels.values()), None)

    place = area or (destination and (local_name(destination) or "").split("・")[0]) or None
    warnings, omitted, queries = [], [], []
    clarification, status = None, "ok"
    known = bool(place and (area_known is None or area_known(place)))
    if context["intent"] in {"explain", "compare"}:
        omitted.append({"code": "venue_search_not_requested"})
    elif not accepted:
        status, clarification = "needs_input", {"code": "all_directions_pruned", "details": rejected}
    elif not known:
        status = "needs_input"
        clarification = {
            "code": "area_unresolved" if place else "missing_location",
            "details": [place] if place else [],
        }
    else:
        dated = bool(market == "JP" and request.meal and context["party_size"])
        if request.meal and not context["party_size"]:
            omitted.append({"code": "dated_search_needs_party_size"})

        def query(row, with_date, position=0):
            terms = row["search_terms"] or [local_name(index.entities[row["entity_ids"][0]])]
            if not terms[0]:
                raise FoodError(
                    "invalid_directions",
                    "A local search term is required",
                    issues=[{"path": "/search_terms", "code": "missing_term", "message": row["id"]}],
                )
            return {
                "direction_id": row["id"],
                "area": place,
                "market": market,
                "keyword": terms[position],
                "vacancy_date": request.meal.date().isoformat() if with_date else None,
                "vacancy_time": request.meal.strftime("%H:%M") if with_date else None,
                "people": context["party_size"] if with_date else None,
                "pages": 1,
                "limit": 20,
            }

        limit = SEARCH_BUDGET["directory_searches"]
        wanted = [query(r, False) for r in accepted] + ([query(r, True) for r in accepted] if dated else [])
        # A broader second term uses leftover budget; its venues prove nothing.
        wanted += [query(r, False, 1) for r in accepted if len(r["search_terms"]) > 1]
        queries = wanted[:limit]
        omitted += [
            {"code": "search_budget", "direction_id": q["direction_id"], "dated": bool(q["vacancy_date"])}
            for q in wanted[limit:]
        ]
    if (context["party_size"] or 0) >= 9:
        warnings.append({"code": "recommend_phone_first", "intent_path": "/party_size"})
    if context["meal_period"] in {"late_night", "after_midnight"} or (
        request.meal and request.meal.hour >= 21
    ):
        warnings.append({"code": "check_last_order", "intent_path": "/meal_at"})
        day = (request.meal.date() + timedelta(days=1)).isoformat() if request.meal else None
        warnings.append({"code": "next_day_option", "intent_path": "/meal_at", "date": day})
    for row in accepted:
        for key in row["entity_ids"]:
            warnings += [
                {"direction_id": row["id"], "entity_id": key, **flag} for flag in judge(request, key)["flags"]
            ]
    for key in context.get("occasion_ids") or []:
        for claim in index.by_subject.get(key, []):
            if relation(claim) == "book_early":
                warnings.append(
                    {
                        "code": "book_early",
                        "intent_path": "/occasion_ids",
                        "claim_ids": [claim["id"]],
                        "verified": request.verified(claim),
                    }
                )
    if request.conflicts:
        status, clarification = (
            "needs_input",
            {"code": "conflicting_preferences", "details": request.conflicts},
        )
        queries = []
    return envelope(
        "plan",
        index,
        as_of,
        status,
        corpus_hash=index.digest,
        provider=provider,
        area=area,
        context=context,
        directions=directions,
        accepted_direction_ids=[r["id"] for r in accepted],
        rejected_directions=rejected,
        queries=queries,
        budget=dict(SEARCH_BUDGET),
        warnings=warnings,
        omitted=omitted,
        clarification=clarification,
        memory_applied=[{k: c[k] for k in ("type", "key", "person")} for c in memory],
        unknowns=sorted(set(request.unknowns)),
        unresolved_ids=request.unresolved,
    )


def verify_plan(index, supplied, *, memory=(), area_known=None):
    """Rebuild the plan and reject anything stale, edited or invented."""
    if not isinstance(supplied, dict) or supplied.get("operation") != "plan":
        raise FoodError("invalid_plan", "Expected the unmodified output of food plan")
    if supplied.get("corpus_hash") != index.digest or supplied.get("policy_version") != policy.POLICY_VERSION:
        raise FoodError("plan_stale", "Corpus or policy changed since planning; plan again")
    try:
        rebuilt = plan(
            index,
            supplied["context"],
            supplied["directions"],
            as_of=supplied["as_of"],
            area=supplied["area"],
            memory=memory,
            area_known=area_known,
            provider=supplied["provider"],
        )
    except (KeyError, TypeError, AttributeError) as error:
        raise FoodError("invalid_plan", "Plan is missing required fields") from error
    if canonical(rebuilt) != canonical(supplied):
        raise FoodError("plan_stale", "Plan or saved restrictions changed since planning; plan again")
    return rebuilt
