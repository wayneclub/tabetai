"""What counts as the asked cuisine on another platform, and Hot Pepper times without a course."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tabetai.domain.ranking import _genre_class
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.hotpepper import booking_check
from tabetai.providers.adapters.ikyu import IkyuCatalog


def edge(number, name, genre):
    return {"node": {"restaurantId": str(number), "name": name, "genre": {"displayName": genre}}}


class IkyuCuisine(unittest.TestCase):
    def listing(self, genre, *edges):
        catalog = IkyuCatalog()
        catalog._restaurants = Mock(return_value={"searchRestaurants": {"edges": list(edges)}})
        rows = catalog.listing(SearchQuery(area="Ginza", genre=genre, people=2, locale="tw", limit=20))
        return catalog._restaurants.call_args.args[0], rows

    def test_a_cuisine_is_sent_as_its_number_not_as_words(self):
        sent, rows = self.listing("motsunabe", edge(100001, "見本亭", "居酒屋"))
        self.assertEqual((sent["genreFeatureIds"], "keyword" in sent), (["44"], False))
        self.assertTrue(rows[0]["genre_listed"])

    def test_a_cuisine_without_a_number_keeps_only_rows_that_name_it(self):
        sent, rows = self.listing("crab", edge(100001, "見本亭", "蟹料理"), edge(100002, "見本軒", "寿司"))
        self.assertEqual((sent["genreFeatureIds"], [r["name"] for r in rows]), ([], ["見本亭"]))
        self.assertNotIn("genre_listed", rows[0])


class GenreLabels(unittest.TestCase):
    def ok(self, label, genre, **row):
        return _genre_class({"name": "見本", "area_genre": f"銀座 / {label}", **row}, genre)["strict_ok"]

    def test_labels_other_platforms_print(self):
        self.assertTrue(self.ok("イタリア料理", "italian"))
        self.assertTrue(self.ok("焼き鳥", "yakitori"))
        self.assertTrue(self.ok("鉄板焼き / ステーキ", "teppanyaki"))

    def test_a_platform_list_settles_a_broad_label_but_not_another_cuisine(self):
        self.assertFalse(self.ok("和食", "yakitori"))
        self.assertTrue(self.ok("和食", "yakitori", genre_listed=True))
        self.assertFalse(self.ok("焼肉・ホルモン", "yakitori", genre_listed=True))


class HotPepperTime(unittest.TestCase):
    SEATS = {"plan_id": "d41", "name": "お席のみのご予約", "seat_only": True, "price_jpy": None}
    COURSE = {"plan_id": "d30", "name": "見本コース", "price_jpy": 4000}

    def check(self, stock, courses, plan_id=None):
        catalog = Mock()
        catalog.calendar_marks.return_value = {"20270115": "◎"}
        catalog.courses.return_value = courses
        catalog.course_time_stock.return_value = stock
        args = SimpleNamespace(url="https://www.hotpepper.jp/strJ000000001/", id=None, locale="tw", people=2,
                               date="2027-01-15", time="19:00", plan_id=plan_id)
        return booking_check(args, catalog=catalog), catalog.course_time_stock

    def test_the_seat_only_course_confirms_a_time(self):
        found, asked = self.check({"instant_available": True, "seats": []}, [self.COURSE, self.SEATS])
        self.assertEqual((found["slot_available"], found["availability_status"]), (True, "available"))
        self.assertEqual(asked.call_args.args[-1], "d41")

    def test_full_seats_do_not_make_the_courses_full(self):
        found, _ = self.check({"instant_available": False}, [self.COURSE, self.SEATS])
        self.assertEqual((found["slot_available"], found["availability_status"]), (None, "date_only"))
        chosen, _ = self.check({"instant_available": False}, [self.COURSE, self.SEATS], "d30")
        self.assertIs(chosen["slot_available"], False)

    def test_without_a_seat_only_course_nothing_extra_is_asked(self):
        found, asked = self.check(None, [self.COURSE])
        self.assertEqual(found["availability_status"], "date_only")
        asked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
