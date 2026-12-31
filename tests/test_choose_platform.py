"""One restaurant on several platforms: the user picks where to book. "Not open yet" is not "full"."""

import io
import json
import re
import sys
from argparse import Namespace
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.booking_compare import compare_booking
from tabetai.cli import main
from tabetai.domain.booking_points import points
from tabetai.presentation.muse.sellers import render_sellers
from tabetai.providers import registry
from tabetai.providers.adapters import booking, hotpepper

PLACE = {"name": "見本亭 銀座店", "telephone": "03-0000-1111", "geo": {"lat": 35.67, "lng": 139.76}}
URLS = {"tabelog": "https://tabelog.com/tokyo/A1301/A130101/13000001/", "ikyu": "https://restaurant.ikyu.com/100001/",
        "hotpepper": "https://www.hotpepper.jp/strJ000000001/", "tablecheck": "https://www.tablecheck.com/mihontei/reserve"}
DAY = "2027-01-19"


class Shop:
    def __init__(self, name, listed=True):
        self.url, self.listed, self.searched = URLS[name], listed, 0

    def search(self, query):
        self.searched += 1
        return [{"name": PLACE["name"], "url": self.url}] if self.listed else []

    def restaurant_id(self, url):
        return url if url == self.url else None

    def detail(self, url, locale="tw"):
        return {**PLACE, "url": self.url}

    identity = lambda self, row, locale="tw": self.detail(row["url"])


def seat(**form):
    return lambda args: {"slot_available": True, "slots": ["19:00"], "date": args.date, "people": args.people, "time": args.time,
                         "form_url": "https://example.com/form", "form": form}


def check(status, **more):
    return lambda args: {"slot_available": None, "slots": [], "date": args.date, "people": args.people, "time": args.time,
                         "availability_status": status, "form": {}, **more}


def compare(checks, shops=None, **options):
    shops = shops or {name: Shop(name) for name in checks}
    args = Namespace(url=URLS["tabelog"], date=DAY, time="19:00", people=2, locale="tw", area="銀座")
    return compare_booking(args, providers={n: (shops[n], c) for n, c in checks.items()}, primary="tabelog", **options)


class ChoicesTest(TestCase):
    def test_each_platform_with_the_seat_is_one_choice(self):
        found = compare({
            "tabelog": seat(login_required=False, free_cancellation_deadline="2027-01-18 19:00 JST"),
            "hotpepper": lambda a: {**seat(login_required=True)(a), "course_required": True},
            "ikyu": check("unavailable", slot_available=False),
        })["choices"]
        self.assertEqual([c["provider"] for c in found], ["tabelog", "hotpepper"])
        first, second = found
        self.assertEqual((first["free_until"], first["login_required"], first["points"]["amount"]), ("2027-01-18 19:00 JST", False, 100))
        self.assertEqual((second["login_required"], second["course_required"], second["points"]["amount"]), (True, True, 100))
        self.assertNotIn("free_until", second)

    def test_a_request_is_a_later_choice_and_says_so(self):
        found = compare({"tabelog": check("request_only", to_confirm=["send_request", "phone"]), "ikyu": seat()})["choices"]
        self.assertEqual([(c["provider"], c["request"]) for c in found], [("ikyu", False), ("tabelog", True)])

    def test_a_day_with_seats_and_no_answer_for_the_time_comes_last(self):
        found = compare({"tabelog": check("date_only", date_available=True), "tablecheck": check("request_only", to_confirm=["send_request"]),
                         "ikyu": seat()})
        self.assertEqual([(c["provider"], c.get("day_only")) for c in found["choices"]], [("ikyu", None), ("tablecheck", None), ("tabelog", True)])
        self.assertEqual(found["available_providers"], ["ikyu"])

    def test_a_full_time_or_a_phone_only_day_is_no_choice(self):
        found = compare({"tabelog": check("unavailable", date_available=True, slot_available=False),
                         "hotpepper": check("phone_only", to_confirm=["phone"]), "ikyu": seat()})["choices"]
        self.assertEqual([c["provider"] for c in found], ["ikyu"])

    def test_a_day_that_is_not_open_yet_is_reported_apart(self):
        found = compare({"tabelog": check("not_open_yet", open_until="2027-01-10"), "ikyu": seat()})
        self.assertEqual([c["provider"] for c in found["choices"]], ["ikyu"])
        self.assertEqual(found["not_open_yet"], {"tabelog": "2027-01-10"})
        self.assertEqual(found["providers"]["tabelog"]["seats"]["state"], "not_open_yet")

    def test_a_known_page_is_read_without_a_search(self):
        shops = {"tabelog": Shop("tabelog"), "ikyu": Shop("ikyu", listed=False), "hotpepper": Shop("hotpepper")}
        found = compare({n: seat() for n in shops}, shops, links={"ikyu": URLS["ikyu"], "hotpepper": "https://www.hotpepper.jp/strJ000000009/"})
        self.assertEqual(len(found["choices"]), 3)
        self.assertEqual((shops["ikyu"].searched, shops["hotpepper"].searched), (0, 1))  # a wrong link still gets a search


class PointsTest(TestCase):
    def test_each_platform_has_its_own_points_and_hours(self):
        def amount(provider, time):
            return points(provider, 2, time)["amount"]
        self.assertEqual([amount("tabelog", t) for t in ("12:00", "15:30", "19:00")], [20, 20, 100])
        self.assertEqual([amount("hotpepper", t) for t in ("12:00", "15:30", "19:00")], [20, 100, 100])
        self.assertEqual([amount("tabelog", None), amount("ikyu", "19:00"), amount("tablecheck", "19:00")], [None] * 3)
        self.assertIsNone(points("opentable", 2, "19:00"))
        self.assertTrue(points("tabelog", 2, "19:00")["some_shops_only"])


class NotOpenTest(TestCase):
    ARGS = dict(url=URLS["tabelog"], id=None, time="19:00", people=2, locale="tw", plan_id=None)

    def tabelog(self, day, dates, seated=(), slots=()):
        def around(_id, near, *_args, **_more):
            if isinstance(seated, Exception):
                raise seated
            return ["18:00"] if near in seated else []
        with patch.object(booking, "vacancy_slots", return_value=list(slots)), patch.object(booking, "vacancy_dates", return_value=dates), \
                patch("tabetai.providers.adapters.tabelog.availability_slots", around), \
                patch("tabetai.providers.adapters.tabelog.detail", return_value={}):
            return booking.booking_check(Namespace(**self.ARGS, date=day))

    def test_a_day_after_the_tabelog_calendar(self):
        dates = [{"date": "2027-02-27", "available": True, "status": 2}, {"date": "2027-02-28", "available": False, "status": 0}]
        found = self.tabelog("2027-04-20", dates)
        # The calendar always ends there, so its end is no day to tell the user.
        self.assertEqual((found["availability_status"], found.get("open_until"), found["slot_available"]), ("not_open_yet", None, None))
        self.assertNotIn("availability_status", self.tabelog("2027-02-28", dates))
        # A shop with no open day at all may not take bookings online.
        self.assertNotIn("availability_status", self.tabelog("2027-04-20", [{**d, "available": False} for d in dates]))

    def test_a_shop_may_sell_further_than_the_tabelog_calendar(self):
        dates = [{"date": "2027-02-27", "available": True, "status": 2}, {"date": "2027-02-28", "available": False, "status": 0}]
        full = self.tabelog("2027-03-01", dates, seated={"2027-03-02"})
        self.assertEqual((full["slot_available"], full.get("availability_status")), (False, None))
        other_time = self.tabelog("2027-03-01", dates, slots=[{"time": "12:00", "form_url": None}])
        self.assertEqual((other_time["slot_available"], other_time.get("availability_status")), (False, None))
        # The last days on sale, or an answer that failed: neither full nor closed is proven.
        for seated in ({"2027-03-30"}, OSError("slow")):
            unclear = self.tabelog("2027-03-31", dates, seated=seated)
            self.assertEqual((unclear["slot_available"], unclear["availability_status"]), (None, "not_checked"))

    def test_closed_days_are_no_nearby_dates(self):
        marks = [{"year": 2027, "month": 1, "day": n + 1, "available": n} for n in range(5)]
        with patch.object(booking, "_calendar", return_value={"list": marks}):
            self.assertEqual([1, 2], [d["status"] for d in booking.vacancy_dates("1") if d["available"]])

    def test_a_day_not_open_yet_needs_no_last_day(self):
        found = compare({"tabelog": check("not_open_yet"), "ikyu": seat()})
        self.assertEqual(found["not_open_yet"], {"tabelog": None})

    def test_a_day_after_the_hot_pepper_calendar(self):
        def found(day, mark="◎"):
            page = f'<a href="/strJ000000001/course/rpn2/?RDT=20270228"><p class="cellMark">{mark}</p></a>'
            shop = hotpepper.HotPepperCatalog(web_fetch_fn=lambda *a: "", web_xhr_fn=lambda *a: page)
            return hotpepper.booking_check(Namespace(**{**self.ARGS, "url": URLS["hotpepper"]}, date=day), catalog=shop)
        late = found("2027-03-15")
        self.assertEqual((late["availability_status"], late["open_until"]), ("not_open_yet", "2027-02-28"))
        self.assertNotEqual(found("2027-02-27")["availability_status"], "not_open_yet")
        self.assertNotEqual(found("2027-03-15", "×")["availability_status"], "not_open_yet")


    def test_hot_pepper_answers_a_far_month_with_the_current_one(self):
        def page(origin, url):
            days = ("20270131", "20270215", "20270228") if "CDT=202701" in url else ("20261227", "20270131")
            return "".join(f'<a href="/strJ000000001/course/rpn2/?RDT={d}"><p class="cellMark">◎</p></a>' for d in days)
        shop = hotpepper.HotPepperCatalog(web_fetch_fn=lambda *a: "", web_xhr_fn=page)
        def found(day):
            return hotpepper.booking_check(Namespace(**{**self.ARGS, "url": URLS["hotpepper"]}, date=day), catalog=shop)
        self.assertEqual(found("2027-05-15")["open_until"], "2027-02-28")
        self.assertEqual((found("2027-02-15")["date_available"], found("2027-02-15").get("open_until")), (True, None))


class CardTest(TestCase):
    FOUND = {"venue": {"name": "見本亭 <銀座>"}, "date": DAY, "time": "19:00", "people": 2, "not_open_yet": {"ikyu": "2027-01-10"}, "choices": [
        {"provider": "tabelog", "request": False, "login_required": False, "free_until": "2027-01-18 19:00 JST", "points": points("tabelog", 2, "19:00")},
        {"provider": "tablecheck", "request": True, "login_required": True, "course_required": True, "points": points("tablecheck", 2, "19:00")}]}

    def test_every_language_shows_the_facts_and_the_party_size(self):
        for lang in ("zh-TW", "en", "ja", "ko", "zh-CN"):
            page = render_sellers(Namespace(lang=lang), self.FOUND, {"tabelog": "Tabelog", "tablecheck": "TableCheck", "ikyu": "一休.com"})
            for text in ("見本亭 &lt;銀座&gt;", "Tabelog", "TableCheck", "一休.com", "100", "1/18 19:00 JST", "1/10"):
                self.assertIn(text, page)
            self.assertEqual(page.count('class="guest-btn"'), 2)
            self.assertNotIn("見本亭 <銀座>", page)  # nor in the script, which keeps the choice under this name
            page = render_sellers(Namespace(lang=lang), {**self.FOUND, "not_open_yet": {"ikyu": None}}, {"ikyu": "一休.com"})
            self.assertIn("一休.com", page)
            self.assertNotIn("None", page)

    def test_a_platform_has_one_pill_and_the_rest_in_notes(self):
        page = render_sellers(Namespace(lang="en"), self.FOUND, {"tabelog": "Tabelog", "tablecheck": "TableCheck"}).split("<script>(function(){var D=")[0]
        tabelog, tablecheck = page.split('class="sell-row"')[1:]
        pills = lambda row: re.findall(r'<span class="pill [^"]*">([^<]+)</span>', row)
        self.assertEqual((pills(tabelog), pills(tablecheck)), (["19:00 bookable"], ["Request only"]))
        self.assertIn("<b>Meal</b> · Course required", tablecheck)
        self.assertRegex(tablecheck, r"<b>Login</b> · required<span data-asked> · earns TC Points at some restaurants</span>")
        self.assertIn('<span data-asked>earns about 100 V Point at some restaurants</span><span data-asked="no" hidden>not needed</span>', tabelog)
        self.assertEqual(page.count("show them before you confirm"), 1)

    def test_an_unconfirmed_time_is_not_called_bookable(self):
        choice = {"provider": "hotpepper", "request": False, "day_only": True}
        for lang, bookable in (("zh-TW", "19:00可訂"), ("en", "19:00 bookable"), ("ja", "19:00予約可"), ("ko", "19:00 예약 가능"), ("zh-CN", "19:00可订")):
            page = render_sellers(Namespace(lang=lang), {**self.FOUND, "choices": [choice]}, {"hotpepper": "Hot Pepper"})
            facts = page.split('class="sell-row"')[1].split('sell-foot')[0]
            self.assertIn("19:00", facts)
            self.assertIn("Hot Pepper", facts)
            self.assertNotIn(bookable, facts)

    def run_main(self, checks):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as out:
            card, summary = Path(tmp, "p.html"), Path(tmp, "s.json")
            row = {"url": URLS["tabelog"], "place": None, "also_on": [{"provider": "ikyu", "url": URLS["ikyu"]}]}
            summary.write_text(json.dumps({"restaurants": [row], "more_restaurants": []}), encoding="utf-8")
            shops = {n: Shop(n) for n in checks}
            with patch.object(registry, "booking_sources", return_value={n: (shops[n], c) for n, c in checks.items()}):
                main(["booking-check", "--url", URLS["tabelog"], "--also", "all", "--date", DAY, "--time", "19:00", "--people", "2",
                      "--summary", str(summary), "--card", str(card), "--lang", "en"])
            return json.loads(out.getvalue()), card.is_file(), shops

    def test_a_card_only_when_there_is_something_to_choose(self):
        found, written, shops = self.run_main({"tabelog": seat(), "ikyu": seat()})
        self.assertTrue(written and found["card"].endswith("p.html"))
        self.assertEqual(shops["ikyu"].searched, 0)
        found, written, _ = self.run_main({"tabelog": seat(), "ikyu": check("unavailable", slot_available=False)})
        self.assertEqual((written, "card" in found), (False, False))
