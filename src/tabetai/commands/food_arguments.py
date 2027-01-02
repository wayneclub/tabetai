"""Command syntax for optional food and visit workflows."""

from argparse import SUPPRESS
from pathlib import Path


def add_parsers(sub, name="food"):
    food = sub.add_parser(
        name,
        help="food understanding: local SQLite search and guides; evaluate reads selected public venue pages",
    )
    actions = food.add_subparsers(dest="food_cmd", required=True)

    def knowledge(name, text):
        p = actions.add_parser(name, help=text)
        p.add_argument(
            "--corpus", help="food corpus directory (default: TABETAI_FOOD_CORPUS, then the packaged release)"
        )
        p.add_argument(
            "--allow-draft",
            action="store_true",
            help="permit unpublished knowledge; every claim stays marked unverified",
        )
        p.add_argument("--as-of", help="evaluation time, RFC3339 with offset (default: now)")
        return p

    def personal(p):
        p.add_argument(
            "--preferences", help="dietary memory file (default ~/workspace/tabetai-preferences.json)"
        )
        p.add_argument(
            "--person",
            action="append",
            help="whose remembered restrictions apply; repeat for companions (default: user)",
        )
        p.add_argument(
            "--override-dislike",
            action="append",
            default=[],
            help="lift one remembered dislike for this meal; allergies cannot be lifted",
        )
        p.add_argument(
            "--no-memory", action="store_true", help="ignore remembered data and the taste profile"
        )
        p.add_argument("--feedback-file")
        p.add_argument("--profile-file")
        p.add_argument("--consent-file")

    def vocabulary(p):
        p.add_argument("--market", type=str.upper, help="destination country, e.g. TW, KR or US")
        p.add_argument("--language", help="display language tag, e.g. zh-TW, th or fr")
        source = p.add_mutually_exclusive_group()
        source.add_argument("--refresh", action="store_true", help="public SQLite release is not active; use bundled knowledge safely")
        source.add_argument("--knowledge-db", type=Path,
                            help="verified local preview food.db with adjacent food-manifest.json")
        p.add_argument("--knowledge-cache", type=Path,
                       help="optional explicit private preview cache and trust ledger; requires --knowledge-db")

    p = actions.add_parser("guide", help="local food suggestions and scoped source-backed cultural context")
    vocabulary(p)
    personal(p)
    p.add_argument("--personalize", action="store_true", help="apply local preferences and consented taste history")
    p.add_argument("--area", help="city, prefecture or region, e.g. 福岡 or 九州; omit for the season alone")
    p.add_argument("--date", help="actual destination-local meal date YYYY-MM-DD; no invented seasonal context")
    from tabetai.commands.parsing import occasion_id as _occasion_id
    p.add_argument("--occasion-id", type=_occasion_id, action="append",
                   help="exact typed occasion explicitly requested by the user; does not prove its date or venue supply")
    p.add_argument("--context-mode", choices=("apply", "off"), default="apply",
                   help="off preserves the previous guide without contextual advice")
    p.add_argument("--topic", help="one section instead, by a word of its heading, e.g. ramen, crab, light")
    p = knowledge("resolve", "find entity IDs for names in any supported language")
    vocabulary(p)
    p.add_argument("--term", action="append", required=True)
    p.add_argument("--reference-examples", action="store_true",
                   help="include bounded source-attributed examples for exact resolved names (unreviewed, not menu or dietary facts)")
    p = actions.add_parser("paths", help="opt-in local reviewed food paths (shadow; no rank or venue effect)")
    vocabulary(p)
    p.add_argument("--term", required=True, help="one exact typed food name or canonical identity")
    p.add_argument("--intent", choices=("explain", "seasonal", "alternative"), default="explain")
    p.add_argument("--area", help="exact destination; unknown cities are not inferred")
    p.add_argument("--date", help="actual destination-local meal date YYYY-MM-DD")
    p.add_argument("--occasion-id", type=_occasion_id, action="append",
                   help="explicit occasion for separate provisional advice")
    p.add_argument("--as-of", help="explicit offset-aware evaluation clock")
    from tabetai.domain.food_policy import DIMENSIONS
    p.add_argument("--dimension", choices=DIMENSIONS, help="soft sensory preference for alternative paths")
    p.add_argument("--max-level", type=int, choices=range(5), help="maximum sensory level (0–4; not a dietary rule)")
    p = knowledge("retrieve", "ranked food directions with evidence for a structured context")
    p.add_argument("--context", required=True)
    p.add_argument("--term", action="append", default=[])
    p.add_argument("--out")
    personal(p)
    p = knowledge("plan", "validate host directions and create bounded searches")
    p.add_argument("--context", required=True)
    p.add_argument("--directions", required=True)
    p.add_argument("--area", help="provider area name, e.g. Ginza")
    p.add_argument("--out")
    personal(p)
    p = knowledge("evaluate", "run a plan read-only and rank meal offers")
    p.add_argument("--plan", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--limit", type=int, default=5, choices=range(1, 11))
    p.add_argument("--locale", default="tw", choices=["tw", "en"])
    p.add_argument("--cards", action="store_true", help="also render the existing venue cards")
    personal(p)

    pref = actions.add_parser("preference", help="local dietary memory and taste preferences").add_subparsers(
        dest="action", required=True
    )
    for name in ("show", "record", "remove", "check-menu"):
        p = pref.add_parser(name)
        p.add_argument("--file", help="default ~/workspace/tabetai-preferences.json")
        if name == "record":
            p.add_argument(
                "--input", required=True, help="JSON: a dietary entry (has type) or a preference event"
            )
            p.add_argument(
                "--agreed",
                action="store_true",
                help="the user agreed to keep this taste preference long term",
            )
            p.add_argument("--replaces", help="ID of the entry this one corrects")
        elif name == "remove":
            p.add_argument("--id", required=True)
        elif name == "check-menu":
            p.add_argument("--item", action="append", required=True)
            p.add_argument("--person", action="append")

    feed = actions.add_parser("feedback", help="typed post-visit feedback, stored locally").add_subparsers(
        dest="action", required=True
    )
    for name in ("eligible", "record", "list", "remove", "opt-out", "opt-in"):
        p = feed.add_parser(name)
        p.add_argument("--file", help="default ~/workspace/tabetai-feedback.json")
        if name == "eligible":
            p.add_argument("--bookings")
            p.add_argument(
                "--mark",
                action="store_true",
                help="record that the question is being asked now, so it is never repeated",
            )
        elif name == "record":
            p.add_argument("--input", required=True)
        elif name == "remove":
            p.add_argument("--id", required=True)


def add_history_actions(past):
    _history_source(past, envelope=True)
    past.add_argument("--consent-file")
    actions = past.add_subparsers(dest="action")
    for name in ("status", "consent", "fetch", "show", "exclude", "forget"):
        p = actions.add_parser(name)
        p.add_argument("--consent-file", default=SUPPRESS)
        p.add_argument("--profile-file", default=SUPPRESS)
        if name == "consent":
            p.add_argument(
                "--answer",
                required=True,
                choices=["yes", "no", "later", "revoke"],
                help="the user's own answer; no/later/revoke delete any profile",
            )
        elif name == "fetch":
            _history_source(p)
        elif name == "exclude":
            p.add_argument("--cuisine", required=True)


def _history_source(parser, *, envelope=False):
    parser.add_argument(
        "--url", help="history page address seen on the logged-in site; default: the link on the points page"
    )
    source = parser.add_mutually_exclusive_group()
    if envelope:
        source.add_argument(
            "--envelope-stdin",
            action="store_true",
            help="read validated browser history pages from stdin, never save raw rows",
        )
    source.add_argument(
        "--text-stdin",
        action="store_true",
        help="page innerText from the logged-in browser on stdin (default route; the cookie stays there)",
    )
    source.add_argument(
        "--html-stdin", action="store_true", help="page HTML from the logged-in browser on stdin"
    )
    source.add_argument(
        "--html-file", action="append", help="parse a page the user saved instead of fetching"
    )
    source.add_argument(
        "--cookie-file", help="user's own session (or TABETAI_TABELOG_COOKIE); used once, never stored"
    )
    source.add_argument(
        "--cookie-stdin", action="store_true", help="session handed over by the host on stdin; memory only"
    )
    parser.add_argument(
        "--visited-list",
        action="store_true",
        help="the page is the visited-restaurants list, so its rows count as visited",
    )
    parser.add_argument("--max-pages", type=int, default=5, choices=range(1, 10 + 1))
    parser.add_argument(
        "--with-bookings", nargs="?", const="", help="also use local booking records (optional file)"
    )



def parse_read_args(argv):
    """Use the same food option builder without constructing unrelated parsers."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from tabetai.commands.parsing import JsonArgumentParser, calendar_day
    from tabetai.domain.destination import time_zone
    from tabetai.providers.markets import market_of

    parser = JsonArgumentParser(description="Tabelog plain-HTTP search/detail/vacancy (read-only)")
    add_parsers(parser.add_subparsers(dest="cmd", required=True))
    options = parser.parse_args(argv)
    if getattr(options, "context_mode", None) == "off" and getattr(options, "occasion_id", None):
        parser.error("Remove --occasion-id when using --context-mode off")
    if options.food_cmd == "paths" and not options.market:
        parser.error("--market is required for food paths")
    area, market = getattr(options, "area", None), options.market
    options.resolved_market = market_of(area, market)
    if day := getattr(options, "date", None):
        zone = time_zone(area, options.resolved_market)
        today = datetime.now(ZoneInfo(zone or "Etc/GMT+12")).date()
        calendar_day(day, "date", today=today, there="in Japan" if zone == "Asia/Tokyo" else "there",
                     error=parser.error)
    return options
