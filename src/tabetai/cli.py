"""Tabetai cli."""

import argparse
import json
from pathlib import Path
import sys
from urllib.error import HTTPError

from tabetai.domain.cuisines import cuisine_id
from tabetai.localization.i18n import DEFAULT_LANG
from tabetai.ports.catalog import SUPPORTED_LOCALES, SearchQuery
from tabetai.providers import registry
from tabetai.providers.cooldown import Cooldown, failure, wait
from tabetai.providers.tabelog_areas import require_one_place


def main():
    ap = argparse.ArgumentParser(description="Tabelog plain-HTTP search/detail/vacancy (read-only)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="search by area/keyword/genre, filter by rating, optional vacancy filter")
    s.add_argument("--area", help="area, e.g. Ginza, Shinjuku, Namba (aliases in several languages)")
    s.add_argument("--keyword", help="keyword, e.g. a restaurant name or cuisine word")
    s.add_argument("--genre", type=cuisine_id, help="genre: sushi/ramen/yakiniku/yakitori/korean/gyutan/churrasco/seafood/nabe/shabu/sukiyaki/crab/dessert/izakaya/cafe/steak/italian/washoku/teppanyaki/tempura/tonkatsu/udon/soba/unagi/curry/gyoza/okonomiyaki/monjayaki/kushiage/motsunabe/chinese/hamburger/buffet, or the same word in Chinese, Japanese or Korean (strict: yakiniku excludes yakitori/Korean/churrasco/gyutan specialists)")
    s.add_argument("--min-rating", type=float, default=3.6)
    s.add_argument("--vacancy-date", help="YYYY-MM-DD, enables the vacancy filter")
    s.add_argument("--vacancy-time", help="HH:MM")
    s.add_argument("--people", type=int)
    s.add_argument("--pages", type=int, default=1)
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--max-lunch-budget", type=int, help="max lunch-budget low end (JPY)")
    s.add_argument("--budget-min", type=int, help="minimum per-person budget (JPY)")
    s.add_argument("--budget-max", type=int, help="maximum per-person budget (JPY)")
    s.add_argument("--meal", choices=["lunch", "dinner"], help="meal period for budget/availability")
    s.add_argument("--private-room", action="store_true", help="require private or semi-private room")
    s.add_argument("--non-smoking", action="store_true", default=None, help="require non-smoking seating")
    s.add_argument("--counter", action="store_true", help="require counter seating")
    s.add_argument("--kid-friendly", action="store_true", help="kid/preschooler friendly")
    s.add_argument("--ayce-food", action="store_true", help="all-you-can-eat (tabehodai/buffet)")
    s.add_argument("--ayce-drink", action="store_true", help="all-you-can-drink (nomihodai/free-flow)")
    s.add_argument("--card-accepted", action="store_true", help="credit card accepted")
    s.add_argument("--scene", choices=["date", "business", "family", "anniversary", "friends", "solo", "group"])
    s.add_argument("--sort", help="provider sort preference (e.g. rating, low_price, distance)")
    s.add_argument("--provider", default="tabelog", choices=registry.names(), help="catalog provider (default: tabelog)")
    s.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
    snapshot = s.add_mutually_exclusive_group()
    snapshot.add_argument("--snapshot", metavar="FILE", help="read a recent local directory snapshot only")
    snapshot.add_argument("--save-snapshot", metavar="FILE", help="save a live directory search for later local use")

    d = sub.add_parser("detail", help="one restaurant in detail")
    d.add_argument("--url", required=True, help="restaurant URL (the url from search results)")
    d.add_argument("--provider", default=None, choices=registry.names(), help="catalog provider (auto-detected from URL)")
    d.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)

    c = sub.add_parser("card", help="info-card material: courses/photos/reviews/menu")
    c.add_argument("--url", required=True)
    c.add_argument("--provider", default=None, choices=registry.names(), help="catalog provider (auto-detected from URL)")
    c.add_argument("--reviews", type=int, default=3)
    c.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)

    g = sub.add_parser("gallery", help="fetch photos only for a selected restaurant")
    g.add_argument("--url", required=True)
    g.add_argument("--provider", default=None, choices=registry.names(), help="catalog provider (auto-detected from URL)")
    g.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)

    rc = sub.add_parser("recommend", help="fixed pipeline: search -> rank -> 5 card HTML files + compact summary")
    rc.add_argument("--provider", default="tabelog", choices=registry.names(), help="catalog provider (default: tabelog)")
    rc.add_argument("--area", help="area, e.g. Ginza (aliases in several languages)")
    rc.add_argument("--keyword", help="keyword")
    rc.add_argument("--genre", type=cuisine_id, help="genre: sushi/ramen/yakiniku/yakitori/korean/gyutan/churrasco/seafood/nabe/shabu/sukiyaki/crab/dessert/izakaya/cafe/steak/italian/washoku/teppanyaki/tempura/tonkatsu/udon/soba/unagi/curry/gyoza/okonomiyaki/monjayaki/kushiage/motsunabe/chinese/hamburger/buffet, or the same word in Chinese, Japanese or Korean (strict: yakiniku excludes yakitori/Korean/churrasco/gyutan specialists)")
    rc.add_argument("--date", help="YYYY-MM-DD")
    rc.add_argument("--time", help="HH:MM")
    rc.add_argument("--people", type=int, default=None)
    rc.add_argument("--min-rating", type=float, help="explicit rating floor, disables automatic relaxation for ratings")
    rc.add_argument("--min-reviews", type=int, help="explicit review count floor, disables automatic relaxation for reviews")
    rc.add_argument("--budget", type=int, default=None, help="per-person budget cap (JPY, optional; omitted = value judged against the same-area/same-cuisine price median)")
    rc.add_argument("--meal", choices=["lunch", "dinner"], help="default: inferred from --time")
    rc.add_argument("--limit", type=int, default=5)
    rc.add_argument("--available-only", action="store_true", help="only restaurants with a confirmed slot at the requested date/time; widen candidates and filter out no-vacancy places, returning a fresh top 5")
    rc.add_argument("--with-gallery", action="store_true",
                    help="fetch food/interior/exterior gallery pages during recommend (default: deferred, hero photos fill the strip; gallery command fetches on demand)")
    rc.add_argument("--with-compare", action="store_true",
                    help="generate the compare card during recommend (default: deferred until the user taps Compare; compare command generates it on demand)")
    rc.add_argument("--regional-alternatives", action="store_true",
                    help="allow a source-backed local alternative when the requested cuisine is sparse")
    rc.add_argument("--embed-images", action="store_true", help="download photos during enrichment and inline image bytes before returning")
    rc.add_argument("--backup-limit", type=int, choices=range(0, 6), default=None,
                    help="additional full cards beyond the requested count (default 0)")
    rc.add_argument("--search-pages", type=int, choices=range(1, 4), default=3,
                    help="maximum discovery pages; add pages after filtering unique candidates")
    rc.add_argument("--availability-days", type=int, choices=range(1, 8), default=None,
                    help="days of slot checks for primary cards (default 2: target day + next day; 1 with --muse-assist; use vacancy --days 7 for a selected restaurant)")
    rc.add_argument("--prefetch-limit", type=int, choices=range(5), default=4,
                    help="maximum speculative venue details while waiting for host selection")
    selection = rc.add_mutually_exclusive_group()
    rc.add_argument("--all-candidates", action="store_true",
                    help="with --muse-once, enrich every eligible venue in the bounded discovery batch")
    rc.add_argument("--muse-once", action="store_true",
                    help="combine choice and text on up to seven enriched candidates")
    rc.add_argument("--dietary-memory", type=Path, metavar="FILE",
                    help="with --next-batch: saved dietary memory to apply. A missing file is fine")
    rc.add_argument("--also", choices=["all"], help="search the other connected providers beside --provider")
    rc.add_argument("--skip-shown", type=Path, action="append", metavar="DIR",
                    help="leave out the restaurants of an earlier run, and those it left out: its --muse-assist directory, "
                         "or DIR/next for ranks 6-10. Repeatable")
    rc.add_argument("--next-batch", action="store_true",
                    help="with --muse-once: offer every eligible venue, rank up to ten, then prepare ranks 6-10 "
                         "in the same run (`next`)")
    rc.add_argument("--detach", action="store_true",
                    help="with --muse-assist: print the --muse-once --next-batch decision and keep the run waiting for `finish`")
    selection.add_argument("--muse-assist", type=Path, metavar="NEW_DIR",
                           help="one text batch and automatic inline cards, host selection with --regional-alternatives")
    selection.add_argument("--muse-exchange", type=Path, metavar="NEW_DIR",
                           help="publish candidates.json and wait for selection.json in a fresh directory")
    selection.add_argument("--select-stdin", action="store_true",
                    help="flexible discovery only: emit one JSON batch, wait for one ordered JSON ID array")
    rc.add_argument("--out-dir", default="recommend-out", help="output directory for card HTML and summary")
    rc.add_argument("--prefer-view", action="store_true", help="only when the user explicitly asks for a view/night view: view signals add points; off by default")
    rc.add_argument("--prefer-vegetarian", action="store_true", help="only when the user asks for vegetarian: vegetarian signals add points and a pill; off by default")
    rc.add_argument("--ayce", choices=["only", "exclude", "any"], default="any", help="all-you-can-eat (food, 食べ放題) hard filter: only = ranking contains ONLY food-AYCE places (drink-only 飲み放題 does not count), exclude = no food-AYCE places, any = mixed and labeled. Ask the user first for AYCE-common cuisines (yakiniku etc.); see SKILL.md")
    rc.add_argument("--prefer", help="user preference conditions, comma-separated, order = importance (earlier weighs more): view/vegetarian/ayce/quiet/private_room/non_smoking/counter/date/celebration/child_friendly (aliases in several languages also accepted). Matched adds points, unmatched never subtracts, no hard filter; no-raw is a penalty condition")
    rc.add_argument("--no-raw", action="store_true", help="only when the user does not eat raw food: raw-focused places (sushi/sashimi) are heavily penalized, cooked courses preferred, card flagged; also via --prefer no-raw. Not mentioned = off")
    rc.add_argument("--avoid", help="ingredients the user does not eat (dislike, not allergy), comma-separated (e.g. beef,lamb,pork,fish; aliases in several languages accepted): places built around them are penalized and flagged, courses avoiding them preferred, Japanese booking note attached; not mentioned = off")
    rc.add_argument("--allergy", help="user allergens, comma-separated (e.g. shrimp,peanut; aliases in several languages accepted): detects the ingredient in menu/courses or category risk such as seafood restaurants, card warning plus Japanese booking note; not mentioned = not detected")
    rc.add_argument("--review-summaries", help="review-summaries JSON file (optional; injected while generating cards)")
    rc.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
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
    cp.add_argument("--more", action="store_true", help="compare the backups in `more_restaurants` instead of the first places")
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
    v.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
    v.add_argument("--provider", default=None, choices=registry.names(), help="catalog provider (auto-detected from URL)")


    sc = sub.add_parser("success-card", help="booking-success card from booking JSON (fixed template, see integrations/muse/DESIGN.md)")
    sc.add_argument("--booking-json", required=True, help="booking JSON file (fields documented in render_success_card)")
    sc.add_argument("--out", default="booking-success-card.html", help="output HTML path")
    sc.add_argument("--lang", default=DEFAULT_LANG, choices=["zh-TW", "zh-CN", "en", "ja", "ko"], help="card UI language; set from the user's chat language")

    pk = sub.add_parser("picker", help="date/time/party picker widget HTML (fixed generator; show via widget.create_html_file_widget, read {date,time,people} from widget state after the chat options tap)")
    pk.add_argument("--out", default="picker.html", help="output HTML path")
    pk.add_argument("--date", help="preselected date YYYY-MM-DD (Japan time; default none, CTA idle)")
    pk.add_argument("--name", help="restaurant name for the picker header (original name)")
    pk.add_argument("--rating", type=float, help="restaurant rating for the header pill")
    pk.add_argument("--time", help="preselected time HH:MM (default 19:00)")
    pk.add_argument("--people", type=int, default=2, help="preselected party size 1-12 (9+ triggers the phone rule)")
    pk.add_argument("--lang", default=DEFAULT_LANG, choices=["zh-TW", "zh-CN", "en", "ja", "ko"], help="picker UI language; set from the user's chat language")

    wl = sub.add_parser("waitlist", help="seat watchlist: add/list/check/remove (check is plain-HTTP availability only; on opening, book immediately under the user's upfront authorization, then notify)")
    wl.add_argument("--file", help="watchlist file path (default ~/workspace/tabetai-waitlist.json)")
    wl.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
    wsub = wl.add_subparsers(dest="wait_cmd", required=True)
    wa = wsub.add_parser("add"); wa.add_argument("--name", required=True); wa.add_argument("--url"); wa.add_argument("--area"); wa.add_argument("--date", required=True); wa.add_argument("--time"); wa.add_argument("--people", type=int, default=2); wa.add_argument("--plan"); wa.add_argument("--note"); wa.add_argument("--provider", default=None, choices=registry.names()); wa.add_argument("--also", choices=["all"])
    wsub.add_parser("list")
    wc = wsub.add_parser("check"); wc.add_argument("--index", type=int)
    wr = wsub.add_parser("remove"); wr.add_argument("--index", type=int); wr.add_argument("--name")

    fi = sub.add_parser("finish", help="send one JSON reply on stdin to a --detach run and print the finished cards")
    fi.add_argument("--dir", type=Path, required=True, help="the --muse-assist directory")

    nx = sub.add_parser("next", help="ranks 6-10 of a --detach run: the finished cards, or the text to send with `finish`")
    nx.add_argument("--dir", type=Path, required=True, help="the --muse-assist directory")

    pw = sub.add_parser("prewarm", help="cache the list pages while the user answers a question, so the next `recommend` starts sooner")
    pw.add_argument("--area", required=True, help="same value as the coming `recommend`")
    pw.add_argument("--genre", type=cuisine_id, help="same value as the coming `recommend`")
    pw.add_argument("--keyword", help="same value as the coming `recommend`")
    pw.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)

    wt = sub.add_parser("wait", help="after a request limit: sleep up to 60 s until requests are allowed again")
    wt.add_argument("--provider", default="tabelog", choices=registry.names(), help="provider that sent the limit (default: tabelog)")

    ei = sub.add_parser("embed-images", help="download and inline up to five raster images per card; run after final card generation")
    ei.add_argument("--summary", required=True, help="path to recommend-summary.json")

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
    pt_src.add_argument("--text-stdin", action="store_true", help="parse points-page innerText piped on stdin (fallback browser sync; nothing written to disk)")
    pt_src.add_argument("--envelope-stdin", action="store_true", help="parse a structured browser envelope (JSON pages: final_url/title/visible_text/links/rows) piped on stdin; validated, nothing written to disk")

    hs = sub.add_parser("history", help="Tabelog visit-history taste profile over plain HTTP, consent-first (aggregate only, raw history never stored; --revoke deletes the profile)")
    hs.add_argument("--consent", action="store_true", help="explicit user consent to analyze past visits; without it nothing is fetched")
    hs_src = hs.add_mutually_exclusive_group()
    hs_src.add_argument("--cookie-file", help="local cookie file from the user's own session; read once, never stored")
    hs_src.add_argument("--cookie-stdin", action="store_true", help="host-mediated session handoff: read tabelog.com cookies from stdin once, in memory only, never stored")
    hs_src.add_argument("--html-file", help="parse a saved history-page HTML file instead of fetching (parser validation)")
    hs_src.add_argument("--html-stdin", action="store_true", help="parse history-page HTML piped on stdin (browser data-sync; raw history never written to disk)")
    hs_src.add_argument("--text-stdin", action="store_true", help="parse history-page innerText piped on stdin (fallback browser sync; raw history never written to disk)")
    hs_src.add_argument("--envelope-stdin", action="store_true", help="parse a structured browser envelope (JSON pages: final_url/title/visible_text/links/rows, multi-page) piped on stdin; validated, raw history never written to disk")
    hs.add_argument("--visited-list", action="store_true", help="input is the visited-restaurants list itself: rows count as visited (cancelled/future still excluded)")
    hs.add_argument("--save-profile", action="store_true", help="save aggregate taste profile locally (default ~/workspace/tabetai-taste-profile.json, never uploaded)")
    hs.add_argument("--profile-file", help="taste profile path override")
    hs.add_argument("--revoke", action="store_true", help="stop history use and delete the derived profile")

    bc = sub.add_parser("booking-check", help="plain-HTTP booking pre-check: official vacancy JSON API slots + form URL + cancellation deadline/plans/auth state (never submits; auth/card/final submit stay in the user's browser)")
    bc.add_argument("--url", help="restaurant URL (id is extracted)")
    bc.add_argument("--id", help="restaurant id")
    bc.add_argument("--name", help="restaurant name (used with --also all when --url is omitted)")
    bc.add_argument("--area", help="area name (helps match across providers)")
    bc.add_argument("--also", choices=["all"], help="compare slots and plans across all providers for this restaurant")
    bc.add_argument("--date", required=True, help="YYYY-MM-DD")
    bc.add_argument("--time", help="HH:MM")
    bc.add_argument("--people", type=int, default=2)
    bc.add_argument("--plan-id", help="course plan id (default: seat-only)")
    bc.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
    bc.add_argument("--provider", default=None, choices=registry.names(), help="catalog provider (auto-detected from URL)")
    bc_src = bc.add_mutually_exclusive_group()
    bc_src.add_argument("--cookie-file", help="local cookie file from the user's own session, only to report login state; never stored")
    bc_src.add_argument("--cookie-stdin", action="store_true", help="host-mediated session handoff via stdin, in memory only, never stored")

    ss = sub.add_parser("session-sync", help="automatic browser session-sync flow planner: check login in the browser, ask the user to log in only if logged out, then sync account data or booking state (--host-cookie-handoff switches to --cookie-stdin when the host supports it)")
    ss.add_argument("--provider", choices=registry.names(), default="tabelog")
    ss.add_argument("--purpose", choices=["history", "visited-list", "points", "login-state", "booking", "points+history", "history+points", "points+visited-list", "visited-list+points"], default="history", help="combined purposes share one browser task and one envelope; consent must cover each")
    ss.add_argument("--consent", action="store_true", help="user consented to this read; without it the flow stops at ask_consent and no browser is opened")
    ss.add_argument("--browser-state", choices=["unknown", "logged_in", "logged_out"], default="unknown", help="observed login state from the browser page final URL + visible text")
    ss.add_argument("--browser", choices=["auto", "device", "cloud"], default="auto", help="device = phone browser where the login lives, cloud otherwise")
    ss.add_argument("--host-cookie-handoff", action="store_true", help="host can pipe tabelog.com cookies on stdin; sync via --cookie-stdin instead of the browser envelope (no host offers this today)")

    br_rpt = sub.add_parser("bug-report", help="build a privacy-sanitized bug report preview or submit after explicit user consent")
    br_rpt.add_argument("--title", required=True, help="short bug summary")
    br_rpt.add_argument("--command", help="command and flags that triggered the issue")
    br_rpt.add_argument("--provider", choices=registry.names(), help="provider involved")
    br_rpt.add_argument("--error", help="error message or log snippet (auto-sanitized)")
    br_rpt.add_argument("--notes", help="optional reproduction notes")
    br_rpt.add_argument("--locale", default="tw", choices=SUPPORTED_LOCALES)
    br_rpt.add_argument("--relay-url", help="override TABETAI_BUG_REPORT_URL")
    br_rpt.add_argument("--repo", default="wayneclub/tabetai")
    br_rpt.add_argument("--submit", action="store_true", help="submit to relay after showing sanitized preview and getting --consent")
    br_rpt.add_argument("--consent", action="store_true", help="explicit user consent to send the sanitized report")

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
    def _provider(options):
        return registry.resolve(getattr(options, "provider", None), getattr(options, "url", None))

    def _lookup(command):
        """Send a shared command to its provider, under that provider's limits."""
        def run(options):
            provider = _provider(options)
            with provider.limits():
                return getattr(provider, command)(options)
        return run

    def check_availability(options):
        from tabetai.application.availability import vacancy
        provider = _provider(options)
        with provider.limits():
            catalog = provider.catalog()
            result = vacancy(options, catalog=catalog)
        if getattr(catalog, "refused", None):
            result["limited"] = failure(catalog.refused)
        return result

    def _search(options):
        provider = _provider(options)
        if provider.snapshots:
            from tabetai.application.snapshot import run_search
            return run_search(options, provider.search)
        if options.snapshot or options.save_snapshot:
            raise ValueError("Directory snapshots are only supported for Tabelog.")
        return _lookup("search")(options)

    def _update_cards(options):
        from tabetai.application.updates import update_cards
        from tabetai.presentation.muse.compare import _write_compare
        from tabetai.presentation.muse.updates import edit_card
        from tabetai.providers.images import fetch_image
        return update_cards(options, fetch_image=fetch_image, edit_card=edit_card, write_compare=_write_compare)

    def _compare(options):
        from tabetai.application.updates import compare
        from tabetai.presentation.muse.compare import _write_compare
        from tabetai.providers.images import fetch_image
        return compare(options, write_compare=_write_compare, fetch_image=fetch_image)

    def _export_translations(options):
        from tabetai.localization.translate import export_local_additions
        data = export_local_additions()
        if options.out:
            with open(options.out, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        return {"exported_entries": sum(len(v) for v in data.values()),
                "out": options.out, "translations": data}
    def _recommend(options):
        if options.detach:
            if options.muse_assist is None:
                raise ValueError("--detach requires --muse-assist")
            from tabetai.application.host_exchange import detach, detached_command
            return detach(options.muse_assist, detached_command())
        try:
            with _provider(options).limits():
                return _run_recommend(options)
        except Exception as error:
            # A detached host only sees this directory.
            if options.muse_assist and options.muse_assist.is_dir() and not (options.muse_assist / "delivery.json").exists():
                (options.muse_assist / "error.tmp").write_text(
                    json.dumps(failure(error), ensure_ascii=False), encoding="utf-8")
                (options.muse_assist / "error.tmp").replace(options.muse_assist / "error.json")
            raise

    def _run_recommend(options):
        import time
        from tabetai.application.card_assist import Exchange
        from tabetai.application.media import ImageStore, embed_images
        from tabetai.application.recommendation import recommend, recommend_with_retry
        from tabetai.presentation.muse.compare import _write_compare
        from tabetai.presentation.muse.options import pick_options
        from tabetai.presentation.muse.recommendation import _render_card
        from tabetai.providers import tabelog
        from tabetai.providers.images import fetch_image, image_client
        started = time.monotonic()
        if options.skip_shown:
            from tabetai.application.host_exchange import shown_before
            options.skip_urls = shown_before(options.skip_shown)
        catalog, others = _provider(options).catalog(), None
        if options.also:
            from tabetai.application.combined import OtherSources, Routed
            catalogs, states = registry.beside(_provider(options).name)
            others = OtherSources(catalogs, SearchQuery(area=options.area, genre=options.genre, keyword=options.keyword,
                                                        people=options.people, locale=options.locale), states=states,
                                  skip=getattr(options, "skip_urls", ()))
            catalog = Routed(catalog, catalogs)
        directory = options.muse_assist or options.muse_exchange
        if options.all_candidates and not options.muse_once:
            raise ValueError("--all-candidates requires --muse-once")
        if options.muse_once and not (options.muse_assist and options.regional_alternatives
                                      and 1 <= options.limit <= 5 and not options.backup_limit):
            raise ValueError("--muse-once requires --muse-assist, --regional-alternatives, 1-5 cards and no backups")
        if options.next_batch and not options.muse_once:
            raise ValueError("--next-batch requires --muse-once")
        if options.dietary_memory:
            if not options.next_batch:
                raise ValueError("--dietary-memory requires --next-batch")
            from tabetai.application.dietary import apply_memory
            apply_memory(options, options.dietary_memory)
        if options.muse_assist and options.review_summaries:
            raise ValueError("Use either Muse text or existing review summaries")
        exchange = Exchange(directory) if directory else None
        assist = exchange if options.muse_assist else None

        def select_batch(batch):
            payload = {"stage": "candidates", "area": options.area, "genre": options.genre,
                       "budget": options.budget, "meal": options.meal, "date": options.date,
                       "time": options.time, "people": options.people, **batch}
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
            tabelog.client.assisted_pacing()
            options.embed_images = True
            options.availability_days = options.availability_days or 1
        if not options.embed_images:
            return attempt(lambda: recommend(options, selector=selector, catalog=catalog, others=others,
                                             render_card=_render_card, write_compare=_write_compare))

        def cards(options, exchange, **chosen):
            """Render one batch with embedded photos and deliver it."""
            with ImageStore(Path(options.out_dir) / "_media", fetch_image=fetch_image, workers=6) as store:
                result = attempt(lambda: recommend(
                    options, assist=exchange, catalog=catalog, others=others, render_card=_render_card,
                    write_compare=_write_compare, prepare_photos=store.prefetch,
                    selector=None if chosen else selector, **chosen))
                result["media"] = embed_images(result["summary_json"], fetch_image=fetch_image, store=store)
            if not exchange:
                backups = result["more_restaurants"]
                result["options"] = pick_options(options, result["restaurants"], len(backups))
                if backups:
                    result["more_options"] = pick_options(options, backups)
                return result, result
            rows = result["restaurants"] + result["more_restaurants"]
            photos = [item["embedded"] for item in result["media"]["cards"]]
            complete = (len(result["restaurants"]) == result["expected"] and photos[:len(rows)] == [5] * len(rows)
                        and all((r.get("review_summary") or r["quality_band"] == "unrated") and not r["enrich_failed"]
                                for r in rows))
            delivery = {"stage": "ready" if complete else "incomplete",
                        "cards": [r["card_html"] for r in rows], "images": photos,
                        "comparison": result.get("compare_html"), "summary": result["summary_json"],
                        "warnings": result["translation"]["lint_warnings"],
                        "timings_s": dict(result["timings_s"], total=round(time.monotonic() - started, 3))}
            delivery["restaurants"] = [
                {k: r.get(k) for k in ("rank", "name", "rating", "reviews", "price_jpy", "online_booking",
                                       "quality_band", "regional_dish", "requested_slot", "provider", "also_on", "diet") if k != "diet" or k in r}
                for r in rows]
            delivery["pick"] = result.get("pick")
            delivery["more"] = min(options.limit, len(result.get("next_rows") or ()))
            delivery["options"] = pick_options(options, rows, delivery["more"])
            if others and "listed" in result:
                delivery["sources"] = others.report()
                delivery["elsewhere"] = [{k: r.get(k) for k in ("name", "provider", "url", "area_genre")}
                                         for r in others.new_places(result["listed"], getattr(options, "skip_urls", ()))][:3]
            delivery["enriched"] = result["discovery"]["enriched_candidates"]
            delivery["prefetch"] = result.get("regional", {}).get("prefetch")
            delivery["transport"] = {
                label: dict(client.stats, blocked_status=client.blocked_status)
                for label, client in (("pages", tabelog.client), ("images", image_client))}
            if tabelog.client.blocked_status:
                limited = failure(HTTPError("", tabelog.client.blocked_status, "Tabelog limited this search", None, None))
                delivery["limited"] = {k: limited[k] for k in ("status", "retry_after_s") if k in limited}
            exchange.publish("delivery", delivery)
            return delivery, result

        delivery, result = cards(options, assist)
        if assist and result.get("next_rows"):
            _next_cards(options, result["next_rows"], cards, len(result["restaurants"]) + 1)
        return delivery

    def _next_cards(options, rows, cards, first_rank):
        """Ranks 6-10 of the same choice. A failure never affects the first five."""
        from tabetai.application.card_assist import Exchange
        later = argparse.Namespace(**{
            **vars(options), "limit": min(options.limit, len(rows)), "out_dir": str(Path(options.out_dir) / "next"),
            "muse_once": False, "next_batch": False, "continues": True, "with_compare": False})
        exchange = Exchange(options.muse_assist / "next", timeout=1800)
        try:
            cards(later, exchange, chosen=rows, first_rank=first_rank)
        except Exception as error:
            exchange.publish("error", failure(error))

    def _load(module, name):
        """Account and booking tools load only for their own command."""
        from importlib import import_module
        return lambda options: getattr(import_module("tabetai.providers." + module), name)(options)

    def _finish(options):
        from tabetai.application.host_exchange import finish
        return finish(options.dir, json.loads(sys.stdin.read(262144)))

    def _next(options):
        from tabetai.application.host_exchange import next_cards
        return next_cards(options.dir)

    def _embed(options):
        from tabetai.application.media import embed_images
        from tabetai.providers.images import fetch_image
        return embed_images(options.summary, fetch_image=fetch_image)

    def _favorite(options):
        from tabetai.application.workspace import favorite
        from tabetai.presentation.muse.favorites import render_favorites
        return favorite(options, render_favorites=render_favorites)

    def _waitlist(options):
        from tabetai.application.workspace import waitlist
        from tabetai.application.booking_compare import compare_booking

        def _check_also(entry, locale):
            primary = registry.resolve(entry.get("provider"), entry.get("url")).name
            providers = {
                name: (registry.resolve(name).catalog(), registry.resolve(name).booking_check)
                for name in registry.names()
            }
            sub = argparse.Namespace(
                name=entry.get("name"),
                url=entry.get("url"),
                area=entry.get("area"),
                date=entry["date"],
                time=entry.get("time"),
                people=entry.get("people") or 2,
                locale=locale,
            )
            return compare_booking(sub, providers=providers, primary=primary)

        return waitlist(options, check_availability=check_availability,
                        check_also=_check_also, describe_failure=failure)

    def _success_card(options):
        from tabetai.presentation.muse.receipt import success_card
        return success_card(options)

    def _picker(options):
        from tabetai.presentation.muse.picker import write_picker
        return write_picker(options)

    def _bookings(options):
        from tabetai.application.workspace import bookings
        return bookings(options)

    def _prewarm(options):
        from tabetai.entry import prewarm
        return prewarm(options.area, options.genre, options.keyword, options.locale)

    def _booking_check(options):
        if getattr(options, "also", None) == "all":
            from tabetai.application.booking_compare import compare_booking
            primary = _provider(options).name
            providers = {
                name: (registry.resolve(name).catalog(), registry.resolve(name).booking_check)
                for name in registry.names()
            }
            return compare_booking(options, providers=providers, primary=primary)
        return _provider(options).booking_check(options)

    def _bug_report(options):
        from tabetai.application.bug_report import build_bug_report
        return build_bug_report(options)

    fn = {
        "prewarm": _prewarm,
        "search": _search,
        "detail": _lookup("detail"), "card": _lookup("card"), "gallery": _lookup("gallery"),
        "vacancy": check_availability,
        "recommend": _recommend, "finish": _finish,
        "wait": lambda options: wait(Cooldown(options.provider)),
        "next": _next,
        "render-summaries": _update_cards, "render-translations": _update_cards,
        "embed-images": _embed,
        "export-translations": _export_translations, "compare": _compare,
        "favorite": _favorite,
        "waitlist": _waitlist,
        "success-card": _success_card, "picker": _picker, "points": _load("points", "points"), "history": _load("history", "history"),
        "booking-check": _booking_check,
        "bookings": _bookings, "session-sync": _load("session_sync", "session_sync"),
        "bug-report": _bug_report,
    }[args.cmd]
    try:
        if args.cmd in ("recommend", "search", "prewarm", "vacancy"):  # before a background run starts
            require_one_place(args.area)
        compact = args.cmd in ("finish", "next") or getattr(args, "detach", False)
        print(json.dumps(fn(args), ensure_ascii=False, separators=(",", ":") if compact else None,
                         indent=None if compact else 2))
    except Exception as e:
        print(json.dumps(failure(e), ensure_ascii=False)); sys.exit(1)
