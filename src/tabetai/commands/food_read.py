"""Read-only SQLite guide/resolve composition, independent of venue evaluation."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import re

from tabetai.application.food import guide as food_guide
from tabetai.domain import food_situations, food_trends, market_trends
from tabetai.providers.geography.tabelog_areas import AREA_NAMES, area_path, require_one_place


@contextmanager
def _catalog_view(options):
    """Pin a single verified database for this operation; no network by default."""
    from tabetai.knowledge.catalog import bundled_catalog

    preview = getattr(options, "knowledge_db", None)
    selected = None
    provenance = {"status": "bundled", "channel": "bundled"}
    if preview is not None:
        from tabetai.knowledge.preview import load_local_preview

        result = load_local_preview(preview, cache_dir=getattr(options, "knowledge_cache", None))
        selected = result.catalog
        provenance = {"status": result.status, "reason": result.reason,
                      **({"fallback": "bundled"} if selected is None else {})}
    elif getattr(options, "refresh", False):
        from tabetai.providers import food_release

        provenance = food_release.refresh_status()
    catalog = selected if selected is not None else bundled_catalog()
    source = "local_preview" if selected is not None else "bundled"
    provenance.update(channel=catalog.channel, sequence=catalog.sequence,
                      db_sha256=catalog.db_sha256, manifest_sha256=catalog.manifest_sha256)
    try:
        yield catalog, source, provenance
    finally:
        if selected is not None:
            selected.close()


def _world(options):
    from tabetai.providers import markets

    area = getattr(options, "area", None)
    destination = markets.resolve_destination(area, options.market)
    if getattr(options, "date", None):
        date.fromisoformat(options.date)
    with _catalog_view(options) as (catalog, source, provenance):
        return _world_answer(options, destination, catalog, source, provenance)


def _world_answer(options, destination, catalog, source, provenance):
    from tabetai.application.food import world
    from tabetai.domain.food_policy import active_preferences
    from tabetai.domain.market_food import vocabulary_for
    from tabetai.domain.regional_profiles import CatalogProfileView

    market = destination["market"]
    book = vocabulary_for(catalog, market)
    profile_view = CatalogProfileView(catalog, market)
    language = options.language or book.markets.get(market, {}).get("language", "en")
    result = {"schema_version": 3, "revision": catalog.revision, "source": source, "market": market,
              "evidence": "search_only", "operation": options.food_cmd, "knowledge": provenance}
    if options.food_cmd == "resolve":
        return result | world.resolve(book, market, options.term, language, profile_view=profile_view,
                                      disclose_label_fallback=True, catalog=catalog,
                                      reference_examples=getattr(options, "reference_examples", False))
    events, rules, taste = [], [], None
    if options.personalize and not options.no_memory:
        people = {person.removeprefix("member:") for person in options.person or ["user"]}
        from tabetai.application.food import memory as food_memory

        store = food_memory.Preferences(options.preferences)
        events, conflicts = active_preferences(
            [e for e in store.show()["preferences"] if e["member_id"].removeprefix("member:") in people], store.now)
        if conflicts:
            return result | {"status": "conflicting_preferences", "directions": []}
        rules = store.constraints(tuple(people), options.override_dislike)
        if "user" in people:
            taste = food_memory.taste(food_memory.History(options.consent_file, options.profile_file),
                                      food_memory.Feedback(options.feedback_file))
    guidance = _guide_context(options, destination, catalog, language,
                              constrained=bool(rules or events or taste))
    # Japan has an existing local knowledge context and its own wishes.
    # With a restriction, neither unfiltered regional prose nor trends can
    # establish that a venue excludes an ingredient.
    regional = {}
    if market == "JP" and not rules and not any(event["direction"] == "avoid" for event in events):
        regional = _japan_regional_context(options, catalog)
        answer = _japan_wish(options, catalog=catalog)
        if answer:
            return result | {"status": "ok" if answer["directions"] else "no_match", "requires_menu_check": True,
                             "dietary_status": "unverified", **answer,
                             "directions": world.with_names(answer["directions"], market, language,
                                                            disclose_label_fallback=True, catalog=catalog)} | regional | guidance
    trends = []
    if market in market_trends.MARKETS and options.topic:
        today = datetime.now(timezone(timedelta(hours=9))).date()
        trends = market_trends.latest(market, [market_trends.bundled(market, catalog=catalog)], today,
                                      catalog=catalog)
    return result | world.suggestions(book, destination, language, events=events, rules=rules,
                                      taste=taste, topic=options.topic, trends=trends, profile_view=profile_view,
                                      disclose_label_fallback=True, catalog=catalog) | regional | guidance


def _guide_context(options, destination, catalog, language, *, constrained=False):
    """Same pinned context advice as ordinary recommend; no provider access.

    Named food topics only receive exactly matching context. The old guide's
    directions, recipe cautions and user preference behavior are untouched.
    """
    if getattr(options, "context_mode", None) == "off":
        return {}
    from tabetai.application.food.context_guidance import (
        context_scope, exact_subject, no_guidance, now_utc, read_context_guidance)
    from tabetai.domain.meal_context import MealContext
    from tabetai.providers.markets import verified_context_scope
    from tabetai.storage.food_repository import FoodRepository
    from tabetai.knowledge.db_schema import CatalogError
    import sqlite3

    def output(guidance):
        return {"context_guidance": guidance.summary(), "context_directions": list(guidance.directions)}

    if constrained:
        return output(no_guidance("explicit_constraints_preserved"))
    # An explicitly selected local preview can demonstrate lexical and
    # dossier changes, but has no installed authority for actionable
    # reviewed or provisional directions. Never mix another release's
    # contextual evidence into a preview or imply that its empty advisory
    # set is a verified absence of local evidence.
    if catalog.trusted_provisional_claims is not True:
        return output(no_guidance("context_preview_untrusted", release_sha256=catalog.db_sha256))
    scope, regions = context_scope(getattr(options, "area", None), destination,
                                   scope_resolver=verified_context_scope)
    # Do not inherit an implicit Japan default without actual place or an
    # explicitly requested market; only proven scopes can retrieve rows.
    if not destination.get("timezone") or not (scope or getattr(options, "market", None)):
        return output(no_guidance("context_destination_unknown"))
    repository = FoodRepository(catalog)
    topic = getattr(options, "topic", None)
    try:
        subject = exact_subject(repository, topic) if topic else None
    except (CatalogError, sqlite3.Error, OSError):
        return output(no_guidance("context_catalog_unavailable"))
    given_date = getattr(options, "date", None)
    context = MealContext.from_validated({
        "market": destination["market"], "timezone": destination["timezone"],
        "destination_id": scope, "meal_period": "unknown",
        "occasion_ids": tuple(dict.fromkeys(getattr(options, "occasion_id", None) or ())),
        "preferences": [], "restriction_ids": [],
    }, as_of=now_utc(), region_ids=regions, explicit_food=bool(topic),
        local_date=date.fromisoformat(given_date) if given_date else None)
    guidance = read_context_guidance(repository, context=context, language=language,
                                    subject_filter=(subject,) if subject else () if topic else None)
    return output(guidance)


def _japan_regional_context(options, catalog):
    """One already-bundled Japan locality/month or topic, not a new food fact.

    The original historical reference is English and was not editorially
    reviewed. Keep it separate from search identities, recipe examples and
    restriction evaluation. No untrusted local preview can supply this prose.
    """
    if (getattr(catalog, "trusted_dietary_policy", False) is not True
            or not (options.area or options.topic) or food_trends.asked(options.topic)):
        return {}
    text = catalog.japan_knowledge()
    try:
        if options.topic:
            context = food_guide.topic(text, options.topic, require_unique=True)
        else:
            area = options.area
            # The world route has already validated the market and entire
            # destination. Use the first exact known JP locality for the
            # regional reference when it has an explicit country qualifier.
            if not area_path(area):
                parts = [part.strip() for part in re.split(r"[,、]", area)]
                first, *qualifiers = parts
                if area_path(first) and all(area_path(part) or part.casefold() in {"jp", "japan", "日本", "일본"}
                                            for part in qualifiers):
                    area = first
            context = _japan_local(options, text, area)
    except food_guide.GuideError:
        return {}  # Unknown locality/topic is not a regional claim.
    return {"regional_context": {"source": "bundled_japan_knowledge", "scope": "legacy_regional_context",
                                 "evidence": "legacy_unreviewed", "language": "en", "translation_status": "original",
                                 "dietary_status": "unverified", "confirm_with_venue": True, **context}}


def _japan_wish(options, *, catalog):
    """Dishes in Japan for a known wish, or None for an unrelated topic."""
    popular = food_trends.asked(options.topic)
    if not popular and not (options.topic and food_situations.identify(options.topic, catalog=catalog)):
        return None
    require_one_place(options.area)
    today = datetime.now(timezone(timedelta(hours=9))).date()
    trends = food_trends.latest([food_trends.bundled(catalog=catalog)], today)
    if popular:
        return {"situation": {"id": "trending", "scope": "trend", "confirm": "menu"},
                "directions": [food_trends.direction(row) for row in trends[:5]]}
    situation, directions = food_situations.in_japan(
        options.topic, (area_path(options.area) or "").split("/")[0] or None, catalog=catalog)
    return situation and {"situation": situation, "directions": food_trends.join(situation["id"], directions, trends)}


def _guide(options):
    from tabetai.domain.destination import destination
    if options.market or options.language or options.personalize or destination(options.area):
        return _world(options)
    # The Japan local/topic guide is retained, but reads only its own verified
    # database row (not host Markdown files or the full culinary catalogue).
    with _catalog_view(options) as (catalog, source, provenance):
        text = catalog.japan_knowledge()
        answer = _japan_guide(options, text, catalog)
        if getattr(options, "occasion_id", None):
            from tabetai.providers.markets import resolve_destination
            from tabetai.application.food.context_guidance import no_guidance
            try:
                resolved = resolve_destination(options.area, getattr(options, "market", None))
            except ValueError:
                missing = no_guidance("context_destination_unknown")
                guidance = {"context_guidance": missing.summary(), "context_directions": []}
            else:
                guidance = _guide_context(options, resolved, catalog, getattr(options, "language", None) or "ja")
            if getattr(options, "context_mode", None) != "off":
                answer = {**answer, **guidance}
        if getattr(options, "knowledge_db", None) is not None or options.refresh:
            return {**answer, "source": source, "knowledge": provenance}
        return answer


def _japan_guide(options, text, catalog):
    if options.topic:
        require_one_place(options.area)
        wish = _japan_wish(options, catalog=catalog)
        if not wish:
            return food_guide.topic(text, options.topic)
        if food_trends.asked(options.topic):
            return wish
        try:
            section = food_guide.topic(text, options.topic)
        except food_guide.GuideError:
            section = {}
        return {**wish, **section}
    require_one_place(options.area)
    return _japan_local(options, text, options.area)


def _japan_local(options, text, area):
    day = date.fromisoformat(options.date) if options.date else datetime.now(timezone(timedelta(hours=9))).date()
    prefecture = (area_path(area) or "").split("/")[0] or None
    places = {prefecture, *(name for path, names in AREA_NAMES.items() if path.split("/")[0] == prefecture
                            for name in names if name.isascii())} - {None}
    return food_guide.local(text, day.month, area=area, prefecture=prefecture, places=places)

def uses_catalog(options):
    """Validate mutually exclusive read modes before selecting a knowledge engine."""
    if options.food_cmd not in ("guide", "resolve", "paths"):
        return False
    local = getattr(options, "knowledge_db", None)
    if getattr(options, "knowledge_cache", None) is not None and local is None:
        raise ValueError("--knowledge-cache requires --knowledge-db")
    if local is not None and options.refresh:
        raise ValueError("--knowledge-db cannot be combined with --refresh")
    if options.food_cmd == "paths":
        if options.refresh or getattr(options, "knowledge_cache", None) is not None:
            raise ValueError("Food paths is offline and read-only; no refresh or cache writes")
        return True
    if options.food_cmd == "guide":
        return True
    explicit_catalog = (options.market or options.language or options.refresh or local is not None
                        or getattr(options, "reference_examples", False))
    editorial = options.corpus or options.allow_draft or options.as_of
    if explicit_catalog and editorial:
        raise ValueError("SQLite vocabulary lookup cannot use editorial corpus flags")
    return not editorial


def read_food(options):
    """Read one already-validated bundled/local-preview operation."""
    if options.food_cmd == "paths":
        return _paths(options)
    return _guide(options) if options.food_cmd == "guide" else _world(options)


def _paths(options):
    """Read-only explicit graph entry sharing the verified catalog and geography."""
    from tabetai.application.food.context_guidance import context_scope, now_utc
    from tabetai.application.food.paths import paths
    from tabetai.domain.meal_context import MealContext
    from tabetai.providers.markets import resolve_destination, verified_context_scope
    from tabetai.storage.food_repository import FoodRepository

    destination = resolve_destination(options.area, options.market)
    scope, regions = context_scope(options.area, destination, scope_resolver=verified_context_scope)
    # An unknown local scope must not become an invented city or hemisphere.
    with _catalog_view(options) as (catalog, source, provenance):
        if options.date and not destination.get("timezone"):
            return {"schema_version": 1, "operation": "paths", "mode": "shadow", "rank_impact": "none",
                    "status": "unsupported", "paths": [], "provisional_directions": [],
                    "knowledge": provenance, "unknowns": ["graph_destination_timezone_unknown"]}
        context = MealContext.from_validated({
            "market": destination["market"], "timezone": destination.get("timezone") or "UTC",
            "destination_id": scope, "occasion_ids": options.occasion_id or (),
        }, as_of=options.as_of or now_utc(), region_ids=regions,
           local_date=date.fromisoformat(options.date) if options.date else None)
        config = catalog.market_config(context.market) or {}
        result = paths(FoodRepository(catalog), context=context, term=options.term,
                       intent=options.intent, language=options.language or config.get("language", "en"),
                       dimension=options.dimension, maximum=options.max_level)
        result["catalog_selection"] = provenance
        return result
