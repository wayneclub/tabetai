"""What the platforms return reaches the cards: seats per day, rated dishes, cancellation fees and the booking's place."""
from argparse import Namespace
import json
import re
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
from tabetai.providers.adapters import booking, day_times, tabelog

ARGS = Namespace(lang="en", date="2027-02-01", time="19:00", people=2, budget=None, meal="dinner")
SHOP = {"name": "Shop", "url": "https://shop.example/", "provider": "tabelog"}


class SeatDaysTest(TestCase):
    def week(self, states, read=({"date": "2027-02-01", "times": ["19:00"]},)):
        return _render_card(1, {**SHOP, "day_states": states}, {}, None, ARGS, "", None, list(read), show_booking=True)

    def test_the_calendar_fills_the_days_that_were_not_read(self):
        card = self.week({"2027-02-02": "full", "2027-02-03": "few", "2027-03-01": "open"})
        self.assertEqual(card.count('class="cal-day'), 3)  # a day outside the week or without a state is left out
        self.assertIn('data-date="2027-02-01" data-time="19:00"', card)
        self.assertRegex(card, r'data-day="2027-02-03" hidden><span class="avnone"><svg.*?</svg><span>Say “2/3”')

    def test_a_read_day_without_times_is_not_called_open(self):
        read = ({"date": "2027-02-01", "times": ["19:00"]}, {"date": "2027-02-02", "times": []})
        self.assertRegex(self.week({"2027-02-02": "open"}, read), r'data-day="2027-02-02" hidden><span class="avnone"><svg.*?</svg><span>Confirm')

    def test_a_recommendation_card_shows_no_booking(self):
        # Wayne, 2026-12-31: the seat calendar, time chips and booking rows belong to the booking
        # flow after a pick, not to the recommendation card.
        card = _render_card(1, {**SHOP, "day_states": {"2027-02-02": "open"}}, {}, None, ARGS, "", None,
                            [{"date": "2027-02-01", "times": ["19:00", "19:15"]}])
        for gone in ('class="availwrap"', 'class="cal-day', 'class="avchip', ">Booking<", ">Service charge<"):
            self.assertNotIn(gone, card)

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
        self.assertEqual(_shown(page).count('<button type="button" class="cal-day'), 7)
        self.assertIn('data-provider="ikyu" data-time="19:00">19:00</button>', page)  # chosen as on a recommendation card

    def test_a_time_on_sale_marks_the_day_that_no_calendar_reaches(self):
        def card(days, slots):
            return render_sellers(ARGS, {"venue": {"name": "Shop"}, "date": "2027-02-01", "time": "19:00", "people": 2,
                                         "choices": [{"provider": "ikyu"}], "providers": {"ikyu": {"slots": slots, "day_states": days}}}, {})
        self.assertIn('<i class="dot open"></i>', card({"2027-02-02": "full"}, ["19:00"]))
        self.assertNotIn('<i class="dot open"></i>', card({"2027-02-02": "full"}, []))
        self.assertNotIn('<i class="dot open"></i>', card({"2027-02-01": "few", "2027-02-02": "full"}, ["19:00"]))


def _shown(page):
    return re.sub(r"<script>.*?</script>", "", page, flags=re.S)


class CalendarTest(TestCase):
    """The week is static HTML. Its script gets every known day, so that the reader can turn to other weeks and months."""

    def data(self, page):
        return json.loads(re.search(r"var D=(\{.*?\}),root=", page)[1])

    def test_the_card_can_turn_to_every_day_that_the_platform_told(self):
        states = {"2027-01-31": "open", "2027-02-02": "full", "2027-04-20": "open"}
        page = _render_card(1, {**SHOP, "provider": "thefork", "day_states": states, "seat_offers": {
            "provider": "thefork", "days": {"2027-04-20": 30, "2027-02-02": 50}}}, {}, None, ARGS, "", None,
            [{"date": "2027-02-01", "times": ["19:00"]}], provider_names={"thefork": "TheFork"}, show_booking=True)
        found = self.data(page)
        self.assertEqual(found["states"], {"2027-02-01": "open", "2027-02-02": "full", "2027-04-20": "open"})  # no day before the week
        self.assertEqual((found["offers"], found["press"], found["first"]), ({"2027-04-20": 30}, True, "2027-02-01"))
        self.assertEqual(found["text"], {"week": "Week", "month": "Month", "prev": "Earlier", "next": "Later"})
        self.assertEqual((found["days"][0], found["days"][6]), ("Sun", "Sat"))
        self.assertNotIn("TheFork offer", _shown(page))  # its day is in another month

    def test_the_platform_card_turns_and_takes_a_day_too(self):
        page = render_sellers(ARGS, {"venue": {"name": "Shop"}, "date": "2027-02-01", "time": "19:00", "people": 2, "choices": [{"provider": "ikyu"}],
                                     "providers": {"ikyu": {"slots": ["19:00"], "day_states": {"2027-02-02": "full", "2027-03-05": "open"}}}}, {})
        self.assertEqual((self.data(page)["press"], self.data(page)["states"]["2027-03-05"]), (True, "open"))


class PeopleTest(TestCase):
    """The platform card can change the party size. It has no seats for the new one, so it asks for a new check."""

    def test_the_stepper_starts_at_the_checked_size(self):
        found = {"venue": {"name": "Shop"}, "date": "2027-02-01", "time": "19:00", "people": 2,
                 "choices": [{"provider": "ikyu"}], "providers": {"ikyu": {"slots": ["19:00"]}}}
        page = render_sellers(ARGS, found, {})
        self.assertIn('<span aria-live="polite">2 guests</span>', page)
        self.assertEqual(_shown(page).count('class="guest-btn"'), 2)
        data = json.loads(re.search(r"var D=(\{.*?\}),card=", page)[1])
        self.assertEqual((data["n"], data["day"], data["time"], len(data["counts"])), (2, "2027-02-01", "19:00", 12))
        self.assertIn("<span>Say “{new}” to check again</span>", data["party"])
        self.assertIn("<span>Say “{day}” for its times</span>", data["days"]["open"])
        self.assertIn('"15":"15 guests"', render_sellers(ARGS, {**found, "people": 15}, {}))


class SeatGridTest(TestCase):
    """Each platform keeps its own times for each day and party size, and the card holds them: it cannot ask again."""

    def page(self, grid, choices=("thefork", "openrice"), **more):
        return render_sellers(ARGS, {"venue": {"name": "Shop"}, "date": "2027-02-01", "time": "19:00", "people": 2,
                                     "choices": [{"provider": name} for name in choices], "seat_grid": grid,
                                     "providers": {name: {"slots": ["19:00"], **more.get(name, {})} for name in choices}}, {})

    def data(self, page):
        return json.loads(re.search(r"var D=(\{.*?\}),card=", page)[1])

    def test_the_card_holds_the_times_of_other_days_and_sizes(self):
        data = self.data(self.page({"thefork": {"2027-02-01": {1: {}, 2: {"19:00": None}}, "2027-02-02": {2: {"18:00": None, "20:00": 20}, 4: {"19:00": None}}}}))
        told = lambda size, day: data["lists"][data["grid"]["thefork"][size][day]]
        self.assertEqual([told("1", "2027-02-01"), told("2", "2027-02-02"), told("4", "2027-02-02")], [[], ["18:00", ["20:00", 20]], ["19:00"]])
        self.assertEqual(data["grid"]["thefork"]["4"], {"2027-02-02": data["grid"]["thefork"]["2"]["2027-02-01"]})  # equal times are written once
        self.assertNotIn("openrice", data["grid"])

    def test_the_dots_follow_the_party_and_an_unread_platform_leaves_them_open(self):
        day, calendar = "2027-02-02", {"day_states": {"2027-02-02": "open", "2027-02-03": "rest"}}
        states = self.data(self.page({"thefork": {day: {2: {"19:00": None}, 3: {}, 4: {}}}, "openrice": {day: {3: {}}}}, thefork=calendar, openrice=calendar))["states"]
        self.assertEqual([states[size].get(day) for size in "234"], ["open", "empty", None])
        self.assertEqual({states[size]["2027-02-03"] for size in "0234"}, {"rest"})
        self.assertNotIn(day, states["0"])  # the calendar was read for the asked party

    def test_a_free_cancellation_date_holds_for_the_asked_day_only(self):
        page = render_sellers(ARGS, {"venue": {"name": "Shop"}, "date": "2027-02-01", "time": "19:00", "people": 2, "providers": {"tabelog": {"slots": ["19:00"]}},
                                     "choices": [{"provider": "tabelog", "free_until": "2027-01-31 05:59 JST"}]}, {})
        self.assertRegex(page, r'<div class="sell-note" data-day="asked">.*?until 1/31 05:59 JST</span></div>')

    def test_the_grid_alone_makes_a_calendar(self):
        self.assertRegex(_shown(self.page({"thefork": {"2027-02-02": {2: {"19:00": None}}}})), 'data-day="2027-02-02"')
        self.assertNotIn('class="sell-week"', self.page({}))

    def test_a_platform_that_sells_only_to_another_size_has_a_row(self):
        day = "2027-02-01"
        page = self.page({"chope": {day: {2: {}, 4: {"19:00": None}}}, "eatigo": {day: {2: {}, 3: {}}}, "naver": {day: {4: {"19:00": None}}}})
        self.assertEqual(re.findall(r'class="sell-row" data-provider="(\w+)"', page), ["thefork", "openrice", "chope"])
        self.assertIn('<div class="sell-none">No times for 2 guests</div>', page)

    def test_a_platform_with_a_table_on_another_day_names_the_nearest(self):
        slots, day = {2: {"19:00": None}}, "2027-02-01"
        page = self.page({"inline": {"2027-01-31": slots, day: {2: {}}, "2027-02-04": slots, "2027-02-05": slots}, "naver": {day: {2: {}}, "2027-02-02": {2: {}}}}, ("thefork",))
        self.assertEqual(re.findall(r'class="sell-row" data-provider="(\w+)"', page), ["thefork", "inline"])
        self.assertIn('<div class="sell-none">No times for 2 guests · next seats 2/4</div>', page)

    def test_a_platform_with_another_time_that_day_shows_it(self):
        day = "2027-02-01"
        found = {"venue": {"name": "Shop"}, "date": day, "time": "19:00", "people": 2, "choices": [{"provider": "thefork"}],
                 "providers": {"thefork": {"slots": ["19:00"]}, "inline": {"slots": [{"time": "20:00"}, {"time": "20:15"}]}},
                 "seat_grid": {"inline": {day: {2: {"20:00": None, "20:15": None}}}}}
        row = render_sellers(ARGS, found, {}).split('data-provider="inline"', 1)[1]
        self.assertIn("No 19:00 table", row)
        self.assertIn('data-time="20:00"', row)

    def test_a_calendar_without_times_names_its_next_day(self):
        found = {"venue": {"name": "Shop"}, "date": "2027-02-01", "time": "19:00", "people": 2, "choices": [{"provider": "thefork"}], "providers": {
            "thefork": {"slots": ["19:00"]}, "hotpepper": {"availability_status": "unavailable", "day_states": {"2027-02-01": "full", "2027-02-03": "open"}}}}
        self.assertIn('<div class="sell-line">next seats 2/3</div>', render_sellers(ARGS, found, {}).split('sell-told" data-provider="hotpepper"')[1])

    def test_a_platform_behind_a_login_says_what_its_page_tells(self):
        def row(day="2027-02-01", **told):
            page = render_sellers(ARGS, {"venue": {"name": "Shop"}, "date": day, "people": 2, "choices": [{"provider": "tabelog"}],
                                         "providers": {"tabelog": {"slots": ["19:00"]}, "omakase": {"public_seats": told}}}, {"omakase": "OMAKASE"})
            row = page.split('sell-told" data-provider="omakase"')[1].split("<script>")[0]
            self.assertIn('aria-label="OMAKASE"', row)  # its logo, like every other platform
            return re.findall(r">([^<>]+)<", re.sub(r"<span data-(until|after)[^>]* hidden>[^<]*</span>|<svg.*?</svg>", "", row))[1:]
        self.assertEqual(row(state="open", until="2027-02-28")[:2], ["Log in for days", "Seats up to 2/28"])
        self.assertEqual(row(state="none", next_sale="2027-02-03 12:00")[:3], ["No seats right now", "More seats", " · 2/3 12:00 JST"])
        self.assertEqual(row(day="2027-03-02", state="open", until="2027-02-28")[:2], ["Log in for days", "only open up to 2/28 so far"])
        self.assertEqual(row(state="login")[0], "Log in for days")


class LimitsTest(TestCase):
    """What the platforms refuse cannot be chosen, and few words say why."""
    WEEK = {"2027-02-02": "closed", "2027-02-03": "full", "2027-02-04": "rest"}

    def page(self, first, second, people=2, **providers):
        return render_sellers(ARGS, {"venue": {"name": "Shop"}, "date": "2027-02-01", "time": "19:00", "people": people,
                                     "choices": [{"provider": "thefork"}, {"provider": "openrice"}], "providers": {
            "thefork": {"slots": ["19:00"], "booking_limits": first, "day_states": self.WEEK},
            "openrice": {"slots": ["19:00"], "booking_limits": second, "day_states": getattr(self, "week", {})}, **providers}}, {"thefork": "TheFork", "openrice": "OpenRice", "chope": "Chope"})

    def script(self, page, end):
        return json.loads(re.search(r"var D=(\{.*?\})," + end, page)[1])

    def test_the_widest_limits_hold_for_the_card_and_each_row_names_its_own(self):
        page = self.page({"min_people": 2, "max_people": 6, "last_day": "2027-02-20"}, {"min_people": 3, "max_people": 8, "last_day": "2027-02-28"})
        self.assertEqual(list(self.script(page, "card=")["counts"]), ["2", "3", "4", "5", "6", "7", "8"])
        self.assertEqual(self.script(page, "root=")["last"], "2027-02-28")
        shown = _shown(page)
        self.assertEqual(shown.count("Bookable to 2/28"), 1)  # below the calendar only
        self.assertRegex(shown, r'data-least="2" data-most="6">2–6 guests</span> · <span class="limit" data-last="2027-02-20">Bookable to 2/20</span>')
        self.assertIn("3–8 guests</span>", shown)

    def test_one_platform_without_a_limit_leaves_the_choice_open(self):
        page = self.page({"max_people": 6, "last_day": "2027-02-20"}, {})
        self.assertEqual((len(self.script(page, "card=")["counts"]), self.script(page, "root=")["last"]), (12, ""))
        self.assertIn("Up to 6 guests</span>", _shown(page))
        self.assertIn("Bookable to 2/20</span>", _shown(page))
        self.assertNotIn("Up to", _shown(self.page({"max_people": 40}, {})))  # the stepper never gets there

    def test_a_platform_that_refuses_the_party_is_named(self):
        page = _shown(self.page({}, {}, chope={"booking_limits": {"min_people": 4}}))
        self.assertRegex(page, r'sell-told" data-provider="chope" data-out.*?<b>Limits</b> · <span class="limit" data-least="4">At least 4 guests</span>')
        self.assertNotIn("Chope", _shown(self.page({}, {}, people=4, chope={"booking_limits": {"min_people": 4}})))

    def test_days_without_booking_are_locked_and_a_full_one_is_not(self):
        locked = lambda page: re.findall(r'data-day="([\d-]+)" disabled', _shown(page))
        self.assertEqual(locked(self.page({}, {})), ["2027-02-04"])  # OpenRice did not say whether it sells on 2/2
        self.week = {"2027-02-02": "closed"}
        self.assertEqual(locked(self.page({}, {})), ["2027-02-02", "2027-02-04"])
        card = _render_card(1, {**SHOP, "day_states": {}, "booking_limits": {"last_day": "2027-02-03"}}, {}, None, ARGS, "", None,
                            [{"date": "2027-02-01", "times": ["19:00"]}, {"date": "2027-02-02", "times": ["19:00"]}, {"date": "2027-02-05", "times": []}], show_booking=True)
        self.assertEqual(re.findall(r'data-day="([\d-]+)" disabled', _shown(card)), ["2027-02-05"])
        self.assertIn("Bookable to 2/3", _shown(card))

    def test_limits_are_kept_per_restaurant(self):
        self.assertEqual(day_times.limits("1", 0, "2027-02-03T00:00"), {"last_day": "2027-02-03"})
        shop = type("Shop", (day_times.KnownLimits,), {"restaurant_id": lambda self, url: url[-1]})()
        shop.keep_limits("7", 2, 6)
        self.assertEqual(shop.limits_of({"url": "https://p.example/7"}), {"min_people": 2, "max_people": 6})
        self.assertEqual(shop.limits_of({"url": "https://p.example/8"}), {})


class OfferTest(TestCase):
    """A discount is shown on its day and its time, and only with a seat of the platform that gives it."""

    def page(self, provider, percents=None):
        row = {**SHOP, "provider": "thefork", "day_states": {"2027-02-02": "open", "2027-02-03": "full"}, "seat_offers": {
            "provider": "thefork", "days": {"2027-02-01": 30, "2027-02-03": 50},
            "times": {"2027-02-01": {"19:00": 20} if percents is None else percents}}}
        return _render_card(1, row, {}, None, ARGS, "", None, [{"date": "2027-02-01", "times": ["12:00", "19:00"], **provider}],
                            provider_names={"thefork": "TheFork"}, show_booking=True)

    def test_the_recommendation_card(self):
        page = self.page({})
        self.assertEqual(page.count('<span class="offer">-20%'), 2)  # the day and its one time, not the 30% of a time not shown
        self.assertRegex(page, r'data-time="19:00" data-provider="thefork">[^<]*</button><span class="offer">-20%</span>')
        self.assertIn("TheFork offer", page)
        self.assertNotIn('<span class="offer">-50%', page)  # that day is full

    def test_equal_times_leave_the_discount_to_the_day(self):
        page = _shown(self.page({}, {"12:00": 30, "19:00": 30}))
        self.assertEqual(page.count('<span class="offer">'), 1)
        self.assertEqual(page.count('data-provider="thefork"'), 2)  # the choice still names the platform
        self.assertNotIn('class="offer"', _shown(self.page({}, {})))  # 30% at a time that is not on the card

    def test_times_of_another_platform_carry_no_discount(self):
        page = self.page({"provider": "inline"})
        self.assertIn('<span class="offer">-30%</span>', page)
        self.assertNotIn('<span class="offer">-20%</span>', page)

    def test_the_platform_card_keeps_it_in_the_row_of_that_platform(self):
        week = {"day_states": {"2027-02-01": "open", "2027-02-02": "open"}}
        page = render_sellers(ARGS, {"venue": {"name": "Shop"}, "date": "2027-02-01", "time": "19:00", "people": 2,
                                     "choices": [{"provider": "opentable"}, {"provider": "thefork"}], "providers": {
                                         "opentable": {"slots": [{"time": "19:00"}], **week},
                                         "thefork": {"slots": [{"time": "12:00"}, {"time": "19:00", "discount_percent": 20}], **week,
                                                     "day_offers": {"2027-02-01": 20, "2027-02-02": 30}}}},
                              {"thefork": "TheFork", "opentable": "OpenTable"})
        shared, other, own = _shown(page).split('<div class="sell-row"')
        self.assertNotIn('class="offer"', shared.split('class="sell-week"')[1] + other)
        self.assertIn('19:00</button><span class="offer">-20%</span>', own)
        self.assertIn('<span class="offer">-30%</span> 2/2 · <span class="offer">-20%</span> 2/1', own)

    def test_the_platform_card_does_not_repeat_an_equal_discount(self):
        slots = [{"time": time, "discount_percent": 30} for time in ("18:00", "19:00")]
        page = render_sellers(ARGS, {"venue": {"name": "Shop"}, "date": "2027-02-01", "time": "19:00", "people": 2, "choices": [{"provider": "thefork"}],
                                     "providers": {"thefork": {"slots": slots, "day_offers": {"2027-02-01": 30}}}}, {})
        self.assertEqual(_shown(page).count('<span class="offer">'), 1)
        self.assertIn('-30%</span> 2/1', page)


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
