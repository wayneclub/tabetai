"""Command wiring for food reasoning, personal memory and visit history."""

from datetime import datetime, timezone
import os
from pathlib import Path

from tabetai.domain.platforms import DEFAULT
from tabetai.application.food import (
    memory as food_memory,
)
from tabetai.application.food.request import FoodError, envelope
from tabetai.domain.food import parse_instant
from tabetai.providers.accounts import visits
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



def _index(options, as_of):
    directory = corpus_path(options.corpus)
    if directory and Path(directory).is_file():
        raise CorpusError("corpus_missing", "Legacy food reasoning requires a validated JSON corpus directory; use recommend --meal-context for reviewed SQLite context")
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
    from tabetai.commands.food_read import read_food, uses_catalog

    if uses_catalog(options):
        return read_food(options)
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
        rows = []
        for term in options.term:
            candidates = index.resolve(term)
            rows.append({
                "term": term,
                "candidates": candidates,
                "similar": [
                    {"id": key, "labels": index.entities[key]["labels"]}
                    for key, _ in index.lexical([term], 5)
                ] if not candidates else [],
            })
        return envelope(
            "resolve", index, as_of, "ok" if all(r["candidates"] for r in rows) else "partial", terms=rows
        )
    memory, taste = _personal(options)
    if options.food_cmd == "retrieve":
        from tabetai.application.food import retrieval as food_retrieval

        return _emit(
            food_retrieval.retrieve(
                index, _read(options.context), as_of=as_of, terms=options.term, memory=memory, taste=taste
            ),
            options.out,
        )
    if options.food_cmd == "plan":
        from tabetai.application.food import planning as food_planning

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
    from tabetai.application.food import evaluation as food_evaluation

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
        from tabetai.application.food.cards import write_cards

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
    """Only load venue/renderer dependencies for commands that need them."""
    from tabetai.commands.food_read import read_food, uses_catalog

    if uses_catalog(options):
        return read_food(options)
    if options.food_cmd not in ("plan", "evaluate"):
        return run_food(options, catalog=None, area_known=None, render_card=None)
    from tabetai.providers import registry

    provider = registry.resolve(None, None)
    render_card = None
    if options.food_cmd == "evaluate" and options.cards:
        from tabetai.presentation.muse.recommendation import _render_card

        render_card = _render_card
    return run_food(
        options,
        catalog=provider.catalog,
        area_known=lambda area: provider.catalog().area_known(area),
        render_card=render_card,
    )
