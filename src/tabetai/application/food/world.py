"""Destination food suggestions. Search terms never certify a menu or an allergy."""
from tabetai.domain import food_policy, food_situations, food_trends, market_trends
from tabetai.domain.regional_profiles import concerns, kind_of, names, profile, recipe_topic, restriction_eligible
from tabetai.domain.market_food import BUNDLED, Vocabulary
from tabetai.storage.food_knowledge import decode, validate_search_pack
from tabetai.storage.food_catalog import entity_labels, exact_label, lexical_fallback, lexical_matches


def release(fetch=None):
    if not fetch:
        return BUNDLED, "bundled"
    raw = fetch(BUNDLED.revision)
    if raw == b"":
        return BUNDLED, "current"
    if raw:
        try:
            data = decode(raw.decode("utf-8"))
            validate_search_pack(data)
            updated = Vocabulary(data)
            if updated.revision > BUNDLED.revision and BUNDLED.entities.keys() <= updated.entities.keys() and (
                BUNDLED.markets.keys() <= updated.markets.keys()
            ):
                return updated, "shared"
        except (ValueError, RecursionError, OverflowError):
            pass
    return BUNDLED, "fallback"


def _label_fallback(actual, requested, disclose):
    if disclose and actual != requested:
        return {"name_language": actual, "name_fallback": True}
    return {}


def describe(book, key, market, language, *, profile_view=None, disclose_label_fallback=False):
    row = book.entities[key]
    labels = row["labels"]
    base = language.split("-")[0]
    actual = language if labels.get(language) else base if labels.get(base) else "en"
    return {**profile(key, view=profile_view), "id": key, "name": book.label(key, language), "parents": row["parents"],
            "search": book.word(key, market), "tags": sorted(book.features(key) - book.lineage[key]),
            **_label_fallback(actual, language, disclose_label_fallback)}


def resolve(book, market, terms, language, *, profile_view=None, disclose_label_fallback=False):
    """Expose imported lexical matches separately. A name match never promotes a draft claim."""
    legacy = lexical_matches(terms)
    results = []
    for term in terms:
        key = book.identify(term, market)
        match = (describe(book, key, market, language, profile_view=profile_view,
                          disclose_label_fallback=disclose_label_fallback) if key in book.entities else None)
        candidates = []
        for ident in legacy[term]:
            label = entity_labels(ident).get(language)
            candidate = {"id": ident, "kind": ident.split(":", 1)[0],
                         "name": label, "language": language if label else None,
                         "evidence": "names_only"}
            if not label:
                name, actual = lexical_fallback(ident, term)
                candidate.update(fallback_name=name, fallback_language=actual)
            candidates.append(candidate)
        results.append({"term": term, "entity": match, "legacy_ids": legacy[term],
                        "lexical_candidates": candidates})
    return {"matches": results}


def _label(labels, language):
    base = language.split("-")[0]
    near = "zh-CN" if language in ("zh", "zh-SG", "zh-Hans") else "zh-TW" if base == "zh" else base
    actual = language if labels.get(language) else near
    return (labels[actual], actual) if labels.get(actual) else None


def with_names(directions, market, language, *, disclose_label_fallback=False):
    """Add the reader's word to each rising dish: the search word stays in the language of the country."""
    rising = [row["keyword"] for row in directions if row["scope"] == "trend"]
    known = lexical_matches(rising) if rising else {}
    named = []
    for row in directions:
        if row["scope"] == "trend":
            own = market_trends.watched().get(market, {}).get(row["keyword"], {}).get("labels", {})
            label = _label(own, language) or next(
                (found for key in known[row["keyword"]] if (found := _label(entity_labels(key), language))), None)
            if label and label[0] != row["keyword"]:
                row = {**row, "name": label[0], **_label_fallback(label[1], language, disclose_label_fallback)}
        named.append(row)
    return named


def suggestions(book, destination, language, *, events=(), rules=(), taste=None, topic=None, trends=(),
                profile_view=None, disclose_label_fallback=False):
    market = destination["market"]
    pack = book.markets.get(market)
    if not pack:
        return {"status": "unsupported_market", "directions": []}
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
            label = exact_label(term, "ingredient", "zh-TW")
            if label:
                recipe_query = field + ":" + label
    if rules or any(event["direction"] == "avoid" for event in events):
        trends = ()  # Nobody has checked what a rising dish contains.
    if food_trends.asked(topic):
        return {"status": "ok" if trends else "no_match", "requires_menu_check": True, "dietary_status": "unverified",
                "situation": {"id": "trending", "scope": "trend", "confirm": "menu"},
                "directions": with_names([market_trends.direction(row, market) for row in trends[:5]], market, language,
                                         disclose_label_fallback=disclose_label_fallback)}
    situation, fitting = food_situations.dishes(topic, market)
    wish = food_situations.identify(topic or "")
    if topic and not recipe_query and not situation:
        topic = topics.get(topic.strip().casefold()) or book.identify(topic, market)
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
    ranked = []
    for key in fitting or pack["picks"]:
        features = book.features(key)
        if strict and (not profile(key, view=profile_view) or not restriction_eligible(key, view=profile_view)):
            continue  # No profile, or source example without exclusion coverage.
        if any(names(key, food, view=profile_view) for food in unknown):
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
        for event in events:
            target = event["target"].removeprefix("food:")
            matched = book.identify(target, market) in features or target in features
            wants = event["direction"] != "avoid"
            if food_policy.is_hard(event) and matched != wants:
                rejected = True
                break
            if matched:
                score += (1 if wants else -1) * food_policy.STRENGTH[event["strength"]]
        if not rejected:
            item = describe(book, key, market, language, profile_view=profile_view,
                            disclose_label_fallback=disclose_label_fallback)
            item["scope"] = "city" if key in local else "market"
            ranked.append((score, item))
    ranked.sort(key=lambda pair: -pair[0])
    directions = [item for _, item in ranked[:4]]
    if wish:
        directions = with_names(market_trends.join(wish, directions, trends, market), market, language,
                                disclose_label_fallback=disclose_label_fallback)
    pending = pending or any(row.get("recipe", {}).get("check_scope") == "example_only" for row in directions)
    return {"status": "ok" if directions else "no_match", "requires_menu_check": pending,
            "dietary_status": "unverified", **({"situation": situation} if situation else {}),
            **({"not_filtered": unknown} if unknown else {}),
            "directions": directions}
