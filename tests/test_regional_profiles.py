"""Culinary examples and restaurant observations have separate trust boundaries."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.food.world import describe, suggestions
from tabetai.domain.food_policy import constraint
from tabetai.domain.market_food import BUNDLED, base_drink_evidence, listing_matcher, menu_evidence
from tabetai.domain.regional_profiles import concerns
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import kakao
from tabetai.providers.transport.errors import status_error


class ProfileTest(unittest.TestCase):
    def test_every_market_pick_has_an_independent_example(self):
        for market in BUNDLED.markets:
            for key in BUNDLED.markets[market]["picks"]:
                self.assertIn("recipe", describe(BUNDLED, key, market, "zh-TW"), (market, key))
                row = describe(BUNDLED, key, market, "zh-TW")["recipe"]
                self.assertIn(row["market"], BUNDLED.markets)
                self.assertEqual(row["dietary_status"], "unverified")
                for field in ("ingredients", "method", "flavor", "check"):
                    self.assertTrue(row[field], (key, field))
                row["check"].clear()
                self.assertTrue(concerns(key))

    def test_an_allergy_keeps_the_dish_out_in_every_country(self):
        for market, rule, dish in (("SG", "shellfish", "chilli_crab"), ("SG", "peanut", "satay"),
                                   ("SG", "shellfish", "satay"), ("TH", "shrimp", "pad_thai"),
                                   ("TH", "fish", "som_tam"), ("HK", "no_pork", "char_siu"), ("FR", "milk", "croissant"),
                                   ("JP", "buckwheat", "soba"), ("AU", "crab", "seafood_platter"), ("CN", "wheat", "dumplings"),
                                   ("GB", "vegetarian", "haggis"), ("IT", "egg", "carbonara"), ("ES", "shrimp", "paella")):
            keys = [row["id"] for row in suggestions(
                BUNDLED, {"market": market}, "zh-TW", rules=[{"hard": True, "key": rule}])["directions"]]
            self.assertNotIn(dish, keys, (market, rule))

    def test_a_dish_without_a_profile_is_not_offered_to_someone_with_a_limit(self):
        with patch("tabetai.application.food.world.profile", return_value={}):
            self.assertTrue(suggestions(BUNDLED, {"market": "TH"}, "zh-TW")["directions"])
            self.assertEqual(suggestions(BUNDLED, {"market": "TH"}, "zh-TW", rules=[{"hard": True, "key": "egg"}])["directions"], [])

    def test_ingredient_query_uses_unique_canonical_labels_only(self):
        from tabetai.storage.food_catalog import exact_label
        self.assertEqual(exact_label("beef", "ingredient", "zh-TW"), "牛肉")
        self.assertIsNone(exact_label("milk", "ingredient", "zh-TW"))  # milk alias is broader dairy
        self.assertIsNone(exact_label("steak", "ingredient", "zh-TW"))
        with patch("tabetai.storage.food_repository.FoodRepository.resolve_identity", return_value=[{"id": "ingredient:beef"}, {"id": "dish_family:other"}]):
            self.assertIsNone(exact_label("beef", "ingredient", "zh-TW"))
        for market in ("US", "TW", "KR"):
            baseline = suggestions(BUNDLED, {"market": market}, "en", topic="ingredients:牛肉")
            self.assertTrue(baseline["directions"], market)
            localized = suggestions(BUNDLED, {"market": market}, "en", topic="ingredients:beef")
            self.assertEqual(localized, baseline)
            self.assertTrue(localized["requires_menu_check"])
            for row in localized["directions"]:
                self.assertEqual(row["recipe"]["scope"], "typical_example")
                self.assertEqual(row["recipe"]["dietary_status"], "unverified")
                self.assertTrue(any("牛肉" in text for text in row["recipe"]["ingredients"]))
        # A precaution on a recipe is not an ingredient, and an ambiguous
        # name does not silently expand into a category.
        self.assertFalse(suggestions(BUNDLED, {"market": "US"}, "en", topic="ingredients:milk")["directions"])

    def test_topics_and_precautions(self):
        for market, topic, expected, rule in (
            ("TW", "食材：花生", "gua_bao", "peanut"),
            ("TW", "三杯雞", "three_cup_chicken", "no_alcohol"),
            ("US", "風味：煙香", "bbq_brisket", "vegetarian"),
            ("US", "milkshake", "milkshake", "vegan"),
            ("KR", "製法：醃漬", "ganjang_gejang", "crustacean"),
            ("KR", "甜米露", "sikhye", "gluten"),
            ("KR", "醬油蟹", "ganjang_gejang", "no_raw"),
        ):
            def guide(rules):
                return suggestions(BUNDLED, {"market": market}, "zh-TW", topic=topic, rules=rules)
            self.assertIn(expected, [d["id"] for d in guide([])["directions"]])
            restricted = guide([{"hard": True, "key": rule}])
            self.assertTrue(restricted["requires_menu_check"])
            self.assertNotIn(expected, [d["id"] for d in restricted["directions"]])
        self.assertFalse(guide([{"hard": True, "key": "seafood"}])["directions"])


class LimitTest(unittest.TestCase):
    def ask(self, kind, food, market, **event):
        rules = [constraint(kind, food, source="memory")] if kind else []
        return suggestions(BUNDLED, {"market": market}, "zh-TW", rules=rules, **event)

    def test_a_diet_counts_in_the_words_of_the_person(self):
        for words, key in (("素食 吃素 蛋奶素 채식 Vegetarian", "vegetarian"), ("全素 純素 vegan", "vegan"), ("清真 할랄", "halal"),
                           ("不吃豬肉 不吃豬 no-pork", "no_pork"), ("不吃牛 不吃牛肉", "beef"), ("不喝酒", "no_alcohol"),
                           ("不吃生食", "no_raw"), ("不吃羊肉", "lamb"), ("不吃海鮮", "seafood")):
            for word in words.split():
                rule = constraint("religious_ethical", word, source="memory")
                self.assertEqual(rule["key"], key, word)
                self.assertTrue(rule["hard"] and rule["words"], word)  # A menu check looks for these words.
        self.assertEqual(constraint("religious_ethical", "耆那教", source="memory")["key"], "耆那教")

    def test_a_vegetarian_gets_no_meat_or_fish_anywhere(self):
        for market in BUNDLED.markets:
            for row in self.ask("religious_ethical", "素食", market)["directions"]:
                self.assertFalse(concerns(row["id"]) & {"meat", "seafood"}, (market, row["id"]))

    def test_one_food_rules_out_its_kind(self):
        for food, kind in (("羊肉", "lamb"), ("龍蝦", "crustacean"), ("生蠔", "shellfish"), ("花枝", "shellfish"), ("鮭魚", "fish"),
                           ("起司", "milk"), ("核桃", "nuts"), ("大蒜", "alliums"), ("海鮮", "seafood")):
            for market in BUNDLED.markets:
                result = self.ask("allergy", food, market)
                self.assertNotIn("not_filtered", result)
                self.assertTrue(result["requires_menu_check"])
                for row in result["directions"]:
                    self.assertNotIn(kind, concerns(row["id"]), (market, food, row["id"]))

    def test_a_dislike_drops_what_names_it_and_says_what_was_not_checked(self):
        cheese = self.ask("dislike", "起司", "US")
        self.assertEqual((cheese["not_filtered"], cheese["requires_menu_check"]), (["起司"], True))
        self.assertTrue(cheese["directions"])
        self.assertFalse(any("起司" in " ".join(row["recipe"]["ingredients"]) for row in cheese["directions"]))
        self.assertEqual(self.ask("allergy", "奇異果", "TW")["not_filtered"], ["奇異果"])
        self.assertNotIn("not_filtered", self.ask("dislike", "牛肉", "TW"))
        seafood = self.ask("dislike", "海鮮", "KR")
        self.assertFalse(any("seafood" in concerns(row["id"]) for row in seafood["directions"]))

    def test_a_firm_wish_to_avoid_a_food_looks_at_what_a_dish_may_contain(self):
        event = {"target": "food:花生", "direction": "avoid", "hard": True, "strength": "strong"}
        found = suggestions(BUNDLED, {"market": "SG"}, "zh-TW", events=[event])["directions"]
        self.assertTrue(found)
        self.assertFalse(any("peanut" in concerns(row["id"]) for row in found))


class EvidenceTest(unittest.TestCase):
    def test_channels_and_review_exclusions(self):
        match = listing_matcher("떡볶이", "KR")
        for channel, basis in (("menus", "menu"), ("yogiyo_menus", "delivery_item"),
                               ("yogiyo_pickup_menus", "pickup_item")):
            panel = {"menu": {channel: {"items": [{"name": "떡볶이"}]}}}
            info = kakao.parse_menus(panel)
            self.assertEqual(menu_evidence(match, info)["basis"], basis)
            self.assertIsNone(menu_evidence(match, dict(info, menu_hints_only=True)))
            self.assertIsNone(menu_evidence(match, dict(info, menu_source="popular_dishes")))
        self.assertIsNone(menu_evidence(match, {"menu": [{"name": "떡볶이", "source": "review"}]}))

    def test_shortlist_is_bounded_and_refusals_stop_reads(self):
        query = SearchQuery(market="KR", keyword="아이스 아메리카노")
        rows = [{"id": str(i), "name": "Cafe", "url": "https://example.org"} for i in range(5)]
        panel = {"menu": {"menus": {"items": [{"name": "아이스아메리카노"}]}}}
        with patch.object(kakao.client, "panel", return_value=panel) as read:
            kakao.KakaoCatalog().verify_search_menu(query, rows)
            self.assertEqual(read.call_count, 5)  # Listings of cafes seldom name a drink.
            self.assertEqual(rows[0]["food_match"]["provider"], "kakao")
        rows = [{"id": str(i), "name": "Diner", "url": "https://example.org"} for i in range(5)]
        with patch.object(kakao.client, "panel", return_value=panel) as read:
            kakao.KakaoCatalog().verify_search_menu(SearchQuery(market="KR", keyword="떡볶이"), rows)
            self.assertEqual(read.call_count, 3)
            self.assertNotIn("food_match", rows[3])
        with patch.object(kakao.client, "panel", side_effect=status_error("", 429, "limited")) as read:
            with self.assertRaises(OSError):
                kakao.KakaoCatalog().verify_search_menu(query, rows[3:])
            read.assert_called_once()

    def test_kakao_drinks_are_branch_and_temperature_specific(self):
        from datetime import date
        from tabetai.providers.menu_evidence import kakao_drink
        row = {"id": "10117321", "name": "가무", "address": "서울 중구 명동4길 16 2-4층"}
        day = date(2026, 12, 30)
        self.assertEqual(kakao_drink(row, "iced_latte", day)["item"], "아이스 카페라떼")
        self.assertIsNone(kakao_drink(row, "iced_americano", day))
        self.assertIsNone(kakao_drink({**row, "address": "서울"}, "iced_latte", day))
        self.assertIsNone(kakao_drink(row, "iced_latte", date(2027, 4, 1)))

    def test_grilled_steak_requires_the_right_preparation(self):
        match = listing_matcher("steak", "US")
        for name in ("Prime Steak Tartare", "Steak Fries", "Steak Sandwich", "Steak Salad"):
            self.assertIsNone(menu_evidence(match, {"menu": [{"name": name}]}))
        for name in ("Steak-frites", "Rib Steak", "12 oz. Hanger Steak"):
            self.assertTrue(match({"name": name}))

    def test_coffee_drinks_keep_their_own_identity(self):
        def hit(asked, title):
            return listing_matcher(asked, "KR")({"name": title})
        for asked, title in (("冰拿鐵", "카페라떼(ICE)"), ("아아", "아메리카노 (아이스)"),
                             ("香草拿鐵", "바닐라라떼"), ("維也納咖啡", "아인슈페너"),
                             ("아이스 아메리카노", "아이스 카페 아메리카노")):
            self.assertTrue(hit(asked, title), (asked, title))
        for asked, title in (("아이스 아메리카노", "아메리카노 (HOT)"), ("冰拿鐵", "카페라떼"), ("冰拿鐵", "Pumpkin Spice Latte"),
                             ("冰拿鐵", "아이스 아메리카노"), ("아아", "아아 카페"),
                             ("바닐라 라떼", "카페라떼")):
            self.assertFalse(hit(asked, title), (asked, title))

    def test_naver_menus_in_simplified_chinese_match(self):
        for asked, title in (("바닐라 라떼", "香草拿铁"), ("아인슈페너", "维也纳奶油咖啡"),
                             ("아이스 카페라떼", "冰拿铁"), ("카페라떼", "拿铁"), ("醬油蟹", "酱油蟹"),
                             ("春川辣炒雞", "春川辣炒鸡")):
            self.assertTrue(listing_matcher(asked, "KR")({"name": title}), (asked, title))
        for asked, title in (("카페라떼", "抹茶拿铁"), ("카페라떼", "抹茶拿鐵"), ("冰拿鐵", "녹차 라떼 (ICE)"),
                             ("冰拿鐵", "抹茶拿铁（冰）"), ("冰拿鐵", "拿铁")):
            self.assertFalse(listing_matcher(asked, "KR")({"name": title}), (asked, title))

    def test_a_plain_drink_never_confirms_the_iced_one(self):
        for asked, titles in (("아이스 아메리카노", ("아메리카노", "美式咖啡", "아메리카노 (싱글)")),
                              ("冰拿鐵", ("카페라떼", "拿铁", "Caffe Latte"))):
            for title in titles:
                info = {"menu": [{"name": title}]}
                self.assertIsNone(menu_evidence(listing_matcher(asked, "KR"), info), title)
                self.assertEqual(base_drink_evidence(asked, "KR", info),
                                 {"basis": "base_item", "item": title, "unstated": "iced"})
        for asked, title in (("아이스 아메리카노", "아메리카노 HOT"), ("아이스 아메리카노", "美式咖啡 热"),
                             ("아이스 아메리카노", "아메리카노 (따뜻한)"), ("아이스 아메리카노", "화이트아메리카노"),
                             ("아이스 아메리카노", "카페라떼"), ("冰拿鐵", "抹茶拿铁"), ("冰拿鐵", "바닐라 라떼"),
                             ("아메리카노", "아메리카노"), ("떡볶이", "아메리카노")):
            self.assertIsNone(base_drink_evidence(asked, "KR", {"menu": [{"name": title}]}), (asked, title))
        for extra in ({"menu_hints_only": True}, {"menu_source": "popular_dishes"}):
            self.assertIsNone(base_drink_evidence("冰拿鐵", "KR", {"menu": [{"name": "拿铁"}], **extra}))

    def test_naver_checks_five_cafes_in_one_request(self):
        import json
        from tabetai.providers.adapters import naver
        titles = [["파이"], ["아메리카노"], ["아메리카노 HOT"], ["아메리카노", "아메리카노 ICE"], []]
        rows = [{"id": str(i), "name": f"Cafe {i}", "url": "https://example.org"} for i in range(6)]
        sent = []

        def block(ident):
            return {"data": {"business": {"base": {"id": ident}, "placeMenus": {
                "items": [{"name": name} for name in titles[int(ident)]]}}}}

        def opener(request, _timeout):
            asked = json.loads(request.data)
            sent.append([part["variables"]["id"] for part in asked])
            return json.dumps([block(ident) for ident in sent[-1]]).encode()

        naver.NaverCatalog(opener=opener).verify_search_menu(
            SearchQuery(market="KR", keyword="아이스 아메리카노"), rows)
        self.assertEqual(sent, [["0", "1", "2", "3", "4"]])
        self.assertEqual([row["id"] for row in rows], ["3", "1", "0", "2", "4", "5"])
        self.assertEqual([(row.get("food_match") or {}).get("basis") for row in rows[:3]], ["menu", "base_item", None])

    def test_one_unreadable_naver_page_does_not_hide_the_others(self):
        import json
        from tabetai.providers.adapters import naver
        rows = [{"id": str(i), "name": "Cafe", "url": "https://example.org"} for i in range(2)]

        def opener(request, _timeout):
            return json.dumps([
                {"errors": [{}]} if part["variables"]["id"] == "0" else
                {"data": {"business": {"base": {"id": "1"}, "placeMenus": {"items": [{"name": "떡볶이 세트"}]}}}}
                for part in json.loads(request.data)]).encode()

        naver.NaverCatalog(opener=opener).verify_search_menu(SearchQuery(market="KR", keyword="떡볶이"), rows)
        self.assertEqual(rows[0]["food_match"]["item"], "떡볶이 세트")

    def test_a_naver_refusal_is_not_retried_place_by_place(self):
        from tabetai.providers.adapters import naver
        sent = []

        def opener(_request, _timeout):
            sent.append(1)
            raise status_error("", 429, "limited")

        rows = [{"id": str(i), "name": "Cafe", "url": "https://example.org"} for i in range(5)]
        with self.assertRaises(OSError):
            naver.NaverCatalog(opener=opener).verify_search_menu(SearchQuery(market="KR", keyword="떡볶이"), rows)
        self.assertEqual(len(sent), 1)

    def test_named_search_hits_still_receive_exact_menu_title(self):
        from tabetai.providers.adapters import naver
        rows = [{"id": str(i), "name": "삼계탕", "url": "https://example.org"} for i in range(5)]
        data = {str(i): {"base": {"id": str(i)}, "placeMenus": {"items": [{"name": "삼계탕"}]}}
                for i in range(5)}
        with patch.object(naver.client, "restaurants", return_value=data) as read:
            naver.NaverCatalog().verify_search_menu(SearchQuery(market="KR", keyword="삼계탕"), rows)
        self.assertEqual(read.call_args.args[0], ["0", "1", "2"])
        self.assertEqual([r["food_match"]["item"] for r in rows[:3]], ["삼계탕"]*3)
        self.assertNotIn("food_match", rows[3])

    def test_naver_detail_carries_the_menu_into_ranking(self):
        from tabetai.providers.adapters import naver
        data = {"base": {"id": "1", "name": "Cafe"}, "placeMenus": {"items": [{"name": "维也纳奶油咖啡"}]}}
        evidence = menu_evidence(listing_matcher("아인슈페너", "KR"), naver._detail_row(data))
        self.assertEqual((evidence or {}).get("item"), "维也纳奶油咖啡")

    def test_ifoodie_delivery_menu_needs_the_same_branch(self):
        from datetime import timedelta
        from tabetai.providers import menu_evidence as source
        for ident, (food, name, address, title, url) in source._IFOODIE.items():
            row = {"id": ident, "name": name, "address": "臺北市" + address}
            evidence = source.taiwan_delivery(row, food, source._OBSERVED)
            self.assertEqual((evidence["basis"], evidence["item"], evidence["source"]), ("delivery_item", title, url))
            for other, key, day in ((dict(row, address="臺北市中正區"), food, 0), (dict(row, id="x"), food, 0),
                                    (dict(row, name="Other"), food, 0), (row, "sushi", 0), (row, food, 91)):
                self.assertIsNone(source.taiwan_delivery(other, key, source._OBSERVED + timedelta(days=day)))

    def test_naver_source_must_be_the_same_place(self):
        from tabetai.providers.adapters import naver
        query = SearchQuery(market="KR", keyword="아이스 아메리카노")
        rows = [{"id": "123", "name": "Cafe", "url": "https://example.org"}]
        data = {"base": {"id": "321"}, "placeMenus": {"items": [{"name": "아이스 아메리카노"}]}}
        with patch.object(naver.client, "restaurants", side_effect=lambda *_a, **_k: {"123": data}):
            naver.NaverCatalog().verify_search_menu(query, rows)
            self.assertNotIn("food_match", rows[0])
            data["base"]["id"] = "123"
            naver.NaverCatalog().verify_search_menu(query, rows)
            self.assertEqual(rows[0]["food_match"]["provider"], "naver")
