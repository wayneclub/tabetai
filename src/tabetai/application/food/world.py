"""Destination food suggestions. Search terms never certify a menu or an allergy."""
from tabetai.domain import food_policy, food_situations, food_trends, market_trends
from tabetai.domain.regional_profiles import (concerns, kind_of, mentions_ingredient_label, names, profile,
                                               recipe_topic, restriction_eligible)
from tabetai.storage.food_repository import FoodRepository


def describe(book, key, market, language, *, profile_view=None, disclose_label_fallback=True, catalog=None, label=None):
    """A search direction, with actual label evidence and a scoped example only."""
    if catalog is None:
        catalog = getattr(book, "catalog", None)
    if profile_view is None and catalog is not None:
        from tabetai.domain.regional_profiles import CatalogProfileView
        profile_view = CatalogProfileView(catalog, market, disclose=False)
    row = book.entities[key]
    if label is None:
        label = FoodRepository(catalog).display_label(key, language)
    return {**profile(key, view=profile_view), "id": key, **label,
            "parents": row["parents"], "search": book.word(key, market),
            "tags": sorted(book.features(key) - book.lineage[key]), "evidence": "search_only"}


def resolve(book, market, terms, language, *, profile_view=None, disclose_label_fallback=True, catalog=None,
            reference_examples=False):
    """Resolve canonical identities, not a market-default search route."""
    if catalog is None:
        catalog = getattr(book, "catalog", None)
    repository = FoodRepository(catalog)
    results = []
    for term in terms:
        candidates = [{**match, **repository.display_label(match["id"], language, term=term)}
                      for match in repository.resolve_identity(term)]
        entity = None
        if len(candidates) == 1:
            candidate = candidates[0]
            key = candidate["id"]
            if candidate["evidence"] == "search_only" and key in book.entities:
                entity = describe(book, key, market, language, profile_view=profile_view,
                                  catalog=catalog, label=candidate)
            else:
                # An imported match stays names-only even when an approved
                # same relationship points to a core concept.
                entity = dict(candidate)
        result = {"term": term, "status": "resolved" if entity else "ambiguous" if candidates else "not_found",
                  "entity": entity, "candidates": [] if entity else candidates}
        if reference_examples:
            result["reference_examples"] = (repository.reference_examples(entity["id"], term, market)
                                            if entity is not None and catalog is not None else [])
        results.append(result)
    return {"matches": results}


def _watch_label(labels, language, keyword, *, fallback=False):
    """A trend's own language-tagged name; do not substitute Chinese locales."""
    from tabetai.knowledge.language import canonical_locale
    requested = canonical_locale(language)
    base = requested.split("-")[0]
    actual = next((tag for tag in (requested, base if base != "zh" else None)
                   if tag and labels.get(tag)), None)
    if actual is None and fallback:
        actual = next((tag for tag in ("en", *sorted(labels)) if labels.get(tag)), None)
    if actual is None:
        return None
    return {"name": labels[actual], "name_language": actual, "name_fallback": actual != requested or requested == "und",
            "name_source": {"ref_id": keyword, "evidence": "trend_label"}}


def with_names(directions, market, language, *, disclose_label_fallback=True, catalog=None):
    """Localize a trend's own label or one unambiguous catalogue identity."""
    if not any(row["scope"] == "trend" for row in directions):
        return directions
    watched = market_trends.watched(market, catalog=catalog)
    repository = FoodRepository(catalog)
    named = []
    for row in directions:
        if row["scope"] == "trend":
            keyword = row["keyword"]
            labels = watched.get(keyword, {}).get("labels", {})
            label = _watch_label(labels, language, keyword)
            if label is None:
                hits = repository.resolve_identity(keyword)
                if len(hits) == 1:
                    label = repository.display_label(hits[0]["id"], language, term=keyword)
                else:
                    # The original keyword may itself have one attested
                    # language even when its culinary identity is ambiguous.
                    locales = {word["language"] for hit in hits for ref in hit["matched_refs"]
                               for word in ref["matched_names"] if word["language"] != "und"
                               and word["role"] in {"label", "alias"} and word["text"] == keyword}
                    actual = next(iter(locales)) if len(locales) == 1 else "und"
                    from tabetai.knowledge.language import canonical_locale
                    label = _watch_label(labels, language, keyword, fallback=True) or {
                        "name": keyword, "name_language": actual,
                        "name_fallback": actual != canonical_locale(language) or actual == "und",
                        "name_source": {"ref_id": keyword, "evidence": "trend_keyword"}}
            row = {**row, **label}
        named.append(row)
    return named

def suggestions(book, destination, language, *, events=(), rules=(), taste=None, topic=None, trends=(),
                profile_view=None, disclose_label_fallback=False, catalog=None):
    market = destination["market"]
    pack = book.markets.get(market)
    if not pack:
        return {"status": "unsupported_market", "directions": []}
    if catalog is None:
        catalog = getattr(book, "catalog", None)
    if profile_view is None:
        from tabetai.domain.regional_profiles import CatalogProfileView
        if catalog is None:
            from tabetai.knowledge.catalog import bundled_catalog
            catalog = bundled_catalog()
        profile_view = CatalogProfileView(catalog, market, disclose=False)
    repository = FoodRepository(catalog)
    area = {str(destination.get(field) or "").casefold() for field in ("area", "city")}
    local = {key for city, ids in pack["cities"].items() if city.casefold() in area for key in ids}
    # Only the destination resolver may identify an explicit qualified
    # locality. Its exact mapped picks rank ahead of the parent city.
    locality = str(destination.get("locality") or "").casefold()
    specific = {key for city, ids in pack["cities"].items() if city.casefold() == locality for key in ids}
    local.update(specific)
    topics = {"飲品": "drink", "飲料": "drink", "饮品": "drink", "饮料": "drink", "drinks": "drink",
              "beverages": "drink", "음료": "drink", "甜點": "dessert", "甜點心": "dessert", "디저트": "dessert",
              "早餐": "breakfast", "小吃": "snack", "咖啡": "coffee", "茶飲": "tea", "酒類": "alcohol"}
    recipe_query = topic.replace("：", ":") if topic and (":" in topic or "：" in topic) else None
    if recipe_query:
        field, _, term = recipe_query.partition(":")
        # Typical examples use zh-TW prose. Expand only an unambiguous
        # canonical ingredient label for substring search over that prose.
        # Do not match precaution/check fields or infer recipe ingredients.
        if field in ("ingredients", "食材") and term.strip():
            label = repository.exact_label(term, "ingredient", "zh-TW")
            if label:
                recipe_query = field + ":" + label
    restricted_preview = (catalog is not None and getattr(catalog, "trusted_dietary_policy", False) is not True
                          and bool(rules or any(event["direction"] == "avoid" and food_policy.is_hard(event) for event in events)))
    if rules or any(event["direction"] == "avoid" for event in events):
        trends = ()  # Nobody has checked what a rising dish contains.
    if food_trends.asked(topic):
        return {"status": "ok" if trends else "no_match", "requires_menu_check": True, "dietary_status": "unverified",
                "situation": {"id": "trending", "scope": "trend", "confirm": "menu"},
                **({"restriction_status": "unreviewed_preview"} if restricted_preview else {}),
                "directions": with_names([market_trends.direction(row, market) for row in trends[:5]], market, language,
                                         disclose_label_fallback=disclose_label_fallback, catalog=catalog)}
    situation, fitting = food_situations.dishes(topic, market, catalog=catalog) if topic else (None, ())
    wish = food_situations.identify(topic, catalog=catalog) if topic else None
    if topic and not recipe_query and not situation:
        topic = topics.get(topic.strip().casefold()) or book.route_query(topic, market)
        topic = {"清淡": "light", "清爽": "light", "暖胃": "warming", "濃郁": "rich",
                 "辣": "spicy"}.get(topic, topic)
        wish = wish or ("sweet_break" if topic == "dessert" else None)
    avoid = {"no_pork": "pork", "no_raw": "raw", "no_alcohol": "alcohol", "no_alliums": "alliums", "dairy": "milk"}
    strict = [rule["key"] for rule in rules] + [
        food_policy.constraint("allergy", e["target"].removeprefix("food:"), source="memory")["key"]
        for e in events if e["direction"] == "avoid" and food_policy.is_hard(e)]
    # An allergy to cheese rules out milk. A dislike of cheese only rules out dishes that name it.
    mild = {rule["key"] for rule in rules if not rule["hard"] and kind_of(rule["key"]) != rule["key"]}
    blocked = {avoid.get(key) or (None if key in mild else kind_of(key)) or key for key in strict}
    unknown = [key for key in dict.fromkeys(rule["key"] for rule in rules)
               if key in mild or key not in avoid and key not in food_policy.RESTRICTIONS and not kind_of(key)]
    # A specific ingredient outside the precaution list can still have one
    # exact names-only label in the language of the example prose. Use that
    # positive text evidence only to exclude, not to claim the absence of an
    # allergen or to remove the original not_filtered/confirmation notice.
    translated_unknown = tuple(dict.fromkeys(label for key in unknown
        if (label := repository.exact_label(key, "ingredient", "zh-TW", allow_ref_id=True)) and label != key))
    if blocked & {"vegetarian", "vegan"}:
        blocked.update({"meat", "beef", "chicken", "pork", "seafood", "grilled_meat"})
    if "vegan" in blocked:
        blocked.update({"milk", "egg", "honey", "dairy"})
    if blocked & {"halal", "pregnancy_guidance"}:
        blocked.add("alcohol")
    if "halal" in blocked:
        blocked.add("pork")
    if "shellfish" in blocked:
        blocked.add("crustacean")  # In English the word means shrimp and crab as well.
    pending = bool(recipe_query or unknown) or any(rule["hard"] for rule in rules) or any(food_policy.is_hard(e) for e in events)
    if restricted_preview:
        return {"status": "no_match", "requires_menu_check": True, "dietary_status": "unverified",
                "restriction_status": "unreviewed_preview", "directions": [],
                **({"situation": situation} if situation else {}), **({"not_filtered": unknown} if unknown else {})}
    event_ids = []
    for event in events:
        target = event["target"].removeprefix("food:")
        wants = event["direction"] != "avoid"
        if target in book.entities:
            candidates = {target}
        else:
            identities = repository.resolve_identity(target)
            candidates = {row["id"] for row in identities if row["id"] in book.entities}
            if wants:
                # An ambiguous name or a market default is not a positive
                # preference match. Only a unique identity can add a bonus.
                candidates = candidates if len(identities) == 1 else set()
            else:
                # A routing default can be a reason to exclude, not evidence
                # that an ambiguous label names one dish. Keep avoidance at
                # least as conservative as before.
                candidates.add(book.route_query(target, market))
        event_ids.append((event, target, wants, candidates))
    ranked = []
    for key in fitting or pack["picks"]:
        features = book.features(key)
        if strict and (not profile(key, view=profile_view) or not restriction_eligible(key, view=profile_view)):
            continue  # No profile, or source example without exclusion coverage.
        if (any(names(key, food, view=profile_view) for food in unknown)
                or any(mentions_ingredient_label(key, label, view=profile_view) for label in translated_unknown)):
            continue
        if recipe_query and not recipe_topic(key, recipe_query, view=profile_view):
            continue
        if (topic and not recipe_query and not situation and topic not in features) or (features | concerns(key, view=profile_view)) & blocked:
            continue
        if "alcohol" in features and topic not in (key, "alcohol", "cocktail"):
            continue
        score = 2 if key in specific else 1 if key in local else 0
        if taste:
            score += taste.bonus(sorted(book.lineage[key]))[0]
        rejected = False
        for event, target, wants, candidates in event_ids:
            matched = bool(candidates & features) or target in features
            if food_policy.is_hard(event) and matched != wants:
                rejected = True
                break
            if matched:
                score += (1 if wants else -1) * food_policy.STRENGTH[event["strength"]]
        if not rejected:
            ranked.append((score, key))
    ranked.sort(key=lambda pair: -pair[0])
    # Only localize the four actual directions, not every eligible candidate.
    directions = [{**describe(book, key, market, language, profile_view=profile_view,
                              disclose_label_fallback=disclose_label_fallback, catalog=catalog),
                   "scope": "city" if key in local else "market"}
                  for _, key in ranked[:4]]
    if wish:
        directions = with_names(market_trends.join(wish, directions, trends, market, catalog=catalog), market, language,
                                disclose_label_fallback=disclose_label_fallback, catalog=catalog)
    pending = pending or any(row.get("recipe", {}).get("check_scope") == "example_only" for row in directions)
    return {"status": "ok" if directions else "no_match", "requires_menu_check": pending,
            "dietary_status": "unverified", **({"situation": situation} if situation else {}),
            **({"not_filtered": unknown} if unknown else {}),
            "directions": directions}
