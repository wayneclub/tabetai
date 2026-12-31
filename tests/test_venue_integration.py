"""Offline examples of identity, partial reads and seller restrictions."""

import sys
import time
from argparse import Namespace
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.booking_compare import _find_match
from tabetai.domain import venue
from tabetai.domain.course_rules import eligible_plans
from tabetai.domain.venue import names, same_place
from tabetai.providers.adapters import booking, hotpepper, ikyu, tablecheck
from tabetai.providers.adapters.tablecheck_terms import terms
from tabetai.providers.geography.tabelog_areas import area_path

DAY = "2027-01-15"
HERE = {"lat": 35.67, "lng": 139.76}
SHOP = dict(
    name="Example",
    venue_alias="架空亭",
    telephone="+81 (0)3 1234 5678",
    address="東京都中央区銀座七丁目５番５号 地下１階",
)
OTHER = dict(name="架空亭", telephone="０３－１２３４－５６７８", address="中央区銀座7−5−5 B1F")


class VenueIdentityTest(TestCase):
    def test_native_name_first_without_coordinates(self):
        self.assertEqual(names(SHOP), ("架空亭", "Example"))
        self.assertTrue(same_place(SHOP, OTHER))
        self.assertIsNone(same_place(SHOP, dict(OTHER, telephone=None)))
        self.assertIsNone(same_place(SHOP, dict(OTHER, address=None)))

    def test_conflicts_override_shared_phone_and_location(self):
        for address in ("中央区銀座7-6-5 B1F", "中央区銀座7-5-5 1F", "港区銀座7-5-5 B1F"):
            self.assertIs(same_place(dict(SHOP, geo=HERE), dict(OTHER, geo=HERE, address=address)), False)
        self.assertIs(
            same_place(
                dict(SHOP, venue_alias="架空亭 上野店", geo=HERE),
                dict(OTHER, name="架空亭 銀座店", venue_alias="Example", geo=HERE),
            ),
            False,
        )

    def test_floor_is_separate_from_block(self):
        above = dict(OTHER, address="中央区銀座7-5-5 4F")
        self.assertTrue(same_place(above, dict(SHOP, address="中央区銀座7丁目5番5号 4階")))
        self.assertFalse(same_place(above, OTHER))

    def test_a_range_of_floors_includes_each_floor(self):
        def at(floor):
            return dict(OTHER, address=f"中央区銀座7-5-5 {floor}")

        for floor in ("1-2F", "1・2階", "1F・2F", "B1F〜2F"):
            self.assertTrue(same_place(at("1F"), at(floor)), floor)
            self.assertFalse(same_place(at("5F"), at(floor)), floor)
        self.assertFalse(same_place(dict(OTHER, address="中央区銀座7-5-5-4F"), at("5F")))

    def test_a_misprinted_last_number_needs_the_same_name_and_spot(self):
        near = dict(OTHER, geo=HERE, address="中央区銀座7-5-6 B1F")
        self.assertTrue(same_place(dict(SHOP, geo=HERE), near))
        self.assertIsNone(same_place(dict(SHOP, geo=HERE), dict(near, telephone="03-9999-9999")))
        self.assertFalse(same_place(dict(SHOP, geo=HERE), dict(near, geo={"lat": 35.6705, "lng": 139.76})))

    def test_long_lists_are_compared_quickly(self):
        rows = [
            dict(OTHER, name=f"店舗{i}号亭", geo=HERE, address=f"中央区銀座7-{i}-5 {i % 9 + 1}F")
            for i in range(200)
        ]
        read_once = (venue._parts, venue._ordered, venue._own_labels, venue._joined_labels, venue._known_number)
        for read in read_once:
            read.cache_clear()
        started = time.process_time()
        self.assertFalse(any(same_place(a, b) for a in rows for b in rows if a is not b))
        # Counted, not timed: a slow computer took as long as a fast one without the caches.
        for read in read_once:
            self.assertLessEqual(read.cache_info().misses, 2 * len(rows), read.__name__)
        self.assertLess(time.process_time() - started, 20)  # 40,000 pairs, about 1 s

    def test_bilingual_detail(self):
        for label in ("架空亭 Example", "Example 架空亭", "Example"):
            self.assertTrue(same_place(dict(SHOP, geo=HERE), dict(name=label, geo=HERE)))

    def test_generic_catalog(self):
        class Catalog:
            def search(self, query):
                self.term = query.keyword
                return [OTHER]

        cat = Catalog()
        self.assertEqual(_find_match(SHOP, cat, "銀座", "tw"), OTHER)
        self.assertEqual(cat.term, "架空亭")

    def test_suggestions_skip_broad_search(self):
        suggest = Mock(return_value={"restaurants": []})
        fetch = Mock(side_effect=AssertionError("unexpected page read"))
        cat = ikyu.IkyuCatalog(fetch_fn=fetch, suggestions_fn=suggest)
        self.assertIsNone(_find_match(SHOP, cat, "銀座", "tw"))
        self.assertEqual([c.args[0] for c in suggest.call_args_list], ["架空亭", "Example"])
        fetch.assert_not_called()

    def test_station_aliases(self):
        self.assertTrue(area_path("祇園"))
        for name in ("祇園四条", "祇園四條", "gion-shijo"):
            self.assertEqual(area_path(name), area_path("祇園"))

    def test_search_from_shop_coordinates_with_unrelated_display_name(self):
        fields = dict(slug="test", names={"ja": "架空亭", "en": "Other"}, location=HERE)
        request = Mock(return_value={"root": {"children": [{"fields": fields}]}})
        cat = tablecheck.TableCheckCatalog(api_key="", request_fn=request)
        row = _find_match(dict(SHOP, geo=HERE), cat, None, "tw")
        self.assertEqual(row["id"], "test")
        self.assertIn("lat=35.67", request.call_args.args[0])
        request.assert_called_once()

    def test_unverified_main_is_not_a_confirmed_seat_gain(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        from measure_venue_gain import measure

        venue = {
            "main": "tabelog:1",
            "sources": {"tabelog": {"state": "ok"}, "other": {"state": "ok"}},
            "offers": [
                {"provider": "tabelog", "seats": {"state": "failed"}},
                {"provider": "other", "seats": {"state": "exact_available"}},
            ],
        }
        result = measure([("Tokyo", "2026-12-23", venue)])
        self.assertEqual(result["gained_seats"], 0)
        self.assertEqual(result["other_exact_main_unknown"], 1)

    @patch.object(ikyu.browser_http, "get_session")
    def test_suggestion_limit_stops_alternate_lookup(self, session):
        session.return_value.fetch_text.return_value = (429, "")
        with self.assertRaises(HTTPError) as exc:
            _find_match(SHOP, ikyu.IkyuCatalog(), "銀座", "tw")
        self.assertEqual(exc.exception.code, 429)
        session.return_value.fetch_text.assert_called_once()


class OfferTest(TestCase):
    def test_distinct_terms_survive(self):
        plans = [dict(name="Dinner", min_people=n) for n in (1, 2)]
        self.assertEqual(eligible_plans(plans, DAY, "19:00", 2), plans)

    def test_menu_constraints(self):
        block = """<div data-is-group-order="true" data-min-order-qty="2" data-valid-start-time-l="18:00" data-valid-end-time-l="20:00">
        <div class="menu-item-small-label">利用可能日</div>2027年1月1日～2027年1月31日</div>
        <div class="menu-item-small-label">曜日</div>金</div>"""
        plan = dict(name="A", **terms(block, "A", 2027))
        self.assertEqual(eligible_plans([plan, dict(plan)], DAY, "19:00", 2), [plan])
        for day, clock, people in [
            (DAY, "19:00", 1),
            (DAY, "21:00", 2),
            ("2027-01-16", "19:00", 2),
            ("2027-02-05", "19:00", 2),
        ]:
            self.assertEqual(eligible_plans([plan], day, clock, people), [])

    @staticmethod
    def rules(label, value, year=2026):
        return terms(f'<div><div class="menu-item-small-label">{label}</div>{value}</div>', "A", year)

    def test_weekdays_and_holidays_in_every_page_language(self):
        for label, value in (
            ("星期", "一, 二, 三, 四, 五, 假日"),
            ("曜日", "月, 火, 水, 木, 金, 祝日"),
            ("曜日", "月曜日~金曜日, 祝日"),
            ("Days", "M, Tu, W, Th, F, Hol"),
        ):
            self.assertEqual(self.rules(label, value), {"weekdays": [0, 1, 2, 3, 4], "holidays": True}, value)
        self.assertEqual(self.rules("星期", "日"), {"weekdays": [6]})
        self.assertEqual(self.rules("曜日", "毎月第一月"), {"unparsed_days": "毎月第一月"})
        weekend = dict(name="A", **self.rules("Days", "Sa, Su, Hol"))
        # 2027-01-11 is a Monday holiday.
        for day, shown in (("2027-01-11", True), ("2027-01-12", False), ("2027-01-16", True)):
            self.assertEqual(bool(eligible_plans([weekend], day, None, 2)), shown, day)

    def test_dates_and_meals_in_every_page_language(self):
        expected = [["2025-12-01", "2025-12-16"], ["2026-01-06", None]]
        for label, value in (
            ("有效期限", "2025年12月1日 ~ 2025年12月16日, 1月6日 ~"),
            ("ご予約可能日", "2025年12月1日 ~ 2025年12月16日, 1月6日 ~"),
            ("Valid Dates", "Dec 01, 2025 ~ Dec 16, 2025, Jan 06 ~"),
        ):
            self.assertEqual([list(r) for r in self.rules(label, value)["date_ranges"]], expected, value)
        self.assertEqual(self.rules("Valid Dates", "until sold out"), {"unparsed_dates": "until sold out"})
        for label, one, both in (
            ("進餐時間", "晚餐", "午餐, 晚餐"),
            ("食事時間", "ディナー", "ランチ, ディナー"),
            ("Meals", "Dinner", "Lunch, Dinner"),
        ):
            self.assertEqual(self.rules(label, one), {"meal": "dinner"})
            self.assertEqual(self.rules(label, both), {})

    def test_hours_past_midnight(self):
        late = [dict(name="A", start_time="18:00", end_time="01:00")]
        for clock, shown in (("19:00", True), ("00:30", True), ("17:00", False), ("02:00", False)):
            self.assertEqual(bool(eligible_plans(late, DAY, clock, 2)), shown, clock)

    def test_other_offers(self):
        plans = [
            dict(name="Lunch", meal="lunch"),
            dict(name="Kids", non_meal=True),
            dict(name="Seat", seat_only=True, min_people=4),
            dict(name="Unknown"),
        ]
        self.assertEqual(eligible_plans(plans, DAY, "19:00", 2), plans[-1:])

    @patch.object(booking, "vacancy_slots")
    def test_policy_and_calendar_error_are_not_sold_out(self, slots):
        args = Namespace(id="12345678", date=DAY, time="19:00", venue={"reservation_policy": "予約不可"})
        self.assertEqual(booking.booking_check(args)["availability_status"], "unsupported")
        slots.assert_not_called()
        args.venue = None
        slots.side_effect = HTTPError("https://example.org", 400, "bad request", {}, None)
        result = booking.booking_check(args)
        self.assertEqual(result["reason"], "calendar_http_400")
        self.assertIsNone(result["slot_available"])
        slots.side_effect = HTTPError("https://example.org", 429, "limited", {}, None)
        with self.assertRaises(HTTPError):
            booking.booking_check(args)

    def test_missing_calendar_preserves_courses(self):
        cat = Mock()
        cat.calendar_marks.side_effect = HTTPError("https://example.org", 404, "missing", {}, None)
        cat.courses.return_value = [{"name": "Dinner"}]
        result = hotpepper.booking_check(Namespace(id="J000000001", date=DAY, time="19:00"), catalog=cat)
        self.assertEqual(result["availability_status"], "failed")
        self.assertEqual(result["read_failed"], ["seats"])
        self.assertEqual(result["form"]["plans"], cat.courses.return_value)


class TwoScriptsTest(TestCase):
    def test_a_korean_name_beside_the_chinese_one_is_the_same_name(self):
        here = {"lat": 25.0355, "lng": 121.5665}
        listed = dict(name="兩餐 韓國年糕火鍋吃到飽 信義店", provider="opentable", geo=here, telephone="02 7745 2220")
        mapped = dict(name="『 兩餐 』 두끼 韓國年糕火鍋吃到飽-信義店", provider="google_maps", geo=here, telephone="02 7745 2220")
        self.assertIs(same_place(listed, mapped), True)
        self.assertIsNot(same_place(listed, {**mapped, "name": "『 兩餐 』 두끼 韓國年糕火鍋吃到飽 西門店"}), True)
