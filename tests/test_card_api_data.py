"""What the platforms return reaches the cards: seats per day, rated dishes, cancellation fees and the booking's place."""
from argparse import Namespace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tabetai.domain.cancel_fees import cancel_steps
from tabetai.domain.dishes import extract_dishes, fruit_signals, merge_dishes
from tabetai.domain.seat_days import best_of
from tabetai.presentation.muse.receipt import render_success_card, success_card
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.presentation.muse.sellers import render_sellers
from tabetai.providers.adapters import booking, tabelog

ARGS = Namespace(lang="en", date="2027-02-01", time="19:00", people=2, budget=None, meal="dinner")
SHOP = {"name": "Shop", "url": "https://shop.example/", "provider": "tabelog"}


class SeatDaysTest(TestCase):
    def week(self, states, read=({"date": "2027-02-01", "times": ["19:00"]},)):
        return _render_card(1, {**SHOP, "day_states": states}, {}, None, ARGS, "", None, list(read))

    def test_the_calendar_fills_the_days_that_were_not_read(self):
        card = self.week({"2027-02-02": "full", "2027-02-03": "few", "2027-03-01": "open"})
        self.assertEqual(card.count('class="cal-day'), 3)  # a day outside the week or without a state is left out
        self.assertIn('data-date="2027-02-01" data-time="19:00"', card)
        self.assertRegex(card, r'data-day="2027-02-03" hidden><span class="avnone">Seats this day')

    def test_a_read_day_without_times_is_not_called_open(self):
        read = ({"date": "2027-02-01", "times": ["19:00"]}, {"date": "2027-02-02", "times": []})
        self.assertRegex(self.week({"2027-02-02": "open"}, read), r'data-day="2027-02-02" hidden><span class="avnone">Confirm')

    def test_tabelog_marks_become_states(self):
        self.assertEqual(tabelog.day_states({"20270201": 0, "20270202": 2, "20270203": 3, "20270204": 9}),
                         {"2027-02-01": "full", "2027-02-02": "open", "2027-02-03": "closed"})

    def test_the_best_state_of_a_day_wins(self):
        self.assertEqual(best_of([{"d": "full"}, {"d": "few", "e": "closed"}]), {"d": "few", "e": "closed"})

    def test_only_a_card_asks_for_the_calendar(self):
        slot = [{"time": "19:00", "form_url": None}]
        for wanted in (False, True):
            with patch.object(booking, "vacancy_slots", return_value=slot), \
                    patch.object(booking, "vacancy_dates", return_value=[]), \
                    patch.object(tabelog, "_calendar_marks", return_value={"2027-02-01": 1, "2027-02-02": 9}) as read:
                found = booking.booking_check(Namespace(id="12345678", url=None, date="2027-02-01", time="19:00", people=2, calendar=wanted))
            self.assertEqual((read.call_count, found.get("day_states")), (1, {"2027-02-01": "open"}) if wanted else (0, None))


class DishTest(TestCase):
    TEXTS = ["海膽是招牌", "這裡的海膽是招牌", "海膽是招牌但等很久"]

    def test_reviews_that_name_a_dish_split_by_their_rating(self):
        dish, = extract_dishes(self.TEXTS[:1] + self.TEXTS[2:], [5, 2])
        self.assertEqual((dish["mentions"], dish["positive"], dish["mixed"]), (2, 1, 1))
        self.assertNotIn("positive", extract_dishes(self.TEXTS[:1])[0])
        self.assertEqual(fruit_signals(["柚子調酒"], [3.5])[0]["positive"], 1)

    def test_one_dish_from_two_platforms_is_one_row(self):
        rows = merge_dishes([{"name": "海膽", "mentions": 2, "positive": 2, "mixed": 0}, {"name": "海膽", "mentions": 1, "positive": 0, "mixed": 1}])
        self.assertEqual(rows, [{"name": "海膽", "mentions": 3, "positive": 2, "mixed": 1}])


class CancelTest(TestCase):
    def test_fees_are_read_per_day(self):
        self.assertEqual(cancel_steps("2日前18:00: 50% / 当日: 100% / 連絡なし: 5000円"),
                         ([("before", 2, "18:00", "50%"), ("day", 0, None, "100%"), ("no_show", 0, None, "¥5,000")], True))
        self.assertEqual(cancel_steps("前日50％\n当日100％")[0], [("before", 1, None, "50%"), ("day", 0, None, "100%")])

    def test_other_terms_are_not_hidden(self):
        self.assertEqual(cancel_steps("当日: 100% / 人数変更も対象"), ([("day", 0, None, "100%")], False))
        self.assertEqual(cancel_steps(None), ([], True))

    def test_the_platform_card_shows_week_times_and_fees(self):
        choice = {"provider": "ikyu", "request": False, "login_required": None, "points": None, "cancellation": "当日: 100%"}
        page = render_sellers(ARGS, {"venue": {"name": "Shop"}, "date": "2027-02-01", "time": "19:00", "people": 2, "choices": [choice],
                                     "providers": {"ikyu": {"slots": [{"time": "19:00"}, "bad"], "day_states": {"2027-02-01": "few", "2027-02-02": "full"}}}}, {})
        self.assertIn('Same day <b class="fee">100%</b>', page)
        self.assertEqual(page.count('class="avchip sel"'), 1)
        self.assertEqual(page.count('<div class="cal-day'), 7)
        self.assertNotIn("<button", page)

    def test_a_time_on_sale_marks_the_day_that_no_calendar_reaches(self):
        def card(days, slots):
            return render_sellers(ARGS, {"venue": {"name": "Shop"}, "date": "2027-02-01", "time": "19:00", "people": 2,
                                         "choices": [{"provider": "ikyu"}], "providers": {"ikyu": {"slots": slots, "day_states": days}}}, {})
        self.assertIn('<i class="dot open"></i>', card({"2027-02-02": "full"}, ["19:00"]))
        self.assertNotIn('<i class="dot open"></i>', card({"2027-02-02": "full"}, []))
        self.assertNotIn('<i class="dot open"></i>', card({"2027-02-01": "few", "2027-02-02": "full"}, ["19:00"]))


class ReceiptTest(TestCase):
    BOOKING = {"name": "Shop", "url": SHOP["url"], "datetime": "2027-02-01 19:00", "booking_number": "SECRET9"}

    def test_the_recommendation_fills_what_the_booking_leaves_out(self):
        row = {**SHOP, "hero_photo_url": "https://p.example/a.jpg", "rating": 3.8, "place": {"address": "Ginza 1", "telephone": "03-0000-0000"}}
        with TemporaryDirectory() as tmp:
            files = [Path(tmp, name) for name in ("booking.json", "summary.json", "card.html")]
            files[0].write_text(json.dumps({**self.BOOKING, "phone": "03-1111-1111"}))
            files[1].write_text(json.dumps({"restaurants": [row]}))
            success_card(Namespace(lang="en", booking_json=files[0], summary=files[1], out=files[2]))
            page = files[2].read_text(encoding="utf-8")
        for shown in ("https://p.example/a.jpg", "★ 3.8", "Ginza 1", "03-1111-1111"):
            self.assertIn(shown, page)
        self.assertNotIn("03-0000-0000", page)

    def test_the_booking_number_is_never_shared(self):
        page = render_success_card(ARGS, self.BOOKING)
        share = page.split('class="share-btn"')[1].split(">")[0]
        self.assertNotIn("SECRET9", share)
        self.assertNotIn('class="share-btn"', render_success_card(ARGS, {**self.BOOKING, "status": "cancelled"}))

    def test_korean_maps_only_in_korea(self):
        self.assertIn("map.naver.com", render_success_card(ARGS, {**self.BOOKING, "phone": "+82 2-000-0000"}))
        self.assertNotIn("map.naver.com", render_success_card(ARGS, {**self.BOOKING, "phone": "03-0000-0000"}))
