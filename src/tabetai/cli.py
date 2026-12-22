"""Tabetai cli."""

import argparse
import json
import sys

from tabetai.application.availability import vacancy
from tabetai.localization.i18n import DEFAULT_LANG
from tabetai.presentation.muse.compare import _write_compare, compare
from tabetai.presentation.muse.favorites import render_favorites
from tabetai.presentation.muse.receipt import success_card
from tabetai.presentation.muse.recommendation import _render_card, render_summaries, render_translations
from tabetai.localization.translate import export_local_additions
from tabetai.providers import tabelog
from tabetai.providers.points import points
from tabetai.providers.history import history
from tabetai.providers.booking import booking_check
from tabetai.providers.session_sync import session_sync
from tabetai.application.recommendation import (RecommendFailed, recommend,
                                                recommend_with_retry)
from tabetai.application.snapshot import run_search
from tabetai.application.workspace import bookings, favorite, waitlist


def main():
    ap = argparse.ArgumentParser(description="Tabelog plain-HTTP search/detail/vacancy (read-only)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="search by area/keyword/genre, filter by rating, optional vacancy filter")
    s.add_argument("--area", help="area, e.g. Ginza, Shinjuku, Namba (aliases in several languages)")
    s.add_argument("--keyword", help="keyword, e.g. a restaurant name or cuisine word")
    s.add_argument("--genre", help="genre: sushi/ramen/yakiniku/yakitori/korean/gyutan/churrasco/seafood/nabe/shabu/sukiyaki/crab/dessert/izakaya/cafe/steak/italian/washoku/teppanyaki (strict: yakiniku excludes yakitori/Korean/churrasco/gyutan specialists)")
    s.add_argument("--min-rating", type=float, default=3.6)
    s.add_argument("--vacancy-date", help="YYYY-MM-DD, enables the vacancy filter")
    s.add_argument("--vacancy-time", help="HH:MM")
    s.add_argument("--people", type=int)
    s.add_argument("--pages", type=int, default=1)
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--max-lunch-budget", type=int, help="max lunch-budget low end (JPY)")
    s.add_argument("--locale", default="tw", choices=["tw", "en"])
    snapshot = s.add_mutually_exclusive_group()
    snapshot.add_argument("--snapshot", metavar="FILE", help="read a recent local directory snapshot only")
    snapshot.add_argument("--save-snapshot", metavar="FILE", help="save a live directory search for later local use")

    d = sub.add_parser("detail", help="one restaurant in detail")
    d.add_argument("--url", required=True, help="restaurant URL (the url from search results)")
    d.add_argument("--locale", default="tw", choices=["tw", "en"])

    c = sub.add_parser("card", help="info-card material: courses/photos/reviews/menu")
    c.add_argument("--url", required=True)
    c.add_argument("--reviews", type=int, default=3)
    c.add_argument("--locale", default="tw", choices=["tw", "en"])

    g = sub.add_parser("gallery", help="fetch photos only for a selected restaurant")
    g.add_argument("--url", required=True)
    g.add_argument("--locale", default="tw", choices=["tw", "en"])

    rc = sub.add_parser("recommend", help="fixed pipeline: search -> rank -> 5 card HTML files + compact summary")
    rc.add_argument("--area", help="area, e.g. Ginza (aliases in several languages)")
    rc.add_argument("--keyword", help="keyword")
    rc.add_argument("--genre", help="genre: sushi/ramen/yakiniku/yakitori/korean/gyutan/churrasco/seafood/nabe/shabu/sukiyaki/crab/dessert/izakaya/cafe/steak/italian/washoku/teppanyaki (strict: yakiniku excludes yakitori/Korean/churrasco/gyutan specialists)")
    rc.add_argument("--date", help="YYYY-MM-DD")
    rc.add_argument("--time", help="HH:MM")
    rc.add_argument("--people", type=int, default=None)
    rc.add_argument("--min-rating", type=float, default=3.6, help="default rating threshold (auto-relaxed stepwise with a note when short)")
    rc.add_argument("--min-reviews", type=int, default=200, help="default review-count threshold (auto-relaxed stepwise with a note when short)")
    rc.add_argument("--budget", type=int, default=None, help="per-person budget cap (JPY, optional; omitted = value judged against the same-area/same-cuisine price median)")
    rc.add_argument("--meal", choices=["lunch", "dinner"], help="default: inferred from --time")
    rc.add_argument("--limit", type=int, default=5)
    rc.add_argument("--available-only", action="store_true", help="only restaurants with a confirmed slot at the requested date/time; widen candidates and filter out no-vacancy places, returning a fresh top 5")
    rc.add_argument("--preview-only", action="store_true", help="fast first paint: search-list preview cards only (<3s target), no enrichment; run again without it in the background for full cards")
    rc.add_argument("--availability-days", type=int, choices=range(1, 8), default=2,
                    help="days of slot preview for primary cards (default 2: target day + next day; use vacancy --days 7 for a selected restaurant)")
    rc.add_argument("--with-gallery", action="store_true",
                    help="fetch food/interior/exterior gallery pages during recommend (default: deferred, hero photos fill the strip; gallery command fetches on demand)")
    rc.add_argument("--with-compare", action="store_true",
                    help="generate the compare card during recommend (default: deferred until the user taps Compare; compare command generates it on demand)")
    rc.add_argument("--out-dir", default="recommend-out", help="output directory for card HTML and summary")
    rc.add_argument("--prefer-view", action="store_true", help="only when the user explicitly asks for a view/night view: view signals add points; off by default")
    rc.add_argument("--prefer-vegetarian", action="store_true", help="only when the user asks for vegetarian: vegetarian signals add points and a pill; off by default")
    rc.add_argument("--ayce", choices=["only", "exclude", "any"], default="any", help="all-you-can-eat (food, 食べ放題) hard filter: only = ranking contains ONLY food-AYCE places (drink-only 飲み放題 does not count), exclude = no food-AYCE places, any = mixed and labeled. Ask the user first for AYCE-common cuisines (yakiniku etc.); see SKILL.md")
    rc.add_argument("--prefer", help="user preference conditions, comma-separated, order = importance (earlier weighs more): view/vegetarian/ayce/quiet/private_room/non_smoking/counter/date/celebration/child_friendly (aliases in several languages also accepted). Matched adds points, unmatched never subtracts, no hard filter; no-raw is a penalty condition")
    rc.add_argument("--no-raw", action="store_true", help="only when the user does not eat raw food: raw-focused places (sushi/sashimi) are heavily penalized, cooked courses preferred, card flagged; also via --prefer no-raw. Not mentioned = off")
    rc.add_argument("--avoid", help="ingredients the user does not eat (dislike, not allergy), comma-separated (e.g. beef,lamb,pork,fish; aliases in several languages accepted): places built around them are penalized and flagged, courses avoiding them preferred, Japanese booking note attached; not mentioned = off")
    rc.add_argument("--allergy", help="user allergens, comma-separated (e.g. shrimp,peanut; aliases in several languages accepted): detects the ingredient in menu/courses or category risk such as seafood restaurants, card warning plus Japanese booking note; not mentioned = not detected")
    rc.add_argument("--review-summaries", help="review-summaries JSON file (optional; injected while generating cards)")
    rc.add_argument("--locale", default="tw", choices=["tw", "en"])
    rc.add_argument("--lang", default=DEFAULT_LANG, choices=["zh-TW", "zh-CN", "en", "ja", "ko"], help="card UI language; set from the user's chat language (restaurant/course names stay original)")

    rs = sub.add_parser("render-summaries", help="inject review-summary JSON into generated cards")
    rs.add_argument("--summary", required=True, help="path to recommend-summary.json")
    rs.add_argument("--summaries", required=True, help="summaries JSON: {rank or restaurant name: 1-2 sentence summary}, in the user's language")
    rs.add_argument("--lang", default=None, choices=["zh-TW", "zh-CN", "en", "ja", "ko"], help="compare-card UI language; defaults to the language recorded in the summary")
    rs.add_argument("--translations", help="agent batch-translations JSON (optional; injected together with summaries)")

    rt = sub.add_parser("render-translations", help="inject the agent's one batch translation of strings-to-translate.json into cards + local overlay cache (mandatory before presenting full cards)")
    rt.add_argument("--summary", required=True, help="path to recommend-summary.json")
    rt.add_argument("--translations", required=True, help="translations JSON: {source or id: translation}")
    rt.add_argument("--lang", default=None, choices=["zh-TW", "zh-CN", "en", "ja", "ko"])

    et = sub.add_parser("export-translations", help="export local overlay additions in seed format, to contribute back to the repo seed cache")
    et.add_argument("--out", help="output JSON path (default: stdout only)")

    cp = sub.add_parser("compare", help="compare for the user: build one polished compare card from a recommend summary (five rows + best markers + pick-for-me), returns pick = highest-ranked online-bookable place")
    cp.add_argument("--summary", required=True, help="path to recommend-summary.json")
    cp.add_argument("--summaries", help="review-summaries JSON (optional, for reasons; defaults to review-summaries.json beside the summary)")
    cp.add_argument("--out-dir", help="compare-card output directory (default: beside the summary)")
    cp.add_argument("--lang", default=DEFAULT_LANG, choices=["zh-TW", "zh-CN", "en", "ja", "ko"], help="card UI language; set from the user's chat language")

    fv = sub.add_parser("favorite", help="favorite restaurants: add/list/remove/compare (user workspace only)")
    fv.add_argument("--file", help="favorites file path (default ~/workspace/tabetai-favorites.json)")
    fsub = fv.add_subparsers(dest="fav_cmd", required=True)
    fa = fsub.add_parser("add"); fa.add_argument("--summary", required=True); fa.add_argument("--rank", type=int, required=True)
    fsub.add_parser("list")
    fr = fsub.add_parser("remove"); fr.add_argument("--index", type=int); fr.add_argument("--name")
    fc = fsub.add_parser("compare"); fc.add_argument("--out-dir", default="recommend-out"); fc.add_argument("--lang", default=DEFAULT_LANG, choices=["zh-TW", "zh-CN", "en", "ja", "ko"], help="card UI language; set from the user's chat language")

    v = sub.add_parser("vacancy", help="check seats for a restaurant on a date/time/party size")
    v.add_argument("--name", help="restaurant name")
    v.add_argument("--url", help="restaurant URL (used to match the id)")
    v.add_argument("--id", help="restaurant id")
    v.add_argument("--area", help="area, to narrow same-named places")
    v.add_argument("--date", required=True, help="YYYY-MM-DD")
    v.add_argument("--time", help="HH:MM")
    v.add_argument("--people", type=int, default=2)
    v.add_argument("--days", type=int, choices=range(1, 8), default=1,
                   help="check up to seven days for the selected restaurant")
    v.add_argument("--locale", default="tw", choices=["tw", "en"])


    sc = sub.add_parser("success-card", help="booking-success card from booking JSON (fixed template, see integrations/muse/DESIGN.md)")
    sc.add_argument("--booking-json", required=True, help="booking JSON file (fields documented in render_success_card)")
    sc.add_argument("--out", default="booking-success-card.html", help="output HTML path")
    sc.add_argument("--lang", default=DEFAULT_LANG, choices=["zh-TW", "zh-CN", "en", "ja", "ko"], help="card UI language; set from the user's chat language")

    wl = sub.add_parser("waitlist", help="seat watchlist: add/list/check/remove (check is plain-HTTP; book only after user confirmation)")
    wl.add_argument("--file", help="watchlist file path (default ~/workspace/tabetai-waitlist.json)")
    wl.add_argument("--locale", default="tw", choices=["tw", "en"])
    wsub = wl.add_subparsers(dest="wait_cmd", required=True)
    wa = wsub.add_parser("add"); wa.add_argument("--name", required=True); wa.add_argument("--url"); wa.add_argument("--area"); wa.add_argument("--date", required=True); wa.add_argument("--time"); wa.add_argument("--people", type=int, default=2); wa.add_argument("--plan"); wa.add_argument("--note")
    wsub.add_parser("list")
    wc = wsub.add_parser("check"); wc.add_argument("--index", type=int)
    wr = wsub.add_parser("remove"); wr.add_argument("--index", type=int); wr.add_argument("--name")

    bk = sub.add_parser("bookings", help="local booking records (user workspace only, never uploaded): add/list/reminders/update/remove; day-before reminder on by default")
    bk.add_argument("--file", help="bookings file path (default ~/workspace/tabetai-bookings.json)")
    bsub = bk.add_subparsers(dest="bookings_cmd", required=True)
    ba = bsub.add_parser("add"); ba.add_argument("--booking-json", help="success-card booking JSON file"); ba.add_argument("--name"); ba.add_argument("--url"); ba.add_argument("--date"); ba.add_argument("--time"); ba.add_argument("--people", type=int); ba.add_argument("--booking-number"); ba.add_argument("--status", choices=["confirmed", "cancelled", "completed", "no_show"])
    bl = bsub.add_parser("list"); bl.add_argument("--upcoming", action="store_true")
    br = bsub.add_parser("reminders"); br.add_argument("--within-days", type=int, default=0, help="also return day-before reminders due within N days (for scheduling ahead)"); br.add_argument("--mark", action="store_true", help="record due reminders as sent so they are not repeated"); br.add_argument("--include-sent", action="store_true")
    bu = bsub.add_parser("update"); bu.add_argument("--index", type=int); bu.add_argument("--booking-number"); bu.add_argument("--booking-json"); bu.add_argument("--date"); bu.add_argument("--time"); bu.add_argument("--people", type=int); bu.add_argument("--status", choices=["confirmed", "cancelled", "completed", "no_show"])
    brm = bsub.add_parser("remove"); brm.add_argument("--index", type=int); brm.add_argument("--booking-number"); brm.add_argument("--name")

    pt = sub.add_parser("points", help="Tabelog V-point balance/expiry/history over plain HTTP (needs the user's own session cookie via TABETAI_TABELOG_COOKIE or --cookie-file; never cached or stored)")
    pt_src = pt.add_mutually_exclusive_group()
    pt_src.add_argument("--cookie-file", help="local cookie file (Netscape format or raw Cookie header) from the user's own logged-in Tabelog session")
    pt_src.add_argument("--cookie-stdin", action="store_true", help="host-mediated session handoff: read tabelog.com cookies from stdin once, in memory only, never stored")
    pt_src.add_argument("--html-file", help="parse a saved points-page HTML file instead of fetching")
    pt_src.add_argument("--html-stdin", action="store_true", help="parse points-page HTML piped on stdin (browser data-sync; nothing written to disk)")
    pt_src.add_argument("--text-stdin", action="store_true", help="parse points-page innerText piped on stdin (fastest no-platform browser sync; nothing written to disk)")

    hs = sub.add_parser("history", help="Tabelog visit-history taste profile over plain HTTP, consent-first (aggregate only, raw history never stored; --revoke deletes the profile)")
    hs.add_argument("--consent", action="store_true", help="explicit user consent to analyze past visits; without it nothing is fetched")
    hs_src = hs.add_mutually_exclusive_group()
    hs_src.add_argument("--cookie-file", help="local cookie file from the user's own session; read once, never stored")
    hs_src.add_argument("--cookie-stdin", action="store_true", help="host-mediated session handoff: read tabelog.com cookies from stdin once, in memory only, never stored")
    hs_src.add_argument("--html-file", help="parse a saved history-page HTML file instead of fetching (parser validation)")
    hs_src.add_argument("--html-stdin", action="store_true", help="parse history-page HTML piped on stdin (browser data-sync; raw history never written to disk)")
    hs_src.add_argument("--text-stdin", action="store_true", help="parse history-page innerText piped on stdin (fastest no-platform browser sync; raw history never written to disk)")
    hs.add_argument("--visited-list", action="store_true", help="input is the visited-restaurants list itself: rows count as visited (cancelled/future still excluded)")
    hs.add_argument("--save-profile", action="store_true", help="save aggregate taste profile locally (default ~/workspace/tabetai-taste-profile.json, never uploaded)")
    hs.add_argument("--profile-file", help="taste profile path override")
    hs.add_argument("--revoke", action="store_true", help="stop history use and delete the derived profile")

    bc = sub.add_parser("booking-check", help="plain-HTTP booking pre-check: official vacancy JSON API slots + form URL + cancellation deadline/plans/auth state (never submits; auth/card/final submit stay in the user's browser)")
    bc.add_argument("--url", help="restaurant URL (id is extracted)")
    bc.add_argument("--id", help="restaurant id")
    bc.add_argument("--date", required=True, help="YYYY-MM-DD")
    bc.add_argument("--time", help="HH:MM")
    bc.add_argument("--people", type=int, default=2)
    bc.add_argument("--plan-id", help="course plan id (default: seat-only)")
    bc.add_argument("--locale", default="tw", choices=["tw", "en", "kr", "cn", "th"])
    bc_src = bc.add_mutually_exclusive_group()
    bc_src.add_argument("--cookie-file", help="local cookie file from the user's own session, only to report login state; never stored")
    bc_src.add_argument("--cookie-stdin", action="store_true", help="host-mediated session handoff via stdin, in memory only, never stored")

    ss = sub.add_parser("session-sync", help="automatic browser session-sync flow planner: check Tabelog login in the browser, ask the user to log in only if logged out, then sync account data to the plain-HTTP tool (cookie never leaves the browser; --host-cookie-handoff switches to --cookie-stdin when the host supports it)")
    ss.add_argument("--purpose", choices=["history", "visited-list", "points", "login-state"], default="history")
    ss.add_argument("--consent", action="store_true", help="user consented to this read; without it the flow stops at ask_consent and no browser is opened")
    ss.add_argument("--browser-state", choices=["unknown", "logged_in", "logged_out"], default="unknown", help="observed login state from the browser page innerText")
    ss.add_argument("--browser", choices=["auto", "device", "cloud"], default="auto", help="device = phone browser where the login lives, cloud otherwise")
    ss.add_argument("--host-cookie-handoff", action="store_true", help="host can pipe tabelog.com cookies on stdin; sync via --cookie-stdin instead of innerText")

    args = ap.parse_args()
    # input validation: fail with a clear message, never silently misrun
    import re as _re
    def _bad(msg): ap.error(msg)
    for _f in ("people", "limit", "pages", "budget", "min_reviews", "max_lunch_budget", "reviews"):
        _v = getattr(args, _f, None)
        if _v is not None and _v < (0 if _f == "min_reviews" else 1):
            _bad(f"--{_f.replace('_','-')} must be positive")
    if getattr(args, "people", None) is not None and args.people > 100:
        _bad("--people over 100 is not an online-booking party size; "
             "confirm the number (large groups usually need a banquet/phone booking)")
    # Dates/times are Japan time (Asia/Tokyo), never the user's local zone:
    # a "tomorrow" computed in a US/EU timezone can already be today in Japan.
    from datetime import date as _date, datetime as _dt
    from zoneinfo import ZoneInfo as _ZI
    _now_jp = _dt.now(_ZI("Asia/Tokyo"))
    _parsed = {}
    for _f in ("date", "vacancy_date"):
        _v = getattr(args, _f, None)
        if _v:
            if not _re.fullmatch(r"\d{4}-\d{2}-\d{2}", _v): _bad(f"--{_f.replace('_','-')} must be YYYY-MM-DD")
            try: _parsed[_f] = _date.fromisoformat(_v)
            except ValueError: _bad(f"--{_f.replace('_','-')} {_v} is not a real calendar date")
            if _parsed[_f] < _now_jp.date():
                _bad(f"--{_f.replace('_','-')} {_v} is in the past in Japan time "
                     f"(today in Japan is {_now_jp.date().isoformat()}); confirm the date")
    for _f, _tf in (("date", "time"), ("vacancy_date", "vacancy_time")):
        _v = getattr(args, _tf, None)
        if _v and not _re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", _v): _bad(f"--{_tf.replace('_','-')} must be HH:MM")
        if _v and _parsed.get(_f) == _now_jp.date():
            _hh, _mm = map(int, _v.split(":"))
            if (_hh, _mm) <= (_now_jp.hour, _now_jp.minute):
                _bad(f"--{_tf.replace('_','-')} {_v} today has already passed in Japan time "
                     f"(now {_now_jp:%H:%M} JST); confirm the date/time")
    if args.cmd == "recommend":
        args.people_assumed = args.people is None
        if args.people is None: args.people = 2
        args.time_assumed = not args.time
    def check_availability(options):
        return vacancy(options, catalog=tabelog.create_catalog())

    def _render_summaries(options):
        out = {}
        if getattr(options, "translations", None):
            out["translations"] = render_translations(options)
        out.update(render_summaries(options))
        return out
    def _export_translations(options):
        data = export_local_additions()
        if options.out:
            with open(options.out, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        return {"exported_entries": sum(len(v) for v in data.values()),
                "out": options.out, "translations": data}
    fn = {
        "search": lambda options: run_search(options, tabelog.search),
        "detail": tabelog.detail, "card": tabelog.card, "gallery": tabelog.gallery,
        "vacancy": check_availability,
        # Bounded retry: at most 3 attempts total on transient failures,
        # then the failure reason is reported (never retry endlessly).
        "recommend": lambda options: recommend_with_retry(lambda: recommend(
            options, catalog=tabelog.create_catalog(), render_card=_render_card, write_compare=_write_compare)),
        "render-summaries": _render_summaries, "render-translations": render_translations,
        "export-translations": _export_translations, "compare": compare,
        "favorite": lambda options: favorite(options, render_favorites=render_favorites),
        "waitlist": lambda options: waitlist(options, check_availability=check_availability),
        "success-card": success_card, "points": points, "history": history, "booking-check": booking_check,
        "bookings": bookings, "session-sync": session_sync,
    }[args.cmd]
    try:
        print(json.dumps(fn(args), ensure_ascii=False, indent=2))
    except RecommendFailed as e:
        print(json.dumps(e.payload, ensure_ascii=False)); sys.exit(1)
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False)); sys.exit(1)
