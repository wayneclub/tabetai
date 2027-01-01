"""Regional knowledge influences discovery only when explicitly enabled."""
from argparse import Namespace
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.recommendation import recommend
from tabetai.application.recommendation.enrichment import _Enrichment
from tabetai.application.recommendation.plan import RecommendationPlan, plan_recommendation
from tabetai.application.search.regional import _scope, choose_batch, discover_with_region
from tabetai.domain.regional import FoodIntent, local_candidates, compose, titled_after
from tabetai.storage.food_catalog import food_catalog
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.ports.catalog import SearchQuery
from tabetai.domain.market_directory import MARKET_DIRECTORY
from tabetai.providers import registry
from tabetai.providers.adapters import tabelog
from tabetai.providers.markets import route


def venue(i, genre, rating=3.6, reviews=180):
    return dict(id=str(i), name=f"Example {i}", url=f"https://example.invalid/{i}",
                area_genre="Station / " + genre, rating=rating, reviews=reviews)


class RequestedCuisineTest(TestCase):
    def test_a_dish_without_a_label_is_told_by_the_name(self):
        for dish, market, fits, other in (("牛肉湯", "TW", "文章牛肉湯", "Speakeasy Bar"), ("bak_kut_teh", "SG", "Song Fa Bak Kut Teh", "One-Ninety"),
                                          ("素麺", "JP", "素麺屋", "うどん処")):
            intent = FoodIntent(dish, *food_catalog()[:2], {}, titled=titled_after(dish, market))
            self.assertEqual([intent.nearness({**venue(1, "Restaurant"), "name": name, "genre_listed": True}) for name in (fits, other)], [0, 2], dish)

    def test_a_wish_or_a_cuisine_is_not_looked_for_in_names(self):
        self.assertIsNone(titled_after("約會", "TW"))
        self.assertIsNone(titled_after("sushi", "SG"))

    def test_every_offered_cuisine_recognises_its_own_label(self):
        features, aliases, _ = food_catalog()
        for genre, label in {"gyutan": "牛舌, 郷土料理", "izakaya": "居酒屋 (酒館), 海鮮", "korean": "韓國料理",
                             "nabe": "火鍋", "crab": "螃蟹", "teppanyaki": "鐵板燒", "churrasco": "巴西烤肉",
                             "dessert": "甜點", "washoku": "日本料理", "ramen": "拉麵"}.items():
            intent = FoodIntent(genre, features, aliases, {})
            self.assertTrue(intent.matches({"area_genre": f"仙台車站 1m / {label}"}), genre)
            self.assertFalse(intent.matches({"area_genre": "仙台車站 1m / 中國菜"}), genre)


class RegionalTest(TestCase):
    def setUp(self):
        super().setUp()
        seats = patch.object(tabelog.TabelogCatalog, "batch_availability_status", return_value={})
        seats.start()
        self.addCleanup(seats.stop)

    def pipeline(self, selector=None, assist=None, **overrides):
        self.queries = []
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        args = Namespace(**dict(dict(area="河口湖站", genre="yakiniku", keyword=None,
                                     limit=5, lang="zh-TW", locale="tw", date=None, time=None,
                                     people=2, meal=None, budget=None, out_dir=tmp.name,
                                     regional_alternatives=True, with_compare=True, muse_assist=bool(assist)), **overrides))

        def search(q):
            self.queries.append(q)
            if q.genre is None:
                rows = [venue(i, "餺飥") for i in range(5, 10)] + [venue(11, "咖啡店", 4.5)]
            else:
                rows = [venue(1, "燒肉", 3.44, 56), venue(2, "燒肉", 3.33, 28),
                        venue(3, "燒肉", 3.02, 2)]
            return {"results": rows, "has_next": False}

        catalog = tabelog.TabelogCatalog(search_fn=search)
        info = {"courses": [{"name": "午餐", "meal": "lunch", "price_jpy": 1000}],
                "hero_photo_urls": [f"https://tblg.k-img.com/{i}.jpg" for i in range(6)]}
        if assist:
            info["reviews_recent"] = [{"rating": 4, "excerpt": "Sample review"}]
        with patch.object(catalog, "enrich_shortlist", return_value=info), \
                patch.object(catalog, "enrich_for_ranking", return_value=info), \
                patch.object(catalog, "menus", return_value={}):
            return recommend(args, selector=selector, assist=assist, catalog=catalog, render_card=_render_card, write_compare=_write_compare)

    def test_two_original_three_category_verified_same_station(self):
        result = self.pipeline()
        self.assertCountEqual([q.genre for q in self.queries], ["yakiniku", None, "hoto"])
        self.assertEqual({q.area for q in self.queries}, {"河口湖站"})
        self.assertEqual(result["regional"]["selected"], 3)
        self.assertEqual([r["regional_dish"] for r in result["restaurants"]],
                         [None, None, "hoto", "hoto", "hoto"])
        for row in result["restaurants"][2:]:
            self.assertEqual(row["category_evidence"], "餺飥")
            self.assertIn("在地替代 · 餺飥麵", Path(row["card_html"]).read_text())
        self.assertEqual(Path(result["compare_html"]).read_text().count("在地替代 · 餺飥麵"), 3)
        self.assertEqual(json.loads(Path(result["summary_json"]).read_text())["regional"], result["regional"])

    def test_restrictions_and_strict_requests_do_not_switch(self):
        for options in ({"regional_alternatives": False}, {"prefer": "vegetarian"},
                        {"allergy": "egg"}, {"keyword": "specific"}, {"ayce": "exclude"}):
            with self.subTest(options=options):
                result = self.pipeline(**options)
                self.assertNotIn("regional", result)
                self.assertNotIn(None, [q.genre for q in self.queries])

    def test_ambiguous_fuji_requires_geography_before_search(self):
        with self.assertRaisesRegex(ValueError, "Fuji"):
            self.pipeline(area="富士山口")
        self.assertEqual(self.queries, [])

    def test_station_and_verified_category_codes(self):
        self.assertTrue(tabelog.area_path("富士山站").endswith("/R8813"))
        self.assertTrue(tabelog.area_path("河口湖站").endswith("/R2844"))
        self.assertEqual(tabelog._search_filters(Namespace(genre="hoto"))[1]["genre_name"], "RC012404")

    def test_no_duplicates_name_only_matches_or_lunch_only_dinner(self):
        rows = [venue(1, "餺飥"), dict(venue(2, "Cafe"), name="餺飥"),
                dict(venue(3, "餺飥"), budget_lunch_low=800), venue(4, "Houtou noodle soup")]
        features, aliases, _ = food_catalog()
        options = local_candidates(FoodIntent("yakiniku", features, aliases, {"hoto": "example"}), rows, [rows[0]], lambda _: True, "dinner")
        self.assertEqual([r["id"] for r in options], ["4"])

    def test_unmapped_area_uses_affinity_and_venue_evidence(self):
        result = self.pipeline(area="Tenjin", genre="steak")
        self.assertEqual(result["regional"]["queries"], ["area", "yakiniku"])
        self.assertEqual(len(result["restaurants"]), 0)  # all fake alternatives below 3.4/80
        features, aliases, _ = food_catalog()
        intent = FoodIntent("steak", features, aliases, {})
        rows = [venue(1, "Yakiniku"), venue(2, "Sushi"), venue(1, "Yakiniku")]
        found = local_candidates(intent, rows, [], lambda _: True, None)
        self.assertEqual([r["id"] for r in found], ["1"])
        self.assertIn("grill", found[0]["food_evidence"]["shared_traits"])
        self.assertIsNone(found[0]["food_evidence"]["source"])

    def test_lexical_hints_cannot_supply_unrelated_dishes(self):
        features, aliases, _ = food_catalog()
        intent = FoodIntent("shabu", features, aliases, {})
        self.assertEqual(intent.category("Beef cutlet"), "gyukatsu")
        self.assertEqual(local_candidates(intent, [venue(3, "烤雞肉串")], [], lambda _: True, None), [])
        self.assertNotEqual(intent.probe(), FoodIntent("sushi", features, aliases, {}).probe())

    def test_small_original_and_no_unnecessary_substitution(self):
        rows = [venue(i, "Sushi") for i in range(5)]
        small = venue(7, "Sushi", 3.7, 57)
        extra = venue(8, "Seafood")
        self.assertEqual(compose(rows, [extra], 5, lambda _: True), rows)
        self.assertEqual(compose(rows[:3] + [small], [extra], 5,
                                 lambda r: r["reviews"] >= 80), rows[:3] + [small, extra])

    def test_dated_request_keeps_three_query_budget(self):
        with patch.object(tabelog.TabelogCatalog, "availability_slots", return_value=[]):
            self.pipeline(date="2027-01-08", time="12:00")
        self.assertCountEqual([(q.genre, q.vacancy_date) for q in self.queries],
                              [("yakiniku", "2027-01-08"), ("yakiniku", None), (None, "2027-01-08")])

    def discover(self, originals):
        # A list answers only once all three are open: one after another would time out.
        together = Barrier(3)

        def search(q):
            together.wait(timeout=5)
            rows = [venue(i, "燒肉") for i in range(1, originals + 1)] if q.genre == "yakiniku" else \
                [venue(i, "餺飥") for i in range(50, 60)]
            return {"results": rows, "has_next": False}

        plan = RecommendationPlan(shortlist=True, meal="dinner", budget=None, menu_required=False,
                                  page_limit=3, output_count=5, target_count=5, candidate_count=5)
        return discover_with_region(
            tabelog.TabelogCatalog(search_fn=search), SearchQuery(area="河口湖站", genre="yakiniku", locale="tw"),
            plan, list, list, Namespace(regional_alternatives=True, limit=5), "any")

    def test_lists_are_read_together_however_many_originals_match(self):
        for originals in (3, 7, 20):
            with self.subTest(originals=originals):
                rows, _, _, local, report = self.discover(originals)
                self.assertEqual(len(rows), originals)
                # Muse ranks ten, and only these lists hold alternatives and unclear labels.
                self.assertTrue(any("餺飥" in row["area_genre"] for row in local))
                self.assertEqual(len(report["queries"]), 2)

    def test_directory_menu_keeps_external_site_off_the_critical_path(self):
        info = dict(_directory_only=True, official_url="https://example.invalid",
                    menu_counts={"lunch": 0, "food": 0})
        with patch.object(tabelog, "parse_official_menu", return_value=([], None)) as external:
            catalog = tabelog.create_catalog()
            row = {"url": "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"}
            catalog.menus(row, "en", info)
            external.assert_not_called()
            catalog.menus(row, "en", dict(info, _directory_only=False))
            external.assert_called_once()

    def test_naver_names_the_meat_of_a_korean_barbecue(self):
        intent = FoodIntent("korean_bbq", *food_catalog()[:2], {})
        for label in ("肉类,肉料理", "猪肉料理", "烤牛肉", "牛肠,皱肠,羊", "육류,고기요리"):
            self.assertTrue(intent.matches({"name": "가게", "area_genre": f"성수동 / {label}"}), label)
        for label in ("比萨", "咖啡厅,点心", "螃蟹料理", "日本式拉面", "居酒屋"):
            self.assertFalse(intent.matches({"name": "가게", "area_genre": f"성수동 / {label}"}), label)

    def test_host_selection_is_bounded_by_evidence(self):
        rows = [venue(i, "Sushi") for i in range(3)]
        alt = dict(venue(4, "Seafood"), regional_dish="seafood")
        intent = FoodIntent("sushi", *food_catalog()[:2], {})
        def select(ids):
            return choose_batch(rows, [alt], 2, intent, lambda _: ids)
        self.assertEqual(select([3, 1]), ([alt, rows[1]], "host"))
        self.assertEqual(select([2, 0]), ([rows[2], rows[0]], "host"))
        for bad in (None, [], [0, 0], [False, 1], [0, -1], [0, 77]):
            with self.assertRaises(ValueError):
                select(bad)

    def test_host_controls_order_and_ratio_before_enrichment(self):
        def pick(batch):
            self.assertIn("hoto", batch["regional_sources"])
            self.assertIn("grill", batch["traits"]["yakiniku"])
            return [r["id"] for r in reversed(batch["candidates"]) if r["category"] == "hoto"]
        result = self.pipeline(selector=pick)
        self.assertEqual(result["regional"]["selected"], 5)
        self.assertEqual([r["name"] for r in result["restaurants"]],
                         [f"Example {i}" for i in range(9, 4, -1)])
        self.assertEqual(len(self.queries), 3)
        with self.assertRaises(ValueError):
            self.pipeline(selector=pick, allergy="egg")

    def test_assist_preserves_finished_prose_on_both_views(self):
        class Host:
            def publish(self, name, request):
                self.request = request

            def receive(self, name, limit):
                return {"summaries": {k: "醬汁好。<unsafe>" for k in self.request["summaries"]},
                        "translations": {}}

        host = Host()
        result = self.pipeline(assist=host, selector=lambda batch: [0, 1, 2, 3, 4])
        self.assertEqual(len(host.request["summaries"]), 5)
        self.assertNotIn("url", json.dumps(host.request))
        for r in result["restaurants"]:
            html = Path(r["card_html"]).read_text()
            self.assertIn("醬汁好。&lt;unsafe&gt;", html)
            self.assertNotIn("醬湯汁", html)
        self.assertIn("醬汁好", Path(result["compare_html"]).read_text())

    def test_no_cache_assist_answers_render_but_do_not_survive_the_run(self):
        from tabetai.localization import translate
        class Host:
            def publish(self,name,request): self.request=request
            def receive(self,name,limit):
                return {"summaries":{key:"試驗摘要" for key in self.request["summaries"]},
                        "translations":{key:("試驗店名"+source.split()[-1] if context=="venue_name" else "試驗文字")
                                        for key,(context,source) in self.request["translations"].items()}}
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"TABETAI_NO_CACHE":"1",
                "TABETAI_TRANSLATION_CACHE":str(Path(tmp)/"no-overlay.json")}), \
                patch.object(translate,"_private_overlay",side_effect=AssertionError("private cache read")):
            host=Host()
            result=self.pipeline(assist=host,selector=lambda batch:[0,1,2,3,4])
            names=[source for context,source in host.request["translations"].values() if context=="venue_name"]
            self.assertTrue(names)
            self.assertIn("試驗店名",Path(result["restaurants"][0]["card_html"]).read_text())
            self.assertIn("試驗店名",Path(result["compare_html"]).read_text())
            self.assertFalse((Path(tmp)/"no-overlay.json").exists())
            self.assertIsNone(translate.lookup(names[0],"zh-TW"))

    def test_clipped_review_does_not_become_a_schedule_claim(self):
        from tabetai.application.host.card_assist import apply_text
        request = {"lang": "zh-TW", "translations": {"1": ["review_title", "週三週..."]}, "summaries": {}}
        reply = {"translations": {"1": "週三週四休息"}, "summaries": {}}
        with patch("tabetai.application.host.card_assist.save_translations") as save:
            apply_text(request, reply)
            self.assertEqual(reply["translations"]["1"], "週三週...")
            save.assert_not_called()

    def test_manual_edits_leave_search_names_unchanged(self):
        from tabetai.presentation.muse.updates import _translate_visible
        source = '<h2>玄</h2><small data-source-label>玄</small><span data-source-label>玄</span>'
        self.assertEqual(_translate_visible(source + '<p>玄</p>', {'玄': 'Gen'}), source + '<p>Gen</p>')

    def test_assist_rejects_incomplete_or_unknown_text_before_cache_write(self):
        from tabetai.application.host.card_assist import apply_text
        request = {"lang": "zh-TW", "translations": {"1": ["course", "例"]}, "summaries": {"1": {}}}
        with patch("tabetai.application.host.card_assist.save_translations") as save:
            for values in ({}, {"1": " "}, {"2": "bad"}, {"1": 1}):
                with self.assertRaises(ValueError):
                    apply_text(request, {"summaries": {"1": "ok"}, "translations": values})
            save.assert_not_called()
            apply_text(request, {"summaries": {"1": "ok"}, "translations": {"1": "範例"}})
            from tabetai.localization.card_text import ref
            save.assert_called_once_with({ref("例","course"): "範例"}, "zh-TW")

    def test_speculation_overlaps_selection_without_changing_order(self):
        from threading import Event
        from tabetai.application.search.regional import select_with_prefetch
        intent = FoodIntent("sushi", *food_catalog()[:2], {})
        rows = [venue(i, "Sushi") for i in range(8)]
        reading, release = Event(), Event()

        def lookup(row):
            reading.set()
            release.wait(2)
            return row["id"]

        def pick(batch):
            self.assertTrue(reading.wait(1))
            release.set()
            return [7, 0]

        chosen, _, futures, count = select_with_prefetch(rows, [], 2, intent, pick, lookup, 1)
        self.assertEqual(chosen, [rows[7], rows[0]])
        self.assertEqual(count, 1)
        self.assertEqual(futures[rows[0]["url"]].result(), "0")
        for limit in (0, 4):
            _, _, futures, count = select_with_prefetch(
                rows, [], 2, intent, lambda _: [7, 0], lookup, limit)
            self.assertEqual((futures, count), ({}, 0))

    def test_muse_any_cuisine_uses_one_area_list_and_one_decision(self):
        class Host:
            def publish(self, name, request):
                self.calls.append(name)
                self.request = request

            def receive(self, name, limit):
                ids = list(range(self.request["count"]))
                return {"selection": ids, "summaries": {str(i): "Good" for i in ids[:5]}, "translations": {}}

        host = Host()
        host.calls = []
        result = self.pipeline(assist=host, selector=lambda _: self.fail("extra call"),
                               genre=None, muse_once=True, next_batch=True)
        self.assertEqual(host.calls, ["decision"])
        self.assertEqual([q.genre for q in self.queries], [None])
        self.assertEqual(len(result["restaurants"]), 5)
        self.assertTrue(all(c["category"] == "any" for c in host.request["candidates"]))

    def test_one_reply_maps_venue_ids_to_ranks_and_keeps_low_volume_choices(self):
        class Host:
            def publish(self, name, request):
                self.name, self.request = name, request

            def receive(self, name, limit):
                ids = [4, 1, 0, 3, 2]
                return {"selection": ids, "summaries": {str(i): f"Choice {i}" for i in ids},
                        "translations": {}}

        for expand, count in ((False, 7), (True, 8)):
            host = Host()
            result = self.pipeline(assist=host, selector=lambda _: self.fail("extra call"),
                                   muse_once=True, all_candidates=expand)
            self.assertEqual(host.name, "decision")
            candidates = host.request["candidates"]
            self.assertEqual(len(candidates), count)
            self.assertEqual(result["regional"]["eligible_total"], 8)
            self.assertEqual(result["restaurants"][0]["name"], candidates[4]["name"])
            self.assertEqual(result["restaurants"][0]["review_summary"], "Choice 4")
            self.assertNotIn("text_round_trip", result["timings_s"])

    def test_one_reply_only_translates_selected_sources(self):
        from tabetai.application.host.card_assist import combined_choice, text_request, visible_items
        from tabetai.localization.translate import collect_pending
        intent = FoodIntent("sushi", *food_catalog()[:2], {})
        args = Namespace(area="Ueno", genre="sushi", budget=None, meal=None, date=None, time=None, people=2)
        items = [(venue(i, "Sushi"), {}, {"name": name}) for i, name in enumerate(
            ["試作献立甲", "試作献立乙", "試作献立丙"])]
        class Host:
            def publish(self, name, request):
                self.batch = request

            def receive(self, name, limit):
                keys = {source: k for k, (_, source) in self.batch["translations"].items()}
                return {"selection": [2, 0], "summaries": {},
                        "translations": {keys["試作献立甲"]: "first"}, "keep": [keys["試作献立丙"]]}
        chosen, remap = combined_choice(items, 2, intent, Host(), args, "zh-TW")
        pending, _ = collect_pending(visible_items(chosen,scoped=True), "zh-TW")
        result = remap(text_request(chosen, pending, "zh-TW"))
        # The built-in table names Sushi, so nobody is asked to translate it.
        self.assertEqual(result["translations"], {"1": "Example 2", "2": "試作献立丙", "3": "Example 0", "4": "first"})

    def test_two_choices_that_are_one_place(self):
        """The map finds the twin at once or only after the choice. Neither ends the search or moves a summary."""
        from tabetai.application.host.card_assist import combined_choice, text_request
        intent = FoodIntent("sushi", *food_catalog()[:2], {})
        args = Namespace(area="Ueno", genre="sushi", budget=None, meal=None, date=None, time=None, people=2)
        info = {"reviews_recent": [{"rating": 5, "excerpt": "Good"}]}
        items = [({**venue(i, "Sushi"), "provider": "google_maps" if i == 1 else "yelp"}, dict(info), {}) for i in range(4)]
        urls = [item[0]["url"] for item in items]

        class Host:
            def publish(self, name, request):
                self.offered = [candidate["name"] for candidate in request["candidates"]]

            def receive(self, name, limit):
                return {"selection": [0, 1, 2], "summaries": {str(i): f"About {self.offered[i]}" for i in range(3)}, "translations": {}}

        def google(places):
            return Namespace(of=lambda url: {"place_id": places.get(url)}, start=lambda *a: None, start_union=lambda *a, **k: None)

        host = Host()
        combined_choice(items, 3, intent, host, args, "zh-TW", google=google({urls[1]: "p", urls[2]: "p"}))
        self.assertEqual(host.offered, ["Example 0", "Example 2", "Example 3"])
        chosen, remap = combined_choice(items, 3, intent, host, args, "zh-TW", google=google({}))
        shown = [chosen[0], chosen[2]]  # merged after the choice
        result = remap(text_request(shown, [], "zh-TW"), [item[0]["url"] for item in shown])
        self.assertEqual(result["summaries"], {"1": "About Example 0", "2": "About Example 2"})


class OpenSearchTest(TestCase):
    """No cuisine named: a saved diet, a wish or all-you-can-eat must not end the search."""

    def test_a_condition_keeps_the_open_search(self):
        catalog = Namespace(area_scope=lambda area: "fukuoka", enrich_shortlist=print, menus=print,
                            search=lambda query: {"results": [], "has_next": False})
        for given in ({}, {"avoid": "beef"}, {"allergy": "羊肉"}, {"prefer": "quiet"}, {"prefer_vegetarian": True},
                      {"no_raw": True}, {"ayce": "only"}, {"ayce": "exclude"}):
            args = Namespace(**{**dict(allergy=None, avoid=None, no_raw=False, prefer=None, prefer_vegetarian=False, ayce=None,
                                       next_batch=True, muse_once=True, regional_alternatives=True, limit=5, meal=None,
                                       time=None, budget=None), **given})
            with patch("tabetai.application.search.regional.discover_pages", return_value=([], [])):
                intent = discover_with_region(catalog, SearchQuery(area="福岡"), plan_recommendation(args, catalog),
                                              list, list, args, args.ayce or "any")[2]
            self.assertIsNotNone(intent, given)

    def test_all_you_can_eat_has_to_be_seen_on_the_page(self):
        def ask(mode, method, *values):
            return getattr(_Enrichment, method)(Namespace(candidates=Namespace(ayce_mode=mode)), *values)
        buffet, plain = {"courses": [{"name": "焼肉食べ放題 90分"}]}, {"courses": [{"name": "飲み放題付き宴会"}]}
        shop, failed = {"name": "焼肉 甲"}, {"_enrich_failed": True}
        self.assertEqual([ask("only", "_ayce_fits", shop, info) for info in (buffet, plain, failed)], [True, False, False])
        self.assertEqual([ask("exclude", "_ayce_fits", shop, info) for info in (buffet, plain, failed)], [False, True, False])
        self.assertTrue(ask("any", "_ayce_fits", shop, failed))
        listed, named = {**shop, "_ayce_candidate": True}, {"name": "火鍋吃到飽 乙"}
        self.assertEqual([ask("only", "_ayce_likely", row) for row in (shop, listed, named)], [False, True, True])
        self.assertEqual([ask("exclude", "_ayce_likely", row) for row in (shop, named)], [True, False])

    def test_what_guests_wrote_counts_when_the_page_is_silent(self):
        def fits(mode, row, *said):
            info = {"reviews_recent": [{"excerpt": text} for text in said]}
            return _Enrichment._ayce_fits(Namespace(candidates=Namespace(ayce_mode=mode)), row, info)
        listed, other = {"name": "辛殿", "_ayce_candidate": True}, {"name": "辛殿"}
        self.assertTrue(fits("only", listed, "麻辣火鍋吃到飽，很划算"))
        self.assertFalse(fits("only", other, "麻辣火鍋吃到飽，很划算"))
        self.assertTrue(fits("only", other, "麻辣火鍋吃到飽", "삼겹살 무한리필"))
        self.assertFalse(fits("only", listed, "青菜吃到飽很讚", "공기밥 무한리필"))
        self.assertFalse(fits("exclude", other, "麻辣火鍋吃到飽", "吃到飽 599 元"))
        self.assertTrue(fits("exclude", other, "湯頭很好"))


class EveryCountryTest(TestCase):
    def test_the_first_platform_of_every_country_lets_the_host_choose(self):
        for market in (*MARKET_DIRECTORY, "JP"):
            name = route(market, "discover").direct[0]
            catalog = registry.resolve(name).catalog()
            self.assertTrue(_scope(catalog, "somewhere") or getattr(catalog, "area_scope", None), (market, name))
            for needed in ("enrich_shortlist", "menus"):
                self.assertTrue(callable(getattr(catalog, needed, None)), (market, name, needed))

    def test_a_dish_without_a_wider_kind_puts_its_own_list_before_the_rest_of_the_area(self):
        features, aliases, _ = food_catalog()
        intent = FoodIntent("dwaeji_gukbap", features, aliases, {})
        self.assertLess(intent.nearness({"name": "안목", "area_genre": "釜山 / 汤饭", "genre_listed": True}),
                        intent.nearness({"name": "B", "area_genre": "釜山 / 咖啡厅"}))
