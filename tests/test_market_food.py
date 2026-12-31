"""Destination-aware cuisine resolution and text searches without live requests."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.commands.arguments import parse_args
from tabetai.application.search.dish import settle
from tabetai.domain.market_food import market_genre, search_word
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.google_maps import GoogleMapsCatalog
from tabetai.providers.adapters.opentable import _food_word
from tabetai.providers.clients.naver import search_text


class MarketFoodTest(unittest.TestCase):
    def test_a_cuisine_named_in_chinese_is_searched_in_english_abroad(self):
        from tabetai.domain.market_food import market_genre
        for word, genre in (("德國菜", "german"), ("葡國菜", "portuguese"), ("印尼菜", "indonesian"), ("포르투갈 요리", "portuguese")):
            self.assertEqual(market_genre(word, "DE"), genre, word)
        # In Macau or Taiwan the Chinese words are what shops are listed under.
        self.assertEqual([market_genre("葡國菜", market) for market in ("MO", "TW")], ["葡國菜", "葡國菜"])

    def test_a_map_is_asked_for_restaurants_of_a_country(self):
        from unittest.mock import patch
        from tabetai.domain.market_food import place_words
        self.assertEqual([place_words(w) for w in ("swiss", "Korean", "hot pot", "한식", None)],
                         ["swiss restaurant", "Korean restaurant", "hot pot", "한식", None])
        catalog, asked = GoogleMapsCatalog(), []
        place = {"place_id": "sample", "name": "Zurich", "lat": 47.37, "lng": 8.54}
        with patch.object(catalog, "_find", side_effect=lambda words, *_, **__: asked.append(words) or ([place] if words == "Zurich" else [])):
            catalog.search(SearchQuery(area="Zurich", market="CH", genre="swiss"))
        self.assertIn("swiss restaurant", asked)
        self.assertNotIn("swiss", asked)

    def test_destination_before_aliases(self):
        for command in ("search", "recommend", "prewarm"):
            for area, word, expected in (
                ("東京", "火鍋", "nabe"), ("台北", "火鍋", "hot_pot"),
                ("台北", "日式火鍋", "nabe"), ("台北", "燒肉", "燒肉"),
                ("首爾", "燒肉", "korean_bbq"), ("首爾", "日式燒肉", "yakiniku"),
                ("New York", "韓式烤肉", "korean_bbq"),
            ):
                with self.subTest(command=command, area=area, word=word):
                    args = parse_args([command, "--area", area, "--genre", word])
                    self.assertEqual(args.genre, expected)

    def test_local_terms(self):
        for market, word, expected in (
            ("TW", "beef noodle soup", "牛肉麵"), ("KR", "蔘雞湯", "삼계탕"),
            ("KR", "日式燒肉", "야키니쿠"), ("US", "美式燒烤", "American BBQ"),
            ("FR", "  HOT   POT ", "hot pot"), ("TW", "店家_招牌", "店家_招牌"),
        ):
            self.assertEqual(search_word(market_genre(word, market), market), expected)
        self.assertEqual(settle(None, "招牌小菜", market="TW"), (None, ("招牌小菜",)))
        self.assertEqual(settle("korean", "招牌小菜", market="KR"), ("korean", ("招牌小菜",)))
        self.assertEqual(search_text("서울", search_word("korean_bbq", "KR")), "서울 고기구이")
        self.assertEqual(_food_word(SearchQuery(market="US", genre="hot_pot")), "hot pot")

    def test_maps_local_query_and_english_evidence(self):
        calls = []

        def find(text, *args, **kwargs):
            calls.append(text)
            if not args:
                return [dict(lat=25, lng=121)]
            return [dict(place_id=str(i), name="Example", url="", rating=4, reviews=1,
                         address="", telephone="", lat=25, lng=121, kinds=kinds)
                    for i, kinds in enumerate((["Chinese restaurant", "Hot pot restaurant"], ["Cafe"]))]

        rows = GoogleMapsCatalog(find=find).search(SearchQuery(area="台北", market="TW", genre="hot_pot"))
        self.assertEqual(calls, ["台北", "火鍋", "火鍋"])
        self.assertTrue(rows[0]["word_listed"])
        self.assertNotIn("word_listed", rows[1])


class SupplementalFoodTest(unittest.TestCase):
    @staticmethod
    def place(key, *labels, lat=43.65, rating=4):
        return dict(place_id=key, name="Example " + key, url="", rating=rating, reviews=140,
                    address="", telephone="", lat=lat, lng=-79.4, kinds=list(labels))

    def catalog(self, initial, extra):
        self.calls = []

        def find(text, *args, **kwargs):
            self.calls.append(text)
            if not args:
                return [dict(lat=43.65, lng=-79.4)]
            if len(self.calls) == 2:
                return initial
            if isinstance(extra, Exception):
                raise extra
            return extra
        return GoogleMapsCatalog(find=find)

    def test_late_category_keeps_primary_and_needs_no_extra_call(self):
        rows = [self.place("1", "Cafe", "Bakery", "Lunch", "Brunch restaurant")]
        catalog = self.catalog(rows, [])
        found = catalog.search(SearchQuery(area="Sydney", market="AU", keyword="brunch", limit=1))
        self.assertEqual(found[0]["cuisine"], "Cafe, Bakery, Brunch")
        self.assertEqual(self.calls, ["Sydney", "brunch"])

    def test_only_distinct_nearby_rated_food_matches_join(self):
        main = self.place("a", "Burger", rating=5)
        extra = [main, self.place("b", "Poutine"), self.place("b", "Poutine"),
                 self.place("c", "Poutine", lat=45), self.place("d", "Pizza"),
                 self.place("e", "Poutine", rating=2)]
        found = self.catalog([main], extra).search(SearchQuery(
            area="Toronto", market="CA", keyword="poutine", min_rating=3))
        self.assertEqual(self.calls, ["Toronto", "poutine", "poutine shop"])
        self.assertEqual([r["id"] for r in found], ["b", "a"])
        ordered = self.catalog([main], extra).search(SearchQuery(
            area="Toronto", market="CA", keyword="poutine", min_rating=3, sort="rating"))
        self.assertEqual([r["id"] for r in ordered], ["a", "b"])

    def test_timeout_keeps_primary_and_refusal_stops(self):
        from urllib.error import HTTPError
        query = SearchQuery(area="Barcelona", market="ES", keyword="tapas")
        main = [self.place("a", "Restaurant")]
        self.assertEqual(len(self.catalog(main, TimeoutError()).search(query)), 1)
        with self.assertRaises(HTTPError):
            self.catalog(main, HTTPError("", 429, "limited", {}, None)).search(query)

    def test_menu_evidence_needs_a_loaded_item_title(self):
        from tabetai.domain.market_food import listing_matcher, menu_match
        matches = listing_matcher("poutine", "CA")
        self.assertEqual(menu_match(matches, {"menu": [{"name_original": "Classic Poutine"}]}), "Classic Poutine")
        self.assertIsNone(menu_match(matches, {"menu": [{"summary": "poutine"}], "reviews_recent": ["poutine"]}))
        self.assertIsNone(menu_match(matches, {"_menu_failed": True, "menu": [{"name": "Poutine"}]}))
