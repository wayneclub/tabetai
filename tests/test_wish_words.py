"""Words that name a wish, a dish abroad or a broad cuisine reach the search that understands them."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.commands.arguments import parse_args
from tabetai.domain.ranking import _genre_class
from tabetai.domain.signals.preferences import _pref_list
from tabetai.providers.adapters import tripadvisor
from tabetai.providers.clients import tripadvisor as client
from tabetai.ports.catalog import SearchQuery


def asked(area, *words):
    args = parse_args(["recommend", "--area", area, *words])
    return args.genre, args.keyword, _pref_list(args)


class WishWordTest(unittest.TestCase):
    def test_a_wish_given_as_a_keyword_is_a_condition(self):
        self.assertEqual(asked("銀座", "--genre", "izakaya", "--keyword", "個室"), ("izakaya", None, ["private_room"]))
        self.assertEqual(asked("銀座", "--keyword", "夜景 個室", "--prefer", "quiet"), (None, None, ["quiet", "view", "private_room"]))
        self.assertEqual(asked("札幌", "--keyword", "個室 味噌ラーメン"), ("ramen", None, ["private_room"]))

    def test_words_that_name_nothing_known_stay(self):
        self.assertEqual(asked("銀座", "--keyword", "テラス 個室"), (None, "テラス", ["private_room"]))
        self.assertEqual(asked("銀座", "--keyword", "一蘭"), (None, "一蘭", []))

    def test_a_dish_abroad_is_searched_as_one(self):
        self.assertEqual(asked("首爾", "--keyword", "參雞湯"), ("samgyetang", None, []))
        self.assertEqual(asked("台北", "--keyword", "牛肉麵"), ("beef_noodle_soup", None, []))
        self.assertEqual(asked("首爾", "--keyword", "約會"), (None, "約會", []))
        self.assertEqual(asked("台北", "--keyword", "鼎泰豐"), (None, "鼎泰豐", []))


class IzakayaTest(unittest.TestCase):
    def test_a_chinese_restaurant_that_is_also_filed_as_izakaya_is_none(self):
        fits = lambda labels: _genre_class({"name": "店", "area_genre": f"銀座 100m / {labels}"}, "izakaya")["strict_ok"]
        for labels in ("中餐, 四川料理, 居酒屋 (酒館)", "中餐, 飲茶・點心, 居酒屋 (酒館)", "義大利料理, 居酒屋 (酒館)"):
            self.assertFalse(fits(labels), labels)
        for labels in ("居酒屋 (酒館), 海鮮", "日本酒酒吧, 居酒屋 (酒館)", "餐吧, 居酒屋 (酒館)", "鄉土料理, 居酒屋 (酒館)"):
            self.assertTrue(fits(labels), labels)


FACETS = {"cuisines": {"items": [{"id": n, "tag": {"localizedName": name}}
                                 for n, name in enumerate(("Barbecue", "Thai", "American", "Steakhouse", "Bar", "Korean"), 1)]}}


class DishOnTripadvisorTest(unittest.TestCase):
    def test_a_dish_is_not_its_whole_cuisine(self):
        found = {name: client.match_cuisine(FACETS, name) for name in ("pad thai", "American fried chicken", "Thai", "steak", "bar")}
        self.assertEqual(found, {"pad thai": None, "American fried chicken": None, "Thai": "2", "steak": "4", "bar": "5"})
        self.assertEqual(client.match_cuisine(FACETS, "pad thai", broader=True), "2")

    def search(self, hits):
        listed = []

        def places(geo, **more):
            listed.append(more.get("cuisine_id"))
            return {"facets": FACETS, "restaurants": []}

        rows = [{"locationId": i, "details": {"localizedName": f"Pad Thai {i}", "defaultUrl": f"/Restaurant_Review-g1-d{i}-Reviews-Pad_Thai.html"}}
                for i in range(1, hits + 1)]
        with patch.object(tripadvisor, "_hydrate_rows", lambda *a, **k: None), patch.object(client, "resolve_geo", lambda *a, **k: (1, None)), patch.object(client, "list_restaurants", places), \
                patch.object(client, "search_eateries", lambda *a, **k: rows):
            found = tripadvisor.create_catalog().search(SearchQuery(area="Bangkok", market="TH", genre="pad_thai", limit=10))
        return len(found), listed

    def test_places_named_after_the_dish_come_first(self):
        self.assertEqual(self.search(6), (6, [None]))

    def test_the_cuisine_fills_up_a_short_list(self):
        self.assertEqual(self.search(2), (2, [None, "2"]))


if __name__ == "__main__":
    unittest.main()
