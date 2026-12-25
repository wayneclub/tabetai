"""Command wiring for food reasoning, personal memory and visit history."""

from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path

from tabetai.application.food import (
    evaluation as food_evaluation,
    guide as food_guide,
    memory as food_memory,
    retrieval as food_retrieval,
)
from tabetai.application.food.retrieval import FoodError
from tabetai.domain.food import parse_instant
from tabetai.providers.accounts import visits
from tabetai.providers.geography.tabelog_areas import AREA_NAMES, area_path, require_one_place
from tabetai.storage import private_file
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


def _guide(options):
    text = (_assets() / "FOOD-KNOWLEDGE.md").read_text(encoding="utf-8")
    if options.topic:
        return food_guide.topic(text, options.topic)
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

    # Only an explicit draft run may read the bundled editorial sources.
    from tempfile import TemporaryDirectory
    from tabetai.storage.food_import import import_topology

    knowledge = PACKAGED.parent
    with TemporaryDirectory(prefix="tabetai-food-") as temp:
        path = Path(temp) / "draft"
        # Pin the source snapshot clock so a later evaluation can verify the plan hash.
        import_topology(
            _assets() / "FOOD-TOPOLOGY.json",
            [],
            path,
            as_of="2026-12-22T13:40:53Z",
            labels_path=knowledge / "labels/food-labels-draft.json",
            draft_paths=[knowledge / "drafts"],
        )
        return FoodIndex.open(path, as_of=as_of, allow_draft=True)


def run_food(options, *, catalog, area_known, render_card):
    if options.food_cmd == "guide":
        return _guide(options)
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
            return store.eligible(food_memory.bookings_rows(options.bookings), mark=options.mark)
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
        return food_retrieval.envelope(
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
        return _emit(
            food_retrieval.plan(
                index,
                _read(options.context),
                _read(options.directions),
                as_of=as_of,
                area=options.area,
                area_known=area_known,
                memory=memory,
            ),
            options.out,
        )
    result, trace, picked, args = food_evaluation.evaluate(
        index,
        _read(options.plan),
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
        summary, strings = food_evaluation.write_cards(result, picked, args, out, render_card)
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
