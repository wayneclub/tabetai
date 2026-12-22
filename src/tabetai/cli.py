"""Tabetai cli."""

import argparse
import json
from pathlib import Path
import sys

from tabetai.application.card_assist import Exchange, check_reply
from tabetai.application.availability import vacancy
from tabetai.application.media import ImageStore, embed_images
from tabetai.localization.i18n import DEFAULT_LANG
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.favorites import render_favorites
from tabetai.presentation.muse.receipt import success_card
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.presentation.muse.updates import edit_card
from tabetai.application.updates import compare, update_cards
from tabetai.localization.translate import export_local_additions
from tabetai.providers import tabelog
from tabetai.providers.images import fetch_image, image_client
from tabetai.application.recommendation import recommend
from tabetai.application.snapshot import run_search
from tabetai.application.workspace import favorite, waitlist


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
    rc.add_argument("--min-rating", type=float, help="explicit rating floor, disables automatic relaxation for ratings")
    rc.add_argument("--min-reviews", type=int, help="explicit review count floor, disables automatic relaxation for reviews")
    rc.add_argument("--budget", type=int, default=None, help="per-person budget cap (JPY, optional; omitted = value judged against the same-area/same-cuisine price median)")
    rc.add_argument("--meal", choices=["lunch", "dinner"], help="default: inferred from --time")
    rc.add_argument("--limit", type=int, default=5)
    rc.add_argument("--regional-alternatives", action="store_true",
                    help="allow a source-backed local alternative when the requested cuisine is sparse")
    rc.add_argument("--embed-images", action="store_true", help="download photos during enrichment and inline image bytes before returning")
    rc.add_argument("--backup-limit", type=int, choices=range(0, 6), default=None,
                    help="additional full cards beyond the requested count (default 0)")
    rc.add_argument("--search-pages", type=int, choices=range(1, 4), default=3,
                    help="maximum discovery pages; add pages after filtering unique candidates")
    rc.add_argument("--availability-days", type=int, choices=range(1, 8), default=1,
                    help="default 1 reuses list slots; larger values request additional date checks")
    rc.add_argument("--prefetch-limit", type=int, choices=range(5), default=4,
                    help="maximum speculative venue details while waiting for host selection")
    selection = rc.add_mutually_exclusive_group()
    rc.add_argument("--all-candidates", action="store_true",
                    help="with --muse-once, enrich every eligible venue in the bounded discovery batch")
    rc.add_argument("--muse-once", action="store_true",
                    help="combine choice and text on up to seven enriched candidates")
    rc.add_argument("--detach", action="store_true",
                    help="with --muse-assist: print the --muse-once decision and keep the run waiting for `finish`")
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

    fi = sub.add_parser("finish", help="send one JSON reply on stdin to a --detach run and print the finished cards")
    fi.add_argument("--dir", type=Path, required=True, help="the --muse-assist directory")

    ei = sub.add_parser("embed-images", help="download and inline up to five raster images per card; run after final card generation")
    ei.add_argument("--summary", required=True, help="path to recommend-summary.json")

    args = ap.parse_args()
    # input validation: fail with a clear message, never silently misrun
    import re as _re
    def _bad(msg): ap.error(msg)
    for _f in ("people", "limit", "pages", "budget", "min_reviews", "max_lunch_budget", "reviews"):
        _v = getattr(args, _f, None)
        if _v is not None and _v < (0 if _f in ("budget", "min_reviews") else 1):
            _bad(f"--{_f.replace('_','-')} must be positive")
    for _f in ("date", "vacancy_date"):
        _v = getattr(args, _f, None)
        if _v and not _re.fullmatch(r"\d{4}-\d{2}-\d{2}", _v): _bad(f"--{_f.replace('_','-')} must be YYYY-MM-DD")
    for _f in ("time", "vacancy_time"):
        _v = getattr(args, _f, None)
        if _v and not _re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", _v): _bad(f"--{_f.replace('_','-')} must be HH:MM")
    if args.cmd == "recommend":
        args.people_assumed = args.people is None
        if args.people is None: args.people = 2
        args.time_assumed = not args.time
    def check_availability(options):
        return vacancy(options, catalog=tabelog.create_catalog())

    def _update_cards(options):
        return update_cards(options, fetch_image=fetch_image, edit_card=edit_card, write_compare=_write_compare)

    def _compare(options):
        return compare(options, write_compare=_write_compare, fetch_image=fetch_image)

    def _export_translations(options):
        data = export_local_additions()
        if options.out:
            with open(options.out, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        return {"exported_entries": sum(len(v) for v in data.values()),
                "out": options.out, "translations": data}
    def _await(directory, names, *, process=None, timeout=60):
        import time
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            ended = process is not None and process.poll() is not None
            for name in (*names, "error"):
                path = directory / (name + ".json")
                if path.exists():
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if name == "error":
                        raise ValueError(data["error"])
                    return data
            if ended:
                raise ValueError("The recommendation run ended without a result")
            time.sleep(0.02)
        raise ValueError("Timed out waiting for the recommendation run")

    def _detach(options):
        """Hand the decision back at once so the host needs no polling or file calls."""
        import subprocess
        if options.muse_assist is None:
            raise ValueError("--detach requires --muse-assist")
        if options.muse_assist.exists():
            raise ValueError("--muse-assist needs a new directory")
        command = [a for a in sys.orig_argv if a != "--detach"]
        if "--muse-once" not in command:
            command.append("--muse-once")
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        return _await(options.muse_assist, ["decision"], process=process)

    def _finish(options):
        decision = json.loads((options.dir / "decision.json").read_text(encoding="utf-8"))
        reply = json.loads(sys.stdin.read(262144))
        check_reply(decision, reply)
        temporary = options.dir / "reply.tmp"
        temporary.write_text(json.dumps(reply, ensure_ascii=False), encoding="utf-8")
        temporary.replace(options.dir / "reply.json")
        return _await(options.dir, ["delivery"])

    def _recommend(options):
        if options.detach:
            return _detach(options)
        try:
            return _run_recommend(options)
        except Exception as error:
            # A detached host only sees this directory.
            if options.muse_assist and options.muse_assist.is_dir() and not (options.muse_assist / "delivery.json").exists():
                (options.muse_assist / "error.tmp").write_text(json.dumps({"error": str(error)}), encoding="utf-8")
                (options.muse_assist / "error.tmp").replace(options.muse_assist / "error.json")
            raise

    def _run_recommend(options):
        import time
        started = time.monotonic()
        catalog = tabelog.create_catalog()
        directory = options.muse_assist or options.muse_exchange
        if options.all_candidates and not options.muse_once:
            raise ValueError("--all-candidates requires --muse-once")
        if options.muse_once and not (options.muse_assist and options.regional_alternatives
                                      and 1 <= options.limit <= 5 and not options.backup_limit):
            raise ValueError("--muse-once requires --muse-assist, --regional-alternatives, 1-5 cards and no backups")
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
            print(json.dumps(payload, ensure_ascii=False), flush=True)
            return json.loads(sys.stdin.readline(4096))

        host_selects = options.select_stdin or options.muse_exchange or (assist and options.regional_alternatives)
        selector = select_batch if host_selects else None
        if assist:
            tabelog.client.assisted_pacing()
            options.embed_images = True
        if not options.embed_images:
            return recommend(options, selector=selector, catalog=catalog, render_card=_render_card, write_compare=_write_compare)
        with ImageStore(Path(options.out_dir) / "_media", fetch_image=fetch_image, workers=6) as store:
            result = recommend(options, selector=selector, assist=assist, catalog=catalog, render_card=_render_card,
                               write_compare=_write_compare, prepare_photos=store.prefetch)
            result["media"] = embed_images(result["summary_json"], fetch_image=fetch_image, store=store)
            if assist:
                rows = result["restaurants"] + result["more_restaurants"]
                photos = [item["embedded"] for item in result["media"]["cards"]]
                complete = (len(result["restaurants"]) == options.limit and len(photos) == len(rows) + 1
                            and photos == [5] * len(rows) + [min(options.limit, 5)]
                            and all(r.get("review_summary") and not r["enrich_failed"] for r in rows))
                delivery = {"stage": "ready" if complete else "incomplete",
                            "cards": [r["card_html"] for r in rows], "images": photos,
                            "comparison": result.get("compare_html"), "summary": result["summary_json"],
                            "warnings": result["translation"]["lint_warnings"],
                            "timings_s": dict(result["timings_s"], total=round(time.monotonic() - started, 3))}
                delivery["restaurants"] = [
                    {k: r.get(k) for k in ("rank", "name", "rating", "reviews", "price_jpy", "online_booking",
                                           "quality_band", "regional_dish", "requested_slot")} for r in rows]
                delivery["pick"] = result.get("pick")
                delivery["enriched"] = result["discovery"]["enriched_candidates"]
                delivery["prefetch"] = result.get("regional", {}).get("prefetch")
                delivery["transport"] = {
                    label: dict(client.stats, blocked_status=client.blocked_status)
                    for label, client in (("pages", tabelog.client), ("images", image_client))}
                assist.publish("delivery", delivery)
                return delivery
            return result
    fn = {
        "search": lambda options: run_search(options, tabelog.search),
        "detail": tabelog.detail, "card": tabelog.card, "gallery": tabelog.gallery,
        "vacancy": check_availability,
        "recommend": _recommend, "finish": _finish,
        "render-summaries": _update_cards, "render-translations": _update_cards,
        "embed-images": lambda options: embed_images(options.summary, fetch_image=fetch_image),
        "export-translations": _export_translations, "compare": _compare,
        "favorite": lambda options: favorite(options, render_favorites=render_favorites),
        "waitlist": lambda options: waitlist(options, check_availability=check_availability),
        "success-card": success_card,
    }[args.cmd]
    try:
        compact = args.cmd == "finish" or getattr(args, "detach", False)
        print(json.dumps(fn(args), ensure_ascii=False, separators=(",", ":") if compact else None,
                         indent=None if compact else 2))
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False)); sys.exit(1)
