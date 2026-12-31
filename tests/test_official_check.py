"""Seats on a restaurant's own site: the right branch, real seats, and never a submission."""

import json
import sys
from argparse import Namespace
from contextlib import redirect_stdout
from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.integration.official_check import official_check, platform_reader
from tabetai.cli import main
from tabetai.domain.venue import proven_by_contact
from tabetai.providers.adapters import official_site, resty, toreta
from tabetai.providers.transport import plain
from tabetai.providers.transport.cooldown import Cooldown
from tabetai.providers.transport.errors import status_error

DAY = (date.today() + timedelta(days=20)).isoformat()
HOME = "https://www.sample.example/"
SHOP = "https://booking.resty.jp/webrsv/search/s000000001/{}"
PLACE = {"name": "見本亭 銀座", "telephone": "+81-3-0000-1111", "address": "東京都中央区銀座1-2-3 見本ビル ６Ｆ",
         "official_url": HOME, "url": "https://tabelog.com/tw/tokyo/A1301/A130101/13000001/"}


def branch(number, name, phone, address="東京都中央区銀座1-2-3 見本ビル 6F"):
    link = f'<a href="https://booking.resebook.jp/webrsv/search/s000000001/{number}">'
    return f'<dt>{link}{name}</a></dt><dd>104-0061　{address}　{phone}<span>{link}<img alt="予約"></a></span></dd>'


LIST = (branch(11, "見本亭 銀座", "03-0000-1111") + branch(12, "見本 上野店", "03-0000-2222", "東京都台東区上野4-5-6 1F")
        + "<!--" + branch(13, "見本亭 銀座", "03-0000-1111") + "-->")


def shop_page(name="株式見本亭　銀座", phone="03-0000-1111", address="東京都中央区銀座1-2-3見本ビル6階", most=10, last=None):
    last = last or (date.today() + timedelta(days=60)).isoformat()
    data = [{"shopinfo": 1, "config": 2, "period": 3, "seat": 4},
            {"shopname": 5, "telno": 6, "address": 7}, {"minpersonnum": 8, "maxpersonnum": 9, "noticefromshop": 10},
            {"mindate": 11, "maxdate": 12}, {"sheetctid": 8, "sheetctnamewebrsv": 13},
            name, phone, address, 2, most, "<b>別途５％のサービス料</b>\n\n<br>コースはお電話で",
            date.today().isoformat(), last, "テーブル個室"]
    return f'<script type="application/json" id="__NUXT_DATA__">{json.dumps(data, ensure_ascii=False)}</script>'


def stocks(**sets):
    times = [{"time": t.replace("_", ":").strip("t"), "sets": n} for t, n in sets.items()]
    return json.dumps({"stocks": [{"headcount": 2, "times": times}, {"headcount": 3, "times": []}]})


class OfficialCheckTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict("os.environ", {"TABETAI_CACHE_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def check(self, pages, place=PLACE, platforms=None, **options):
        self.asked = []

        def fetch(url, **_):
            self.asked.append(url)
            page = next((page for part, page in pages.items() if part in url), None)
            if isinstance(page, Exception):
                raise page
            if page is None:
                raise status_error(url, 404, "missing")
            return page
        args = Namespace(**{**dict(url=place["url"], date=DAY, time="18:00", people=2, locale="tw"), **options})
        readers = {"resty": lambda *a: resty.check(*a, fetch=fetch), "toreta": lambda *a: toreta.check(*a, get_json=lambda url, cache=True: json.loads(fetch(url))),
                   **{name: platform_reader(*pair) for name, pair in (platforms or {}).items()}}
        return official_check(args, place=place, find=lambda url, venue: official_site.booking_links(url, venue, fetch),
                              readers=readers)

    def pages(self, *, sets=None, **page):
        return {"stocks": stocks(**(sets or {"t17_30": 0, "t18_00": 2})), "webrsv/search": shop_page(**page), "sample": LIST}

    def test_a_free_seat_comes_with_a_filled_in_link_and_nothing_is_sent(self):
        found = self.check(self.pages())
        self.assertEqual((found["state"], found["slot_available"]), ("exact_available", True))
        self.assertEqual(found["form_url"], SHOP.format(11) + f"?date={DAY}&time=18%3A00&adults=2")
        self.assertEqual([s["time"] for s in found["slots"]], ["18:00"])
        self.assertEqual((found["match"]["by"], found["match"]["phone"]), ("phone", "03-0000-1111"))
        self.assertEqual(found["house_rules"], "別途５％のサービス料\nコースはお電話で")
        self.assertIn("nothing was booked", found["note"])
        self.assertNotIn("The user opens", found["note"])
        self.assertEqual(len(self.asked), 3)
        self.assertFalse([url for url in self.asked if "/times" in url or "pre-book" in url or "/entry" in url])

    def test_each_answer_has_its_own_state(self):
        for sets, time, state, times in (
            ({"t14_00": 1, "t18_00": 0}, "18:00", "nearby_available", ["14:00"]),
            ({"t14_00": 0, "t18_00": 0}, "18:00", "unavailable", []),
            ({"t14_00": 1, "t18_00": 1}, None, "day_available", ["14:00", "18:00"]),
        ):
            found = self.check(self.pages(sets=sets), time=time)
            self.assertEqual((found["state"], [s["time"] for s in found["slots"]]), (state, times))
        self.assertEqual(self.check(self.pages(), people=3)["state"], "not_bookable_that_day")
        self.assertEqual(self.check(self.pages(most=None), people=9)["state"], "unsupported_party")
        self.assertEqual(self.check({**self.pages(), "stocks": "{}"})["state"], "failed")

    def test_a_party_or_day_the_site_does_not_take_asks_for_no_seats(self):
        for options, page, state in (({"people": 11}, {}, "unsupported_party"),
                                     ({}, {"last": date.today().isoformat()}, "not_bookable_that_day")):
            found = self.check(self.pages(**page), **options)
            self.assertEqual((found["state"], found["phone"], found["slots"]), (state, "03-0000-1111", []))
            self.assertFalse([url for url in self.asked if "stocks" in url])

    def test_another_branch_is_never_offered(self):
        other = {**PLACE, "name": "見本 新宿店", "telephone": "03-0000-3333", "address": "東京都新宿区新宿7-8-9 2F"}
        found = self.check(self.pages(), other)
        self.assertEqual((found["state"], found["official_url"], found["phone"]),
                         ("branch_not_proven", HOME, "03-0000-3333"))
        self.assertNotIn("form_url", found)
        found = self.check(self.pages(name="見本 上野店", phone="03-0000-2222", address="東京都台東区上野4-5-6 1F"))
        self.assertEqual((found["state"], found["slots"]), ("branch_not_proven", []))
        self.assertFalse([url for url in self.asked if "stocks" in url])

    def test_a_place_with_only_a_booking_number_is_found_by_its_address(self):
        chain = branch(12, "見本 上野店", "03-0000-2222", "東京都台東区上野4-5-6 1F") + branch(14, "見本 新宿店", "03-0000-4444",
                                                                                "東京都新宿区新宿7-8-9 2F")
        place = {**PLACE, "name": "見本 新宿", "telephone": "050-0000-0000", "address": "東京都新宿区新宿7-8-9 見本館 2F"}
        page = {"name": "見本　新宿店", "phone": "03-0000-4444", "address": "東京都新宿区新宿7-8-9見本館2階"}
        found = self.check({**self.pages(**page), "sample": chain}, place)
        self.assertEqual((found["state"], found["match"]["by"], found["phone"]), ("exact_available", "address", "03-0000-4444"))
        self.assertIn("/14?", found["form_url"])

    def test_two_shops_of_one_brand_at_one_address_are_not_guessed(self):
        both = branch(21, "見本亭 銀座", "03-0000-1111") + branch(22, "見本亭ステーキ 銀座", "03-0000-9999")
        pages = {"/s000000001/21": shop_page(), "/s000000001/22": shop_page("見本亭ステーキ　銀座", "03-0000-9999"),
                 "stocks": stocks(t18_00=1), "sample": both}
        self.assertEqual(self.check(pages, {**PLACE, "name": "見本亭", "telephone": "050-0000-0000"})["state"], "branch_not_proven")
        found = self.check(pages, {**PLACE, "name": "見本亭", "telephone": "03-0000-9999"})
        self.assertEqual((found["state"], found["phone"]), ("exact_available", "03-0000-9999"))

    def test_the_booking_page_is_found_one_link_away_on_the_same_site(self):
        home = '<a href="/reserve/">ご予約</a><a href="https://other.example/reserve">予約</a><a href="/menu/">menu</a>'
        pages = {"stocks": stocks(t18_00=1), "webrsv/search": shop_page(), "/reserve/": LIST, "sample": home}
        self.assertEqual(self.check(pages)["state"], "exact_available")
        self.assertEqual(self.asked[:2], [HOME, HOME + "reserve/"])
        self.assertFalse([url for url in self.asked if "other.example" in url])

    def test_a_site_that_cannot_be_used_still_gives_its_link_and_phone(self):
        for pages, state in (({"sample": "<p>お電話で</p>"}, "no_booking_page"),
                             ({"sample": status_error("", 500, "down")}, "failed")):
            found = self.check(pages)
            self.assertEqual((found["state"], found["official_url"], found["phone"]), (state, HOME, "+81-3-0000-1111"))
        found = self.check({}, {**PLACE, "official_url": None})
        self.assertEqual((found["state"], self.asked), ("no_official_site", []))

    def test_a_refusal_stops_and_the_next_check_asks_nothing(self):
        pages = {**self.pages(), "stocks": status_error("", 403, "no")}
        self.assertEqual(self.check(pages)["state"], "refused")
        self.assertTrue(Cooldown("resty").refused())
        again = self.check(self.pages())
        self.assertEqual((again["state"], again["phone"]), ("refused", "+81-3-0000-1111"))
        self.assertEqual(again["official_url"], HOME)
        self.assertFalse([url for url in self.asked if "resty" in url or "ebica" in url])


    def test_each_kind_of_page_says_what_its_link_fills_in(self):
        for kind, filled in (("search", ["date", "time", "people"]), ("vacant", ["people"]), ("plan_search", ["people"])):
            link = f'<a href="https://booking.ebica.jp/webrsv/{kind}/e000000001/31?isfixshop=true">予約</a>'
            found = self.check({"stocks": stocks(t18_00=1), "/webrsv/": shop_page(), "sample": link})
            self.assertEqual((found["state"], found["prefilled"]), ("exact_available", filled))
            self.assertTrue(found["form_url"].startswith(f"https://booking.ebica.jp/webrsv/{kind}/e000000001/31?date="))

    def test_a_calendar_page_keeps_its_house_rules(self):
        page = shop_page().replace("noticefromshop", "book_notice")
        link = '<a href="https://booking.ebica.jp/webrsv/vacant/e000000001/31">予約</a>'
        found = self.check({"stocks": stocks(t18_00=1), "/webrsv/": page, "sample": link})
        self.assertIn("別途５％のサービス料", found["house_rules"])

    def platform(self, name="見本亭 銀座", phone="03-0000-1111", slots=("18:00",)):
        geo = {"lat": 35.67, "lng": 139.76}
        self.checked = []

        class Catalog:
            restaurant_id = staticmethod(lambda url: url.rstrip("/").split("/")[-1])
            detail = staticmethod(lambda url, locale: {"name": name, "telephone": phone, "geo": geo, "url": url})

        def seats(args):
            self.checked.append(args.url)
            return {"date": DAY, "time": args.time, "people": args.people, "times_status": "shown",
                    "slots": [{"time": t, "form_url": args.url + "?t=" + t} for t in slots],
                    "slot_available": args.time in slots, "form_url": args.url + "/form"}
        return (Catalog, seats), {**PLACE, "geo": geo}

    def test_a_platform_linked_from_the_site_is_checked_by_its_own_reader(self):
        for name, link, page in (
            ("tablecheck", "https://www.tablecheck.com/ja/mihon-ginza/reserve/landing", "https://www.tablecheck.com/en/shops/mihon-ginza"),
            ("tablecheck", "https:\\/\\/www.tablecheck.com\\/shops\\/mihon-ginza\\/reserve", "https://www.tablecheck.com/en/shops/mihon-ginza"),
            ("hotpepper", "https://www.hotpepper.jp/strJ000000009/yoyaku/hpds/?ROUTE_KBN=20", "https://www.hotpepper.jp/strJ000000009/"),
            ("ikyu", "https://restaurant.ikyu.com/100009?utm=x", "https://restaurant.ikyu.com/100009/"),
        ):
            pair, place = self.platform()
            found = self.check({"sample": f'<a href="{link}">予約</a>'}, place, {name: pair})
            self.assertEqual((found["state"], found["system"], self.checked), ("exact_available", name, [page]))
            self.assertEqual([s["time"] for s in found["slots"]], ["18:00"])

    def test_another_restaurant_on_a_platform_is_not_checked(self):
        pair, place = self.platform(name="MIHONTEI")
        found = self.check({"sample": '<a href="https://www.tablecheck.com/shops/mihon/reserve">予約</a>'}, place, {"tablecheck": pair})
        self.assertEqual(found["state"], "branch_not_proven")  # the same phone alone
        pair, place = self.platform(name="別の店", phone="03-0000-7777")
        found = self.check({"sample": '<a href="https://www.tablecheck.com/shops/other/reserve">予約</a>'}, place, {"tablecheck": pair})
        self.assertEqual((found["state"], self.checked), ("branch_not_proven", []))

    def test_a_full_platform_does_not_hide_a_seat_on_the_next_one(self):
        pair, place = self.platform(slots=())
        home = LIST + '<a href="https://www.tablecheck.com/shops/mihon/reserve">予約</a>'
        found = self.check({**self.pages(), "sample": home}, place, {"tablecheck": pair})
        self.assertEqual((found["state"], found["system"]), ("exact_available", "resty"))
        found = self.check({**self.pages(sets={"t18_00": 0}), "sample": home}, place, {"tablecheck": pair})
        self.assertEqual((found["state"], len(self.checked)), ("unavailable", 1))

    def test_a_system_without_a_reader_gives_its_link_for_a_single_restaurant_only(self):
        link = '<a href="https://omakase.in/ja/r/ab123456">予約</a>'
        found = self.check({"sample": link + "TEL 03-0000-1111 / FAX 03-0000-5555"})
        self.assertEqual((found["state"], found["form_url"], found["slot_available"]),
                         ("seats_not_read", "https://omakase.in/ja/r/ab123456", None))
        self.assertEqual(self.asked, [HOME])
        for page in (link, link + "銀座 03-0000-1111 上野 03-0000-2222",
                     link + '03-0000-1111 <a href="https://omakase.in/r/cd999999">上野</a>',
                     link + "03-0000-1111" + "".join(  # a chain that names its other shops only by links
                         f'<a href="https://www.hotpepper.jp/strJ00000000{n}/">予約</a>' for n in range(1, 6))):
            pair, _ = self.platform(name="別の店", phone="03-0000-7777")
            self.assertEqual(self.check({"sample": page}, platforms={"hotpepper": pair})["state"], "branch_not_proven", page)

    def test_booking_sites_left_out_on_purpose_are_never_offered(self):
        agent = '<a href="https://autoreserve.com/ja/restaurants/Ab12">予約</a> ' \
                '<a href="https://res-reserve.com/ja/restaurants/mihon">予約</a> ' \
                '<a href="https://r.gnavi.co.jp/a123456/">予約</a> TEL 03-0000-1111 '
        found = self.check({"sample": agent})
        self.assertEqual((found["state"], found["phone"], found["official_url"]), ("no_booking_page", PLACE["telephone"], HOME))
        found = self.check({"sample": agent + '<a href="https://omakase.in/ja/r/ab123456">予約</a>'})
        self.assertEqual((found["system"], "others" in found), ("omakase", False))

    def test_a_toreta_page_proves_its_branch_and_then_gives_its_seats(self):
        home = '<a href="https://yoyaku.toreta.in/mihon/#/">予約</a>'
        days = [[{"start_time": 64800}] if n == int(DAY[-2:]) else [] for n in range(1, 33)]
        for phone, state, reads in (("03-0000-1111", "exact_available", 2), ("03-0000-2222", "branch_not_proven", 1)):
            shop = {"key": "k1", "restaurant_name": "見本亭 銀座", "restaurant_tel": phone,
                    "restaurant_min_seats": "1", "restaurant_max_seats": "6"}
            found = self.check({"contents.json": json.dumps({"restaurant": shop}),
                                "days.json": json.dumps({"result": {"days": days}}), "sample": home})
            self.assertEqual((found["state"], len(self.asked)), (state, 1 + reads))
            self.assertFalse([url for url in self.asked if "temporary" in url])

    def test_a_missing_second_page_does_not_end_the_search(self):
        home = '<a href="/reserve/">予約</a><a href="/yoyaku/">予約</a>'
        pages = {"/reserve/": status_error("", 404, "gone"), "/yoyaku/": LIST, **self.pages(), "sample": home}
        self.assertEqual(self.check(pages)["state"], "exact_available")

    def test_many_branches_without_a_clue_are_not_read_one_by_one(self):
        links = "".join(f'<a href="https://booking.ebica.jp/webrsv/search/e000000001/{n}">予約</a>' for n in range(31, 39))
        self.assertEqual(self.check({"sample": links})["state"], "branch_not_proven")
        self.assertEqual(self.asked, [HOME])


class CommandTest(TestCase):
    def test_the_command_reads_the_picked_page_first(self):
        out = StringIO()
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"TABETAI_CACHE_DIR": tmp}), \
                patch("tabetai.providers.adapters.tabelog.detail", return_value={**PLACE, "official_url": None}), \
                redirect_stdout(out):
            main(["official-check", "--url", PLACE["url"], "--date", DAY, "--time", "18:00"])
        found = json.loads(out.getvalue())
        self.assertEqual((found["state"], found["phone"], found["people"]), ("no_official_site", PLACE["telephone"], 2))

    def test_the_command_reads_toreta_seats(self):
        with patch("tabetai.application.integration.official_check.official_check", return_value={}) as check, \
                patch("tabetai.providers.adapters.tabelog.detail", return_value=PLACE), redirect_stdout(StringIO()):
            main(["official-check", "--url", PLACE["url"], "--date", DAY])
        readers = check.call_args.kwargs["readers"]
        self.assertIs(readers["toreta"], toreta.check)
        self.assertIn("sevenrooms", readers)
        self.assertIn("thefork", readers)
        self.assertIn("zenchef", readers)
        self.assertIn("covermanager", readers)
        self.assertIn("dish", readers)
        self.assertIn("resdiary", readers)
        self.assertIn("opentable", readers)
        self.assertIn("resy", readers)
        self.assertIn("inline", readers)
        self.assertIn("chope", readers)
        self.assertIn("reztoran", readers)
        self.assertIn("eatapp", readers)


class EuropeanWidgetTest(TestCase):
    def test_european_readable_widgets_are_detected(self):
        cases = (
            ("sevenrooms", '<a href="https://www.sevenrooms.com/reservations/bistro-paris">Book</a>',
             "https://www.sevenrooms.com/reservations/bistro-paris"),
            ("sevenrooms", '<a href="https://www.sevenrooms.com/explore/bistro-paris/reservations/create/search">Book</a>',
             "https://www.sevenrooms.com/reservations/bistro-paris"),
            ("sevenrooms", '<iframe src="https://www.sevenrooms.com/widget/embed.html?venue=bistro-paris"></iframe>',
             "https://www.sevenrooms.com/reservations/bistro-paris"),
            ("thefork", '<a href="https://www.thefork.fr/restaurant/le-train-bleu-r4712">Réserver</a>',
             "https://www.thefork.com/restaurant/le-train-bleu-r4712"),
            ("thefork", '<a href="https://www.thefork.es/restaurant/casa-sample-r9021">Reservar</a>',
             "https://www.thefork.com/restaurant/casa-sample-r9021"),
            ("thefork", '<a href="https://www.lafourchette.com/restaurant/le-bistro-r1234">Réserver</a>',
             "https://www.thefork.com/restaurant/le-bistro-r1234"),
            ("zenchef", '<a href="https://bookings.zenchef.com/results?rid=354321&pid=1001">Réserver</a>',
             "https://bookings.zenchef.com/results?rid=354321"),
            ("zenchef", '<a href="https://www.zenchef.com/widget?restaurantId=354321">Réserver</a>',
             "https://bookings.zenchef.com/results?rid=354321"),
            ("zenchef", '<div class="zc-widget-config" data-restaurant="354321" data-open="2000"></div>',
             "https://bookings.zenchef.com/results?rid=354321"),
            ("zenchef", '<div data-restaurant="354321" class="zc-widget-config"></div>',
             "https://bookings.zenchef.com/results?rid=354321"),
            ("covermanager", '<iframe src="https://www.covermanager.com/reserve/module_restaurant/restaurante-ejemplo"></iframe>',
             "https://www.covermanager.com/reserve/module_restaurant/restaurante-ejemplo"),
            ("covermanager", '<a href="https://www.covermanager.com/es/reserve/module_restaurant/restaurante-ejemplo">Reservar</a>',
             "https://www.covermanager.com/reserve/module_restaurant/restaurante-ejemplo"),
            ("covermanager", '<a href="https://covermanager.com/reservation/module_restaurant/restaurante-brach-madrid/spanish">Reservar</a>',
             "https://www.covermanager.com/reserve/module_restaurant/restaurante-brach-madrid"),
            ("dish", '<iframe src="https://reservation.dish.co/widget/hydra-11112222-3333"></iframe>',
             "https://reservation.dish.co/widget/hydra-11112222-3333"),
            ("dish", '<a href="https://reservation.dish.co/landingPage/hydra-11112222-3333">Reserve</a>',
             "https://reservation.dish.co/widget/hydra-11112222-3333"),
            ("dish", '<a href="https://reserve.dish.co/298742">Reserve</a>',
             "https://reservation.dish.co/shortlink/298742"),
            ("dish", '<a href="https://reservation.dish.co/shortlink/298742">Reserve</a>',
             "https://reservation.dish.co/shortlink/298742"),
            ("resdiary", '<a href="https://booking.resdiary.com/widget/Standard/ExampleKitchen/12345">Book</a>',
             "https://booking.resdiary.com/widget/Standard/ExampleKitchen"),
            ("opentable", '<a href="https://www.opentable.co.uk/r/sample-london">Book</a>',
             "https://www.opentable.com/r/sample-london"),
            ("opentable", '<a href="https://www.opentable.fr/r/sample-paris">Réserver</a>',
             "https://www.opentable.com/r/sample-paris"),
            ("resy", '<a href="https://resy.com/cities/london-uk/venues/example-kitchen">Book</a>',
             "https://resy.com/cities/london-uk/venues/example-kitchen"),
            ("inline", '<a href="https://inline.app/booking/-SampleCompany%3Ainline-live-2/branch-1?language=zh-tw">訂位</a>',
             "https://inline.app/booking/-SampleCompany%3Ainline-live-2/branch-1"),
            ("chope", '<a href="https://www.chope.co/singapore-restaurants/restaurant/haku-sushi">Book</a>',
             "https://www.chope.co/singapore-restaurants/restaurant/haku-sushi"),
            ("reztoran", '<a href="https://www.reztoran.com/restoranlar/ali-ocakbasi-karakoy">Rezerve</a>',
             "https://www.reztoran.com/restoranlar/ali-ocakbasi-karakoy"),
            ("eatapp", '<a href="https://eatapp.co/reserve/roberto-s-dubai-gate-village-difc?locale=en">Book</a>',
             "https://eatapp.co/reserve/roberto-s-dubai-gate-village-difc"),
        )
        for system, html, expected_url in cases:
            self.assertIn(system, official_site.READABLE)
            found = official_site.booking_links(HOME, {"name": "Bistro Paris"}, fetch=lambda _: html)
            self.assertEqual([(item["system"], item["url"]) for item in found["read"]], [(system, expected_url)])

    def test_european_subpage_discovery_and_intl_phone_handoff(self):
        pages = {
            HOME: "<nav><a href='/reserver/'>Réserver une table</a></nav>",
            "https://www.sample.example/reserver/": (
                '<p>Tel: 00 44 20 7946 0004</p>'
                '<a href="https://omakase.in/en/r/aa112233">Book</a>'
            ),
        }
        place = {"name": "Example Kitchen", "telephone": "+44 20 7946 0004"}
        found = official_site.booking_links(HOME, place, fetch=lambda u: pages[u])
        self.assertEqual([(item["system"], item["url"]) for item in found["open"]],
                         [("omakase", "https://omakase.in/ja/r/aa112233")])

        # A second conflicting phone number suppresses single-restaurant handoff.
        conflict = {**pages, "https://www.sample.example/reserver/":
                    pages["https://www.sample.example/reserver/"] + " <p>Other branch: +44 20 7946 9999</p>"}
        found_conflict = official_site.booking_links(HOME, place, fetch=lambda u: conflict[u])
        self.assertEqual(found_conflict["open"], [])

    def test_european_chain_picks_branch_by_international_phone(self):
        html = "".join(
            f'<section><h3>Branch {i}</h3><p>+44 20 7946 000{i}</p>'
            f'<a href="https://www.sevenrooms.com/reservations/branch-{i}">Book</a></section>'
            for i in range(1, 6)
        )
        place = {"name": "Branch 4", "telephone": "020 7946 0004"}
        found = official_site.booking_links(HOME, place, fetch=lambda _: html)
        urls = [(item["system"], item["url"]) for item in found["read"]]
        self.assertIn(("sevenrooms", "https://www.sevenrooms.com/reservations/branch-4"), urls)
        self.assertLessEqual(len(urls), 2)

    def test_only_omakase_remains_handoff_only(self):
        self.assertEqual([s for s in official_site.SYSTEMS if s not in official_site.READABLE], ["omakase"])

    def test_direct_booking_url_skips_fetching_the_landing_page(self):
        def fail_if_called(url):
            raise AssertionError(f"should not fetch direct booking URL: {url}")

        found = official_site.booking_links(
            "https://booking.resdiary.com/widget/Standard/DinnioRestaurant/9605",
            {"name": "Dinnio Restaurant"},
            fetch=fail_if_called,
        )
        self.assertEqual([(item["system"], item["url"]) for item in found["read"]],
                         [("resdiary", "https://booking.resdiary.com/widget/Standard/DinnioRestaurant")])


class ProofTest(TestCase):
    def test_a_phone_or_a_full_address_proves_a_similar_name(self):
        page = {"name": "株式見本亭　銀座", "telephone": "03-0000-1111", "address": "東京都中央区銀座1-2-3見本ビル6階"}
        for change, by in (({}, "phone"), ({"telephone": "050-0000-0000"}, "address"),
                           ({"telephone": None, "address": "東京都中央区銀座1-2-3 見本ビル"}, None),
                           ({"telephone": None, "address": "東京都中央区銀座1-2-3 見本ビル 5F"}, None),
                           ({"telephone": "03-0000-9999"}, None),  # its neighbour on the same floor
                           ({"name": "MIHONTEI"}, "phone"),  # one shop, its name in another script
                           ({"name": "MIHONTEI", "address": "東京都中央区銀座1-2-3 見本ホテル 6F"}, None),  # a shared desk
                           ({"name": "別の店", "telephone": "050-0000-0000"}, None),
                           ({"name": "別の店", "address": "東京都中央区銀座1-2-3 見本ビル"}, None), ({"telephone": None, "address": None}, None)):
            self.assertEqual(proven_by_contact({**PLACE, **change}, page), by, change)


class PlainFetchTest(TestCase):
    def test_only_public_web_hosts_are_read(self):
        for url in ("file:///etc/passwd", "http://localhost/", "http://127.0.0.1/", "http://10.0.0.1/", "http://[::1]/",
                    "https://user:pw@sample.example/", "http://169.254.169.254/latest"):
            with self.assertRaises(ValueError, msg=url):
                plain.fetch(url)
            with patch.object(plain, "getproxies", return_value={"http": "http://proxy", "https": "http://proxy"}), \
                    patch.object(plain, "proxy_bypass", return_value=False), self.assertRaises(ValueError, msg=url):
                plain.fetch(url)
        with patch.object(plain, "getproxies", return_value={}), \
                patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("192.168.0.5", 443))]), self.assertRaises(ValueError):
            plain.fetch("https://inside.example/")
