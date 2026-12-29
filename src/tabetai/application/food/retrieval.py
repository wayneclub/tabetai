"""Offline food reasoning: validate intent, retrieve evidence, plan searches.

No network, no free-text parsing and no user-facing prose. Results carry
reason codes, intent paths, claim IDs and explicit unknowns for the host.
"""

from datetime import timedelta
from zoneinfo import ZoneInfo
import json

from tabetai.domain import food_policy as policy
from tabetai.domain.food import claim_readiness, parse_instant
from tabetai.storage.food_index import relation
from tabetai.storage.food_knowledge import canonical, upgrade, validate_record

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
COMPONENT_LINKS = {
    "uses_ingredient": "certain",
    "made_with": "certain",
    "uses_technique": "certain",
    "may_use_ingredient": "possible",
    "has_taste": "certain",
}
ALTERNATIVE_LINKS = {"contrasts_with", "lighter_alternative", "substitutable_for", "similar_to"}
MEAL_CONCEPTS = {
    "breakfast": ["breakfast"],
    "lunch": ["lunch"],
    "afternoon": ["afternoon"],
    "dinner": ["dinner"],
    "late_night": ["late_night", "meal_time-late_night"],
    "after_midnight": ["after_midnight"],
}
SEASONS = (
    "winter",
    "winter",
    "spring",
    "spring",
    "spring",
    "summer",
    "summer",
    "summer",
    "autumn",
    "autumn",
    "autumn",
    "winter",
)
PACKET = {"items": 8, "claims": 24, "explanations": 4, "cases": 3, "tokens": 6000}
SEARCH_BUDGET = {"directory_searches": 3, "venue_rows": 60, "enriched_venues": 12, "slot_probes": 5}


class FoodError(ValueError):
    """Stable failure code; the CLI prints ``payload`` and exits nonzero."""

    def __init__(self, code, message, **details):
        super().__init__(message)
        self.payload = {
            "schema_version": 2,
            "mode": "food_understanding",
            "status": "unavailable",
            "error": code,
            "message": message,
            **details,
        }


def envelope(operation, index, as_of, status="ok", **fields):
    return {
        "schema_version": 2,
        "mode": "food_understanding",
        "operation": operation,
        "status": status,
        "corpus_version": index.release,
        "corpus_status": index.status,
        "policy_version": policy.POLICY_VERSION,
        "as_of": as_of,
        **fields,
    }


def load_context(context, index):
    """Reject anything that could silently drop a restriction."""
    issues = validate_record("context", context)
    if not issues:
        for number, event in enumerate(context["preferences"]):
            issues += [
                {**row, "path": f"/preferences/{number}{row['path']}"}
                for row in validate_record("preference", event)
            ]
            target = event["target"]
            if not policy.dimension(target) and target not in index.entities:
                issues.append(
                    {
                        "path": f"/preferences/{number}/target",
                        "code": "unknown_preference_target",
                        "message": "Use a sensory dimension or an existing entity ID (see food resolve)",
                    }
                )
        for number, key in enumerate(context["restriction_ids"]):
            name = key.removeprefix("restriction:")
            if key.startswith("restriction:") and name not in policy.RESTRICTIONS:
                issues.append(
                    {
                        "path": f"/restriction_ids/{number}",
                        "code": "unknown_restriction",
                        "message": f"Known: {', '.join(policy.RESTRICTIONS)}",
                    }
                )
        meal, deadline = context["meal_at"], context.get("departure_deadline")
        if meal and deadline and parse_instant(deadline) <= parse_instant(meal):
            issues.append(
                {
                    "path": "/departure_deadline",
                    "code": "chronology",
                    "message": "Deadline must follow the meal time",
                }
            )
    if issues:
        raise FoodError(
            "invalid_context", "Context failed validation; nothing was searched", issues=issues[:20]
        )
    return upgrade("context", context)


class Request:
    """One validated intent joined with one corpus at one evaluation time."""

    def __init__(self, index, context, *, as_of, memory=()):
        self.index, self.context, self.as_of = index, load_context(context, index), as_of
        self.unknowns, self.unresolved = [], []
        self.zone = ZoneInfo(self.context["timezone"])
        meal = parse_instant(context["meal_at"]).astimezone(self.zone) if context["meal_at"] else None
        self.meal, self.month, self.year = meal, meal.month if meal else None, meal.year if meal else None
        self.regions = self._regions(context["destination_id"])
        self.preferences, self.conflicts = policy.active_preferences(context["preferences"], as_of)
        for field in ("craving_entity_ids", "rejected_entity_ids", "recent_meal_ids", "occasion_ids"):
            for key in context.get(field) or []:
                if key not in index.entities:
                    self.unresolved.append({"intent_path": f"/{field}", "id": key})
        self.constraints = [self._constraint(key) for key in context["restriction_ids"]]
        known = {(c["type"], c["key"]) for c in self.constraints}
        self.constraints += [c for c in memory if (c["type"], c["key"]) not in known]
        self._ready, self._features = {}, {}
        for name in ("meal_at", "party_size", "destination_id"):
            if context[name] is None:
                self.unknowns.append(f"{name}_unknown")

    def _constraint(self, key):
        path = "/restriction_ids"
        if key.startswith("restriction:"):
            name = key.removeprefix("restriction:")
            return policy.constraint(
                "no_raw" if name == "no_raw" else "religious_ethical", name, source="context", path=path
            )
        if key not in self.index.entities:
            self.unresolved.append({"intent_path": path, "id": key})
            return policy.constraint("allergy", key, source="context", path=path)
        labels = self.index.entities[key]["labels"]
        names = [name for _, name in self.index.entity_names(key)]
        rule = policy.constraint(
            "allergy", labels.get("en") or key, source="context", names=names, label_ja=labels.get("ja"), path=path
        )
        return {**rule, "entity_id": key}

    def _regions(self, key):
        if not key:
            return set()
        if key not in self.index.entities:
            self.unresolved.append({"intent_path": "/destination_id", "id": key})
            return set()
        found, frontier = {key}, [key]
        for _ in range(3):
            frontier = [
                c["value"]["entity_id"]
                for node in frontier
                for c in self.index.by_subject[node]
                if relation(c) in {"in_region", "near_city", "associated_with_place"}
                and c["value"]["kind"] == "entity_ref"
                and c["value"]["entity_id"].startswith("place:")
            ]
            found.update(frontier)
        return found

    def applies(self, claim):
        return policy.scope_state(claim["scope"], self.context, self.regions, self.month, self.year)

    def ready(self, claim):
        if claim["id"] not in self._ready:
            self._ready[claim["id"]] = claim_readiness(claim, self.index.sources, as_of=self.as_of)
        return self._ready[claim["id"]]

    def verified(self, claim):
        # A claim whose conditions are unmet or unknown cannot be asserted.
        return self.ready(claim)["status"] == "evidence_current" and self.applies(claim) == "applies"

    def ancestors(self, key):
        found, frontier = [], [key]
        for _ in range(3):
            frontier = [
                c["value"]["entity_id"]
                for node in frontier
                for c in self.index.by_subject[node]
                if relation(c) == "variant_of"
            ]
            found += [n for n in frontier if n not in found and n != key]
        return found

    def features(self, key, basis="general_knowledge"):
        """Supported features. Families do not lend sensory values to variants."""
        cache = (key, basis)
        if cache in self._features:
            return self._features[cache]
        dims, dietary, services = [], [], []
        entities = {key: {"certainty": "certain", "claim_ids": [], "verified": True, "basis": basis}}
        for parent in self.ancestors(key):
            entities[parent] = {
                "certainty": "certain",
                "verified": True,
                "basis": basis,
                "claim_ids": [c["id"] for c in self.index.by_subject[key] if relation(c) == "variant_of"],
            }
        frontier = [(key, "certain", [], True)]
        for hop in range(2):
            following = []
            for node, certainty, path, sure in frontier:
                for claim in self.index.by_subject[node]:
                    name, value = relation(claim), claim["value"]
                    if self.applies(claim) == "excluded":
                        continue
                    verified = sure and self.verified(claim)
                    if hop == 0 and value["kind"] == "sensory":
                        dims += [
                            {
                                "dimension": d,
                                "interval": v,
                                "claim_id": claim["id"],
                                "verified": verified,
                                "basis": basis,
                            }
                            for d, v in value["dimensions"].items()
                            if v
                        ]
                        for trait in [*value["aroma_ids"], *value["texture_ids"]]:
                            entities.setdefault(
                                trait,
                                {
                                    "certainty": "certain",
                                    "claim_ids": [claim["id"]],
                                    "verified": verified,
                                    "basis": basis,
                                },
                            )
                    elif value["kind"] == "dietary":
                        dietary.append((claim, verified))
                    elif hop == 0 and value["kind"] == "service":
                        services.append((claim, verified))
                    elif name in COMPONENT_LINKS:
                        target = value["entity_id"]
                        weak = "possible" in (COMPONENT_LINKS[name], certainty) or (
                            claim["assertion"] in {"possible", "disputed"}
                            and claim["predicate"] != "legacy_relation"
                            and claim["basis"] != "legacy_import"
                        )
                        ids = [*path, claim["id"]]
                        row = {
                            "certainty": "possible" if weak else "certain",
                            "claim_ids": ids,
                            "verified": verified,
                            "basis": basis,
                        }
                        old = entities.get(target)
                        if not old or (old["certainty"], not old["verified"]) > (
                            row["certainty"],
                            not verified,
                        ):
                            entities[target] = row
                        following.append((target, row["certainty"], ids, verified))
            frontier = following
        result = {
            "dims": policy.merge_dims(dims),
            "entities": entities,
            "dietary": dietary,
            "services": services,
        }
        self._features[cache] = result
        return result

    def restrictions(self, key):
        """Dish-level restriction screening; it can warn or prune, never clear."""
        features = self.features(key)
        text = " / ".join(name for _, name in self.index.entity_names(key))
        parts = {
            n: " / ".join(name for _, name in self.index.entity_names(n))
            for n in features["entities"]
            if n != key and n in self.index.entities and not n.startswith("sensory_descriptor:")
        }
        rows = []
        for rule in self.constraints:
            row = policy.check_text(rule, text)
            row.update(claim_ids=[], intent_path=rule["path"], hard=rule["hard"])
            for node, names in parts.items():
                feature = features["entities"][node]
                if row["outcome"] != "conflict" and (
                    node == rule.get("entity_id") or policy.word_hit(names, rule["words"])[0]
                ):
                    row.update(
                        outcome="conflict" if feature["certainty"] == "certain" else "requires_confirmation",
                        reason="component",
                        evidence=node,
                        claim_ids=feature["claim_ids"],
                    )
            for claim, _ in features["dietary"]:
                value = claim["value"]
                same = (
                    value["ingredient_id"] == rule.get("entity_id")
                    if value["restriction"] == "allergen"
                    else value["restriction"] == rule["key"]
                )
                if same and value["status"] in {"contains", "may_contain"} and row["outcome"] != "conflict":
                    row.update(
                        outcome="conflict" if value["status"] == "contains" else "requires_confirmation",
                        reason="dietary_claim",
                        evidence=claim["subject"],
                        claim_ids=[claim["id"]],
                    )
            rows.append(row)
        return rows

    def seeds(self):
        """Context values that may lead to food, each tied to an intent path."""
        context, rows = self.context, []

        def add(path, names, note=None):
            rows.extend((path, n, note) for n in names if n in self.index.entities)

        add("/destination_id", sorted(self.regions))
        add("/occasion_ids", context.get("occasion_ids") or [])
        add("/meal_period", [f"context_concept:{n}" for n in MEAL_CONCEPTS.get(context["meal_period"], [])])
        if self.month:
            add("/meal_at", [f"context_concept:{SEASONS[self.month - 1]}"])
        if context["party_size"] == 1:
            add("/party_size", ["context_concept:solo"])
        weather = context.get("weather")
        if weather:
            same_day = self.meal and parse_instant(weather["target_at"]).astimezone(self.zone).date() == self.meal.date()
            if not same_day:
                self.unknowns.append("weather_not_for_meal_date")
            else:
                if weather["basis"] == "climate_average":
                    self.unknowns.append("weather_is_climate_average")
                heat, wet = weather["temperature_c"], weather["humidity_percent"]
                if heat is not None and (heat <= 12 or heat >= 27):
                    add(
                        "/weather/temperature_c",
                        ["context_concept:" + ("cold" if heat <= 12 else "hot")],
                        weather["basis"],
                    )
                if wet is not None and (wet <= 40 or wet >= 75):
                    add(
                        "/weather/humidity_percent",
                        ["context_concept:" + ("dry" if wet <= 40 else "humid")],
                        weather["basis"],
                    )
        return rows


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


def evidence(request, claim):
    """Host-facing evidence row; unverified is stated on every claim."""
    state = request.ready(claim)
    scope = request.applies(claim)
    return {
        "claim_id": claim["id"],
        "subject": claim["subject"],
        "relation": relation(claim),
        "value": claim["value"],
        "assertion": claim["assertion"],
        "confidence": claim["confidence"],
        "verification": "current" if request.verified(claim) else "unverified",
        "reason_codes": state["reason_codes"] + ([f"scope_{scope}"] if scope != "applies" else []),
        "verified_at": claim["verified_at"],
        "freshness": claim["freshness"],
        "scope": claim["scope"],
        "exceptions": claim["exceptions"][:5],
        "source_ids": claim["source_ids"],
    }


def judge(request, key):
    """Preference and restriction verdict for one dish, with prune reasons."""
    features = request.features(key)
    wishes = [policy.assess_preference(event, features) for event in request.preferences]
    limits = request.restrictions(key)
    pruned, flags = [], []
    rejected = set(request.context["rejected_entity_ids"])
    for hit in sorted(rejected & {key, *request.ancestors(key)}):
        pruned.append(
            {
                "code": "rejected_by_user",
                "target": hit,
                "intent_path": "/rejected_entity_ids",
                "claim_ids": [],
                "verified": True,
            }
        )
    for row in wishes:
        if row["hard"] and row["outcome"] == "conflict":
            pruned.append(
                {
                    "code": "hard_preference_conflict",
                    "target": row["target"],
                    "intent_path": "/preferences",
                    "claim_ids": row["claim_ids"],
                    "verified": row["verified"],
                }
            )
        elif row["hard"] and (row["outcome"] != "match" or not row["verified"]):
            flags.append(
                {"code": "requires_confirmation", "target": row["target"], "intent_path": "/preferences"}
            )
    for row in limits:
        if row["hard"] and row["outcome"] == "conflict":
            pruned.append(
                {
                    "code": f"{row['type']}_conflict",
                    "target": row["key"],
                    "person": row["person"],
                    "intent_path": row["intent_path"],
                    "claim_ids": row["claim_ids"],
                    "evidence": row["evidence"],
                    "verified": all(request.verified(request.index.claims[c]) for c in row["claim_ids"]),
                }
            )
        elif row["outcome"] == "conflict":
            flags.append({"code": "disliked", "target": row["key"], "intent_path": row["intent_path"]})
        elif row["hard"]:
            flags.append(
                {"code": "requires_confirmation", "target": row["key"], "intent_path": row["intent_path"]}
            )
    for claim, verified in features["services"]:
        if claim["value"]["queue_type"] in {"walk_in_only", "ticket"}:
            flags.append(
                {
                    "code": claim["value"]["queue_type"],
                    "claim_ids": [claim["id"]],
                    "verified": verified,
                    "scope": "typical_not_venue_fact",
                }
            )
    return {"wishes": wishes, "limits": limits, "pruned": pruned, "flags": flags}


def _alternatives(request, key):
    rows = []
    for claim in [*request.index.by_subject[key], *request.index.by_object[key]]:
        name = relation(claim)
        if name not in ALTERNATIVE_LINKS or claim["value"]["kind"] != "entity_ref":
            continue
        # "lighter alternative" is directional; the reverse is not lighter.
        if (
            name == "lighter_alternative"
            or claim["legacy"]
            and claim["legacy"]["original_relation"] == "lighter_alternative"
        ):
            if claim["subject"] != key:
                continue
        other = claim["value"]["entity_id"] if claim["subject"] == key else claim["subject"]
        if other != key and other in request.index.entities and not judge(request, other)["pruned"]:
            rows.append(
                {
                    "id": other,
                    "labels": request.index.entities[other]["labels"],
                    "relation": name,
                    "claim_id": claim["id"],
                    "verified": request.verified(claim),
                }
            )
    return sorted({r["id"]: r for r in rows}.values(), key=lambda r: r["id"])[:4]


def _tokens(value):
    text = json.dumps(value, ensure_ascii=False)
    wide = sum(ord(c) > 0x2E7F for c in text)
    return wide + (len(text) - wide) // 4 + 1


def retrieve(index, context, *, as_of, terms=(), memory=(), taste=None):
    request = Request(index, context, as_of=as_of, memory=memory)
    exact, ambiguous = {}, []
    for key in context.get("craving_entity_ids") or []:
        if key in index.entities:
            exact[key] = ("/craving_entity_ids", 2.0)
    for term in terms:
        hits = index.resolve(term)
        if len(hits) > 1:
            ambiguous.append({"term": term, "candidates": hits})
        for hit in hits:
            exact.setdefault(hit["id"], ("terms", 2.0))
    lexical = dict(index.lexical(terms)) if terms else {}
    paths = _paths(request)
    support = {
        key: round(
            sum(
                (1.0 if len(row["claims"]) == 1 else 0.6)
                * (1.0 if all(request.verified(c) for c in row["claims"]) else 0.7)
                * _signal_weight(context, path, row)
                for path, row in rows.items()
            ),
            6,
        )
        for key, rows in paths.items()
    }
    explaining = context["intent"] in {"explain", "compare"}
    children = {}
    for key in exact:
        for claim in index.by_object[key]:
            if relation(claim) == "variant_of":
                children[claim["subject"]] = 1.0
    wanted = {}
    if request.preferences and not explaining:
        for key, entity in index.entities.items():
            if entity["kind"] in DISH_KINDS:
                fit, coverage = policy.weighted_fit(
                    [policy.assess_preference(e, request.features(key)) for e in request.preferences]
                )
                if coverage and fit > 0.5:
                    wanted[key] = round(fit, 4)
    if explaining or (exact and context["intent"] != "explore"):
        # A named food is a constraint on the answer, not one signal among many.
        pool = {**exact, **children, **{k: v for k, v in lexical.items() if not exact}}
    else:
        pool = {**exact, **children, **lexical, **support, **wanted}
    pool = {k for k in pool if explaining or index.entities[k]["kind"] in FOOD_KINDS}
    # Alcohol is offered when the user brings it up, never from season or place.
    asked = {*exact, *children, *lexical}
    pool = {
        k
        for k in pool
        if k in asked
        or not (
            index.entities[k]["kind"] in {"beverage", "venue_format", "service_style"}
            and any(
                relation(c) == "uses_ingredient" and c["value"]["entity_id"] == "ingredient:alcohol"
                for c in index.by_subject[k]
            )
        )
    }
    fused = policy.fuse(
        [
            {k: v for k, v in ranking.items() if k in pool}
            for ranking in ({k: v[1] for k, v in exact.items()}, children, lexical, support, wanted)
        ]
    )
    top = max(fused.values(), default=1)
    recent = set(context["recent_meal_ids"])
    rows, pruned = [], []
    for key in sorted(pool):
        verdict = judge(request, key)
        entity = index.entities[key]
        head = {
            "id": key,
            "kind": entity["kind"],
            "labels": entity["labels"],
            "label_gaps": [lang for lang, name in entity["labels"].items() if not name],
        }
        if verdict["pruned"] and not explaining:
            pruned.append({**head, "reasons": verdict["pruned"], "alternatives": _alternatives(request, key)})
            continue
        reasons, claims = [], []
        if key in exact:
            reasons.append(
                {"code": "requested_food", "intent_path": exact[key][0], "claim_ids": [], "verified": True}
            )
        for path, row in sorted(paths.get(key, {}).items()):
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
        for wish in verdict["wishes"]:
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
        if not claims or explaining:
            claims += index.by_subject[key]
        fit, coverage = policy.weighted_fit(verdict["wishes"])
        disliked = any(f["code"] == "disliked" for f in verdict["flags"])
        repeated = bool(recent & {key, *request.ancestors(key)})
        familiar = (
            taste.dish_bonus([n for _, n in index.entity_names(key)]) if taste and key not in exact else 0
        )
        score = (
            0.5 * fused.get(key, 0) / top
            + 0.5 * fit
            - (0.3 if disliked else 0)
            - (0.1 if repeated else 0)
            + familiar
        )
        if repeated:
            reasons.append(
                {
                    "code": "recently_eaten",
                    "intent_path": "/recent_meal_ids",
                    "claim_ids": [],
                    "verified": True,
                }
            )
        if familiar:
            reasons.append(
                {
                    "code": "taste_profile_pattern",
                    "intent_path": "taste_profile",
                    "claim_ids": [],
                    "verified": True,
                }
            )
        sensory = {
            d: {k: r[k] for k in ("interval", "verified", "claim_ids", "disputed")}
            for d, r in request.features(key)["dims"].items()
        }
        rows.append(
            {
                **head,
                "score": round(score, 4),
                "preference_coverage": round(coverage, 3),
                "sensory": sensory,
                "reasons": reasons,
                "flags": verdict["flags"],
                "alternatives": [],
                "_claims": list({c["id"]: c for c in claims}.values()),
            }
        )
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
    # No single dish family may crowd out the packet unless it was asked for.
    items, families = [], {}
    for row in rows:
        family = (request.ancestors(row["id"]) or [row["id"]])[-1]
        if families.get(family, 0) < (99 if exact else 3) and len(items) < PACKET["items"]:
            families[family] = families.get(family, 0) + 1
            items.append(row)
    used, share = {}, max(1, PACKET["claims"] // max(1, len(items)))
    for quota in (share, PACKET["claims"]):  # fair share first, then spare room
        for item in items:
            for claim in item["_claims"][:quota]:
                if claim["id"] in used or len(used) < PACKET["claims"]:
                    used[claim["id"]] = claim
    if explaining:
        for item in items:
            item["alternatives"] = _alternatives(request, item["id"])
    ids = {i["id"] for i in items}
    units = [u for u in index.explanations if ids & set(u["entity_ids"])]
    units.sort(key=lambda u: (u["language"] != context["language"], u["id"]))
    explanations = [
        {
            **{k: u[k] for k in ("id", "entity_ids", "claim_ids", "language", "sections")},
            "verified": u["review_status"] == "reviewed"
            and all(c in index.claims and request.verified(index.claims[c]) for c in u["claim_ids"]),
        }
        for u in units[: PACKET["explanations"]]
    ]
    cases = [
        {k: c[k] for k in ("id", "utterance", "acceptable_entity_ids", "forbidden_deductions", "correction")}
        for c in index.cases
        if ids & set(c["acceptable_entity_ids"]) or set(used) & set(c["relevant_claim_ids"])
    ]
    omitted = {
        "items": len(rows) - len(items),
        "explanations": len(units) - len(explanations),
        "cases": max(0, len(cases) - PACKET["cases"]),
        "pruned": max(0, len(pruned) - 12),
        "withheld_claims": index.withheld_claims,
    }
    total_claims = len({c["id"] for r in rows for c in r["_claims"]})
    clarification = None
    if request.conflicts:
        clarification = {"code": "conflicting_preferences", "details": request.conflicts}
    elif ambiguous:
        clarification = {"code": "ambiguous_term", "details": ambiguous}
    elif not items:
        clarification = {
            "code": "all_directions_pruned" if pruned else "missing_food_or_context",
            "details": [],
        }
    result = envelope(
        "retrieve",
        index,
        as_of,
        items=items,
        pruned=pruned[:12],
        explanations=explanations,
        cases=cases[: PACKET["cases"]],
        clarification=clarification,
        unknowns=sorted(set(request.unknowns)),
    )

    def finish():
        kept = {c["id"] for i in items for c in i["_claims"] if c["id"] in used}
        result["evidence"] = [evidence(request, used[k]) for k in sorted(kept)]
        cited = {s for row in result["evidence"] for s in row["source_ids"]}
        result["sources"] = [
            {k: index.sources[s][k] for k in ("id", "kind", "publisher", "title", "url")}
            for s in sorted(cited)
        ]
        return _tokens(
            {
                k: ([{x: y for x, y in i.items() if x != "_claims"} for i in v] if k == "items" else v)
                for k, v in result.items()
            }
        )

    size = finish()
    while size > PACKET["tokens"] and (
        result["cases"] or len(result["pruned"]) > 4 or len(items) > 1 or explanations
    ):
        if result["cases"]:
            result["cases"].pop()
            omitted["cases"] += 1
        elif len(result["pruned"]) > 4:
            result["pruned"].pop()
            omitted["pruned"] += 1
        elif len(explanations) > 1:
            explanations.pop()
            omitted["explanations"] += 1
        elif len(items) > 1:
            items.pop()
            omitted["items"] += 1
        else:
            explanations.pop()
            omitted["explanations"] += 1
        size = finish()
    omitted["claims"] = total_claims - len(result["evidence"])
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
                    "alternatives": [a for key in row["entity_ids"] for a in _alternatives(request, key)][:4],
                }
            )
        else:
            accepted.append(upgrade("direction", row))
    return accepted, rejected, [upgrade("direction", row) for row in directions]


def plan(index, context, directions, *, as_of, area=None, area_known=None, memory=(), provider="tabelog"):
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
