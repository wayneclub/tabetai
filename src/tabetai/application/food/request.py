"""One validated meal intent joined with one corpus: what applies, what a food contains and what rules it out.

No network, no free-text parsing and no user-facing prose. Results carry
reason codes, intent paths, claim IDs and explicit unknowns for the host.
"""

from zoneinfo import ZoneInfo

from tabetai.domain import food_policy as policy
from tabetai.domain.food import claim_readiness, parse_instant
from tabetai.storage.food_index import relation
from tabetai.storage.food_knowledge import upgrade, validate_record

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


def alternatives(request, key):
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
