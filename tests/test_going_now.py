"""Going now: Japan's clock, listed hours and seats decide what is offered."""

import time
from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

import test_host_latency as base
from tests.test_next_five import Host, PassCase
from tabetai.application.integration.google_facts import GoogleFacts
from tabetai.commands.arguments import parse_args
from tabetai.domain.food_hours import at_visit, next_visit, restaurant_visit, with_seat
from tabetai.providers.adapters import tabelog

FRIDAY = "2027-01-15"
EVENING = "星期一，星期二，星期三，星期四，星期五 17:00 - 23:00"


class ClockTest(TestCase):
    def test_the_next_half_hour_a_guest_can_reach(self):
        for now, expected in (("14:18", (FRIDAY, "14:30")), ("14:25", (FRIDAY, "15:00")),
                              ("14:50", (FRIDAY, "15:00")), ("23:55", ("2027-01-16", "00:30"))):
            self.assertEqual(next_visit(datetime.fromisoformat(f"{FRIDAY}T{now}")), expected)

    def test_now_fills_date_and_time_and_excludes_both(self):
        args = parse_args(["recommend", "--area", "Ueno", "--genre", "bar", "--now"])
        self.assertRegex(args.date + args.time, r"^\d{4}-\d\d-\d\d\d\d:[03]0$")
        with self.assertRaises(SystemExit), patch("sys.stderr"):
            parse_args(["recommend", "--area", "Ueno", "--genre", "bar", "--now", "--time", "20:00"])


class HoursTest(TestCase):
    def status(self, text, clock, day=FRIDAY):
        return at_visit(text, day, clock)["status"]

    def test_irregular_closing_days_never_open_a_place(self):
        text = EVENING + " ■店休日 不定休"
        self.assertEqual((self.status(text, "15:00"), self.status(text, "20:00")), ("closed", "open"))

    def test_full_width_hours_are_read(self):
        self.assertEqual(self.status("17：00～23：00（L.O. 料理22:00 ドリンク22:20）", "20:00"), "open")

    def test_a_bar_that_still_serves_drinks_is_open(self):
        text = "17:00 - 02:00 L.O. 料理23:00 飲品01:30"
        self.assertEqual(at_visit(text, FRIDAY, "23:30")["reason"], "drinks_only")
        self.assertEqual(self.status("17:00 - 23:00 L.O. 料理22:00 飲品22:15", "22:30"), "closed")

    def test_am_pm_hours_are_read(self):
        text = "Mon 5:00 PM - 11:00 PM; Tue 5:00 PM - 11:00 PM"
        self.assertEqual(at_visit(text, "2026-12-28", "20:00", "US")["status"], "open")
        self.assertEqual(at_visit(text, "2026-12-29", "00:30", "US")["status"], "closed")

    def test_year_end_suspends_only_japans_table(self):
        text = "Mon 17:00 - 23:00; Tue 17:00 - 23:00"
        self.assertEqual(at_visit(text, "2026-12-29", "20:00", "US")["status"], "open")
        self.assertEqual(at_visit(text, "2026-12-29", "20:00")["reason"],
                         "year_end_hours_unconfirmed")

    def test_a_day_off_stays_one_in_the_first_days_of_january(self):
        text = "星期一，星期二，星期三，星期四，星期五，星期六 17:00 - 23:00 節假日 17:00 - 22:00 星期日 公休日"
        self.assertEqual(at_visit(text, "2027-01-03", "18:00")["reason"], "listed_closing_day")
        self.assertEqual(at_visit(text, "2027-01-02", "18:00")["reason"], "year_end_hours_unconfirmed")
        december = text.replace("星期日 公休日", "星期日 17:00 - 23:00").replace("星期三，", "") + " 星期三 公休日"
        self.assertEqual(at_visit(december, "2026-12-30", "18:00")["reason"], "year_end_hours_unconfirmed")

    def test_a_place_open_all_day_is_open_at_any_hour(self):
        for text in ("星期一，星期五，節假日 24小時營業 【營業時間變更通知】 12月24日 0:00～10:45", "月・金 24時間営業", "Mon Open 24 hours; Fri Open 24 hours"):
            for clock in ("03:00", "23:30"):
                self.assertEqual(self.status(text, clock), "open", (text, clock))
        self.assertEqual(self.status("月 24時間営業 金 11:00 - 20:00", "23:30"), "closed")

    def test_a_lunch_counter_is_closed_on_any_evening(self):
        lunch = "星期一，星期二，星期三，星期四，星期五 08:15 - 14:30 星期六，星期日，節假日 公休日"
        self.assertEqual(at_visit(lunch, "2026-12-30", "18:00")["status"], "closed")
        self.assertEqual(at_visit(lunch, "2026-12-30", "12:00")["reason"], "year_end_hours_unconfirmed")

    def test_part_of_a_week_can_only_say_open(self):
        def status(day, clock):
            return restaurant_visit({}, {"google": {"some_hours": "Sun 12:00-23:30"}}, day, clock, "GB")["status"]
        self.assertEqual(status("2027-01-10", "13:00"), "open")
        self.assertEqual(status("2027-01-10", "09:00"), "unknown")
        self.assertEqual(status("2027-01-11", "13:00"), "unknown")

    def test_the_whole_week_of_the_map_counts_when_the_page_has_none(self):
        week = {"google": {"hours": "Mon closed / " + " / ".join(f"{day} 11:00-19:00" for day in ("Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))}}
        def visit(info, day, clock, row=None):
            return restaurant_visit(row or {}, info, day, clock, "FR")
        self.assertEqual(visit(week, "2027-01-12", "12:00")["status"], "open")  # a Tuesday
        self.assertEqual(visit(week, "2027-01-12", "21:00")["status"], "closed")
        self.assertEqual(visit(week, "2027-01-11", "12:00")["status"], "closed")
        for own in ({"info": {**week, "hours": "Tue 18:00-23:00"}}, {"info": week, "row": {"hours": "Tue 18:00-23:00"}}):
            self.assertEqual(visit(day="2027-01-12", clock="21:00", **own)["status"], "open")  # the page of the place comes first

    def test_a_table_on_sale_beats_the_week_of_the_map_but_not_the_page(self):
        row, week = {"available_times": ["20:00"]}, "Tue 11:00-19:00"
        for info, status in (({"google": {"hours": week}}, "open"), ({"hours": week}, "closed")):
            self.assertEqual(with_seat(restaurant_visit(row, info, "2027-01-12", "20:00", "FR"), row, "20:00")["status"], status)

    def test_missing_hours_or_time_say_nothing(self):
        self.assertEqual(self.status(None, "20:00"), "unknown")
        self.assertIsNone(at_visit(EVENING, FRIDAY, None))


class OfferTest(PassCase):
    def setUp(self):
        super().setUp()
        seats = patch.object(tabelog.TabelogCatalog, "batch_availability_status", return_value={})
        seats.start()
        self.addCleanup(seats.stop)

    def visit(self, host, closed, seats=(), unknown=(), **options):
        def detail(args):
            number = int(args.url.rstrip("/").rsplit("/", 1)[1])
            hours = None if number in unknown else EVENING if number in closed else "11:00 - 23:00"
            return {**base.OverlapTest.detail(args), "hours": hours}

        rows = [{**base.row(i), "available_times": ["15:00"] if i in seats else []} for i in range(1, 21)]
        with patch("tabetai.providers.adapters.tabelog.TabelogCatalog.availability_slots", return_value=[]):
            return self.run_pass(host, detail=detail, rows=rows, date=FRIDAY, time="15:00", now=True, **options)[0]

    def test_closed_places_are_left_out_unless_a_seat_is_confirmed(self):
        host = Host(lambda d: list(range(d["count"])))
        result = self.visit(host, closed={1, 2, 9}, seats={2})
        cards = [int(r["name"].split()[-1]) for r in result["restaurants"]]
        self.assertNotIn(1, cards)
        self.assertIn(2, cards)
        self.assertEqual(len(cards), 5)
        self.assertGreaterEqual(result["discovery"]["closed_at_visit"], 1)
        self.assertTrue(all(r["open_then"]["status"] == "open" or r["requested_slot"] == "available"
                            for r in result["restaurants"]))

    def test_a_place_the_map_closes_that_day_gives_its_card_to_the_next(self):
        class Map(GoogleFacts):
            def _find(self, url, place, listed=None):
                time.sleep(0.2)  # later than the detail pages
                shut = int(url.rstrip("/").rsplit("/", 1)[1]) in (1, 3)
                return {"dated_hours": {FRIDAY: {"status": "closed"}}} if shut else {}

        with patch("tabetai.providers.adapters.tabelog.TabelogCatalog.availability_slots", return_value=[]):
            result = self.run_pass(Host(lambda d: list(range(d["count"]))), date=FRIDAY, time="19:00",
                                   google=Map(lambda *_: [], lambda *_: []))[0]
        cards = [int(r["name"].split()[-1]) for r in result["restaurants"]]
        self.assertEqual((len(cards), {1, 3} & set(cards)), (5, set()))

    def test_unconfirmed_hours_are_left_out_when_going_now(self):
        host = Host(lambda d: list(range(d["count"])))
        result = self.visit(host, closed=(), unknown={1, 2, 3})
        cards = [int(r["name"].split()[-1]) for r in result["restaurants"]]
        self.assertTrue(cards and not ({1, 2, 3} & set(cards)))
        self.assertTrue(all(r["open_then"]["status"] == "open" for r in result["restaurants"]))

    def test_all_unconfirmed_returns_no_cards_or_host_request(self):
        host = Host(lambda d: list(range(d["count"])))
        result = self.visit(host, closed=(), unknown=set(range(1, 21)))
        self.assertEqual(result["restaurants"], [])
        self.assertFalse(host.asked)
        self.assertTrue(result["discovery"]["hours_unconfirmed"])
        self.assertGreater(result["discovery"]["unconfirmed_at_visit"], 0)

    def test_unread_places_with_a_seat_come_before_the_others(self):
        host = Host(lambda d: list(range(d["count"])))
        self.visit(host, closed=(), seats={18, 19})
        rest = [bool(c.get("available_times")) for c in host.asked["decision"]["candidates"]]
        self.assertEqual(rest, sorted(rest, reverse=True))
