"""What counts as the asked cuisine on another platform, and Hot Pepper times without a course."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError

from tabetai.domain.booking_steps import to_confirm
from tabetai.domain.ranking import _genre_class
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.hotpepper import HotPepperCatalog, booking_check, parse_calendar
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

    def test_a_label_in_ikyus_own_words_settles_the_cuisine(self):
        rows = self.listing("pizza", edge(100001, "見本亭", "イタリア料理"))[1]
        self.assertTrue(rows[0]["word_listed"])
        self.assertNotIn("word_listed", self.listing("motsunabe", edge(100001, "見本亭", "居酒屋"))[1][0])

    def test_a_cuisine_without_a_number_keeps_only_rows_that_name_it(self):
        sent, rows = self.listing("monjayaki", edge(100001, "見本亭", "もんじゃ焼き"), edge(100002, "見本軒", "居酒屋"))
        self.assertEqual((sent["genreFeatureIds"], [r["name"] for r in rows]), ([], ["見本亭"]))
        self.assertNotIn("genre_listed", rows[0])

    def test_a_place_that_only_serves_the_dish_is_not_that_cuisine(self):
        _, rows = self.listing("crab", edge(1001, "甲", "北京料理"), edge(1004, "丁", "懐石料理"), edge(1002, "乙", "居酒屋"), edge(1003, "丙", "蟹料理"))
        self.assertEqual([r["name"] for r in rows], ["丙", "乙"])

    def test_broad_places_only_fill_a_short_list(self):
        crab = [edge(1000 + n, f"見本{n}", "かに") for n in range(5)]
        _, rows = self.listing("crab", edge(2000, "広い店", "居酒屋"), *crab)
        self.assertEqual([r["name"] for r in rows], [f"見本{n}" for n in range(5)])

    def test_other_words_for_a_cuisine_count(self):
        for genre, label in (("italian", "イタリア料理"), ("chinese", "四川料理"), ("buffet", "ブッフェ")):
            self.assertEqual(len(self.listing(genre, edge(1001, "見本", label))[1]), 1, genre)


class GenreLabels(unittest.TestCase):
    def ok(self, label, genre, **row):
        return _genre_class({"name": "見本", "area_genre": f"銀座 / {label}", **row}, genre)["strict_ok"]

    def test_labels_other_platforms_print(self):
        self.assertTrue(self.ok("イタリア料理", "italian"))
        self.assertTrue(self.ok("焼き鳥", "yakitori"))
        self.assertTrue(self.ok("鉄板焼き / ステーキ", "teppanyaki"))

    def test_a_joined_label_is_judged_by_its_first_cuisine(self):
        self.assertTrue(self.ok("鉄板焼・ステーキ", "teppanyaki"))
        self.assertTrue(_genre_class({"name": "見本", "area_genre": "東銀座/新橋 / 焼鳥・鳥料理"}, "yakitori")["strict_ok"])

    def test_a_platform_list_settles_a_broad_label_but_not_another_cuisine(self):
        self.assertFalse(self.ok("和食", "yakitori"))
        self.assertTrue(self.ok("和食", "yakitori", genre_listed=True))
        self.assertFalse(self.ok("焼肉・ホルモン", "yakitori", genre_listed=True))


class HotPepperTime(unittest.TestCase):
    SEATS = {"plan_id": "d41", "name": "お席のみのご予約", "seat_only": True, "price_jpy": None}
    COURSE = {"plan_id": "d30", "name": "見本コース", "price_jpy": 4000}

    def args(self, plan_id=None):
        return SimpleNamespace(url="https://www.hotpepper.jp/strJ000000001/", id=None, locale="tw", people=2,
                               date="2027-01-15", time="19:00", plan_id=plan_id)

    def check(self, stock, courses, plan_id=None):
        catalog = Mock()
        catalog.calendar_marks.return_value = {"20270115": "◎"}
        catalog.courses.return_value = courses
        catalog.course_time_stock.return_value = stock
        return booking_check(self.args(plan_id), catalog=catalog), catalog.course_time_stock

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

    def test_days_without_a_link_are_read(self):
        page = '''2027年 01月 <a href="/strJ1/?RDT=20270114&RTM=1900"><p class="cellNumber">14</p><p class="cellMark">◎</p></a>
        <p class="cellNumber">15</p><p class="cellMarkDim lastChild">TEL</p>
        <p class="cellNumber">16</p><p class="cellMarkDim lastChild">休</p>
        2027年 02月 <p class="cellNumber">1</p><p class="cellMarkDim lastChild">×</p>'''
        self.assertEqual(parse_calendar(page), {"20270114": "◎", "20270115": "TEL", "20270116": "休", "20270201": "×"})

    def test_a_phone_day_is_not_full(self):
        catalog = Mock()
        catalog.calendar_marks.return_value = {"20270115": "TEL", "20270116": "◎"}
        catalog.courses.return_value = [self.SEATS]
        found = booking_check(self.args(), catalog=catalog)
        self.assertEqual((found["availability_status"], found["slot_available"]), ("phone_only", None))
        self.assertEqual((to_confirm(found), found["nearby_dates"][0]["date"]), (["phone"], "2027-01-16"))
        self.assertTrue(found["telephone_url"].endswith("/strJ000000001/tel/"))
        catalog.course_time_stock.assert_not_called()

    def test_a_shop_without_online_booking_and_a_time_it_does_not_take(self):
        def answers(*codes):
            replies = [c if isinstance(c, str) else HTTPError("u", c, "", {}, None) for c in codes]
            return HotPepperCatalog(web_fetch_fn=lambda url, locale="tw": "", web_xhr_fn=Mock(side_effect=replies))
        found = booking_check(self.args(), catalog=answers(400, 404))
        self.assertEqual((found["availability_status"], to_confirm(found)), ("unsupported", ["phone"]))
        day = '<a href="/x/?RDT=20270115"><p class="cellMark">◎</p></a>'
        self.assertEqual(booking_check(self.args(), catalog=answers(400, day))["availability_status"], "date_only")


class ToConfirm(unittest.TestCase):
    COURSES = {"plans": [{"plan_id": "d30", "name": "見本コース"}]}

    def test_an_open_day_without_a_time_gives_the_user_a_way_forward(self):
        day = {"time": "19:00", "availability_status": "date_only", "slot_available": None}
        self.assertEqual(to_confirm({**day, "form": self.COURSES}), ["choose_course", "phone"])
        self.assertEqual(to_confirm({**day, "form": self.COURSES, "plan_id": "d30"}), ["open_page", "phone"])
        self.assertEqual(to_confirm(day), ["open_page", "phone"])

    def test_each_platform_state(self):
        for check, steps in (
            ({"slot_available": True}, []),
            ({"slot_available": True, "course_required": True}, ["choose_course"]),
            ({"slot_available": False, "availability_status": "unavailable"}, []),
            ({"slot_available": False, "calendar_mark_code": "phone_only"}, ["phone"]),
            ({"calendar_mark_code": "request_only", "availability_status": "unknown"}, ["send_request", "phone"]),
            ({"times_status": "times_not_shown"}, ["open_page", "phone"]),
            ({"reason": "reservation_policy_excludes_booking"}, ["phone"]),
            ({"reason": "walk_in_only"}, ["walk_in"]),
        ):
            self.assertEqual(to_confirm(check), steps, check)


if __name__ == "__main__":
    unittest.main()
