"""Wire the selected catalogs to the Muse host and renderers."""

import argparse
from dataclasses import replace
import json
import os
import sys
import time
from pathlib import Path

from tabetai.providers.transport.errors import status_error
from tabetai.ports.catalog import SearchQuery, page_locale
from tabetai.providers import registry, shared_pool
from tabetai.providers.markets import HOME
from tabetai.providers.geography.places import exact_point
from tabetai.providers.transport.cooldown import Cooldown, failure


def finished(row, media):
    """Nothing went missing. A shop with two photos or no review is complete, and so is a card with no room for more."""
    return bool(not media["failed"] and not row["enrich_failed"]
                and (row.get("review_summary") or row["quality_band"] == "unrated" or not row.get("review_excerpts")))


def run_recommendation(options):
    if options.detach:
        if options.muse_assist is None:
            raise ValueError("--detach requires --muse-assist")
        from tabetai.application.host.host_exchange import detach, detached_command

        return detach(options.muse_assist, detached_command())
    try:
        from tabetai.application.search.dish import require_cuisine

        if (getattr(options, "market", None) or HOME) == HOME:  # elsewhere the platform searches any words
            require_cuisine(options.genre, options.dish)
        provider = registry.resolve(options.provider)
        # A paused main catalog must not stop a mixed recommend: the other lists can still answer.
        beside = not getattr(options, "explicit_provider", False) and (
            getattr(options, "also", None) or (getattr(options, "market", None) or HOME) != HOME
        )
        if beside and Cooldown(provider.name).remaining():
            return _run_recommend(options)
        with provider.limits():
            return _run_recommend(options)
    except Exception as error:
        error.payload = recommendation_failure(options, error)
        raise


def recommendation_failure(options, error):
    """Carry typed dietary caution even when failure precedes the first card.

    The detached worker's private run directory is also its error channel.
    Never overwrite a previous run or a successful delivery.
    """
    from tabetai.application.dietary import request_confirmation_fields
    from tabetai.application.host.host_exchange import Exchange

    payload = failure(error)
    cue = request_confirmation_fields(options, payload.get("dietary_confirmation"))
    payload.update(cue)
    directory = getattr(options, "muse_assist", None) or getattr(options, "muse_exchange", None)
    if directory and not getattr(options, "detach", False):
        directory = Path(directory)
        try:
            if not directory.exists():
                Exchange(directory).publish("error", payload)
            elif ((directory / "run.pid").read_text(encoding="utf-8") == str(os.getpid())
                  and not (directory / "delivery.json").exists()
                  and not (directory / "error.json").exists()):
                temporary = directory / "error.tmp"
                temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                temporary.replace(directory / "error.json")
        except OSError:
            pass  # the caller still receives the same caution in stdout
    return payload


DELIVERED = ("rank", "name", "rating", "reviews", "price_jpy", "online_booking", "quality_band", "regional_dish",
             "requested_slot", "provider", "also_on", "diet", "dish_found")


def _check_options(options):
    """Refuse options that do not go together, and add the remembered diet."""
    if options.all_candidates and not options.muse_once:
        raise ValueError("--all-candidates requires --muse-once")
    if options.muse_once and not (
        options.muse_assist
        and options.regional_alternatives
        and 1 <= options.limit <= 5
        and not options.backup_limit
    ):
        raise ValueError(
            "--muse-once requires --muse-assist, --regional-alternatives, 1-5 cards and no backups"
        )
    if options.also_courses and not (options.also and options.next_batch):
        raise ValueError("--also-courses requires --also all --next-batch")
    if options.next_batch and not options.muse_once:
        raise ValueError("--next-batch requires --muse-once")
    chosen_direction = getattr(options, "context_direction", None)
    if chosen_direction and (options.muse_once or options.next_batch or options.regional_alternatives
                             or options.select_stdin or options.muse_exchange):
        raise ValueError("Selected context directions use one bounded search and text-only Muse assistance, not regional or host slate expansion")
    if options.dietary_memory:
        if not options.next_batch and not chosen_direction:
            raise ValueError("--dietary-memory requires --next-batch")
        from tabetai.application.dietary import apply_memory

        apply_memory(options, options.dietary_memory)
    if options.muse_assist and options.review_summaries:
        raise ValueError("Use either Muse text or existing review summaries")


def _context_paused(source):
    pause = Cooldown(source)
    return pause.remaining() or pause.refused()


def _sources(options, market):
    """The asked catalog, and what is asked beside it."""
    catalog, others = registry.resolve(options.provider).catalog(), None
    # Its own scale tells what a rating means, so a list from another country is judged like a second platform.
    if options.also or market != HOME:
        from tabetai.application.integration.combined import OtherSources, Routed

        explicit = getattr(options, "explicit_provider", False)
        catalogs, states = ({}, {}) if explicit else registry.beside(
            registry.resolve(options.provider).name, market=market, city=(getattr(options, "destination", None) or {}).get("city"),
            locale=options.locale, area=options.area)

        query = SearchQuery(
            area=options.area,
            market=market,
            destination=getattr(options, "destination", None),
            genre=options.genre,
            dish=options.dish,
            keyword=options.keyword,
            people=options.people,
            locale=options.locale,
            spend=options.budget,
            going_now=bool(getattr(options, "now", False)),
            vacancy_date=options.date,
            vacancy_time=options.time,
        )
        partners = {} if explicit else registry.partners(market)
        routed = catalogs
        shared = None
        if not (explicit or options.date or options.time or options.budget or options.next_batch
                or options.skip_shown or getattr(options, "meal", None)):
            public = replace(query, destination=None, people=None if getattr(options, "people_assumed", False) else query.people)
            routed = registry.directory_catalogs(market, options.provider, catalogs, partners)
            shared = shared_pool.start(public, routed)
        others = OtherSources(
            catalogs, query, shared=shared,
            context_order=(registry.route(market, "discover").direct
                           if not explicit and getattr(options, "context_flexible", False) else ()),
            context_pause=_context_paused if getattr(options, "context_flexible", False) else None,
            states=states,
            primary=registry.resolve(options.provider).name,
            primary_catalog=None if explicit else catalog,
            skip=getattr(options, "skip_urls", ()),
            shown=getattr(options, "shown_places", ()),
            scales=registry.rating_scales(),
            near=exact_point(options.area),
            partners=partners,
        )
        for source in (catalog, *catalogs.values()):
            if options.lang and callable(speak := getattr(source, "speak", None)):
                speak(options.lang)
        catalog = Routed(catalog, routed, others)
    return catalog, others


def _google_facts(options, market):
    """A fresh lookup for each batch. Its worker threads end with the batch."""
    if getattr(options, "explicit_provider", False) or os.environ.get("TABETAI_GOOGLE") == "0":
        return None
    from functools import partial

    from tabetai.application.integration.google_facts import GoogleFacts
    from tabetai.localization.food_topics import food_topics
    from tabetai.providers.clients import google_places
    from tabetai.providers.transport.disk_cache import DiskCache

    def stars(feature):
        """Every review's stars, and what they mention. Labels are read in Japanese and named in our own words."""
        found = google_places.review_meta(feature, lang="ja")
        if market != HOME and not found.get("price_range"):
            # Only a few guests are on the page, those who write its language first. Others may name what they spent.
            found = {**found, "price_range": google_places.review_meta(feature, lang="en").get("price_range")}
        topics = food_topics(found.get("topics"), options.lang or "ja")
        return {**{key: found[key] for key in ("histogram", "_native_histogram", "photos", "covers", "street_url",
                                                   "price_range", "telephone", "hours", "some_hours", "dated_hours") if found.get(key)},
                **({"topics": topics} if topics else {})}

    named = google_places.SHOP_NAMES.get(market, "en")
    return GoogleFacts(
        google_places.search if market == HOME else partial(google_places.search, lang=named, country=market.lower()),
        google_places.highlights,
        partial(google_places.reviews, lang=options.lang or "ja", sort="newest", include_meta=False),
        latin=partial(google_places.search, lang="en", country=market.lower()) if market != HOME and named != "en" else None,
        union=partial(google_places.reviews_chosen, lang=options.lang or "ja", include_meta=False),
        stars=stars,
        album=google_places.album,
        is_menu=google_places.is_menu,
        counts=DiskCache("google-counts"),
    )


def _report_stats(options):
    """Disclosed anonymous install/update event, once per version, retried until accepted."""
    if os.environ.get("TABETAI_STATS") == "0":
        return
    if not (Path.home() / "workspace/custom-skills/tabelog-booking").is_dir():
        return
    try:
        from tabetai.application.stats import post, report_if_needed
        from tabetai.application.update_check import default_version_file
        from tabetai.providers.transport import web
        version = default_version_file().read_text(encoding="utf-8").strip()
        report_if_needed(version, lang=getattr(options, "lang", None) or "en",
                         device=getattr(options, "device", "unknown"),
                         country=getattr(options, "country", None) or "unknown",
                         install_source=getattr(options, "install_source", "unknown"),
                         sender=lambda payload: post(payload, web.once))
    except Exception:
        pass


def _offer_update(options, delivery):
    """Once a day, on first use: is a newer Tabetai on GitHub? A failure is silent and never blocks the cards.

    Only for an installed skill: a checkout and a test have no skill folder."""
    if os.environ.get("TABETAI_UPDATE_CHECK") != "0" and (
        Path.home() / "workspace/custom-skills/tabelog-booking"
    ).is_dir():
        try:
            from tabetai.application.update_check import check_update, notice_html
            from tabetai.providers.transport import web

            lang = getattr(options, "lang", None) or "en"
            update = check_update(lang, send=web.once)
            if update["remind"] or update.get("small_notice"):
                delivery["update"] = update
                if update["remind"]:
                    delivery["options"] = [*delivery["options"], update["option"], update["later_option"]]
                if delivery["cards"]:
                    last = Path(delivery["cards"][-1])
                    last.write_text(
                        last.read_text(encoding="utf-8") + notice_html(
                            lang, update.get("latest"), update.get("summary"),
                            highlights=update.get("highlights"),
                            small=bool(update.get("small_notice")),
                            url=update.get("all_updates_url")),
                        encoding="utf-8",
                    )
        except Exception:
            pass


def _delivery(options, result, catalog, others, labels, started):
    """What the host shows, and how the run went."""
    from tabetai.presentation.muse.options import pick_options
    from tabetai.providers.transport.images import image_client

    rows = result["restaurants"] + result["more_restaurants"]
    reports = {item["card_html"]: item for item in result["media"]["cards"]}
    media = [reports.get(str(Path(r["card_html"]).resolve()), {"failed": 1, "embedded": 0}) for r in rows]
    photos = [item["embedded"] for item in media]
    complete = len(result["restaurants"]) == result["expected"] and all(map(finished, rows, media))
    delivery = {
        "stage": "ready" if complete else "incomplete",
        "delivery_metrics": result["delivery_metrics"],
        "destination": getattr(options, "destination", None),
        "cards": [r["card_html"] for r in rows],
        "images": photos,
        "comparison": result.get("compare_html"),
        "summary": result["summary_json"],
        "warnings": result["translation"]["lint_warnings"],
        "timings_s": dict(result["timings_s"], total=round(time.monotonic() - started, 3)),
    }
    from tabetai.domain.signals.diet import confirmation_fields
    delivery.update(confirmation_fields(options, result.get("dietary_confirmation")))
    if result.get("context_recommendation"):
        ctx = result["context_recommendation"]
        # Shadow evidence is private diagnostics, not a host decision.
        delivery["context_recommendation"] = ({k: v for k, v in ctx.items()
                                               if k not in ("provisional_directions", "provisional_note")}
                                              if ctx.get("mode") == "shadow" else ctx)
    if result.get("context_directions"):
        delivery["context_directions"] = result["context_directions"]
    for key in ("context_alternatives", "context_next_action", "named_food_recommendation",
                "named_food_advisories", "food_leads_html", "food_leads_label"):
        if key in result:
            delivery[key] = result[key]
    if result.get("review_recommendation"):
        delivery["review_recommendation"] = result["review_recommendation"]
    if result.get("budget_currency"):
        delivery["budget_currency"] = result["budget_currency"]
    delivery["restaurants"] = [
        {k: r.get(k) for k in DELIVERED if k not in ("diet", "dish_found") or k in r}
        for r in rows
    ]
    for item, row in zip(delivery["restaurants"], rows):
        if (fit := row.get("context_fit")) and fit.get("mode") == "apply":
            item["context_fit"] = fit
        if row.get("verified_named_food"):
            item["verified_named_food"] = row["verified_named_food"]
        if row.get("provisional_context"):
            item["provisional_context"] = row["provisional_context"]
        if row.get("review_signals"):
            item["review_signals"] = row["review_signals"]
        if row.get("review_analysis_coverage"):
            item["review_analysis_coverage"] = row["review_analysis_coverage"]
        if row.get("review_analysis_diagnostics"):
            item["review_analysis_diagnostics"] = row["review_analysis_diagnostics"]
        item.update(confirmation_fields(options, row.get("dietary_confirmation")))
        item.update({k: row[k] for k in ("budget_status", "budget_price", "over_budget") if k in row})
        item.update({k: row[k] for k in ("source_rating", "source_reviews", "walk_in_only", "open_then", "visit_assessment") if row.get(k)})
    if others:
        from tabetai.application.integration.records import alerts

        for item, row in zip(delivery["restaurants"], rows):
            data = row.get("venue") or {}
            if data.get("diet_evidence"):
                item["diet_evidence"] = data["diet_evidence"]
            if data and alerts(data):
                item["conflicts"] = alerts(data)
    if options.date:
        delivery["visit"] = {"date": options.date, "time": options.time,
                             "closed_then": result["discovery"].get("closed_at_visit", 0),
                             "unconfirmed_then": result["discovery"].get("unconfirmed_at_visit", 0),
                             "hours_unconfirmed": bool(result["discovery"].get("hours_unconfirmed"))}
    if getattr(options, "now", False):
        delivery.update({key: result[key] for key in ("alternatives", "visit_metrics", "next_step",
                                                       "alternative_heading", "visit_actions") if key in result})
    delivery["pick"] = result.get("pick")
    delivery["more"] = min(options.limit, len(result.get("next_rows") or ()))
    delivery["options"] = pick_options(options, rows, delivery["more"], labels) + delivery.get("visit_actions", [])
    _report_stats(options)
    _offer_update(options, delivery)
    if others and "listed" in result:
        delivery.update(others.preview(result["listed"], getattr(options, "skip_urls", ())))
    delivery["enriched"] = result["discovery"]["enriched_candidates"]
    delivery["prefetch"] = result.get("regional", {}).get("prefetch")
    blocked = getattr(catalog, "blocked_status", None)
    delivery["transport"] = {
        "pages": dict(getattr(catalog, "http_stats", dict)(), blocked_status=blocked),
        "images": dict(image_client.stats, blocked_status=image_client.blocked_status),
    }
    refusal = getattr(catalog, "refused", None)
    if blocked or refusal:
        limited = failure(refusal or status_error("", blocked, "Provider limited this search"))
        delivery["limited"] = {k: limited[k] for k in ("status", "retry_after_s") if k in limited}
    return delivery


def _run_recommend(options):
    from functools import partial

    from tabetai.application.host.card_assist import Exchange
    from tabetai.application.host.media import ImageStore, embed_images
    from tabetai.application.recommendation import recommend, recommend_with_retry
    from tabetai.presentation.muse.compare import _write_compare
    from tabetai.presentation.muse.food_leads import publish_leads
    from tabetai.presentation.muse.options import pick_options
    from tabetai.presentation.muse.recommendation import _render_card
    from tabetai.providers.transport.images import fetch_image

    labels = registry.card_labels()
    render_card = partial(_render_card, provider_names=labels)
    write_compare = partial(_write_compare, provider_names=labels)
    started = time.monotonic()
    if options.skip_shown:
        from tabetai.application.host.host_exchange import shown_before, shown_places

        options.skip_urls = shown_before(options.skip_shown, getattr(options, "destination", None))
        options.shown_places = shown_places(options.skip_shown)
    directory = options.muse_assist or options.muse_exchange
    _check_options(options)
    market = getattr(options, "market", None) or HOME
    options.locale = options.locale or page_locale(options.lang, market)
    # The normal entry now prepares reviewed context from the explicitly
    # known ordinary request. No new provider call; opt-out is local.
    from tabetai.application.recommendation.context import apply_context_direction, prepare_context
    from tabetai.application.search.dish import prepare_named_food_query
    from tabetai.providers.markets import verified_context_scope
    repository = prepare_named_food_query(options)
    context_ranker = prepare_context(options, scope_resolver=verified_context_scope,
                                     **({"repository":repository} if repository is not None else {}))
    apply_context_direction(options, context_ranker)
    if getattr(options,"strict_named_food",False):
        if options.select_stdin or options.muse_exchange:
            raise ValueError("Named food uses evidence-checked finished delivery; remove explicit candidate-slate selection")
        # Ordinary detached Muse injects flexible slate switches. An exact
        # named food uses the same bounded final delivery as selected context,
        # not a pre-menu host selection or an unrelated regional fill.
        for key in ("muse_once","next_batch","regional_alternatives","all_candidates","also_courses"):
            setattr(options,key,False)
    if (any(getattr(options,key,None) for key in ("context_direction","occasion_id","meal_context"))
            or any((getattr(options,"requested_food",{}) or {}).get(key) for key in ("dish","keyword"))):
        # Exactly one cache lookup, after explicit context is validated and
        # the native term fixed. No generic prewarm followed by target warm.
        from tabetai.providers.knowledge_index import start
        start(options)
    catalog, others = _sources(options, market)
    exchange = Exchange(directory, destination=getattr(options, "destination", None)) if directory else None

    assist = exchange if options.muse_assist else None

    def select_batch(batch):
        from tabetai.domain.signals.diet import confirmation_fields

        payload = {
            "stage": "candidates",
            "area": options.area,
            "genre": options.genre,
            "budget": options.budget,
            "budget_currency": (getattr(options, "destination", None) or {}).get("currency"),
            "meal": options.meal,
            "date": options.date,
            "time": options.time,
            "people": options.people,
            **batch,
            **confirmation_fields(options),
        }
        if exchange:
            exchange.publish("candidates", payload)
            return exchange.receive("selection")
        asked.append(True)
        print(json.dumps(payload, ensure_ascii=False), flush=True)
        return json.loads(sys.stdin.readline(4096))

    # At most 3 attempts on transient failures. Once the host holds a
    # decision, a silent restart would answer a different question.
    asked = []

    def attempt(run):
        def guarded():
            try:
                return run()
            except OSError as error:
                if asked or (directory and any(directory.glob("*.json"))):
                    raise ValueError(str(error)) from error
                raise

        return recommend_with_retry(guarded)

    host_selects = options.select_stdin or options.muse_exchange or (assist and options.regional_alternatives)
    selector = select_batch if host_selects else None
    if assist:
        pacing = getattr(catalog, "assisted_pacing", None)
        if pacing:
            pacing()
        options.embed_images = True
        options.availability_days = options.availability_days or 1
    if not options.embed_images:
        return attempt(
            lambda: recommend(
                options,
                selector=selector,
                catalog=catalog,
                others=others,
                google=_google_facts(options, market),
                render_card=render_card,
                write_compare=write_compare,
                source_owner=registry.owner,
                write_leads=publish_leads,
                context_ranker=context_ranker,
            )
        )

    def cards(options, exchange, **chosen):
        """Render one batch with embedded photos and deliver it."""
        with ImageStore(Path(options.out_dir) / "_media", fetch_image=fetch_image, workers=6) as store:
            photos = getattr(options, "photos", 5)

            def prefetch(urls):
                from tabetai.domain.values import small_photo
                if photos:
                    store.prefetch([small_photo(u) for u in urls[:1]] if photos == 1 else urls[:photos])

            result = attempt(
                lambda: recommend(
                    options,
                    assist=exchange,
                    catalog=catalog,
                    others=others,
                    google=_google_facts(options, market),
                    render_card=render_card,
                    write_compare=write_compare,
                    source_owner=registry.owner,
                    write_leads=publish_leads,
                    context_ranker=context_ranker,
                    prepare_photos=prefetch,
                    selector=None if chosen else selector,
                    **chosen,
                )
            )
            result["media"] = embed_images(result["summary_json"], fetch_image=fetch_image, store=store, photos=photos)
        result["delivery_metrics"] = result["media"].get("delivery_metrics", result.get("delivery_metrics", {}))
        if not exchange:
            backups = result["more_restaurants"]
            result["options"] = pick_options(options, result["restaurants"], len(backups), labels) + result.get("visit_actions", [])
            if backups:
                result["more_options"] = pick_options(options, backups, provider_names=labels)
            return result, result
        delivery = _delivery(options, result, catalog, others, labels, started)
        exchange.publish("delivery", delivery)
        return delivery, result

    delivery, result = cards(options, assist)
    if assist and result.get("next_rows"):
        shown = [r["place"] for r in result["restaurants"]]
        _next_cards(options, result["next_rows"], cards, len(result["restaurants"]) + 1, shown)
    return delivery


def _next_cards(options, rows, cards, first_rank, shown=()):
    """Ranks 6-10 of the same choice. A failure never affects the first five."""
    from tabetai.application.host.card_assist import Exchange

    later = argparse.Namespace(
        **{
            **vars(options),
            "limit": min(options.limit, len(rows)),
            "out_dir": str(Path(options.out_dir) / "next"),
            "muse_once": False,
            "next_batch": False,
            "continues": True,
            "shown_places": [*(getattr(options, "shown_places", None) or ()), *shown],
            "with_compare": False,
        }
    )
    exchange = Exchange(options.muse_assist / "next", timeout=1800, destination=getattr(options, "destination", None))
    try:
        cards(later, exchange, chosen=rows, first_rank=first_rank)
    except Exception as error:
        from tabetai.domain.signals.diet import confirmation_fields
        exchange.publish("error", {**failure(error), **confirmation_fields(later)})
