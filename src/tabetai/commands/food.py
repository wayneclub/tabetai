"""Command wiring for food reasoning, personal memory and visit history."""

from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path

from tabetai.domain.platforms import DEFAULT
from tabetai.application.food import (
    evaluation as food_evaluation,
    guide as food_guide,
    memory as food_memory,
    planning as food_planning,
    retrieval as food_retrieval,
)
from tabetai.application.food.cards import write_cards
from tabetai.application.food.request import FoodError, envelope
from tabetai.domain import food_situations, food_trends, market_trends
from tabetai.domain.food import parse_instant
from tabetai.providers.accounts import visits
from tabetai.providers.geography.tabelog_areas import AREA_NAMES, area_path, require_one_place
from tabetai.storage import private_file
from tabetai.storage.food_catalog import names_index
from tabetai.storage.food_index import PACKAGED, CorpusError, FoodIndex, corpus_path
from tabetai.storage.food_knowledge import decode

MAX_INPUT = 1024 * 1024


def _read(path):
    path = Path(path)
    if path.stat().st_size > MAX_INPUT:
        raise FoodError("invalid_input", "Input file is too large")
    try:
        return decode(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise FoodError("invalid_input", f"Input is not valid JSON: {error}") from error


def _history(options):
    return food_memory.History(options.consent_file, options.profile_file)


def run_history(options, stdin=None):
    state = _history(options)
    if options.action is None and not options.revoke and options.envelope_stdin:
        # Keep the existing envelope and single-read CLI contract.
        from tabetai.providers.accounts.history import history

        if state.consent()["status"] in {"declined", "revoked"}:
            return state.refuse()

        def summarize_visits(rows):
            # Preserve the browser envelope parser while sharing one consent and profile format.
            if options.save_profile and not state.granted():
                return state.refuse()
            visits = [
                {
                    "venue": row["_name_hint"],
                    "date": row["date"],
                    "status": row["status"],
                    "cuisines": row["genres"],
                    "price_jpy": row["price"],
                    "prefecture": next(iter(row["areas"]), None),
                }
                for row in rows
            ]
            if not options.save_profile:
                from tabetai.domain.taste import derive_profile

                profile = derive_profile(visits, state.today)
                return {
                    "profile": profile,
                    "status": "ok" if profile["visits_analyzed"] else "no_usable_visits",
                }
            saved = state.analyze(visits, {})
            return {
                "profile_saved": str(state.profile_path) if saved.get("profile_saved") else False,
                "status": saved["status"],
            }

        if options.consent and options.save_profile and not state.granted():
            state.set_consent("granted")
        return history(options, stdin=stdin, summarize_visits=summarize_visits)
    if options.action is None and options.revoke:
        return {"revoked": True, **state.set_consent("revoked")}
    if options.action == "status":
        return state.status()
    if options.action == "consent":
        return state.set_consent(
            {"yes": "granted", "no": "declined", "later": "later", "revoke": "revoked"}[options.answer]
        )
    if options.action == "forget":
        return state.forget()
    if options.action == "exclude":
        return state.exclude(options.cuisine)
    if options.action == "show":
        return {**state.status(), "profile": state.profile()}
    # Consent is checked before stdin, a cookie, page or booking record is touched.
    save = options.action == "fetch" or options.save_profile
    allowed = state.granted
    if options.action is None and options.consent and state.status()["may_offer"]:
        if save:
            state.set_consent("granted")
        else:

            def allowed():
                return state.granted() or state.status()["may_offer"]

    if not allowed():
        return state.refuse()
    try:
        if options.text_stdin or options.html_stdin:
            rows = visits.parse_page(visits.read_stdin(stdin), options.visited_list)
            info = {"pages": 1, "stopped": None, "more_pages": False}
        elif options.html_file:
            rows = []
            for name in options.html_file:
                if Path(name).stat().st_size > visits.MAX_BYTES:
                    raise visits.HistoryUnavailable("response_too_large")
                rows += visits.parse_page(
                    Path(name).read_text(encoding="utf-8", errors="ignore"), options.visited_list
                )
            info = {"pages": len(options.html_file), "stopped": None, "more_pages": False}
        else:
            rows, info = visits.fetch_history(
                url=options.url,
                cookie_file=options.cookie_file,
                cookie_stdin=options.cookie_stdin,
                stdin=stdin,
                max_pages=options.max_pages,
                visited_list=options.visited_list,
                allowed=allowed,
            )
    except visits.HistoryUnavailable as error:
        return {
            "status": error.code,
            "fetched": False,
            "login_required": error.code == "login_required",
            "profile_changed": False,
        }
    extra = [] if options.with_bookings is None else food_memory.bookings_rows(options.with_bookings or None)
    result = state.analyze(rows, info, bookings=extra, save=save, allowed=allowed)
    if options.action is None and result.get("fetched"):
        from tabetai.providers.accounts.history import taste_profile

        legacy = [
            {
                "date": row["date"],
                "status": row["status"],
                "genres": row["cuisines"],
                "_name_hint": row["venue"],
                "price": row.get("price_jpy"),
                "areas": [row["prefecture"]] if row.get("prefecture") else [],
            }
            for row in rows
            if row.get("date")
        ]
        result.update(
            taste_profile=taste_profile(legacy, state.today), pages_fetched=info["pages"], consent=True
        )
        if result.get("profile_saved"):
            result["profile_saved"] = str(state.profile_path)
    if not rows:
        result["parse_warning"] = (
            "no visit rows recognised; the page layout may have changed. Do not invent history."
        )
    return result


def _personal(options):
    if options.no_memory:
        return [], None
    people = tuple(options.person or ["user"])
    rules = food_memory.Preferences(options.preferences).constraints(people, options.override_dislike)
    taste = food_memory.taste(_history(options), food_memory.Feedback(options.feedback_file))
    return rules, taste


def _emit(result, out):
    if not out:
        return result
    private_file.save(out, result)
    return {
        k: result.get(k) for k in ("status", "operation", "corpus_version", "corpus_status", "clarification")
    } | {"out": str(out)}


def _assets():
    """The folder of the skill files: in the repository, or the installed skill itself."""
    root = Path(__file__).resolve().parents[3]
    return root / "integrations/muse" if (root / "integrations/muse").is_dir() else root


def _market_view(options, market):
    """Select an explicit local release once; preserve the existing public V2 path."""
    from tabetai.application.food import world

    directory = getattr(options, "market_pack_dir", None)
    if directory is None:
        from tabetai.providers import food_release

        book, source = world.release(food_release.read if options.refresh else None)
        return book, source, None, {}
    from tabetai.application.food.market_release_reader import load_market_release, local_reader
    from tabetai.domain.market_food import BUNDLED
    from tabetai.domain.regional_profiles import MarketProfileView

    loaded = load_market_release(market, local_reader(directory),
                                 cache_dir=getattr(options, "market_pack_cache", None))
    provenance = {"mode": "local_canary", "market": market, "status": loaded.status, "reason": loaded.reason}
    pair = loaded.pair
    if pair is None:
        provenance["fallback"] = "bundled"
        return BUNDLED, "bundled", None, {"market_pack": provenance}
    provenance.update(sequence=pair.sequence, manifest_sha256=pair.manifest_sha256,
                      core_sha256=pair.core_sha256, market_sha256=pair.market_sha256)
    return pair.vocabulary, "local_market_pack", MarketProfileView(market, pair.profiles), {"market_pack": provenance}


def _world(options):
    from tabetai.application.food import world
    from tabetai.domain.food_policy import active_preferences
    from tabetai.providers import markets

    area = getattr(options, "area", None)
    destination = markets.resolve_destination(area, options.market)
    market = destination["market"]
    if getattr(options, "date", None):
        date.fromisoformat(options.date)
    book, source, profile_view, provenance = _market_view(options, market)
    local_pack = bool(provenance)
    language = options.language or book.markets.get(market, {}).get("language", "en")
    result = {"schema_version": 2, "revision": book.revision, "source": source, "market": market,
              "evidence": "search_only", "operation": options.food_cmd, **provenance}
    if options.food_cmd == "resolve":
        return result | world.resolve(book, market, options.term, language, profile_view=profile_view,
                                      disclose_label_fallback=local_pack)
    events, rules, taste = [], [], None
    if options.personalize and not options.no_memory:
        people = {person.removeprefix("member:") for person in options.person or ["user"]}
        store = food_memory.Preferences(options.preferences)
        events, conflicts = active_preferences(
            [e for e in store.show()["preferences"] if e["member_id"].removeprefix("member:") in people], store.now)
        if conflicts:
            return result | {"status": "conflicting_preferences", "directions": []}
        rules = store.constraints(tuple(people), options.override_dislike)
        if "user" in people:
            taste = food_memory.taste(_history(options), food_memory.Feedback(options.feedback_file))
    # Japan has its own trends and situations. With a restriction they stay out: nobody has checked what is in them.
    if market == "JP" and not rules and not any(event["direction"] == "avoid" for event in events):
        answer = _japan_wish(options, bundled_only=local_pack)
        if answer:
            return result | {"status": "ok" if answer["directions"] else "no_match", "requires_menu_check": True,
                             "dietary_status": "unverified", **answer,
                             "directions": world.with_names(answer["directions"], market, language,
                                                            disclose_label_fallback=local_pack)}
    trends = []
    if market in market_trends.MARKETS and options.topic:
        # The trends count weeks up to today in the country, and learning runs on the clock of Japan.
        today = datetime.now(timezone(timedelta(hours=9))).date()
        feeds = [market_trends.bundled(market)]
        if not local_pack:
            from tabetai.providers import food_trend_feed

            feeds.append(food_trend_feed.read(market))
        trends = market_trends.latest(market, feeds, today)
    return result | world.suggestions(book, destination, language, events=events, rules=rules,
                                      taste=taste, topic=options.topic, trends=trends, profile_view=profile_view,
                                      disclose_label_fallback=local_pack)


def _japan_wish(options, *, bundled_only=False):
    """Dishes in Japan for a known wish or for what is popular, or None for any other topic."""
    popular = food_trends.asked(options.topic)
    if not popular and not (options.topic and food_situations.identify(options.topic)):
        return None
    require_one_place(options.area)
    today = datetime.now(timezone(timedelta(hours=9))).date()
    feeds = [food_trends.bundled()]
    if not bundled_only:
        from tabetai.providers import food_trend_feed

        feeds.append(food_trend_feed.read())
    trends = food_trends.latest(feeds, today)
    if popular:
        return {"situation": {"id": "trending", "scope": "trend", "confirm": "menu"},
                "directions": [food_trends.direction(row) for row in trends[:5]]}
    situation, directions = food_situations.in_japan(
        options.topic, (area_path(options.area) or "").split("/")[0] or None)
    return situation and {"situation": situation, "directions": food_trends.join(situation["id"], directions, trends)}


def _guide(options):
    from tabetai.domain.destination import destination
    if (options.market or options.language or options.refresh or options.personalize
            or getattr(options, "market_pack_dir", None) is not None or destination(options.area)):
        return _world(options)
    text = (_assets() / "FOOD-KNOWLEDGE.md").read_text(encoding="utf-8")
    if options.topic:
        require_one_place(options.area)
        wish = _japan_wish(options)
        if not wish:
            return food_guide.topic(text, options.topic)
        if food_trends.asked(options.topic):
            return wish
        try:
            section = food_guide.topic(text, options.topic)
        except food_guide.GuideError:
            section = {}
        return {**wish, **section}
    day = date.fromisoformat(options.date) if options.date else datetime.now(timezone(timedelta(hours=9))).date()
    require_one_place(options.area)
    prefecture = (area_path(options.area) or "").split("/")[0] or None
    # The file is in English: a prefecture is meant by its own name and by its towns.
    places = {prefecture, *(name for path, names in AREA_NAMES.items() if path.split("/")[0] == prefecture
                            for name in names if name.isascii())} - {None}
    return food_guide.local(text, day.month, area=options.area, prefecture=prefecture, places=places)


def _index(options, as_of):
    directory = corpus_path(options.corpus)
    if directory or not options.allow_draft or (PACKAGED / "manifest.json").exists():
        return FoodIndex.open(directory, as_of=as_of, allow_draft=options.allow_draft)

    # Only an explicit draft run may read the editorial sources. An installed copy holds the names alone.
    checkout = Path(__file__).resolve().parents[3]
    if not (checkout / "editorial/food-authoring").is_dir():
        if options.food_cmd == "resolve":
            return names_index()
        raise CorpusError("corpus_missing", "This copy holds food names only. Draft knowledge stays in the repository")
    # The explicit developer-only fallback uses the same manifest/path checks
    # as the authoring command. Installed bundles do not ship editorial/tools.
    import importlib.util
    import sys
    from tempfile import TemporaryDirectory
    from tabetai.storage.food_import import import_topology

    registry = checkout / "tools/food_authoring_registry.py"
    spec = importlib.util.spec_from_file_location("_tabetai_local_authoring_registry", registry)
    if spec is None or spec.loader is None:
        raise CorpusError("corpus_missing", "Run the food knowledge draft builder in the repository")
    module = importlib.util.module_from_spec(spec)
    previous = sys.modules.get(spec.name)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        inputs = module.load_authoring(checkout)
    finally:
        if previous is None:
            sys.modules.pop(spec.name, None)
        else:
            sys.modules[spec.name] = previous
    with TemporaryDirectory(prefix="tabetai-food-") as temp:
        path = Path(temp) / "draft"
        # Pin the source snapshot clock so a later evaluation can verify the plan hash.
        import_topology(
            inputs.topology_path,
            [],
            path,
            as_of="2026-12-22T13:40:53Z",
            labels_path=inputs.labels_path,
            draft_paths=inputs.draft_paths,
        )
        return FoodIndex.open(path, as_of=as_of, allow_draft=True)


def _route(context, japan_known):
    from tabetai.providers.markets import resolve_destination, route

    if not isinstance(context, dict):
        raise FoodError("invalid_context", "Expected a meal context")
    market = context.get("market", "JP")
    if market == "JP":
        return DEFAULT, japan_known
    if not isinstance(market, str):
        raise FoodError("invalid_context", "Expected a destination market")

    def known(area):
        destination = resolve_destination(area, market)
        if destination["timezone"] and context.get("timezone") != destination["timezone"]:
            raise FoodError("invalid_context", "Meal time zone does not match the destination")
        return True

    return route(market, "discover").direct[0], known


def run_food(options, *, catalog, area_known, render_card):
    if options.food_cmd in ("guide", "resolve"):
        local = getattr(options, "market_pack_dir", None)
        if getattr(options, "market_pack_cache", None) is not None and local is None:
            raise ValueError("--market-pack-cache requires --market-pack-dir")
        if local is not None and options.refresh:
            raise ValueError("--market-pack-dir cannot be combined with --refresh")
    if options.food_cmd == "guide":
        return _guide(options)
    if options.food_cmd == "resolve" and (options.market or options.language or options.refresh
                                               or getattr(options, "market_pack_dir", None) is not None):
        if options.corpus or options.allow_draft or options.as_of:
            raise ValueError("Public vocabulary lookup cannot use editorial corpus flags")
        return _world(options)
    if options.food_cmd == "preference":
        store = food_memory.Preferences(options.file)
        if options.action == "record":
            return store.record(_read(options.input), consent=options.agreed, replaces=options.replaces)
        if options.action == "remove":
            return store.remove(options.id)
        if options.action == "check-menu":
            return food_memory.check_menu(store.constraints(tuple(options.person or ["user"])), options.item)
        return store.show()
    if options.food_cmd == "feedback":
        store = food_memory.Feedback(options.file)
        if options.action == "eligible":
            from tabetai.domain.local_day import today_in
            from tabetai.providers import registry
            return store.eligible(food_memory.bookings_rows(options.bookings), mark=options.mark,
                                  day_at=lambda row: today_in(registry.zone(row)))
        if options.action == "record":
            return store.record(_read(options.input))
        if options.action == "remove":
            return store.remove(options.id)
        if options.action in {"opt-out", "opt-in"}:
            return store.opt(options.action == "opt-out")
        return {
            "feedback": store.data["feedback"],
            "opted_out": store.data["opted_out"],
            "note": food_memory.NOTE,
        }

    as_of = options.as_of or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        parse_instant(as_of)
    except ValueError as error:
        raise FoodError("invalid_input", f"--as-of: {error}") from error
    try:
        index = _index(options, as_of)
    except CorpusError as error:
        raise FoodError(error.code, str(error), fallback="recommend") from error
    if options.food_cmd == "resolve":
        rows = [
            {
                "term": t,
                "candidates": index.resolve(t),
                "similar": [
                    {"id": k, "labels": index.entities[k]["labels"]} for k, _ in index.lexical([t], 5)
                ]
                if not index.resolve(t)
                else [],
            }
            for t in options.term
        ]
        return envelope(
            "resolve", index, as_of, "ok" if all(r["candidates"] for r in rows) else "partial", terms=rows
        )
    memory, taste = _personal(options)
    if options.food_cmd == "retrieve":
        return _emit(
            food_retrieval.retrieve(
                index, _read(options.context), as_of=as_of, terms=options.term, memory=memory, taste=taste
            ),
            options.out,
        )
    if options.food_cmd == "plan":
        context = _read(options.context)
        provider, area_known = _route(context, area_known)
        return _emit(
            food_planning.plan(
                index,
                context,
                _read(options.directions),
                provider=provider,
                as_of=as_of,
                area=options.area,
                area_known=area_known,
                memory=memory,
            ),
            options.out,
        )
    supplied = _read(options.plan)
    if not isinstance(supplied, dict) or supplied.get("schema_version") != 2:
        raise FoodError("plan_stale", "Rebuild the plan with food plan before evaluation")
    provider, area_known = _route(supplied.get("context"), area_known)
    if supplied.get("provider") != provider:
        raise FoodError("plan_stale", "Destination provider changed. Rebuild the plan")
    if provider != DEFAULT:
        from tabetai.providers import registry
        catalog = registry.resolve(provider).catalog
    result, trace, picked, args = food_evaluation.evaluate(
        index,
        supplied,
        catalog=catalog(),
        as_of=as_of,
        memory=memory,
        taste=taste,
        area_known=area_known,
        limit=options.limit,
        locale=options.locale,
    )
    out = Path(options.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o700)
    result["trace_file"] = str(out / "decision-trace.json")
    if options.cards:
        summary, strings = write_cards(result, picked, args, out, render_card)
        private_file.save(out / "recommend-summary.json", summary)
        private_file.save(out / "strings-to-translate.json", strings)
        result["cards"] = {
            "summary_json": str(out / "recommend-summary.json"),
            "count": len(picked),
            "strings_to_translate": str(out / "strings-to-translate.json"),
        }
    private_file.save(out / "decision-trace.json", trace)
    private_file.save(out / "food-evaluation.json", result)
    return result


def execute(options):
    """Only load evaluation dependencies for an explicit food command."""
    from tabetai.presentation.muse.recommendation import _render_card
    from tabetai.providers import registry

    provider = registry.resolve(None, None)
    return run_food(
        options,
        catalog=provider.catalog,
        area_known=lambda area: provider.catalog().area_known(area),
        render_card=_render_card,
    )
