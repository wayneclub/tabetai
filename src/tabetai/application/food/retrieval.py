"""Find the foods and the evidence that fit one meal intent, offline."""

import json

from tabetai.application.food.request import COMPONENT_LINKS, Request, alternatives, envelope, evidence, judge
from tabetai.domain import food_policy as policy
from tabetai.storage.food_index import relation

DISH_KINDS = {"dish_family", "dish_variant"}
FOOD_KINDS = DISH_KINDS | {"ingredient", "ingredient_variant", "beverage", "pairing", "venue_format"}
PLACE_LINKS = {"associated_with_place", "in_region", "from_region", "specialty_of", "near_city"}
CONTEXT_LINKS = PLACE_LINKS | {
    "contextual_affinity",
    "in_season",
    "suits_weather",
    "suits_context",
    "suits_meal_time",
    "festival_food",
    "nearby_food",
}
DRINK_KINDS = {"beverage", "venue_format", "service_style"}
PACKET = {"items": 8, "claims": 24, "explanations": 4, "cases": 3, "pruned": 12, "tokens": 6000}


def _signal_weight(context, path, row):
    """Breakfast, a late night or a named place says more than "winter" or "dinner"."""
    if path == "/meal_period" and context["meal_period"] in {"breakfast", "late_night", "after_midnight"}:
        return 3.0
    if path == "/destination_id":
        return 2.0 if row["nodes"][0] == context["destination_id"] else 1.5
    return 1.0


def _paths(request):
    """Food reached from context within two whitelisted hops."""
    index, found = request.index, {}

    def add(key, path, nodes, claims):
        if index.entities[key]["kind"] in FOOD_KINDS:
            rows = found.setdefault(key, {})
            if path not in rows or len(rows[path]["claims"]) > len(claims):
                rows[path] = {"nodes": nodes, "claims": claims}

    reached = []
    for path, seed, note in request.seeds():
        for claim in [*index.by_subject[seed], *index.by_object[seed]]:
            if (
                relation(claim) in CONTEXT_LINKS
                and claim["value"]["kind"] == "entity_ref"
                and request.applies(claim) != "excluded"
            ):
                other = claim["value"]["entity_id"] if claim["subject"] == seed else claim["subject"]
                if other in index.entities:
                    reached.append((other, path, [seed, other], [claim]))
    if request.month:
        for claim in index.claims.values():
            if (
                claim["predicate"] == "seasonal_window"
                and request.month in claim["value"]["months"]
                and request.applies(claim) != "excluded"
            ):
                reached.append((claim["subject"], "/meal_at", [claim["subject"]], [claim]))
    for key, path, nodes, claims in reached:
        add(key, path, nodes, claims)
        if index.entities[key]["kind"].startswith(("ingredient", "cut")):
            for claim in index.by_object[key]:
                if relation(claim) in COMPONENT_LINKS and request.applies(claim) != "excluded":
                    add(claim["subject"], path, [*nodes, claim["subject"]], [*claims, claim])
    return found


def _tokens(value):
    text = json.dumps(value, ensure_ascii=False)
    wide = sum(ord(c) > 0x2E7F for c in text)
    return wide + (len(text) - wide) // 4 + 1


def _is_alcohol(index, key):
    return any(
        relation(c) == "uses_ingredient" and c["value"]["entity_id"] == "ingredient:alcohol"
        for c in index.by_subject[key]
    )


class _Pool:
    """The foods worth judging for one request, and how strongly each signal points at them."""

    def __init__(self, request, context, terms):
        index = request.index
        self.explaining = context["intent"] in {"explain", "compare"}
        self.exact, self.ambiguous = {}, []
        for key in context.get("craving_entity_ids") or []:
            if key in index.entities:
                self.exact[key] = ("/craving_entity_ids", 2.0)
        for term in terms:
            hits = index.resolve(term)
            if len(hits) > 1:
                self.ambiguous.append({"term": term, "candidates": hits})
            for hit in hits:
                self.exact.setdefault(hit["id"], ("terms", 2.0))
        lexical = dict(index.lexical(terms)) if terms else {}
        self.paths = _paths(request)
        support = self._support(request, context)
        children = {
            claim["subject"]: 1.0
            for key in self.exact
            for claim in index.by_object[key]
            if relation(claim) == "variant_of"
        }
        wanted = {} if self.explaining else self._wanted(request)
        if self.explaining or (self.exact and context["intent"] != "explore"):
            # A named food is a constraint on the answer, not one signal among many.
            pool = {*self.exact, *children, *(() if self.exact else lexical)}
        else:
            pool = {*self.exact, *children, *lexical, *support, *wanted}
        # Alcohol is offered when the user brings it up, never from season or place.
        asked = {*self.exact, *children, *lexical}
        self.keys = {
            k
            for k in pool
            if (self.explaining or index.entities[k]["kind"] in FOOD_KINDS)
            and (k in asked or index.entities[k]["kind"] not in DRINK_KINDS or not _is_alcohol(index, k))
        }
        self.fused = policy.fuse(
            [
                {k: v for k, v in ranking.items() if k in self.keys}
                for ranking in ({k: v[1] for k, v in self.exact.items()}, children, lexical, support, wanted)
            ]
        )
        self.top = max(self.fused.values(), default=1)

    def _support(self, request, context):
        """How much the season, place, time and party speak for each food."""
        return {
            key: round(
                sum(
                    (1.0 if len(row["claims"]) == 1 else 0.6)
                    * (1.0 if all(request.verified(c) for c in row["claims"]) else 0.7)
                    * _signal_weight(context, path, row)
                    for path, row in rows.items()
                ),
                6,
            )
            for key, rows in self.paths.items()
        }

    @staticmethod
    def _wanted(request):
        """Dishes that fit the stated preferences."""
        found = {}
        for key, entity in request.index.entities.items() if request.preferences else ():
            if entity["kind"] in DISH_KINDS:
                fit, coverage = policy.weighted_fit(
                    [policy.assess_preference(e, request.features(key)) for e in request.preferences]
                )
                if coverage and fit > 0.5:
                    found[key] = round(fit, 4)
        return found


def _head(index, key):
    entity = index.entities[key]
    return {
        "id": key,
        "kind": entity["kind"],
        "labels": entity["labels"],
        "label_gaps": [lang for lang, name in entity["labels"].items() if not name],
    }


def _reasons(request, pool, key, wishes):
    """Why this food is offered, and the claims behind each reason."""
    index, reasons, claims = request.index, [], []
    if key in pool.exact:
        reasons.append(
            {"code": "requested_food", "intent_path": pool.exact[key][0], "claim_ids": [], "verified": True}
        )
    for path, row in sorted(pool.paths.get(key, {}).items()):
        claims += row["claims"]
        reasons.append(
            {
                "code": "context_path",
                "intent_path": path,
                "path": row["nodes"],
                "claim_ids": [c["id"] for c in row["claims"]],
                "verified": all(request.verified(c) for c in row["claims"]),
            }
        )
    for wish in wishes:
        if wish["outcome"] in {"match", "conflict", "mixed"}:
            claims += [index.claims[c] for c in wish["claim_ids"]]
            reasons.append(
                {
                    "code": f"preference_{wish['outcome']}",
                    "intent_path": "/preferences",
                    "target": wish["target"],
                    "interval": wish["interval"],
                    "claim_ids": wish["claim_ids"],
                    "verified": wish["verified"],
                }
            )
    if not claims or pool.explaining:
        claims += index.by_subject[key]
    return reasons, claims


def _row(request, pool, key, verdict, recent, taste):
    """One food with its score, reasons and flags. `_claims` stays until the packet is cut."""
    index = request.index
    reasons, claims = _reasons(request, pool, key, verdict["wishes"])
    fit, coverage = policy.weighted_fit(verdict["wishes"])
    disliked = any(f["code"] == "disliked" for f in verdict["flags"])
    repeated = bool(recent & {key, *request.ancestors(key)})
    familiar = (
        taste.dish_bonus([n for _, n in index.entity_names(key)]) if taste and key not in pool.exact else 0
    )
    score = (
        0.5 * pool.fused.get(key, 0) / pool.top
        + 0.5 * fit
        - (0.3 if disliked else 0)
        - (0.1 if repeated else 0)
        + familiar
    )
    for applies, code, path in (
        (repeated, "recently_eaten", "/recent_meal_ids"),
        (familiar, "taste_profile_pattern", "taste_profile"),
    ):
        if applies:
            reasons.append({"code": code, "intent_path": path, "claim_ids": [], "verified": True})
    return {
        **_head(index, key),
        "score": round(score, 4),
        "preference_coverage": round(coverage, 3),
        "sensory": {
            d: {k: r[k] for k in ("interval", "verified", "claim_ids", "disputed")}
            for d, r in request.features(key)["dims"].items()
        },
        "reasons": reasons,
        "flags": verdict["flags"],
        "alternatives": [],
        "_claims": list({c["id"]: c for c in claims}.values()),
    }


def _judged(request, pool, recent, taste):
    """(foods best first, foods ruled out with their reasons)."""
    index, rows, pruned = request.index, [], []
    for key in sorted(pool.keys):
        verdict = judge(request, key)
        if verdict["pruned"] and not pool.explaining:
            pruned.append(
                {**_head(index, key), "reasons": verdict["pruned"], "alternatives": alternatives(request, key)}
            )
        else:
            rows.append(_row(request, pool, key, verdict, recent, taste))
    # Equal scores go to the better-connected food (umeshu before lychee liqueur), then to a stable id.
    # A dish comes before a bare ingredient, which is harder to order or search for.
    rows.sort(
        key=lambda r: (
            -r["score"],
            -len(r["reasons"]),
            r["kind"].startswith(("ingredient", "cut")),
            -len(index.by_object[r["id"]]),
            r["id"],
        )
    )
    pruned.sort(key=lambda r: (-len(index.by_object[r["id"]]), r["id"]))
    return rows, pruned


def _shown(request, rows, per_family):
    """The first foods, with no dish family crowding out the packet."""
    items, families = [], {}
    for row in rows:
        family = (request.ancestors(row["id"]) or [row["id"]])[-1]
        if families.get(family, 0) < per_family and len(items) < PACKET["items"]:
            families[family] = families.get(family, 0) + 1
            items.append(row)
    return items


def _shared_claims(items):
    """The claims that fit the packet: a fair share for each food first, then spare room."""
    used, share = {}, max(1, PACKET["claims"] // max(1, len(items)))
    for quota in (share, PACKET["claims"]):
        for item in items:
            for claim in item["_claims"][:quota]:
                if claim["id"] in used or len(used) < PACKET["claims"]:
                    used[claim["id"]] = claim
    return used


def _explanations(request, ids, language):
    index = request.index
    units = [u for u in index.explanations if ids & set(u["entity_ids"])]
    units.sort(key=lambda u: (u["language"] != language, u["id"]))
    return [
        {
            **{k: u[k] for k in ("id", "entity_ids", "claim_ids", "language", "sections")},
            "verified": u["review_status"] == "reviewed"
            and all(c in index.claims and request.verified(index.claims[c]) for c in u["claim_ids"]),
        }
        for u in units
    ]


def _clarification(request, pool, items, pruned):
    if request.conflicts:
        return {"code": "conflicting_preferences", "details": request.conflicts}
    if pool.ambiguous:
        return {"code": "ambiguous_term", "details": pool.ambiguous}
    if not items:
        return {"code": "all_directions_pruned" if pruned else "missing_food_or_context", "details": []}
    return None


def _fit(request, result, used, omitted):
    """Drop the least useful parts until the answer fits the token limit. Returns its estimated size."""
    index = request.index

    def size():
        kept = {c["id"] for i in result["items"] for c in i["_claims"] if c["id"] in used}
        result["evidence"] = [evidence(request, used[k]) for k in sorted(kept)]
        cited = {s for row in result["evidence"] for s in row["source_ids"]}
        result["sources"] = [
            {k: index.sources[s][k] for k in ("id", "kind", "publisher", "title", "url")}
            for s in sorted(cited)
        ]
        items = [{k: v for k, v in item.items() if k != "_claims"} for item in result["items"]]
        return _tokens({**result, "items": items})

    while (now := size()) > PACKET["tokens"]:
        # The least useful part goes first. The last explanation outlives every food but one.
        part = next(
            (
                name
                for name, least in (("cases", 0), ("pruned", 4), ("explanations", 1), ("items", 1), ("explanations", 0))
                if len(result[name]) > least
            ),
            None,
        )
        if part is None:
            break
        result[part].pop()
        omitted[part] += 1
    return now


def retrieve(index, context, *, as_of, terms=(), memory=(), taste=None):
    request = Request(index, context, as_of=as_of, memory=memory)
    pool = _Pool(request, context, terms)
    rows, pruned = _judged(request, pool, set(context["recent_meal_ids"]), taste)
    items = _shown(request, rows, 99 if pool.exact else 3)
    used = _shared_claims(items)
    if pool.explaining:
        for item in items:
            item["alternatives"] = alternatives(request, item["id"])
    ids = {i["id"] for i in items}
    explanations = _explanations(request, ids, context["language"])
    cases = [
        {k: c[k] for k in ("id", "utterance", "acceptable_entity_ids", "forbidden_deductions", "correction")}
        for c in index.cases
        if ids & set(c["acceptable_entity_ids"]) or set(used) & set(c["relevant_claim_ids"])
    ]
    omitted = {
        "items": len(rows) - len(items),
        "explanations": max(0, len(explanations) - PACKET["explanations"]),
        "cases": max(0, len(cases) - PACKET["cases"]),
        "pruned": max(0, len(pruned) - PACKET["pruned"]),
        "withheld_claims": index.withheld_claims,
    }
    result = envelope(
        "retrieve",
        index,
        as_of,
        items=items,
        pruned=pruned[: PACKET["pruned"]],
        explanations=explanations[: PACKET["explanations"]],
        cases=cases[: PACKET["cases"]],
        clarification=_clarification(request, pool, items, pruned),
        unknowns=sorted(set(request.unknowns)),
    )
    size = _fit(request, result, used, omitted)
    omitted["claims"] = len({c["id"] for r in rows for c in r["_claims"]}) - len(result["evidence"])
    known = {row["claim_id"] for row in result["evidence"]}
    for item in items:
        item.pop("_claims")
        item["evidence_ids"] = sorted({c for r in item["reasons"] for c in r["claim_ids"] if c in known})
    grounded = [r for i in items for r in i["reasons"] if r["claim_ids"]]
    result["coverage"] = {
        "retrieval": "none"
        if not items
        else "partial"
        if any(omitted.values()) or request.unresolved
        else "complete",
        "omitted": omitted,
        "unresolved_ids": request.unresolved,
        "verified_reasons": sum(r["verified"] for r in grounded),
        "total_reasons": len(grounded),
        "estimated_tokens": size,
    }
    if not items:
        result["status"] = "needs_input"
    elif request.unresolved or any(r["verification"] == "unverified" for r in result["evidence"]):
        result["status"] = "partial"
    return result
