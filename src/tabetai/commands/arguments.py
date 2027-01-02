"""Command arguments and destination-time validation."""

import argparse
from pathlib import Path

from tabetai.commands.parsing import JsonArgumentParser as _Parser, calendar_day, occasion_id as _occasion_id
from tabetai.domain.cuisines import CUISINES
from tabetai.localization.i18n import DEFAULT_LANG
from tabetai.ports.catalog import SUPPORTED_LOCALES
from tabetai.providers import registry
from tabetai.providers.accounts.point_programs import PROGRAMS


def parse_args(argv=None):
    if argv is None:
        import sys
        argv = sys.argv[1:]
    if list(argv[:2]) in (["food", "guide"], ["food", "resolve"], ["food", "paths"]):
        from tabetai.commands.food_arguments import parse_read_args
        return parse_read_args(argv)
    ap = _Parser(description="Tabelog plain-HTTP search/detail/vacancy (read-only)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name, (configure, _) in COMMANDS.items():
        configure(sub, name)
    args = ap.parse_args(argv)
    if args.cmd == "search":
        args.default_rating = args.min_rating is None
        if args.default_rating:
            args.min_rating = 3.6
    # input validation: fail with a clear message, never silently misrun
    import re as _re

    def _bad(msg):
        if args.cmd == "recommend":
            from tabetai.application.dietary import request_confirmation_fields
            ap.error_fields = request_confirmation_fields(args)
        ap.error(msg)

    for _f in ("people", "limit", "pages", "budget", "budget_min", "budget_max", "min_reviews", "max_lunch_budget", "reviews"):
        _v = getattr(args, _f, None)
        if _v is not None and _v < (0 if _f == "min_reviews" else 1):
            _bad(f"--{_f.replace('_', '-')} must be positive")
    if getattr(args, "people", None) is not None and args.people > 100:
        _bad(
            "--people over 100 is not an online-booking party size; "
            "confirm the number (large groups usually need a banquet/phone booking)"
        )
    # Dates/times are the time at the restaurant, never the user's local zone:
    # a "tomorrow" computed in a US/EU timezone can already be today in Japan.
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo as _ZI
    from tabetai.domain.destination import time_zone
    from tabetai.providers.markets import HOME, market_of

    _market = market_of(getattr(args, "area", None), getattr(args, "market", None))
    args.resolved_market = _market
    if args.cmd in ("search", "recommend", "prewarm"):
        from tabetai.application.search.dish import named_food, settle, split_wishes
        if args.cmd == "recommend":
            # Distinguish a guest's explicit cuisine from the category
            # inferred by settle() from a named dish. Context may intersect
            # the former, never silently replace the latter.
            args.requested_food = {key: getattr(args,key,None) for key in ("genre","dish","keyword")}
        if args.cmd == "recommend" and _market == HOME and args.keyword:
            args.keyword, wishes = split_wishes(args.keyword)
            args.prefer = ",".join(filter(None, (args.prefer, *wishes))) or None
        if args.cmd != "search" and args.keyword and not (args.genre or args.dish) and named_food(args.keyword, _market):
            args.dish, args.keyword = args.keyword, None
        if args.cmd == "recommend" and _market != HOME and args.keyword and not (args.genre or args.dish) and args.muse_assist:
            # Abroad --genre takes any words, and an assisted run needs them there: 馬來菜, nasi goreng.
            args.genre, args.keyword = args.keyword, None
        args.genre, args.dish = settle(args.genre, args.dish, market=_market)
        if args.cmd == "search" and args.dish:
            args.genre, args.keyword = None, " ".join(filter(None, (args.keyword, args.dish[0])))
    _zone = time_zone(getattr(args, "area", None), _market)
    if not any(getattr(args, key, None) for key in ("area", "market")) and (getattr(args, "url", None) or getattr(args, "provider", None)):
        _zone = registry.zone({"url": getattr(args, "url", None), "provider": getattr(args, "provider", None)})
    _there = "in Japan" if _zone == "Asia/Tokyo" else "there"
    # An unknown zone gets the last place on earth where a day is still today, so no valid date is refused.
    _local_now = _dt.now(_ZI(_zone or "Etc/GMT+12"))
    if (getattr(args, "budget_min", None) and getattr(args, "budget_max", None)
            and args.budget_min > args.budget_max):
        _bad("--budget-min cannot exceed --budget-max")
    if getattr(args, "now", False):
        if args.date or args.time:
            _bad("use --now or --date and --time, not both")
        if not _zone:
            _bad("--now needs a city whose local time is known; give --date and --time")
        from tabetai.domain.food_hours import next_visit
        args.date, args.time = next_visit(_local_now)
    offset = getattr(args, "utc_offset", None)
    if offset and not ((getattr(args, "date", None) and getattr(args, "time", None)) or
                       (getattr(args, "vacancy_date", None) and getattr(args, "vacancy_time", None))):
        _bad("--utc-offset requires a date and time")
    _parsed = {}
    for _f in ("date", "vacancy_date"):
        _v = getattr(args, _f, None)
        if _v:
            _parsed[_f] = calendar_day(_v, _f, today=_local_now.date(), there=_there, error=_bad)
    for _f, _tf in (("date", "time"), ("vacancy_date", "vacancy_time")):
        _v = getattr(args, _tf, None)
        if _v and not _re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", _v):
            _bad(f"--{_tf.replace('_', '-')} must be HH:MM")
        if _v and _parsed.get(_f) and args.cmd in ("recommend", "search", "vacancy") and _zone:
            from tabetai.domain.destination import visit_instant
            try:
                instant = visit_instant(_parsed[_f], _v, _zone, offset)
            except ValueError as error:
                _bad(str(error))
            args.visit_utc = instant.isoformat()
            if instant <= _local_now:
                _bad(f"--{_tf.replace('_', '-')} {_v} today has already passed {_there} "
                     f"(now {_local_now:%H:%M}); confirm the date/time")
        elif offset and _v and not _zone:
            _bad("A known city time zone is required to validate --utc-offset")
        elif _v and _parsed.get(_f) == _local_now.date():
            _hh, _mm = map(int, _v.split(":"))
            if (_hh, _mm) <= (_local_now.hour, _local_now.minute):
                _bad(
                    f"--{_tf.replace('_', '-')} {_v} today has already passed {_there} "
                    f"(now {_local_now:%H:%M}); confirm the date/time"
                )
    if args.cmd == "recommend":
        args.people_assumed = args.people is None
        if args.people is None:
            args.people = 2
        args.time_assumed = not args.time
    return args


def _country(text):
    if len(text) != 2 or not (text.isascii() and text.isalpha()):
        raise argparse.ArgumentTypeError("use a two-letter country code, e.g. JP")
    return text.upper()


def _direction_id(text):
    import re
    if not isinstance(text, str) or len(text) > 180 or not re.fullmatch(r"claim:[a-z0-9_][a-z0-9_.:-]*", text):
        raise argparse.ArgumentTypeError("select an exact claim ID returned by food guide")
    return text


def _search_options(sub, command_name):
    s = sub.add_parser(
        command_name, help="search by area/keyword/genre, filter by rating, optional vacancy filter"
    )
    s.add_argument("--area", help="area, e.g. Ginza, Shinjuku, Namba (aliases in several languages)")
    s.add_argument("--utc-offset", help="choose a repeated local time, e.g. --utc-offset=-08:00")
    s.add_argument("--market", type=_country, help="two-letter country of the area, when its name does not say (JP)")
    s.add_argument("--live", action="store_true", help="skip the shared name index and check live sources")
    s.add_argument("--name", help="one restaurant by name, on every platform and with any rating")
    s.add_argument("--keyword", help="word to search for. For a restaurant use --name, which has no rating floor")
    s.add_argument(
        "--genre",
        help=f"genre: {'/'.join(CUISINES)}, or the same word in Chinese, Japanese or Korean (strict: yakiniku excludes yakitori/Korean/churrasco/gyutan specialists)",
    )
    s.add_argument("--dish", help="a dish in any language, e.g. 小籠包 or lu rou fan. Japanese names are looked up in Japan")
    s.add_argument("--min-rating", type=float)
    s.add_argument("--vacancy-date", help="YYYY-MM-DD, enables the vacancy filter")
    s.add_argument("--vacancy-time", help="HH:MM")
    s.add_argument("--people", type=int)
    s.add_argument("--pages", type=int, default=1)
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--max-lunch-budget", type=int, help="max lunch-budget low end (local currency)")
    s.add_argument("--budget-min", type=int, help="minimum per-person budget (local currency)")
    s.add_argument("--budget-max", type=int, help="maximum per-person budget (local currency)")
    s.add_argument("--meal", choices=["lunch", "dinner"], help="meal period for budget/availability")
    s.add_argument("--private-room", action="store_true", help="require private or semi-private room")
    s.add_argument("--non-smoking", action="store_true", default=None, help="require non-smoking seating")
    s.add_argument("--counter", action="store_true", help="require counter seating")
    s.add_argument("--kid-friendly", action="store_true", help="kid/preschooler friendly")
    s.add_argument("--ayce-food", action="store_true", help="all-you-can-eat (tabehodai/buffet)")
    s.add_argument("--ayce-drink", action="store_true", help="all-you-can-drink (nomihodai/free-flow)")
    s.add_argument("--card-accepted", action="store_true", help="credit card accepted")
    s.add_argument(
        "--scene", choices=["date", "business", "family", "anniversary", "friends", "solo", "group"]
    )
    s.add_argument("--sort", help="provider sort preference (e.g. rating, low_price, distance, trending for Naver weekly badges)")
    s.add_argument(
        "--provider",
        default=None,
        choices=registry.names("search"),
        help="catalog provider (default: the main one of the area's country)",
    )
    s.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
    snapshot = s.add_mutually_exclusive_group()
    snapshot.add_argument("--snapshot", metavar="FILE", help="read a recent local directory snapshot only")
    snapshot.add_argument(
        "--save-snapshot", metavar="FILE", help="save a live directory search for later local use"
    )


def _detail_options(sub, command_name):
    d = sub.add_parser(command_name, help="one restaurant in detail")
    d.add_argument("--url", required=True, help="restaurant URL (the url from search results)")
    d.add_argument(
        "--provider",
        default=None,
        choices=registry.names("detail"),
        help="catalog provider (auto-detected from URL)",
    )
    d.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)


def _card_options(sub, command_name):
    c = sub.add_parser(command_name, help="info-card material: courses/photos/reviews/menu")
    c.add_argument("--url", required=True)
    c.add_argument(
        "--provider",
        default=None,
        choices=registry.names("card"),
        help="catalog provider (auto-detected from URL)",
    )
    c.add_argument("--reviews", type=int, default=3)
    c.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)


def _gallery_options(sub, command_name):
    g = sub.add_parser(command_name, help="fetch photos only for a selected restaurant")
    g.add_argument("--url", required=True)
    g.add_argument(
        "--provider",
        default=None,
        choices=registry.names("gallery"),
        help="catalog provider (auto-detected from URL)",
    )
    g.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)


def _recommend_options(sub, command_name):
    rc = sub.add_parser(
        command_name, help="fixed pipeline: search -> rank -> 5 card HTML files + compact summary"
    )
    rc.add_argument(
        "--provider",
        default=None,
        choices=registry.names("recommend"),
        help="catalog provider (default: the main one of the area's country)",
    )
    rc.add_argument("--area", help="area, e.g. Ginza (aliases in several languages)")
    rc.add_argument("--utc-offset", help="choose a repeated local time, e.g. --utc-offset=-08:00")
    rc.add_argument("--market", type=_country, help="two-letter country of the area, when its name does not say (JP)")
    rc.add_argument("--keyword", help="keyword")
    rc.add_argument(
        "--genre",
        help=f"genre: {'/'.join(CUISINES)}, or the same word in Chinese, Japanese or Korean (strict: yakiniku excludes yakitori/Korean/churrasco/gyutan specialists)",
    )
    rc.add_argument("--dish", help="a dish in any language, e.g. 小籠包 or lu rou fan. Japanese names are looked up in Japan")
    rc.add_argument("--date", help="YYYY-MM-DD")
    rc.add_argument("--time", help="HH:MM")
    rc.add_argument(
        "--now", action="store_true",
        help="eat or drink now: takes today and the next half hour at the destination instead of --date and --time",
    )
    rc.add_argument("--confirmed-only", action="store_true", help="with --now, omit the separate unconfirmed leads")
    rc.add_argument("--people", type=int, default=None)
    rc.add_argument(
        "--temp", type=float, default=None,
        help="temperature in Celsius at the meal, from the host's weather lookup; "
             "any-cuisine ranking only, omit when unknown (never invent one)",
    )
    rc.add_argument(
        "--min-rating", type=float, help="explicit rating floor, disables automatic relaxation for ratings"
    )
    rc.add_argument(
        "--min-reviews",
        type=int,
        help="explicit review count floor, disables automatic relaxation for reviews",
    )
    rc.add_argument(
        "--budget",
        type=int,
        default=None,
        help="per-person budget cap (destination currency, whole units, optional; omitted = value judged against the same-area/same-cuisine price median)",
    )
    rc.add_argument("--meal", choices=["lunch", "dinner"], help="default: inferred from --time")
    rc.add_argument("--limit", type=int, default=5)
    rc.add_argument(
        "--available-only",
        action="store_true",
        help="only restaurants with a confirmed slot at the requested date/time; widen candidates and filter out no-vacancy places, returning a fresh top 5",
    )
    rc.add_argument("--meal-context", type=Path, help="optional local validated v2 meal context")
    rc.add_argument("--context-mode", choices=("off", "shadow", "apply"), help="meal context: reviewed apply (default), shadow diagnostics, or off (legacy score)")
    rc.add_argument("--review-mode", choices=("observations", "off"), default="observations",
                    help="review comparison: descriptive distribution, platform difference, aspects, frequency and 90-day trend (default); off disables these comparative signals. Never changes rank without an independently approved study.")
    rc.add_argument("--occasion-id", type=_occasion_id, action="append",
                    help="exact typed occasion from explicit user intent (repeatable); no assumption the event occurs today or a restaurant serves a special menu")
    rc.add_argument("--context-direction", type=_direction_id,
                    help="select an applicable claim ID returned by food guide; an exact same named dish or actual compatible venue genre is allowed")
    rc.add_argument("--context-flexible", action="store_true",
                    help="only with a selected context direction and user-authorized flexible food choice: separate general alternatives; if short, check one eligible same-provider directory page")
    rc.add_argument("--context-weather-area", help="exact locality for the provided weather evidence")
    rc.add_argument("--context-precipitation-mm", type=float, help="precipitation amount at the supplied weather target (not probability)")
    _card_options_for_recommend(rc)
    _selection_options_for_recommend(rc)
    _preferences_options_for_recommend(rc)


def _card_options_for_recommend(rc):
    rc.add_argument("--photos", type=int, choices=(0, 1, 5), default=5, help="embedded photos per card")
    rc.add_argument(
        "--with-gallery",
        action="store_true",
        help="has no effect: cards show only the restaurant's own photos, and the gallery command fetches the rest",
    )
    rc.add_argument(
        "--with-compare",
        action="store_true",
        help="generate the compare card during recommend (default: deferred until the user taps Compare; compare command generates it on demand)",
    )
    rc.add_argument(
        "--regional-alternatives",
        action="store_true",
        help="allow a source-backed local alternative when the requested cuisine is sparse",
    )
    rc.add_argument(
        "--embed-images",
        action="store_true",
        help="download photos during enrichment and inline image bytes before returning",
    )
    rc.add_argument(
        "--backup-limit",
        type=int,
        choices=range(0, 6),
        default=None,
        help="additional full cards beyond the requested count (default 0)",
    )
    rc.add_argument(
        "--search-pages",
        type=int,
        choices=range(1, 4),
        default=3,
        help="maximum discovery pages; add pages after filtering unique candidates",
    )
    rc.add_argument(
        "--availability-days",
        type=int,
        choices=range(1, 8),
        default=None,
        help="days of slot checks for primary cards (default 2: target day + next day; 1 with --muse-assist; use vacancy --days 7 for a selected restaurant)",
    )
    rc.add_argument(
        "--prefetch-limit",
        type=int,
        choices=range(5),
        default=4,
        help="maximum speculative venue details while waiting for host selection",
    )


def _selection_options_for_recommend(rc):
    selection = rc.add_mutually_exclusive_group()
    rc.add_argument(
        "--all-candidates",
        action="store_true",
        help="with --muse-once, enrich every eligible venue in the bounded discovery batch",
    )
    rc.add_argument(
        "--muse-once", action="store_true", help="combine choice and text on up to seven enriched candidates"
    )
    rc.add_argument(
        "--dietary-memory",
        type=Path,
        metavar="FILE",
        help="with --next-batch: saved dietary memory to apply. A missing file is fine",
    )
    rc.add_argument(
        "--also-courses",
        action="store_true",
        help="read matched providers’ courses for the background batch with --also all --next-batch",
    )
    rc.add_argument("--also", choices=["all"], help="search the other connected providers beside --provider")
    rc.add_argument(
        "--skip-shown",
        type=Path,
        action="append",
        metavar="DIR",
        help="leave out the restaurants of an earlier run, and those it left out: its --muse-assist directory, "
        "or DIR/next for ranks 6-10. Repeatable",
    )
    rc.add_argument(
        "--next-batch",
        action="store_true",
        help="with --muse-once: offer every eligible venue, rank up to ten, then prepare ranks 6-10 "
        "in the same run (`next`)",
    )
    rc.add_argument(
        "--detach",
        action="store_true",
        help="with --muse-assist: print the --muse-once --next-batch decision and keep the run waiting for `finish`",
    )
    selection.add_argument(
        "--muse-assist",
        type=Path,
        metavar="NEW_DIR",
        help="one text batch and automatic inline cards, host selection with --regional-alternatives. With --detach, auto creates a private Muse run with regional selection and saved dietary preferences",
    )
    selection.add_argument(
        "--muse-exchange",
        type=Path,
        metavar="NEW_DIR",
        help="publish candidates.json and wait for selection.json in a fresh directory",
    )
    selection.add_argument(
        "--select-stdin",
        action="store_true",
        help="flexible discovery only: emit one JSON batch, wait for one ordered JSON ID array",
    )


def _preferences_options_for_recommend(rc):
    rc.add_argument("--out-dir", default="recommend-out", help="output directory for card HTML and summary")
    rc.add_argument(
        "--prefer-view",
        action="store_true",
        help="only when the user explicitly asks for a view/night view: view signals add points; off by default",
    )
    rc.add_argument(
        "--prefer-vegetarian",
        action="store_true",
        help="only when the user asks for vegetarian: vegetarian signals add points and a pill; off by default",
    )
    rc.add_argument(
        "--ayce",
        choices=["only", "exclude", "any"],
        default="any",
        help="all-you-can-eat (food, 食べ放題) hard filter: only = ranking contains ONLY food-AYCE places (drink-only 飲み放題 does not count), exclude = no food-AYCE places, any = mixed and labeled. Ask the user first for AYCE-common cuisines (yakiniku etc.); see SKILL.md",
    )
    rc.add_argument(
        "--prefer",
        help="user preference conditions, comma-separated, order = importance (earlier weighs more): view/vegetarian/halal/ayce/ayce_drink/quiet/private_room/non_smoking/counter/date/celebration/child_friendly (aliases in several languages also accepted). Matched adds points, unmatched never subtracts, no hard filter; no-raw is a penalty condition",
    )
    rc.add_argument(
        "--wish",
        help="what else the user said that no other option holds, in their own words, e.g. 帶爸媽，不要觀光客店. "
        "It stays on this machine and is shown with the candidates, so the host weighs it",
    )
    rc.add_argument(
        "--look-for",
        help="with --wish: comma-separated words reviews would use about it, in the language of --locale, "
        "e.g. 觀光客,外國,常客. Reviews of the leading places are read and the sentences are shown",
    )
    rc.add_argument(
        "--no-raw",
        action="store_true",
        help="only when the user does not eat raw food: raw-focused places (sushi/sashimi) are heavily penalized, cooked courses preferred, card flagged; also via --prefer no-raw. Not mentioned = off",
    )
    rc.add_argument(
        "--avoid",
        help="ingredients the user does not eat (dislike, not allergy), comma-separated (e.g. beef,lamb,pork,fish; aliases in several languages accepted): places built around them are penalized and flagged, courses avoiding them preferred, Japanese booking note attached; not mentioned = off",
    )
    rc.add_argument(
        "--allergy",
        help="user allergens, comma-separated (e.g. shrimp,peanut; aliases in several languages accepted): detects the ingredient in menu/courses or category risk such as seafood restaurants, card warning plus Japanese booking note; not mentioned = not detected",
    )
    rc.add_argument(
        "--review-summaries", help="review-summaries JSON file (optional; injected while generating cards)"
    )
    rc.add_argument("--locale", choices=SUPPORTED_LOCALES, help="language of the pages read; chosen from --lang and the country when left out")
    rc.add_argument(
        "--lang",
        default=DEFAULT_LANG,
        choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
        help="card UI language; set from the user's chat language (restaurant/course names stay original)",
    )
    rc.add_argument("--device", choices=["ios", "android", "desktop", "unknown"], default="unknown",
                    help="host device type, for the disclosed anonymous install statistics only")
    rc.add_argument("--country", type=_country, default=None,
                    help="user country code from host timezone/language, for install statistics only; never the search market")
    rc.add_argument("--install-source", choices=["website", "readme", "space", "unknown"], default="unknown")


def _render_summaries_options(sub, command_name):
    rs = sub.add_parser(command_name, help="inject review-summary JSON into generated cards")
    rs.add_argument("--summary", required=True, help="path to recommend-summary.json")
    rs.add_argument(
        "--summaries",
        required=True,
        help="summaries JSON: {rank or restaurant name: 1-2 sentence summary}, in the user's language",
    )
    rs.add_argument(
        "--lang",
        default=None,
        choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
        help="compare-card UI language; defaults to the language recorded in the summary",
    )
    rs.add_argument(
        "--translations", help="agent batch-translations JSON (optional; injected together with summaries)"
    )


def _render_translations_options(sub, command_name):
    rt = sub.add_parser(
        command_name,
        help="inject the agent's one batch translation of strings-to-translate.json into cards + local overlay cache (mandatory before presenting full cards)",
    )
    rt.add_argument("--summary", required=True, help="path to recommend-summary.json")
    rt.add_argument("--translations", required=True, help="translations JSON: {pending id: translation}")
    rt.add_argument("--lang", default=None, choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"])


def _export_translations_options(sub, command_name):
    et = sub.add_parser(
        command_name,
        help="report public seed additions (private unreviewed local translations are excluded)",
    )
    et.add_argument("--out", help="output JSON path (default: stdout only)")


def _compare_options(sub, command_name):
    cp = sub.add_parser(
        command_name,
        help="compare for the user: build one polished compare card from a recommend summary (five rows + best markers + pick-for-me), returns pick = highest-ranked online-bookable place",
    )
    cp.add_argument("--summary", required=True, help="path to recommend-summary.json")
    cp.add_argument(
        "--more",
        action="store_true",
        help="compare the backups in `more_restaurants` instead of the first places",
    )
    cp.add_argument(
        "--summaries",
        help="review-summaries JSON (optional, for reasons; defaults to review-summaries.json beside the summary)",
    )
    cp.add_argument("--out-dir", help="compare-card output directory (default: beside the summary)")
    cp.add_argument("--wish", help="what the user said they want (e.g. fruit cocktails), in their words; the verdict speaks to it")
    cp.add_argument("--try-item", help="signature item to suggest trying at the pick, from shop evidence")
    cp.add_argument(
        "--lang",
        default=None,
        choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
        help="card UI language; defaults to the language recorded in the summary",
    )


def _itinerary_options(sub, command_name):
    it = sub.add_parser(command_name, help="plan the meals of a trip from a draft, or show the saved plan again")
    isub = it.add_subparsers(dest="itinerary_cmd", required=True)
    ip = isub.add_parser("plan", help="resolve shops, fill the open meals, schedule, save, and write one card per day")
    ip.add_argument("--draft", required=True, help="draft JSON written from the user's own text")
    ip.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
    ip.add_argument("--dietary-memory", metavar="FILE", help="default ~/workspace/tabetai-preferences.json. A missing file is fine")
    for command in (ip, isub.add_parser("show", help="write the cards of the saved plan again. Sends no request")):
        command.add_argument("--file", help="plan file path (default ~/workspace/tabetai-itinerary.json)")
        command.add_argument("--out-dir", default="itinerary-out", help="output directory for the day cards")
        command.add_argument("--lang", default=DEFAULT_LANG, choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
                             help="card UI language; set from the user's chat language")
    ie = isub.add_parser("export", help="write the saved plan as Markdown or KML. Sends no request")
    ie.add_argument("--format", required=True, choices=["md", "kml"])
    ie.add_argument("--out", required=True, help="file to write")
    ie.add_argument("--file", help="plan file path (default ~/workspace/tabetai-itinerary.json)")
    ie.add_argument("--lang", default=DEFAULT_LANG, choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
                    help="export language; set from the user's chat language")
    ish = isub.add_parser("share", help="plain text of the saved plan, without private fields. Sends no request")
    ish.add_argument("--file", help="plan file path (default ~/workspace/tabetai-itinerary.json)")
    ish.add_argument("--lang", default=DEFAULT_LANG, choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
                     help="share language; set from the user's chat language")


def _favorite_options(sub, command_name):
    fv = sub.add_parser(
        command_name, help="favorite restaurants: add/list/remove/compare/profile/nearby/share/maps/maps-save/export-kml"
    )
    fv.add_argument("--file", help="favorites file path (default ~/workspace/tabetai-favorites.json)")
    fsub = fv.add_subparsers(dest="fav_cmd", required=True)
    fa = fsub.add_parser("add")
    fa.add_argument("--summary", required=True)
    fa.add_argument("--rank", type=int, required=True)
    fsub.add_parser("list")
    fr = fsub.add_parser("remove")
    fr.add_argument("--index", type=int)
    fr.add_argument("--name")
    fc = fsub.add_parser("compare")
    fc.add_argument("--out-dir", default="recommend-out")

    fsub.add_parser("profile")
    fn = fsub.add_parser("nearby")
    fn.add_argument("--lat", type=float, required=True)
    fn.add_argument("--lng", type=float, required=True)
    fn.add_argument("--within-km", type=float, default=1.0)
    fsub.add_parser("share")
    fl = fsub.add_parser("maps", help="official Google Maps links that open the favorites, up to 20 each, ready to save")
    fl.add_argument("--index", type=int, action="append", help="favorite to include, repeatable (default: all)")
    fl.add_argument("--pick", action="append", metavar="INDEX=PLACE_ID", help="the place the user chose for an unsure one")
    fm = fsub.add_parser("maps-save", help="save favorites into a Google Maps list through the signed-in browser tab")
    fm.add_argument("--list", required=True, help="exact name of the user's existing Google Maps list")
    fm.add_argument("--index", type=int, action="append", help="favorite to save, repeatable (default: all)")
    fm.add_argument("--result", help="answer of the last script: a file, or - for stdin")
    fm.add_argument("--pick", action="append", metavar="INDEX=CHOICE", help="the place the user chose for an unsure one")
    fe = fsub.add_parser("export-kml")
    fe.add_argument("--out", required=True)
    fe.add_argument("--title", default="tabetai favorites")
    for command in fsub.choices.values():
        command.add_argument(
            "--lang",
            default=DEFAULT_LANG,
            choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
            help="card UI language; set from the user's chat language",
        )


def _vacancy_options(sub, command_name):
    v = sub.add_parser(command_name, help="check seats for a restaurant on a date/time/party size")
    v.add_argument("--name", help="restaurant name")
    v.add_argument("--url", help="restaurant URL (used to match the id)")
    v.add_argument("--id", help="restaurant id")
    v.add_argument("--area", help="area, to narrow same-named places")
    v.add_argument("--utc-offset", help="choose a repeated local time, e.g. --utc-offset=-08:00")
    v.add_argument("--market", type=_country)
    v.add_argument("--date", required=True, help="YYYY-MM-DD")
    v.add_argument("--time", help="HH:MM")
    v.add_argument("--people", type=int, default=2)
    v.add_argument(
        "--days",
        type=int,
        choices=range(1, 8),
        default=1,
        help="check up to seven days for the selected restaurant",
    )
    v.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
    v.add_argument(
        "--provider",
        default=None,
        choices=registry.names("vacancy"),
        help="catalog provider (auto-detected from URL)",
    )


def _success_card_options(sub, command_name):
    sc = sub.add_parser(
        command_name,
        help="booking-success card from booking JSON (fixed template, see integrations/muse/DESIGN.md)",
    )
    sc.add_argument(
        "--booking-json", required=True, help="booking JSON file (fields documented in render_success_card)"
    )
    sc.add_argument("--summary", type=Path, help="summary.json of the recommendation: fills the photo, rating, address and phone")
    sc.add_argument("--out", default="booking-success-card.html", help="output HTML path")
    sc.add_argument(
        "--lang",
        default=DEFAULT_LANG,
        choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
        help="card UI language; set from the user's chat language",
    )


def _picker_options(sub, command_name):
    pk = sub.add_parser(
        command_name,
        help="date/time/party picker widget HTML (fixed generator; show via widget.create_html_file_widget, read {date,time,people} from widget state after the chat options tap)",
    )
    pk.add_argument("--out", default="picker.html", help="output HTML path")
    pk.add_argument("--date", help="preselected date YYYY-MM-DD (at the restaurant; default none, CTA idle)")
    pk.add_argument("--url", help="restaurant page, for the local date there")
    pk.add_argument("--area", help="its city, when the page does not tell the country")
    pk.add_argument("--name", help="restaurant name for the picker header (original name)")
    pk.add_argument("--rating", type=float, help="restaurant rating for the header pill")
    pk.add_argument("--time", help="preselected time HH:MM (default 19:00)")
    pk.add_argument(
        "--people", type=int, default=2, help="preselected party size 1-12 (9+ triggers the phone rule)"
    )
    pk.add_argument(
        "--lang",
        default=DEFAULT_LANG,
        choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
        help="picker UI language; set from the user's chat language",
    )


def _waitlist_options(sub, command_name):
    wl = sub.add_parser(
        command_name,
        help="seat watchlist: add/list/check/remove (check is plain-HTTP availability only; on opening, book immediately under the user's upfront authorization, then notify)",
    )
    wl.add_argument("--file", help="watchlist file path (default ~/workspace/tabetai-waitlist.json)")
    wl.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
    wsub = wl.add_subparsers(dest="wait_cmd", required=True)
    wa = wsub.add_parser("add")
    wa.add_argument("--name", required=True)
    wa.add_argument("--url")
    wa.add_argument("--area")
    wa.add_argument("--date", required=True)
    wa.add_argument("--time")
    wa.add_argument("--people", type=int, default=2)
    wa.add_argument("--plan")
    wa.add_argument("--note")
    wa.add_argument("--provider", default=None, choices=registry.names("vacancy"))
    wa.add_argument("--also", choices=["all"])
    wsub.add_parser("list")
    wc = wsub.add_parser("check")
    wc.add_argument("--index", type=int)
    wr = wsub.add_parser("remove")
    wr.add_argument("--index", type=int)
    wr.add_argument("--name")


def _finish_options(sub, command_name):
    fi = sub.add_parser(
        command_name, help="send one JSON reply on stdin to a --detach run and print the finished cards"
    )
    fi.add_argument("--brief", action="store_true", help="keep only the picked card reference and reason in stdout")
    fi.add_argument("--dir", type=Path, required=True, help="the --muse-assist directory")


def _next_options(sub, command_name):
    nx = sub.add_parser(
        command_name, help="ranks 6-10 of a --detach run: the finished cards, or the text to send with `finish`"
    )
    nx.add_argument("--dir", type=Path, required=True, help="the --muse-assist directory")


def _prewarm_options(sub, command_name):
    pw = sub.add_parser(
        command_name,
        help="cache the list pages while the user answers a question, so the next `recommend` starts sooner",
    )
    pw.add_argument("--area", required=True, help="same value as the coming `recommend`")
    pw.add_argument("--market", type=_country, help="two-letter country of the area, when its name does not say (JP)")
    pw.add_argument("--genre", help="same value as the coming `recommend`")
    pw.add_argument("--dish", help="same value as the coming `recommend`")
    pw.add_argument("--keyword", help="same value as the coming `recommend`")
    pw.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)


def _wait_options(sub, command_name):
    wt = sub.add_parser(
        command_name, help="after a request limit: sleep up to 60 s until requests are allowed again"
    )
    wt.add_argument(
        "--provider",
        default=registry.DEFAULT,
        choices=registry.names(),
        help="provider that sent the limit (default: tabelog)",
    )


def _embed_images_options(sub, command_name):
    ei = sub.add_parser(
        command_name,
        help="download and inline up to five raster images per card; run after final card generation",
    )
    ei.add_argument("--summary", required=True, help="path to recommend-summary.json")


def _stats_options(sub, command_name):
    s = sub.add_parser(command_name, help="anonymous install statistics on/off/status")
    s.add_argument("action", choices=["on", "off", "status"])


def _onboarding_options(sub, command_name):
    ob = sub.add_parser(
        command_name,
        help="first-run guide: check whether to show it (with greeting and five example labels), seen marks it done (local file only)",
    )
    ob.add_argument("--file", help="onboarding state file path (default ~/workspace/tabetai-onboarding.json)")
    obsub = ob.add_subparsers(dest="onboarding_cmd", required=True)
    obc = obsub.add_parser("check")
    obc.add_argument(
        "--lang",
        default=DEFAULT_LANG,
        choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
        help="guide language; set from the user's chat language",
    )
    obsub.add_parser("seen")


def _update_options(sub, command_name):
    up = sub.add_parser(
        command_name,
        help="update check: once a day compare the installed VERSION with the latest GitHub Release; prints the update question + options when a newer Tabetai release exists (silent on failure); notices on/off/status records the proactive-notice choice",
    )
    upsub = up.add_subparsers(dest="update_cmd", required=True)
    upc = upsub.add_parser("check")
    upc.add_argument(
        "--lang",
        default=DEFAULT_LANG,
        choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
        help="notice language; set from the user's chat language",
    )
    upn = upsub.add_parser("notices")
    upn.add_argument("action", choices=["on", "off", "status"])
    upl = upsub.add_parser("later")
    upl.add_argument("--version", help="exact version shown in the update notice")
    upa = upsub.add_parser("announce", help="internal: record an observed release for the update hook")
    upa.add_argument("--version", required=True)
    upa.add_argument("--dry-run", action="store_true")
    upl.add_argument(
        "--lang",
        default=DEFAULT_LANG,
        choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"],
        help="notice language; set from the user's chat language",
    )


def _bookings_options(sub, command_name):
    bk = sub.add_parser(
        command_name,
        help="local booking records (user workspace only, never uploaded): add/list/reminders/update/remove/check; day-before reminder on by default",
    )
    bk.add_argument("--file", help="bookings file path (default ~/workspace/tabetai-bookings.json)")
    bsub = bk.add_subparsers(dest="bookings_cmd", required=True)
    ba = bsub.add_parser("add")
    ba.add_argument("--booking-json", help="success-card booking JSON file")
    ba.add_argument("--name")
    ba.add_argument("--url")
    ba.add_argument("--date")
    ba.add_argument("--time")
    ba.add_argument("--people", type=int)
    ba.add_argument("--booking-number")
    ba.add_argument("--status", choices=["requested", "confirmed", "cancelled", "completed", "no_show"])
    bl = bsub.add_parser("list")
    bl.add_argument("--upcoming", action="store_true")
    br = bsub.add_parser("reminders")
    br.add_argument(
        "--within-days",
        type=int,
        default=0,
        help="also return day-before reminders due within N days (for scheduling ahead)",
    )
    br.add_argument(
        "--mark", action="store_true", help="record due reminders as sent so they are not repeated"
    )
    br.add_argument("--include-sent", action="store_true")
    br.add_argument("--id", dest="ids", action="append", help="only this record_id; may be repeated")
    bu = bsub.add_parser("update")
    bu.add_argument("--id", help="record_id from add, list or reminders")
    bu.add_argument("--version", type=int, help="the version shown with it; a record changed since is left alone")
    bu.add_argument("--index", type=int, help="names the record at this position; changes nothing")
    bu.add_argument("--booking-number")
    bu.add_argument("--booking-json")
    bu.add_argument("--date")
    bu.add_argument("--time")
    bu.add_argument("--people", type=int)
    bu.add_argument("--status", choices=["requested", "confirmed", "cancelled", "completed", "no_show"])
    brm = bsub.add_parser("remove")
    brm.add_argument("--id", help="record_id from add, list or reminders")
    brm.add_argument("--version", type=int, help="the version shown with it; a record changed since is left alone")
    brm.add_argument("--index", type=int, help="names the record at this position; changes nothing")
    brm.add_argument("--booking-number")
    brm.add_argument("--name")
    bsub.add_parser("check", help="count records that may be one booking kept twice; writes nothing")


def _food(sub, name):
    from tabetai.commands.food_arguments import add_parsers
    add_parsers(sub, name)


def _points_options(sub, command_name):
    pt = sub.add_parser(
        command_name,
        help="points balance and expiry. Tabelog: plain HTTP with the user's own session cookie (TABETAI_TABELOG_COOKIE or --cookie-file; never cached or stored) or a browser page. Other platforms: a browser page only",
    )
    pt.add_argument(
        "--provider",
        choices=[registry.DEFAULT, *PROGRAMS],
        default=registry.DEFAULT,
        help="platform whose points to read; `session-sync --purpose points` plans the browser visit",
    )
    pt_src = pt.add_mutually_exclusive_group()
    pt_src.add_argument(
        "--cookie-file",
        help="local cookie file (Netscape format or raw Cookie header) from the user's own logged-in Tabelog session",
    )
    pt_src.add_argument(
        "--cookie-stdin",
        action="store_true",
        help="host-mediated session handoff: read tabelog.com cookies from stdin once, in memory only, never stored",
    )
    pt_src.add_argument("--html-file", help="parse a saved points-page HTML file instead of fetching")
    pt_src.add_argument(
        "--html-stdin",
        action="store_true",
        help="parse points-page HTML piped on stdin (browser data-sync; nothing written to disk)",
    )
    pt_src.add_argument(
        "--text-stdin",
        action="store_true",
        help="parse points-page innerText piped on stdin (fallback browser sync; nothing written to disk)",
    )
    pt_src.add_argument(
        "--envelope-stdin",
        action="store_true",
        help="parse a structured browser envelope (JSON pages: final_url/title/visible_text/links/rows) piped on stdin; validated, nothing written to disk",
    )


def _history_options(sub, command_name):
    hs = sub.add_parser(
        command_name,
        help="Tabelog visit-history taste profile over plain HTTP, consent-first (aggregate only, raw history never stored; --revoke deletes the profile)",
    )
    hs.add_argument(
        "--consent",
        action="store_true",
        help="explicit user consent to analyze past visits; without it nothing is fetched",
    )
    hs.add_argument(
        "--save-profile",
        action="store_true",
        help="save aggregate taste profile locally (default ~/workspace/tabetai-taste-profile.json, never uploaded)",
    )
    hs.add_argument("--profile-file", help="taste profile path override")
    hs.add_argument("--revoke", action="store_true", help="stop history use and delete the derived profile")

    from tabetai.commands.food_arguments import add_history_actions
    add_history_actions(hs)


def _booking_check_options(sub, command_name):
    bc = sub.add_parser(
        command_name,
        help="plain-HTTP booking pre-check: official vacancy JSON API slots + form URL + cancellation deadline/plans/auth state (never submits; the agent submits only after the final confirmation; login and card entry stay with the user)",
    )
    bc.add_argument("--url", help="restaurant URL (id is extracted)")
    bc.add_argument("--id", help="restaurant id")
    bc.add_argument("--name", help="restaurant name (used with --also all when --url is omitted)")
    bc.add_argument("--area", help="area name (helps match across providers)")
    bc.add_argument(
        "--summary",
        type=Path,
        help="recommend summary with this --url: with --also all, other providers can answer while its own is limited",
    )
    bc.add_argument("--allergy", help="local allergy checks on compared plans only")
    bc.add_argument("--avoid", help="local ingredient checks on compared plans only")
    bc.add_argument("--no-raw", action="store_true", help="check compared plans for raw food locally")
    bc.add_argument(
        "--also", choices=["all"], help="compare slots and plans across all providers for this restaurant"
    )
    bc.add_argument(
        "--card", type=Path, help="with --also all: write a card of the platforms here when two or more can take the visit"
    )
    bc.add_argument("--lang", default=DEFAULT_LANG, choices=["zh-TW", "zh-CN", "en", "ja", "ko", "es"], help="card language")
    bc.add_argument("--date", required=True, help="YYYY-MM-DD")
    bc.add_argument("--time", help="HH:MM")
    bc.add_argument("--people", type=int, default=2)
    bc.add_argument("--plan-id", help="course plan id (default: seat-only)")
    bc.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
    bc.add_argument(
        "--provider",
        default=None,
        choices=registry.names("booking-check"),
        help="catalog provider (auto-detected from URL)",
    )
    bc_src = bc.add_mutually_exclusive_group()
    bc_src.add_argument(
        "--cookie-file",
        help="local cookie file from the user's own session, only to report login state; never stored",
    )
    bc_src.add_argument(
        "--cookie-stdin",
        action="store_true",
        help="host-mediated session handoff via stdin, in memory only, never stored",
    )


def _official_check_options(sub, command_name):
    oc = sub.add_parser(
        command_name,
        help="after a pick, when no platform has a seat: seats on the restaurant's own booking page, with the branch "
        "proven by phone or address and a prefilled link (reads only, never submits)",
    )
    oc.add_argument("--url", required=True, help="Tabelog page of the picked restaurant")
    oc.add_argument("--date", required=True, help="YYYY-MM-DD")
    oc.add_argument("--time", help="HH:MM")
    oc.add_argument("--people", type=int, default=2)
    oc.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)


def _opentable_match_options(sub, command_name):
    om = sub.add_parser(
        command_name,
        help="which record of the host's OpenTable connector is the picked restaurant. Reads "
        '{"candidates": [{provider_id: "opentable:<rid>", name, name_ja, address, phone, lat, lng, profile_url}]} on stdin',
    )
    om.add_argument("--url", required=True, help="page of the picked restaurant")
    om.add_argument("--people", type=int, default=2)
    om.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)


def _opentable_offer_options(sub, command_name):
    oo = sub.add_parser(
        command_name,
        help="seat state of the connector's availability answer. Reads "
        '{provider_id, requested: {date, time, party}, times: ["YYYY-MM-DDTHH:MM"], no_availability_reasons, cancellation, '
        'checked_at}, or {"status": "not_connected|declined|rate_limited|error"}, on stdin',
    )
    oo.add_argument("--date", required=True, help="YYYY-MM-DD")
    oo.add_argument("--time", help="HH:MM")
    oo.add_argument("--people", type=int, default=2)


def _session_sync_options(sub, command_name):
    ss = sub.add_parser(
        command_name,
        help="automatic browser session-sync flow planner: check login in the browser, ask the user to log in only if logged out, then sync account data or booking state (--host-cookie-handoff switches to --cookie-stdin when the host supports it)",
    )
    ss.add_argument("--provider", choices=registry.names("session-sync"), default=registry.DEFAULT)
    ss.add_argument(
        "--purpose",
        choices=[
            "history",
            "visited-list",
            "points",
            "login-state",
            "booking",
            "points+history",
            "history+points",
            "points+visited-list",
            "visited-list+points",
        ],
        default="history",
        help="combined purposes share one browser task and one envelope; consent must cover each",
    )
    ss.add_argument(
        "--consent",
        action="store_true",
        help="user consented to this read; without it the flow stops at ask_consent and no browser is opened",
    )
    ss.add_argument(
        "--browser-state",
        choices=["unknown", "logged_in", "logged_out"],
        default="unknown",
        help="observed login state from the browser page final URL + visible text",
    )
    ss.add_argument(
        "--browser",
        choices=["auto", "device", "cloud"],
        default="auto",
        help="device = phone browser where the login lives, cloud otherwise",
    )
    ss.add_argument(
        "--host-cookie-handoff",
        action="store_true",
        help="host can pipe tabelog.com cookies on stdin; sync via --cookie-stdin instead of the browser envelope (no host offers this today)",
    )


def _bug_report_options(sub, command_name):
    br_rpt = sub.add_parser(
        command_name,
        help="build a privacy-sanitized bug report preview or submit after explicit user consent",
    )
    br_rpt.add_argument("--title", required=True, help="short bug summary")
    br_rpt.add_argument("--command", help="command and flags that triggered the issue")
    br_rpt.add_argument("--provider", choices=registry.names(), help="provider involved")
    br_rpt.add_argument("--error", help="error message or log snippet (auto-sanitized)")
    br_rpt.add_argument("--notes", help="optional reproduction notes")
    br_rpt.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
    br_rpt.add_argument("--relay-url", help="override TABETAI_BUG_REPORT_URL")
    br_rpt.add_argument("--repo", default="wayneclub/tabetai")
    br_rpt.add_argument(
        "--submit",
        action="store_true",
        help="submit to relay after showing sanitized preview and getting --consent",
    )
    br_rpt.add_argument(
        "--consent", action="store_true", help="explicit user consent to send the sanitized report"
    )


def _google_reviews_options(sub, command_name):
    gr = sub.add_parser(
        command_name,
        help="aggregate Google Maps reviews: signed-in envelope on stdin, or signed-out newest pages / sort-language union for one chosen place",
    )
    gr.add_argument(
        "--envelope-stdin",
        action="store_true",
        help="read a structured Google Maps review JSON envelope from stdin (never stored or logged)",
    )
    gr.add_argument(
        "--newest",
        action="store_true",
        help="read signed-out newest review pages for --feature (chosen place only, counts only out)",
    )
    gr.add_argument(
        "--union",
        action="store_true",
        help="read the signed-out sort/language union for --feature (chosen place only, counts only out)",
    )
    gr.add_argument("--feature", help="Google Maps feature id for --union or --newest")
    gr.add_argument("--lang", default="ja", help="local language for --union or --newest (default: ja)")
    gr.add_argument("--country", help="place country code for --union language choice (e.g. JP, US, KR)")
    gr.add_argument(
        "--target",
        type=int,
        default=20,
        help="target number of reviews for completeness check (default: 20, max: 30)",
    )


def _rednote_notes_options(sub, command_name):
    rn = sub.add_parser(
        command_name,
        help="build simplified-Chinese RedNote queries or fetch/rank candidate notes over pure HTTP",
    )
    rn.add_argument("--name", default="", help="restaurant name (converted to simplified Chinese for search)")
    rn.add_argument("--summary", help="recommend-summary.json path for batch mode across all top restaurants")
    rn.add_argument("--area", default="", help="city or district (e.g. 銀座, 東京)")
    rn.add_argument("--alias", action="append", default=[], dest="aliases", help="alternate restaurant name")
    rn.add_argument("--hashtag", action="append", default=[], dest="hashtags", help="extra hashtag without #")
    rn.add_argument(
        "--recency",
        choices=("d", "w", "m", "y", ""),
        default="y",
        help="Google tbs=qdr window for --queries (default: y)",
    )
    rn.add_argument(
        "--queries",
        action="store_true",
        help="output simplified-Chinese Google site: and RedNote keyword/hashtag URLs only",
    )
    rn.add_argument(
        "--discover",
        action="store_true",
        help="discover public RedNote note URLs over pure HTTP (via Yahoo Japan search) before fetching",
    )
    rn.add_argument(
        "--url",
        action="append",
        default=[],
        dest="urls",
        help="candidate RedNote note URL or 24-hex id (repeatable)",
    )
    rn.add_argument(
        "--urls-stdin",
        action="store_true",
        help="read candidate note URLs (lines or JSON array) from stdin",
    )
    rn.add_argument("--min-notes", type=int, default=3, help="minimum target notes before backfilling older posts (default: 3)")
    rn.add_argument("--max-notes", type=int, default=60, help="maximum notes collected for summary per shop (default: 60)")
    rn.add_argument("--recent-days", type=int, default=180, help="recency window in days prioritized for summary (default: 180)")
    rn.add_argument("--card-links", type=int, default=5, help="top note links returned for card display (default: 5)")
    rn.add_argument("--workers", type=int, default=4, help="concurrent HTTP readers (default: 4)")


def _menu_prepare_options(sub, command_name):
    parser=sub.add_parser(command_name,help="prepare one selected menu for Muse's own reading")
    parser.add_argument("--summary",type=Path)
    parser.add_argument("--index",type=int)
    parser.add_argument("--lang",default="zh-TW",choices=("zh-TW","zh-CN","en","ja","ko","es"))
    parser.add_argument("--run",type=Path)
    parser.add_argument("--continue",dest="continuation")


def _menu_save_options(sub, command_name):
    parser=sub.add_parser(command_name,help="validate and retain one selected menu reading locally")
    parser.add_argument("--run",type=Path,required=True)
    parser.add_argument("--brief",action="store_true")
    parser.add_argument("--translations",action="store_true",help="save only pending localized text")


def _menu_prune_generated_options(sub, command_name):
    parser=sub.add_parser(command_name,help="inspect expired generated menu visuals; dry-run unless --apply")
    target=parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--parent",type=Path,help="absolute summary directory containing the owned run namespace")
    target.add_argument("--run",type=Path,help="one absolute owned menu run")
    parser.add_argument("--apply",action="store_true",help="reclaim only verified terminal generated PNGs")


# Public spelling, argument builder and method on cli._Commands, in help order.
COMMANDS = {
    "search": (_search_options, "_search"),
    "detail": (_detail_options, "lookup"),
    "card": (_card_options, "lookup"),
    "gallery": (_gallery_options, "lookup"),
    "menu-prepare": (_menu_prepare_options, "_menu_prepare"),
    "menu-save": (_menu_save_options, "_menu_save"),
    "menu-prune-generated": (_menu_prune_generated_options, "_menu_prune_generated"),
    "recommend": (_recommend_options, "recommend"),
    "render-summaries": (_render_summaries_options, "_update_cards"),
    "render-translations": (_render_translations_options, "_update_cards"),
    "export-translations": (_export_translations_options, "_export_translations"),
    "compare": (_compare_options, "_compare"),
    "itinerary": (_itinerary_options, "_itinerary"),
    "favorite": (_favorite_options, "_favorite"),
    "vacancy": (_vacancy_options, "check_availability"),
    "success-card": (_success_card_options, "_success_card"),
    "picker": (_picker_options, "_picker"),
    "waitlist": (_waitlist_options, "_waitlist"),
    "finish": (_finish_options, "_finish"),
    "next": (_next_options, "_next"),
    "prewarm": (_prewarm_options, "_prewarm"),
    "wait": (_wait_options, "wait"),
    "embed-images": (_embed_images_options, "_embed"),
    "onboarding": (_onboarding_options, "_onboarding"),
    "stats": (_stats_options, "_stats"),
    "update": (_update_options, "_update"),
    "bookings": (_bookings_options, "_bookings"),
    "food": (_food, "_food"),
    "rednote-notes": (_rednote_notes_options, "_rednote_notes"),
}

_ACCOUNT_COMMANDS = {
    "points": (_points_options, "_points"),
    "history": (_history_options, "_food"),
    "booking-check": (_booking_check_options, "_booking_check"),
    "official-check": (_official_check_options, "_official_check"),
    "opentable-match": (_opentable_match_options, "_opentable_match"),
    "opentable-offer": (_opentable_offer_options, "_opentable_offer"),
    "session-sync": (_session_sync_options, "_session_sync"),
    "bug-report": (_bug_report_options, "_bug_report"),
    "google-reviews": (_google_reviews_options, "_google_reviews"),
}
COMMANDS.update(_ACCOUNT_COMMANDS)


def add_accounts(sub):
    """Install only the account-related parsers for standalone account tools."""
    for name, (configure, _) in _ACCOUNT_COMMANDS.items():
        configure(sub, name)
