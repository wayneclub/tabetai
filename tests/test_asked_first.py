"""What the user asked for comes first: the dish, a private room, the budget. Unknown is not a refusal."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.search.dish import found_in
from tabetai.domain.food_policy import constraint
from tabetai.domain.venue import brand
from tabetai.providers.adapters import tabelog
from tests.test_mixed_search import Search, listed


def number(row):
    return int(row["id"]) - 13000000


class DishFirstTest(Search):
    def test_places_where_the_dish_was_seen_lead(self):
        def read(row, *_, **__):
            return {"online_booking": True, "menu": [{"name": "味噌ラーメン" if number(row) in (3, 6) else "醤油ラーメン", "price_jpy": 900}]}

        found = self.search([listed(i, 3.9 - i * .01, genre="拉麵") for i in range(10)], main_read=read, limit=4,
                            genre="ramen", dish=("味噌ラーメン", "味噌拉麵"))
        self.assertEqual([r["name"] for r in found], ["本店舗3", "本店舗6", "本店舗0", "本店舗1"])

    def test_a_menu_may_leave_out_the_kind(self):
        names = ("味噌ラーメン", "味噌拉麵")
        seen = lambda item: found_in({"name": "店"}, {"menu": [{"name": item}]}, names)
        for item in ("味噌", "味噌チャーシュー", "味噌らーめん", "辛味噌ラーメン"):
            self.assertEqual(seen(item), "menu", item)
        for item in ("味噌汁", "味噌おでん", "サッポロビール"):
            self.assertIsNone(seen(item), item)
        self.assertIsNone(found_in({"name": "店"}, {"menu": [{"name": "札幌啤酒"}]}, ("札幌ラーメン", "札幌拉麵")))


class PrivateRoomTest(Search):
    def names(self, rooms, stated=lambda n: None, **more):
        """`rooms` are on the site's list of places with a private room."""
        self.asked = []
        rows = [listed(i, 3.9 - i * .01) for i in range(8)]

        def search(_, query):
            self.asked.append(query.private_room)
            return [dict(r) for r in rows + [listed(20, 3.6)] if number(r) in rooms] if query.private_room else [dict(r) for r in rows]

        def read(row, *_, **__):
            return {"online_booking": True, "private_room": stated(number(row))}

        with patch.object(tabelog.TabelogCatalog, "search", search), \
                patch.object(tabelog.TabelogCatalog, "search_page", lambda c, q: (search(c, q), False)):
            return [r["name"] for r in self.search([], main_read=read, limit=4, **more)]

    def test_places_with_a_room_lead_and_those_without_come_last(self):
        found = self.names({4, 20}, stated=lambda n: {4: "有 (可供6人使用)", 20: "有", 0: "不可"}.get(n), prefer="private_room")
        self.assertEqual(found[:2], ["本店舗4", "本店舗20"])
        self.assertNotIn("本店舗0", found)

    def test_a_lower_rating_with_both_wishes_beats_a_higher_one_with_one(self):
        rows = [{**listed(i, 3.45, 300), "budget_dinner": "JPY 8,000 - JPY 9,999"} for i in range(5)]
        both = [{**listed(i, 3.32, 90), "budget_dinner": "JPY 4,000 - JPY 4,999"} for i in range(10, 13)]
        with patch.object(tabelog.TabelogCatalog, "search", lambda _, q: [dict(r) for r in rows + both]), \
                patch.object(tabelog.TabelogCatalog, "search_page", lambda _, q: ([dict(r) for r in rows + both], False)), \
                patch.object(tabelog.TabelogCatalog, "batch_availability_status", return_value={}), \
                patch("tests.test_mixed_search.OtherSources", lambda *_, **__: None):
            found = self.search([], main_read=lambda *_, **__: {"online_booking": True, "private_room": "有"}, limit=4, budget=6000,
                                meal="dinner", date="2027-01-15", time="19:00", prefer="private_room")
        self.assertEqual({r["name"] for r in found[:3]}, {"本店舗10", "本店舗11", "本店舗12"})

    def test_nobody_asked_for_a_room(self):
        self.assertEqual(self.names({4, 20}), ["本店舗0", "本店舗1", "本店舗2", "本店舗3"])
        self.assertNotIn(True, self.asked)

    def test_the_site_is_asked_for_rooms(self):
        query = SimpleNamespace(area="銀座", private_room=True)
        self.assertEqual(tabelog._search_filters(query)[1]["ChkRoom"], "1")


class BudgetFirstTest(Search):
    def test_a_free_table_does_not_make_a_dearer_place_the_better_answer(self):
        rows = [{**listed(i, 3.9 - i * .01), "budget_dinner": f"JPY {price} - JPY {price}", "available_times": ["19:00"] if price > "6" else []}
                for i, price in enumerate(("8,000", "7,000", "5,000", "4,000", "9,000", "5,500", "7,500", "3,000"))]
        for prefer in (None, "quiet"):
            with patch("tests.test_mixed_search.OtherSources", lambda *_, **__: None), \
                    patch.object(tabelog.TabelogCatalog, "batch_availability_status", return_value={}):
                found = self.search(rows, limit=4, budget=6000, meal="dinner", date="2027-01-15", time="19:00", prefer=prefer)
            self.assertEqual({r["name"] for r in found}, {"本店舗2", "本店舗3", "本店舗5", "本店舗7"}, prefer)


class NamedBudgetTest(Search):
    def names(self, rows, **asked):
        with patch("tests.test_mixed_search.OtherSources", lambda *_, **__: None):
            return [r["name"] for r in self.search(rows, limit=3, meal="dinner", **asked)]

    def test_a_cake_shop_or_a_bar_is_not_a_cheap_dinner(self):
        shops = [listed(i, 3.9, genre=genre, budget_dinner="JPY 1,000 - JPY 1,999") for i, genre in enumerate(("洋菓子", "パン", "カフェ", "バー"))]
        meals = [listed(i, 3.6, genre="居酒屋", budget_dinner="JPY 4,000 - JPY 4,999") for i in range(5, 8)]
        self.assertEqual(set(self.names(shops + meals, budget=6000)), {"本店舗5", "本店舗6", "本店舗7"})

    def test_a_dear_area_is_also_asked_for_places_within_the_budget(self):
        asked = []
        dear = [listed(i, 3.9, 900, budget_dinner="JPY 30,000 - JPY 39,999") for i in range(20)]
        cheap = [listed(i, 3.7, budget_dinner="JPY 4,000 - JPY 4,999") for i in range(30, 33)]

        def search(_, query):
            asked.append(query.listed_within)
            return [dict(r) for r in (cheap if query.listed_within else dear)]

        with patch.object(tabelog.TabelogCatalog, "search", search), \
                patch.object(tabelog.TabelogCatalog, "search_page", lambda c, q: (search(c, q), False)):
            self.assertEqual(set(self.names([], budget=6000)), {"本店舗30", "本店舗31", "本店舗32"})
            self.assertIn(6000, asked)
            asked.clear()
            self.names([])
            self.assertEqual(set(asked), {None})
        self.assertEqual(tabelog._search_filters(SimpleNamespace(area="銀座", listed_within=4500, meal="dinner"))[1],
                         {"RdoCosTp": "2", "LstCosT": "4"})

    def test_lower_ratings_are_tried_before_dearer_places(self):
        dear = [listed(i, 3.9, 900, budget_dinner="JPY 9,000 - JPY 9,999") for i in range(12)]
        cheap = [listed(i, 3.42, 95, budget_dinner="JPY 4,000 - JPY 4,999") for i in range(20, 23)]
        self.assertEqual(set(self.names(dear + cheap, budget=6000)), {"本店舗20", "本店舗21", "本店舗22"})
        self.assertFalse(set(self.names(dear + cheap)) & {"本店舗20", "本店舗21", "本店舗22"})


class BrandTest(Search):
    def test_another_shop_is_read_in_place_of_a_second_branch(self):
        names = ("燒肉乃 富士吉", "富士吉 別館", "生粹", "大將軍", "牛藏", "翠苑")
        rows = [listed(i, 3.9 - i * .01, name=name, genre="燒肉") for i, name in enumerate(names)]
        with patch("tests.test_mixed_search.OtherSources", lambda *_, **__: None):
            found = self.search(rows, limit=5, genre="yakiniku")
        self.assertNotIn("富士吉 別館", [r["name"] for r in found])

    def test_a_near_miss_takes_the_card_when_only_the_branch_is_left(self):
        rows = [listed(i, 3.9 - i * .01, name=name, genre="燒肉") for i, name in enumerate(("燒肉乃 富士吉", "富士吉 別館", "生粹", "大將軍"))]
        near, far = listed(8, 3.45, name="牛藏", genre="燒肉"), listed(9, 3.1, name="翠苑", genre="燒肉")
        with patch("tests.test_mixed_search.OtherSources", lambda *_, **__: None):
            found = [r["name"] for r in self.search([*rows, near, far], limit=4, genre="yakiniku")]
            self.assertEqual((sorted(found), self.summary["threshold_relaxed"]), (sorted(("燒肉乃 富士吉", "生粹", "大將軍", "牛藏")), True))
            found = [r["name"] for r in self.search([*rows, far], limit=4, genre="yakiniku")]
            self.assertIn("富士吉 別館", found)  # better than a poor place

    def test_one_shop_written_two_ways(self):
        self.assertEqual(brand("燒肉乃 富士吉"), brand("富士吉 別館"))
        self.assertEqual(brand("Sample Chicken Rice @ Yishun"), brand("Sample Chicken Rice @  Tampines Mart"))
        self.assertEqual(brand("味噌ラーメン 山岡家 すすきの店"), brand("山岡家 新館"))

    def test_different_shops_stay_apart(self):
        for a, b in (("燒肉 大", "燒肉 小"), ("炭火燒肉 A5", "燒肉 A5"), ("上野 藪蕎麥", "神田 藪蕎麥"), ("富士吉", "富士屋"), ("燒肉", "壽司")):
            self.assertNotEqual(brand(a), brand(b), (a, b))


class DislikeTest(unittest.TestCase):
    def test_a_disliked_food_is_known_in_other_languages(self):
        for asked in ("香菜", "cilantro", "パクチー", "고수"):
            words = constraint("dislike", asked, source="memory")["words"]
            self.assertTrue({"パクチー", "香菜", "coriander"} <= set(words), asked)
        self.assertEqual(constraint("dislike", "秋葵", source="memory")["words"], ("秋葵",))


if __name__ == "__main__":
    unittest.main()
