"""Keep host work small and overlap provider reads with host thinking time."""
from argparse import Namespace
from pathlib import Path
import json
import os
import re
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from urllib.error import HTTPError
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from tabetai.domain.ranking import _meal_service
from tabetai.providers.transport.errors import status_error
from tabetai.application.host import card_assist
from tabetai.application.host.card_assist import Exchange, check_reply
from tabetai.application.recommendation import recommend
from tabetai.application.recommendation.plan import RecommendationPlan
from tabetai.application.search.regional import discover_with_region
from tabetai.localization import translate as _translate
from tabetai.localization.translate import collect_pending
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.recommendation import _render_card
from tabetai import entry
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import tabelog
from tabetai.providers.transport.http import PublicHTTP


def pending(labels, lang="zh-TW", context="menu_item"):
    return [p["source"] for p in collect_pending([(s, context) for s in labels], lang)[0]]


class LocalizedSourceTest(TestCase):
    def setUp(self):
        # The user's local translation overlay must not decide these cases:
        # a label translated on this machine would vanish from pending.
        self.tmp = TemporaryDirectory()
        os.environ["TABETAI_TRANSLATION_CACHE"] = str(
            Path(self.tmp.name) / "overlay.json")
        _translate.reload_local()

    def tearDown(self):
        os.environ.pop("TABETAI_TRANSLATION_CACHE", None)
        _translate.reload_local()
        self.tmp.cleanup()

    def test_readable_chinese_page_text_is_not_sent_to_the_host(self):
        self.assertEqual(pending(["筍干拉麵", "無肉拉麵（大）", "學生優惠拉麵<至高中生為止>",
                                  "雞醬油拉麵", "【推薦】親子丼與手打蕎麥麵套餐"]), [])
        self.assertEqual(pending(["貝類溫和鮮美的滋味"], context="review_title"), [])

    def test_ambiguous_han_kana_and_machine_artifacts_still_go_to_the_host(self):
        labels = ["大根煮込", "岩魚", "鰻", "焼肉定食", "きじ亭的全力之作鍋", "雅套餐 料理僅",
                  "牛舌筋大根燉煮", "특선 拉麵"]
        self.assertEqual(pending(labels), labels)

    def test_a_reading_beside_its_kanji_needs_no_translation(self):
        self.assertEqual(pending(["2200日圓OFF!!【早割】極(きわみ)套餐[附120分鐘無限暢飲]",
                                  "2100日圓OFF!!【早鳥優惠】至福(しふく)套餐[含120分鐘無限暢飲]",
                                  "遠瀛觀〜えいえんかん〜 上海蟹兩隻 豪華蟹殼盛合套餐"], context="course"), [])

    def test_kana_that_may_carry_meaning_still_goes_to_the_host(self):
        labels = [
            "海鮮(いくら)套餐", "特選（うに）套餐", "極(もつ)套餐",  # food in brackets, not a reading
            "拼盤(きわみ)套餐", "燒肉(しふく)套餐",               # Chinese words have no Japanese reading
            "極(ハラミ)套餐", "極(カルビ)套餐",                   # katakana usually names food
            "岩魚(いわな)套餐", "香魚(あゆ)套餐",               # the reading names a fish
            "岩魚（いわな）", "諧奇趣〜かいきしゅ〜",              # nothing shows the rest is Chinese
            "極(きわみ)定食", "極(きわみ)套餐 つけ麵",             # Japanese left outside the brackets
            "炙りサーモン丼", "兩種沾醬 つけ麵", "【Wechat】烤肉うしごろ套餐",
        ]
        self.assertEqual(pending(labels), labels)
        self.assertEqual(pending(["極(きわみ)套餐"], "en"), ["極(きわみ)套餐"])

    def test_host_is_told_to_leave_out_labels_with_only_a_name_in_kana(self):
        for task in (card_assist.TASK, card_assist.TASK_TEN, card_assist.TEXT_TASK):
            self.assertIn("If `lang` is Chinese, also omit a label that is Chinese apart from a shop name or reading in kana.", task)

    def test_chinese_evidence_does_not_exempt_other_languages(self):
        for lang in ("ja", "ko", "en"):
            self.assertEqual(pending(["無肉拉麵（大）"], lang), ["無肉拉麵（大）"], lang)


def row(i):
    return {"id": str(i), "url": f"https://tabelog.com/tw/tokyo/A1311/A131101/{i:08d}/",
            "name": f"Shop {i}", "rating": 3.9 - i / 100, "reviews": 300, "area_genre": "上野站 100m / 拉麵",
            "budget_dinner": "JPY 1,000 - JPY 1,999", "available_times": []}


class Host:
    def __init__(self, on_publish=lambda: None):
        self.on_publish = on_publish

    def publish(self, name, data):
        self.decision = data
        self.on_publish()

    def receive(self, name, limit):
        ids = list(range(self.decision["count"]))
        return {"selection": ids, "summaries": {str(i): "好吃" for i in ids[:self.decision.get("show")]}}


class OverlapTest(TestCase):
    def setUp(self):
        super().setUp()
        seats = patch.object(tabelog.TabelogCatalog, "batch_availability_status", return_value={})
        seats.start()
        self.addCleanup(seats.stop)

    def run_once(self, host, *, search=None, detail=None, menus=None, **options):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        args = Namespace(**dict(dict(area="Ueno", genre="ramen", keyword=None, limit=5, lang="zh-TW",
                         locale="tw", date=None, time=None, people=2, meal=None, budget=None,
                         out_dir=tmp.name, regional_alternatives=True, muse_once=True), **options))
        catalog = tabelog.TabelogCatalog(
            search_fn=search or (lambda q: {"results": [row(i) for i in range(1, 9)], "has_next": False}),
            detail_fn=detail or self.detail)
        with patch.object(catalog, "menus", side_effect=menus or self.menus), \
                patch.object(catalog, "reviews_in", return_value=[]):
            selector = options.get("selector", lambda _: self.fail("extra call"))
            return recommend(args, selector=selector, assist=host, catalog=catalog,
                             render_card=_render_card, write_compare=_write_compare)

    @staticmethod
    def detail(args):
        return {"courses": [], "course_count": 0, "menu_counts": {},
                "hero_photo_urls": [f"https://tblg.k-img.com/{i}.jpg" for i in range(6)],
                "overview_reviews": [{"rating": 4, "excerpt": "好吃"}] * 3}

    @staticmethod
    def menus(venue, locale, info):
        return {"menu": [{"name": "招牌拉麵", "price_jpy": 1100}], "lunch_menu": [], "_menus_deferred": False}

    def test_menus_load_while_the_host_decides(self):
        published = Event()

        def menus(*args):
            self.assertTrue(published.wait(2), "menu delayed the decision")
            return self.menus(*args)

        result = self.run_once(Host(published.set), menus=menus)
        self.assertEqual(result["restaurants"][0]["plan"], "招牌拉麵")
        self.assertEqual(result["restaurants"][0]["price_jpy"], 1100)

    def when_menus_load(self, detail=None, within=0.3, **options):
        """The shops whose menu the decision waited for."""
        published, early = Event(), []

        def menus(venue, *args):
            if not published.wait(within):
                early.append(venue["id"])
            return self.menus(venue, *args)

        self.run_once(Host(published.set), menus=menus, detail=detail, next_batch=True, **options)
        return sorted(early)

    def test_a_time_or_a_wish_about_the_room_does_not_wait_for_menus(self):
        from tabetai.providers.adapters import booking
        with patch.object(booking, "_calendar", return_value={"selection": {}, "list": []}), \
                patch.object(tabelog, "batch_availability_status", return_value={}):
            self.assertEqual(self.when_menus_load(within=3, meal="dinner"), [])  # a busy computer is slow, too
            self.assertEqual(self.when_menus_load(within=3, prefer="quiet,private_room,date"), [])

    def test_a_need_that_only_dishes_can_prove_still_reads_menus_first(self):
        for need in ({"allergy": "shrimp"}, {"avoid": "beef"}, {"no_raw": True}, {"prefer": "quiet,halal"},
                     {"prefer": "ayce_drink"}):
            self.assertTrue(self.when_menus_load(**need), need)

    def test_dish_names_load_while_the_lists_do_when_dishes_will_be_checked(self):
        from tabetai.application import dietary

        def search(query):
            if need:
                self.assertTrue(loaded.wait(2), "the dish names waited for the lists")
            return {"results": [row(i) for i in range(1, 9)], "has_next": False}

        for need in ({"avoid": "beef"}, {}):
            loaded = Event()
            with patch.object(dietary, "load_names", loaded.set):
                self.run_once(Host(), search=search, next_batch=True, **need)
            self.assertEqual(loaded.is_set(), bool(need))

    def test_card_pages_let_reviews_pass_unless_the_choice_needs_them(self):
        for need, expected in (({}, True), ({"allergy": "shrimp"}, False)):
            with patch.object(tabelog.TabelogCatalog, "put_off_menus") as put_off:
                self.when_menus_load(**need)
            self.assertEqual(put_off.called, expected, need)

    def test_a_menu_is_read_first_when_only_it_could_show_which_meals_are_served(self):
        def search(query):
            return {"results": [{**row(i), "budget_dinner": None} for i in range(1, 9)], "has_next": False}

        def counted(**counts):
            return lambda args: dict(self.detail(args), menu_counts=counts)

        # A busy computer is slow, too: only a decision that really waits takes 3 s.
        self.assertEqual(self.when_menus_load(counted(lunch=0), within=3, search=search, meal="dinner"), [])
        self.assertTrue(self.when_menus_load(counted(), search=search, meal="dinner"))
        self.assertEqual(_meal_service({}, {"menu_counts": {"lunch": 3}}), "only_lunch")  # counted, so not read

    def test_a_place_is_kept_when_only_its_course_page_shows_the_asked_meal(self):
        def search(query):
            return {"results": [{**row(i), "budget_dinner": None} for i in range(1, 9)], "has_next": False}

        lunch = {"name": "午間套餐", "price_jpy": 2000, "meal": "lunch"}
        dinner = {"name": "主廚套餐", "price_jpy": 5000, "meal": "dinner"}

        def detail(args):  # the page shows one of its two courses
            return dict(self.detail(args), courses=[lunch], course_count=2, menu_counts={"lunch": 0, "food": 0})

        with patch.object(tabelog.TabelogCatalog, "courses", return_value=[lunch, dinner]):
            result = self.run_once(Host(), search=search, detail=detail, meal="dinner")
        self.assertEqual(len(result["restaurants"]), 5)
        self.assertEqual(result["restaurants"][0]["plan"], "主廚套餐")

    def test_foreign_ui_still_sends_menus_for_translation(self):
        host = Host()
        self.run_once(host, lang="ko")
        self.assertIn("招牌拉麵", [s for _, s in host.decision["translations"].values()])

    def test_strong_originals_start_before_slower_lists_finish(self):
        started = Event()

        def search(q):
            if q.genre != "ramen":
                self.assertTrue(started.wait(2), "details waited for the other lists")
            return {"results": [row(i) for i in range(1, 9)], "has_next": False}

        def detail(args):
            started.set()
            return self.detail(args)

        self.assertEqual(len(self.run_once(Host(), search=search, detail=detail)["restaurants"]), 5)

    def candidates(self, prices, **options):
        def search(q):
            rows = []
            for i, price in enumerate(prices, 1):
                low = f"JPY {price:,} - JPY {price + 999:,}" if price else None
                rows.append(dict(row(i), budget_dinner=low, budget_lunch=low, budget_lunch_low=price))
            return {"results": rows, "has_next": False}

        host = Host()
        result = self.run_once(host, search=search, **options)
        if options.get("budget"):
            self.assertEqual(host.decision["budget_currency"], "JPY")
            self.assertNotIn("Do not re-rank", host.decision["task"])
            self.assertIn("prefer budget_status=within", host.decision["task"])
            for venue in result["restaurants"]:
                status = {True: "over", False: "within", None: "unknown"}[venue.get("over_budget")]
                self.assertEqual(venue["budget_status"], status)
                self.assertEqual("budget_price" in venue, status != "unknown")
        elif options.get("wish"):
            self.assertIn("Ignore price when choosing", host.decision["task"])
            self.assertNotIn("budget_note", host.decision)
        return host.decision["candidates"]

    def test_unrelated_wish_keeps_quality_order_across_price_changes(self):
        prices = [9000, None, 300, 5000, 1200]
        def names(values):
            return [c["name"] for c in self.candidates(values, wish="quiet room")]
        self.assertEqual(names(prices), names(prices[::-1]))

    def test_muse_receives_budget_evidence_in_quality_order(self):
        # In price order: far over, slightly over, unknown, then within.
        offered = self.candidates([9000, 3000, None, 1000, 1500], budget=2000)
        self.assertEqual([c["name"] for c in offered], [row(i)["name"] for i in (1, 2, 3, 4, 5)])
        self.assertEqual([c.get("over_budget") for c in offered], [True, True, None, None, None])

        self.assertEqual([c["budget_status"] for c in offered], ["over", "over", "unknown", "within", "unknown"])

    def test_even_far_over_budget_does_not_override_quality_order(self):
        offered = self.candidates([60000, 20000, 9000, 1000, 1500], budget=2000)
        self.assertEqual([c["name"] for c in offered], [row(i)["name"] for i in (1, 2, 3, 4, 5)])

    def test_only_expensive_restaurants_still_give_results(self):
        self.assertEqual(len(self.candidates([9000] * 5, budget=2000)), 5)

    def test_price_never_changes_order_without_a_budget(self):
        offered = self.candidates([9000, 3000, None, 1000, 1500])
        self.assertEqual([c["name"] for c in offered], [row(i)["name"] for i in range(1, 6)])
        self.assertFalse(any("over_budget" in c or "budget_status" in c for c in offered))

    def test_primary_list_is_requested_first(self):
        order = []

        def search(q):
            order.append(q.genre)
            return {"results": [row(i) for i in range(1, 9)], "has_next": False}

        self.run_once(Host(), search=search)
        self.assertEqual(order[0], "ramen")

    def stalled(self, venue):
        release = Event()
        self.addCleanup(release.set)

        def detail(args):
            if f"/{venue:08d}/" in args.url:
                release.wait(1)
            return self.detail(args)

        host = Host()
        self.run_once(host, detail=detail)
        return [c["name"] for c in host.decision["candidates"]]

    def test_stalled_backup_misses_the_decision(self):
        names = self.stalled(7)
        self.assertNotIn(row(7)["name"], names)
        self.assertEqual(len(names), 6)

    def test_stalled_leading_restaurant_is_always_offered(self):
        self.assertIn(row(1)["name"], self.stalled(1))

    def test_a_card_is_finished_when_it_has_all_the_shop_offers(self):
        from tabetai.commands.recommendation import finished

        row = {"enrich_failed": False, "quality_band": "standard", "review_summary": "好"}
        two = {"embedded": 2, "failed": 0}
        self.assertTrue(finished(row, two))
        self.assertFalse(finished(row, {"embedded": 4, "failed": 1}))
        self.assertFalse(finished({**row, "enrich_failed": True}, two))
        self.assertTrue(finished({**row, "review_summary": None, "review_excerpts": []}, two))
        self.assertFalse(finished({**row, "review_summary": None, "review_excerpts": [{"title": "x"}]}, two))

    def test_incomplete_courses_load_while_the_host_decides(self):
        published = Event()

        def detail(args):
            return dict(self.detail(args), courses=[], course_count=3)

        def courses(catalog, venue, locale):
            self.assertTrue(published.wait(2), "course page delayed the decision")
            return [{"name": "主廚套餐", "price_jpy": 5000}]

        with patch.object(tabelog.TabelogCatalog, "courses", courses):
            result = self.run_once(Host(published.set), detail=detail)
        self.assertEqual(result["restaurants"][0]["courses"][0]["name"], "主廚套餐")

    def test_provider_failure_is_not_reported_as_no_candidates(self):
        def detail(args):
            raise OSError("HTTP Error 429: Tabelog request failed")
        with self.assertRaisesRegex(OSError, "429"):
            self.run_once(Host(), detail=detail)

    def test_blocked_provider_keeps_its_status_so_it_is_never_retried(self):
        def detail(args):
            raise status_error("https://tabelog.com/", 429, "limited", None)
        with self.assertRaises(HTTPError) as error:
            self.run_once(Host(), detail=detail)
        self.assertEqual(error.exception.code, 429)

    def test_vacancy_reads_confirm_slots_that_lists_missed(self):
        def slots(venue, day, people, locale):
            return ["12:00", "19:00"] if venue["id"] == "1" else []

        with patch.object(tabelog.TabelogCatalog, "availability_slots", side_effect=slots):
            result = self.run_once(Host(), date="2099-01-05", time="19:00", availability_days=1)
        rows = {r["name"]: r for r in result["restaurants"]}
        first = rows[row(1)["name"]]
        self.assertEqual((first["requested_slot"], first["available_times"]), ("available", ["19:00"]))
        self.assertEqual(rows[row(2)["name"]]["requested_slot"], "unknown")

    def test_the_seat_overview_loads_while_the_host_decides(self):
        published, known = Event(), []

        def overview(catalog, ids, locale="tw"):
            self.assertTrue(published.wait(2), "seat overview delayed the decision")
            return {"1": {"20990105": 2}}

        def seats(venue, *args, **kwargs):
            known.append((venue["id"], venue.get("_day_statuses")))
            return []

        with patch.object(tabelog.TabelogCatalog, "batch_availability_status", overview), \
                patch.object(tabelog.TabelogCatalog, "availability_slots", side_effect=seats):
            self.run_once(Host(published.set), date="2099-01-05", time="19:00", availability_days=1)
        self.assertIn(("1", {"20990105": 2}), known)  # each shop's own read waits for the overview

    def test_a_refused_seat_overview_still_stops_the_run(self):
        def overview(catalog, ids, locale="tw"):
            raise status_error("https://tabelog.com/", 403, "refused", None)

        with patch.object(tabelog.TabelogCatalog, "batch_availability_status", overview), \
                patch.object(tabelog.TabelogCatalog, "availability_slots", return_value=[]):
            with self.assertRaises(HTTPError) as error:
                self.run_once(Host(), date="2099-01-05", time="19:00", availability_days=1)
        self.assertEqual(error.exception.code, 403)

    def test_vacancy_api_overrides_truncated_list_times(self):
        # The rstLst list shows only a window around the queried time; the
        # official vacancy API is authoritative and complete. A seeded (short)
        # list time must not suppress the fuller API read for the queried day.
        def search(q):
            return {"results": [{**row(1), "available_times": ["19:00"]}, row(2)],
                    "has_next": False}

        def slots(venue, day, people, locale):
            return ["18:00", "19:00", "19:30", "20:00"] if venue["id"] == "1" else []

        with patch.object(tabelog.TabelogCatalog, "availability_slots", side_effect=slots):
            result = self.run_once(Host(), search=search, date="2099-01-05",
                                   time="19:00", availability_days=1)
        first = {r["name"]: r for r in result["restaurants"]}[row(1)["name"]]
        self.assertEqual(first["available_times"], ["18:00", "19:00", "19:30", "20:00"])

    def test_available_only_keeps_confirmed_slots(self):
        def slots(venue, day, people, locale):
            return ["19:00"] if venue["id"] in {"2", "4"} else ["20:00"]

        with patch.object(tabelog.TabelogCatalog, "availability_slots", side_effect=slots):
            result = self.run_once(None, date="2099-01-05", time="19:00", selector=None,
                                   regional_alternatives=False, muse_once=False, available_only=True)
        self.assertCountEqual([r["name"] for r in result["restaurants"]], [row(2)["name"], row(4)["name"]])
        self.assertEqual(result["filtered_no_vacancy"], 6)

    def test_available_only_relaxes_ratings_until_seats_are_found(self):
        def slots(venue, day, people, locale):
            return ["19:00"] if int(venue["id"]) > 8 else []

        def search(q):
            return {"results": [row(i) for i in range(1, 9)]
                    + [{**row(i), "rating": 3.42, "reviews": 90} for i in range(9, 15)], "has_next": False}

        with patch.object(tabelog.TabelogCatalog, "availability_slots", side_effect=slots):
            result = self.run_once(None, search=search, date="2099-01-05", time="19:00", selector=None,
                                   regional_alternatives=False, muse_once=False, available_only=True)
        self.assertEqual(len(result["restaurants"]), 5)
        self.assertTrue(result["threshold_relaxed"])
        self.assertTrue(all("19:00" in r["available_times"] for r in result["restaurants"]))

    def test_decision_carries_its_own_short_contract(self):
        host = Host()
        self.run_once(host)
        self.assertEqual(next(iter(host.decision)), "task")
        self.assertIn("No web search", host.decision["task"])
        self.assertNotIn(None, host.decision.values())


class ReplyTest(TestCase):
    decision = {"count": 2, "translations": {"1": ["course", "x"]},
                "candidates": [{"id": i, "reviews_sample": [[4, "x"]] if i else []} for i in range(3)]}

    def test_correctable_replies_are_rejected_before_the_run_sees_them(self):
        check_reply(self.decision, {"selection": [1, 0], "summaries": {"1": "ok"}})
        for bad in ({"selection": [1, 1], "summaries": {"1": "ok"}},
                    {"selection": [1, 9], "summaries": {"1": "ok"}},
                    {"selection": [1, 0], "summaries": {}},
                    {"selection": [1, 0], "summaries": {"1": "ok"}, "translations": {"7": "x"}}, []):
            with self.assertRaises(ValueError):
                check_reply(self.decision, bad)

    def test_wait_is_bounded(self):
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "Timed out"):
                Exchange(Path(tmp) / "x", timeout=0).receive("reply")


class TimeoutTest(TestCase):
    def test_one_stalled_read_is_retried_on_a_fresh_connection(self):
        opened = []

        class Response:
            status, headers, will_close = 200, {}, False
            def read(self, limit): return b"ok"
            def close(self): pass

        class Connection:
            sock = None
            def __init__(self, *args, **kwargs): opened.append(self)
            def connect(self):
                pass

            def request(self, *args, **kwargs): pass
            def close(self): pass
            def getresponse(self):
                if len(opened) == 1:
                    raise TimeoutError("stalled")
                return Response()

        def fetch(**options):
            opened.clear()
            return PublicHTTP(interval=0, factory=Connection, proxy_for=lambda _: None, use_cache=False,
                              **options).fetch("https://tabelog.com/tw/", {})
        self.assertEqual(fetch(retry_timeouts=True), "ok")
        self.assertEqual(len(opened), 2)
        with self.assertRaises(TimeoutError):
            fetch()


class DetachedCommandTest(TestCase):
    def test_start_failure_returns_immediately(self):
        with TemporaryDirectory() as tmp:
            done = subprocess.run(
                [sys.executable, str(ROOT / "tools/tabetai_cli.py"), "recommend", "--area", "富士山", "--genre",
                 "yakiniku", "--regional-alternatives", "--detach", "--muse-assist", tmp + "/x", "--out-dir", tmp + "/o"],
                capture_output=True, text=True, timeout=20, env=dict(os.environ, TABETAI_CACHE_DIR=tmp + "/c"))
            self.assertEqual(done.returncode, 1)
            self.assertIn("Specify a Fuji area", json.loads(done.stdout)["error"])


class HostEntryTest(TestCase):
    def test_brief_delivery_keeps_cards_options_and_alerts_without_copying_the_venue(self):
        from tabetai.application.host.host_exchange import brief_delivery

        record = {"rank": 2, "name": "B", "card_html": "2.html", "reason": "near"}
        full = dict(record, venue={"offers": ["menu"]})
        data = dict(cards=["1.html", "2.html"], restaurants=[{"diet": "check"}],
                    summary="summary.json", options=["A", "B"], warnings=["check"], pick=full)
        self.assertEqual(brief_delivery(data), dict(data, pick=record))
        self.assertIn("venue", data["pick"])
        self.assertIs(brief_delivery(data)["cards"], data["cards"])
        text = {"stage": "text", "translations": {}}
        self.assertIs(brief_delivery(text), text)

    def test_auto_run_is_private_and_preserves_mixed_search_and_preferences(self):
        from tabetai.entry import _handoff

        argv = ["recommend", "--detach", "--muse-assist", "auto", "--also", "all", "--area", "銀座"]
        with TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp)), \
                patch.object(sys, "orig_argv", ["python3", "tabelog.py", *argv]), \
                patch("tabetai.application.host.host_exchange.detach", return_value={"count": 5}) as launch:
            runs = [_handoff(argv)() for _ in range(2)]
            self.assertNotEqual(runs[0]["run"], runs[1]["run"])
            run = Path(runs[1]["run"])
            self.assertEqual(run.stat().st_mode & 0o077, 0)
            root, command = launch.call_args.args
            self.assertEqual(root, run / "host")
            self.assertEqual(command[command.index("--muse-assist") + 1], str(root))
            self.assertEqual(command[command.index("--also") + 1], "all")
            self.assertEqual(command[command.index("--out-dir") + 1], str(run / "cards"))
            self.assertIn(str(Path(tmp) / "workspace/tabetai-preferences.json"), command)
            self.assertIn("--next-batch", command)
            self.assertIn("--regional-alternatives", command)
            self.assertEqual(runs[1]["count"], 5)

    def test_handoff_commands_do_not_load_the_application(self):
        code = ("import sys; sys.path.insert(0, 'src'); sys.argv = ['x', 'finish', '--dir', '/nonexistent']\n"
                "from tabetai import entry\n"
                "try: entry.main()\nexcept SystemExit: pass\n"
                "print([m for m in sys.modules if m in ('tabetai.cli', 'tabetai.providers.transport.http', 'argparse')])")
        done = subprocess.run([sys.executable, "-c", code], input="{}", capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.stdout.strip().split("\n")[-1], "[]", done.stderr)


class SkillSizeTest(TestCase):
    def test_recommendation_prompt_stays_small_and_directed(self):
        skill = (ROOT / "integrations/muse/SKILL.md").read_text(encoding="utf-8")
        self.assertLess(len(skill.encode()), 10_000)
        self.assertIn("Call 1 is fast and bookable", skill)
        for command in ("--detach", "finish --dir"):
            self.assertIn(command, skill)
        for name in ("references/booking.md", "references/recommendation.md", "DESIGN.md"):
            self.assertIn(name, skill)
            self.assertTrue((ROOT / "integrations/muse" / name).is_file())


class PrewarmTest(TestCase):
    def test_skill_prewarm_fills_every_list_that_call_one_reads(self):
        skill = (ROOT / "integrations/muse/SKILL.md").read_text(encoding="utf-8")
        command = re.search(r"tabelog\.py (prewarm [^`]+)`", skill).group(1)
        self.assertNotIn("prewarm", (ROOT / "integrations/muse/FLOW.md").read_text(encoding="utf-8"))
        options_with_name = shlex.split(command)
        options = options_with_name[1:]
        read = []
        with patch.object(tabelog, "fetch", side_effect=lambda url, locale: read.append((url, locale)) or ""):
            with patch.object(sys, "argv", ["tabelog.py", *options_with_name]), patch("builtins.print"):
                entry.main()
            ready = set(read)
            read.clear()
            # Call 1 passes no locale, and the ranked flow asks for the rating order.
            query = SearchQuery(area=options[options.index("--area") + 1],
                                genre=options[options.index("--genre") + 1], sort="rating")
            plan = RecommendationPlan(shortlist=True, meal="dinner", budget=None, menu_required=False,
                                      page_limit=3, output_count=5, target_count=5, candidate_count=5)
            discover_with_region(tabelog.create_catalog(), query, plan, list, list,
                                 Namespace(regional_alternatives=True, limit=5), "any")
        self.assertEqual(len(read), 3)
        self.assertEqual(set(read), ready)

    def test_prewarm_is_listed_in_help(self):
        done = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'src'); "
                               "sys.argv = ['x', 'prewarm', '--help']; from tabetai import entry; entry.main()"],
                              capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--genre", done.stdout)


class ListRowTest(TestCase):
    def test_candidates_carry_an_award_but_no_filler(self):
        page = ('<div class="list-rst js-bookmark js-rst-cassette-wrap" data-detail-url="https://tabelog.com/tw/tokyo/A1304/A130401/13000001/">'
                '<a class="cpy-rst-name" href="#">Example</a>'
                '<p class="list-rst__holiday-text">-</p><li class="list-rst__search-word-item">可信用卡付款</li>'
                '<p class="list-rst__pr-title">Special offer</p>'
                '<div class="list-rst__award-tooltip">百名店 2026</div></div>')
        row, = tabelog.parse_list(page)
        self.assertEqual(row["award"], "百名店 2026")
        self.assertFalse({"holiday", "tags", "pr_title", "photos"} & set(row))


class AreaAliasTest(TestCase):
    def test_common_han_names_share_verified_codes(self):
        for han, landmark in (("鎌倉", "鎌倉大佛"), ("淺草", "淺草寺"), ("祇園", "清水寺"), ("奈良", "奈良公園"),
                              ("天神", "Tenjin")):
            self.assertEqual(tabelog.area_path(han), tabelog.area_path(landmark), han)
            self.assertIsNotNone(tabelog.area_path(han))
