"""A dish the user names becomes a cuisine, a Japanese search word and evidence."""
import io
import json
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Timer
from unittest import TestCase
from unittest.mock import patch

import test_combined
import test_host_latency as base
from test_next_five import Host, PassCase
from tabetai import entry
from tabetai.application.integration.combined import OtherSources
from tabetai.application.search import dish, regional
from tabetai.application.search.dish import found_in, listed_as, require_cuisine, settle
from tabetai.application.search.regional import prewarm_lists
from tabetai.commands.arguments import parse_args
from tabetai.domain.cuisines import CUISINES
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import hotpepper, ikyu, tabelog
from tabetai.storage import food_catalog

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import sync_food_names  # noqa: E402

os.environ["TABETAI_GOOGLE"] = "0"  # no test may reach Google


class SettleTest(TestCase):
    def test_a_dish_in_any_language_gets_its_cuisine_and_japanese_name(self):
        for word, cuisine, japanese in (("小籠包", "dimsum", "小籠包"), ("烤鴨", "chinese", "北京ダック"), ("滷肉飯", "taiwanese", "ルーローハン"),
                                        ("味噌拉麵", "ramen", "味噌ラーメン"), ("bibimbap", "korean", "ビビンバ"), ("布丁", "dessert", "プリン")):
            genre, names = settle(word)
            self.assertEqual((genre, names[0]), (cuisine, japanese), word)

    def test_dishes_that_search_reports_name_have_a_cuisine(self):
        for word, cuisine in (("ラムしゃぶ", "shabu"), ("ぶりしゃぶ", "shabu"), ("海老", "seafood"), ("カツオ", "seafood"),
                              ("馬肉", "sashimi"), ("くじら", "gibier"), ("ユッケ", "korean"), ("牛かつ", "tonkatsu"),
                              ("チーズフォンデュ", "french"), ("松茸", "washoku"), ("焼きしゃぶ", "yakiniku")):
            self.assertEqual(settle(word)[0], cuisine, word)
        self.assertNotEqual(settle("どんぶり")[0], "seafood")  # ends like ぶり, but is a bowl of rice

    def test_a_cuisine_stays_a_cuisine_and_reads_no_names(self):
        with patch.object(dish, "names_of", side_effect=AssertionError):
            self.assertEqual(settle("拉麵"), ("ramen", ()))
            self.assertEqual(settle(None, "拉麵"), ("ramen", ()))
            self.assertEqual(settle("RC0121"), ("RC0121", ()))
            self.assertEqual(settle(None), (None, ()))

    def test_the_cuisine_the_host_gives_wins(self):
        self.assertEqual(settle("izakaya", "親子丼")[0], "izakaya")

    def test_an_unlisted_dish_is_still_searched(self):
        self.assertEqual(settle("鴨肉拉麵"), ("ramen", ("鴨肉ラーメン", "鴨肉拉麵")))
        self.assertEqual(settle("chinese", "怪味雞絲"), ("chinese", ("怪味鶏絲", "怪味雞絲")))

    def test_a_dish_without_a_known_cuisine_says_what_to_do(self):
        with self.assertRaises(ValueError) as caught:
            require_cuisine(*settle("怪味雞絲"))
        self.assertIn("--dish '怪味雞絲'", caught.exception.payload["next_step"])

    def test_the_background_run_reports_it_before_starting(self):
        with self.assertRaises(ValueError):
            entry._handoff(["recommend", "--detach", "--muse-assist", "/nonexistent/x", "--area", "上野", "--genre", "怪味雞絲"])

    def test_search_uses_the_japanese_name(self):
        args = parse_args(["search", "--area", "上野", "--genre", "烤鴨"])
        self.assertEqual((args.genre, args.keyword), (None, "北京ダック"))


class EvidenceTest(TestCase):
    names = ("雲丹", "うに", "海膽")

    def test_only_a_name_that_holds_the_dish_counts(self):
        self.assertTrue(listed_as({"name": "海膽專賣店"}, self.names))
        self.assertFalse(listed_as({"name": "BROWNIE"}, self.names))
        self.assertFalse(listed_as({"name": "うにゃ"}, self.names))
        self.assertFalse(listed_as({"name": "海膽"}, ()))

    def test_a_label_or_list_of_the_platform_counts(self):
        self.assertEqual(listed_as({"name": "x", "area_genre": "上野 / 餃子, 小籠包"}, ("小籠包",)), "platform")
        self.assertEqual(listed_as({"name": "x", "dish_listed": True}, ("小籠包",)), "platform")
        self.assertIsNone(listed_as({"name": "x", "area_genre": "上野 / 餃子"}, ("小籠包",)))

    def test_where_the_dish_was_seen(self):
        row = {"name": "Example"}
        self.assertEqual(found_in(row, {"menu": [{"name": "生うに"}]}, self.names), "menu")
        self.assertEqual(found_in(row, {"reviews_recent": [{"excerpt": "海膽很甜"}]}, self.names), "reviews")
        self.assertIsNone(found_in(row, {"reviews_recent": [{"excerpt": "夢のように"}]}, self.names))


class ListsTest(TestCase):
    def test_prewarm_reads_the_list_of_shops_named_after_the_dish(self):
        asked = []

        class Catalog:
            def area_scope(self, _): return "tokyo"
            def search(self, query): asked.append((query.genre, query.keyword))

        prewarm_lists(Catalog(), SearchQuery(area="上野", genre="dimsum", dish=("小籠包",)))
        self.assertCountEqual(asked, [("dimsum", None), (None, None), (None, "小籠包")])

    def test_prewarm_and_recommend_settle_the_dish_alike(self):
        with patch.object(entry, "prewarm", side_effect=lambda area, genre, keyword, locale, dish: [genre, dish[0]]), \
                patch.object(sys, "argv", ["x", "prewarm", "--area", "上野", "--genre", "小籠包"]), redirect_stdout(io.StringIO()) as out:
            entry.main()
        args = parse_args(["recommend", "--area", "上野", "--genre", "小籠包"])
        self.assertEqual(json.loads(out.getvalue()), [args.genre, args.dish[0]])


class DecisionTest(PassCase):
    def test_the_host_sees_the_dish_and_where_it_was_found(self):
        def search(query):
            named = [dict(base.row(30), name="親子丼 花", area_genre="上野站 9m / 定食", rating=3.4)]
            return {"results": named if query.keyword else [base.row(i) for i in range(1, 9)], "has_next": False}

        def menus(venue, locale, info):
            return {"menu": [{"name": "特製親子丼"}] if venue["id"] == "2" else [], "lunch_menu": [], "_menus_deferred": False}

        host = Host(lambda d: list(range(5)))
        with patch.object(base.OverlapTest, "menus", staticmethod(menus)):
            result, _ = self.run_pass(host, search=search, dish=("親子丼", "Oyakodon"))
        decision = host.asked["decision"]
        self.assertEqual(decision["dish"], "親子丼")
        self.assertIn("dish_found", decision["task"])
        self.assertNotIn("Do not think or speak first", decision["task"])
        found = {c["name"]: c.get("dish_found") for c in decision["candidates"]}
        self.assertEqual(decision["candidates"][0]["name"], "親子丼 花")
        self.assertEqual((found["親子丼 花"], found["Shop 2"], found["Shop 1"]), ("name", "menu", None))
        self.assertEqual(result["restaurants"][0]["dish_found"], "name")

    def test_only_places_not_known_to_serve_it_need_their_menu_first(self):
        host, waits, read = Host(lambda d: list(range(5))), {}, tabelog.TabelogCatalog.enrich_shortlist
        rows = [dict(base.row(i), name=f"親子丼 {i}" if i < 4 else f"Shop {i}") for i in range(1, 9)]

        def noted(catalog, venue, locale, **options):
            waits[int(venue["id"])] = options.get("defer_courses", False)
            return read(catalog, venue, locale, **options)

        with patch.object(tabelog.TabelogCatalog, "enrich_shortlist", noted):
            self.run_pass(host, rows=rows, dish=("親子丼",))
        self.assertTrue(waits.keys() - {1, 2, 3})
        self.assertEqual({i for i, waited in waits.items() if waited}, waits.keys() & {1, 2, 3})

    def test_a_request_without_a_dish_is_unchanged(self):
        host = Host(lambda d: list(range(5)))
        result, _ = self.run_pass(host)
        self.assertNotIn("dish", host.asked["decision"])
        self.assertNotIn("dish_found", result["restaurants"][0])


class SpellingTest(TestCase):
    def test_every_form_of_a_character_is_the_same_name(self):
        for typed, japanese in (("擔擔麵", "担々麺"), ("雞白湯", "鶏白湯")):
            self.assertIn(japanese, dish.find_dish(typed)[1])
            self.assertEqual(dish.settle(None, typed)[0], "ramen")
        self.assertEqual(listed_as({"name": "壽限無 擔擔麵 上野店"}, ("担々麺",)), "name")


    def test_a_place_before_a_cuisine_gives_the_japanese_name(self):
        for typed, cuisine, japanese in (("鹿兒島拉麵", "ramen", "鹿児島ラーメン"), ("橫手炒麵", "yakisoba", "横手焼きそば"),
                                         ("月島文字燒", "monjayaki", "月島もんじゃ焼き"), ("神戶牛", "yakiniku", "神戸牛"),
                                         ("鰻魚飯三吃", "unagi", "ひつまぶし"), ("越前蟹", "crab", "越前蟹")):
            found, names = dish.settle(None, typed)
            self.assertEqual((found, names[0]), (cuisine, japanese))


class PlatformDishTest(TestCase):
    def test_hot_pepper_reads_its_own_dish_page(self):
        asked = []
        catalog = hotpepper.HotPepperCatalog(web_fetch_fn=lambda url, locale: asked.append(url) or "<html></html>")
        self.assertEqual(catalog.dish_listing(SearchQuery(area="上野", dish=("親子丼", "Oyakodon"))), [])
        self.assertRegex(asked[0], r"/SA11/[^/]+/[^/]+/MT00082/$")
        catalog.dish_listing(SearchQuery(area="上野", dish=("怪味雞絲",)))
        self.assertEqual(len(asked), 1)

    def test_a_food_filed_as_its_cooking_is_found(self):
        for term, code in (("海膽", "MT00018"), ("擔擔麵", "MT00207")):
            asked = []
            catalog = hotpepper.HotPepperCatalog(web_fetch_fn=lambda url, locale: asked.append(url) or "<html></html>")
            catalog.dish_listing(SearchQuery(area="上野", dish=dish.settle(None, term)[1]))
            self.assertTrue(asked and asked[0].endswith(f"/{code}/"), term)

    def test_the_cuisine_list_outlives_a_refused_or_slow_dish_page(self):
        class Refused(Exception):
            code = 403

        class Seller:
            def __init__(self, error=None):
                self.error, self.go = error, Event()

            def dish_listing(self, query):
                if self.error:
                    raise self.error
                self.go.wait(5)
                return [{"name": "丼屋", "url": "u1", "dish_listed": True}]

            def listing(self, query):
                return [{"name": "丼屋", "url": "u1", "genre_listed": True}]

        refused = OtherSources({"seller": Seller(Refused())}, SearchQuery(dish=("親子丼",)))
        self.assertTrue(refused.arrived(2))
        self.assertEqual(refused.report()["seller"], "refused")
        slow = Seller()
        others = OtherSources({"seller": slow}, SearchQuery(dish=("親子丼",)))
        self.assertTrue(others.arrived(0.2))  # the cuisine list counts by itself at the deadline
        self.assertNotIn("dish_listed", next(others._listed()))
        Timer(0.1, slow.go.set).start()
        self.assertTrue(others.arrived(5))  # before it, both are waited for
        row, = others._listed()
        self.assertTrue(row["dish_listed"] and row["genre_listed"])

    def test_a_dish_page_can_be_used_before_the_cuisine_list(self):
        go = Event()
        self.addCleanup(go.set)

        class Seller:
            def dish_listing(self, query):
                return [{"name": "丼屋", "url": "u1", "dish_listed": True}]

            def listing(self, query):
                go.wait(5)
                return []

        others = OtherSources({"seller": Seller()}, SearchQuery(dish=("親子丼",)))
        others.dish_arrived(2)
        self.assertEqual([r["url"] for r in others._listed()], ["u1"])
        self.assertEqual(others.report()["seller"], "late")

    def test_both_lists_arrive_together_and_a_failed_dish_page_costs_nothing(self):
        def seller(fail):
            class Seller:
                def dish_listing(self, query):
                    if fail:
                        raise OSError("404")
                    return [{"name": "丼屋", "url": "u1", "dish_listed": True}]

                def listing(self, query):
                    return [{"name": "丼屋", "url": "u1"}, {"name": "鳥屋", "url": "u2"}]
            return Seller()

        for fail in (False, True):
            others = OtherSources({"seller": seller(fail)}, SearchQuery(dish=("親子丼",)))
            self.assertTrue(others.arrived(2))
            rows = {r["url"]: r.get("dish_listed") for r in others._listed()}
            self.assertEqual(rows, {"u1": None if fail else True, "u2": None})
            self.assertEqual(others.report()["seller"], "ok")

    def test_a_few_shops_filed_under_the_dish_lead_and_the_rest_compete(self):
        # Exercise the existing normalized internal flexible slate. The
        # public raw --dish route now requires native menu proof and finished
        # delivery; its distinct contract is covered by installed CLI tests.
        case = test_combined.WholeRunTest()
        self.addCleanup(case.doCleanups)
        rows = [{**test_combined.row("tablecheck", f"居酒屋{i}", test_combined.HERE), "area_genre": "上野 / 居酒屋", "dish_listed": True}
                for i in range(6)]
        with TemporaryDirectory() as tmp, patch("tabetai.application.search.dish.prepare_named_food_query", return_value=None):
            _, _, root = case.go(tmp, "a", case.Other(rows), "--dish", "親子丼")
            asked = json.loads((root / "host/decision.json").read_text(encoding="utf-8"))["candidates"]
        self.assertEqual([c.get("provider") == "tablecheck" for c in asked[:4]], [True, True, True, False])
        self.assertEqual({c["dish_found"] for c in asked[:3]}, {"platform"})


class NearnessTest(TestCase):
    def test_a_name_counts_when_the_label_is_only_a_wide_one(self):
        def near(genre, name, label):
            return regional._other_lists(SearchQuery(genre=genre), "")[0].nearness({"name": name, "area_genre": f"銀座 / {label}"})

        self.assertEqual(near("kaiseki", "京懷石 吉泉", "日本料理"), 0)
        self.assertEqual(near("sushi", "うまい鮨勘", "和食"), 0)
        self.assertEqual(near("kaiseki", "祇園Yuyama", "日本料理"), 1)
        self.assertEqual(near("kaiseki", "MOTOI", "法式料理"), 3)
        self.assertEqual(near("sushi", "個室 肉寿司 焼き鳥", "居酒屋"), 3)

    def test_the_asked_cuisine_a_little_over_the_budget_comes_before_another_within_it(self):
        case = test_combined.WholeRunTest()
        self.addCleanup(case.doCleanups)
        rows = [{**test_combined.row("tablecheck", name, test_combined.HERE), "area_genre": f"上野 / {label}",
                 "budget_dinner": price, "budget_lunch": price}
                for name, label, price in (("寿司A", "寿司", "JPY 9,000"), ("酒場B", "海鮮", "JPY 3,000"), ("寿司C", "寿司", "JPY 5,000"))]
        with TemporaryDirectory() as tmp:
            _, _, root = case.go(tmp, "a", case.Other(rows), "--genre", "sushi", "--budget", "6000")
            asked = json.loads((root / "host/decision.json").read_text(encoding="utf-8"))["candidates"]
        self.assertEqual([c["name"] for c in asked if c.get("provider") == "tablecheck"], ["寿司C", "寿司A", "酒場B"])


class CityTest(TestCase):
    def test_a_capital_named_like_its_prefecture_is_searched_around_its_centre(self):
        for name in ("京都", "大阪", "静岡", "高松", "松山", "別府"):
            sent = ikyu._build_restaurants_input(SearchQuery(area=name, genre="sushi"))
            self.assertEqual(sent["radius"], 3, name)
        for name in ("静岡県", "愛知"):  # too wide for one point, or named unlike its capital
            self.assertNotIn("coordinate", ikyu._build_restaurants_input(SearchQuery(area=name, genre="sushi")), name)

    def test_a_kind_without_its_own_category_reads_its_wider_kind(self):
        for genre, wider in (("kaiseki", "washoku"), ("whisky_bar", "bar"), ("sushi", None)):
            self.assertEqual(regional._other_lists(SearchQuery(genre=genre), "")[1][0], {"genre": wider})


class OrderTest(TestCase):
    def test_a_better_rated_place_of_another_cuisine_only_fills_up(self):
        case = test_combined.WholeRunTest()
        self.addCleanup(case.doCleanups)
        rows = [{**test_combined.row("tablecheck", f"とんかつ{i}", test_combined.HERE), "area_genre": "上野 / とんかつ"} for i in range(2)]
        with TemporaryDirectory() as tmp:  # Tabelog's invented places are all ramen
            _, _, root = case.go(tmp, "a", case.Other(rows), "--genre", "tonkatsu")
            asked = json.loads((root / "host/decision.json").read_text(encoding="utf-8"))["candidates"]
        self.assertEqual([c.get("provider") == "tablecheck" for c in asked[:3]], [True, True, False])

    def test_a_specialist_leads_and_another_cuisine_waits(self):
        # Flexible discovery can rank specialists before generic rows;
        # strict --dish is tested separately with actual native menu proof.
        case = test_combined.WholeRunTest()
        self.addCleanup(case.doCleanups)
        rows = [{**test_combined.row("tablecheck", name, test_combined.HERE), "area_genre": f"上野 / {label}", "dish_listed": True}
                for name, label in (("居酒屋A", "居酒屋"), ("居酒屋B", "居酒屋"), ("焼鳥C", "焼鳥"))]
        with TemporaryDirectory() as tmp, patch("tabetai.application.search.dish.prepare_named_food_query", return_value=None):
            _, _, root = case.go(tmp, "a", case.Other(rows), "--dish", "親子丼")
            asked = json.loads((root / "host/decision.json").read_text(encoding="utf-8"))["candidates"]
        self.assertEqual(asked[0]["name"], "焼鳥C")

    def test_a_cuisine_without_label_rules_still_puts_its_own_places_first(self):
        case = test_combined.WholeRunTest()
        self.addCleanup(case.doCleanups)
        rows = [{**test_combined.row("tablecheck", f"點心{i}", test_combined.HERE), "area_genre": "上野 / 飲茶"} for i in range(5)]
        with TemporaryDirectory() as tmp:  # Tabelog's twenty places are ramen shops
            _, _, root = case.go(tmp, "a", case.Other(rows), "--genre", "dimsum")
            asked = json.loads((root / "host/decision.json").read_text(encoding="utf-8"))["candidates"]
        self.assertEqual({c["category"] for c in asked[:5]}, {"dimsum"})
        self.assertEqual({c["category"] for c in asked[5:]}, {"unclear"})


class KnowledgeFilesTest(TestCase):
    def test_compiled_files_match_their_sources(self):
        names = sync_food_names.compile_names(ROOT)
        from tabetai.knowledge.catalog import bundled_catalog
        self.assertEqual(names["entities"], bundled_catalog().lexical_records())
        self.assertEqual(sync_food_names.compile_category_names(ROOT, names), food_catalog.food_catalog()[1])

    def test_each_ending_means_one_offered_cuisine(self):
        from tabetai.knowledge.catalog import bundled_catalog
        table = bundled_catalog().dish_cuisines()
        endings = [word for words in table.values() for word in words]
        self.assertLessEqual(set(table), set(CUISINES))
        self.assertEqual(len(endings), len(set(endings)))
