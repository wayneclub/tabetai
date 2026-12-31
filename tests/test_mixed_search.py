"""Mixed searches: every seller competes on the same facts, and waiting time is used."""

import itertools
import os
import socket
import sys
import time
import urllib.request
from argparse import Namespace
from http.client import RemoteDisconnected
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Timer
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

import benchmark_mixed

from tabetai.application.integration.combined import OtherSources, Routed
from tabetai.application.recommendation import recommend
from tabetai.domain.discovery_rank import diversify, reputation
from tabetai.domain.ranking import _score_parts
from tabetai.ports.catalog import SearchQuery
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.providers.geography.places import exact_point
from tabetai.providers.adapters import hotpepper, ikyu, tabelog
from tabetai.providers.transport import keepalive


def card(number, name, *prices, label="居酒屋｜銀座", extra=""):
    link = f'<a href="/strJ00000000{number}/">'
    return (f'<div class="shopDetailTop"><p class="parentGenreName">{label}</p><h3>{link}{name}</a></h3>{extra}'
            + "".join(f'<p class="{kind}Budget">{text}</p>' for kind, text in prices) + "</div>")


class HotPepperPriceTest(TestCase):
    def prices(self, *cards):
        return [(r["budget_lunch"], r["budget_dinner"], r["budget_lunch_low"])
                for r in hotpepper.parse_web_search("".join(cards))]

    def test_each_shop_keeps_its_own_price_for_each_meal(self):
        self.assertEqual(self.prices(card(1, "店一", ("dinner", "3001～4000円"), ("lunch", "501～1000円")), card(2, "店二"),
                                     card(3, "店三", ("dinner", "10,001～12,000円"))),
                         [("JPY 501～JPY 1,000", "JPY 3,001～JPY 4,000", 501), (None, None, None),
                          (None, "JPY 10,001～JPY 12,000", None)])

    def test_open_ranges_and_text_that_is_no_price(self):
        for text, expected in (("～500円", "～JPY 500"), ("30001円～", "JPY 30,001～"), ("800円", "JPY 800"),
                               ("0円", None), ("－", None), ("人気1位", None), ("要問合せ3000円", None)):
            self.assertEqual(self.prices(card(1, "店一", ("lunch", text)))[0][0], expected, text)

    def test_a_card_without_its_own_label_takes_no_price(self):
        self.assertEqual(self.prices(card(1, "店一", ("lunch", "501～1000円"), label="居酒屋")), [(None, None, None)])


class TieTest(TestCase):
    def order(self, rows):
        rows = [dict(r) for r in rows]
        reputation(rows, "a")
        return [r["url"] for r in diversify(rows, lambda r: r, lambda r: 50, lambda r: 0, len(rows))]

    def test_neither_registry_position_nor_arrival_settles_a_tie(self):
        rows = [dict(provider=p, name=f"店{p}{i}", url=f"https://{p}.example/{i}", area_genre=f"駅 / 料理{p}{i}")
                for p in "abcd" for i in range(2)]
        expected = self.order(rows)
        for providers in itertools.permutations("abcd"):
            self.assertEqual(self.order(sorted(rows, key=lambda r: providers.index(r["provider"]))), expected)
        self.assertEqual(self.order(rows[::-1]), expected)

    def test_known_facts_lead_equal_scores(self):
        bare = dict(provider="a", name="甲", url="a", area_genre="駅 / 鮨")
        for fact in ({"hero_photo_url": "p"}, {"source_rating": 4}):
            for name in ("乙", "丙", "丁"):
                self.assertEqual(self.order([bare, dict(bare, provider="b", name=name, url="b", **fact)])[0], "b")
        rows = [dict(bare, provider="b", name=name, url=name) for name in ("乙", "丙", "丁")]
        self.assertEqual(self.order(rows), self.order([dict(r, budget_dinner="JPY 3,000") if r["url"] == "丁" else r for r in rows]))


def listed(i, rating=3.6, reviews=200, genre="鮨", **more):
    return {"id": str(13000000 + i), "name": f"本店舗{i}", "area_genre": f"銀座 / {genre}", "rating": rating,
            "reviews": reviews, "available_times": [],
            "url": f"https://tabelog.com/tw/tokyo/A1301/A130101/{13000000 + i}/", **more}


class Seller:
    """A provider no code knows about. `gate` holds its list back."""

    def __init__(self, name, *rows, gate=None, page=None):
        self.name, self.gate, self.page, self.read = name, gate, page or {}, []
        self.rows = [{"id": f"{name}{i}", "name": f"{name}館{i}", "url": f"https://{name}.example/{i}",
                      "area_genre": f"銀座 / 料理{name}{i}", "rating": None, "reviews": None, **row}
                     for i, row in enumerate(rows)]

    def listing(self, query):
        if self.gate:
            self.gate.wait(5)
        return [dict(r) for r in self.rows]

    def enrich_shortlist(self, row, locale, **_):
        self.read.append(row["url"])
        return {"name": row["name"], "url": row["url"], "online_booking": True, **self.page}


class CuisineTest(TestCase):
    def test_one_cuisine_counts_once_however_each_platform_spells_it(self):
        labels = ("中餐", "中国料理", "中華", "フランス料理")
        rows = [dict(provider=p, name=n, url=n, area_genre="駅 / " + label)
                for p, n, label in zip("abcd", ("甲", "乙", "丙", "丁"), labels)]
        reputation(rows, "a")
        chosen = diversify(rows, lambda r: r, lambda r: 50 - rows.index(r) / 10, lambda r: 0, 4)
        self.assertEqual([r["name"] for r in chosen], ["甲", "丁", "乙", "丙"])


class FairEvidenceTest(TestCase):
    def test_review_counts_compare_with_their_own_platform(self):
        # The same standing: one platform's places have 1000 reviews, the other's 20.
        rows = [dict(provider="big", rating=3 + i / 10, reviews=1000 * (i + 1)) for i in range(9)] \
            + [dict(provider="small", rating=3 + i / 10, reviews=20 * (i + 1)) for i in range(9)]
        reputation(rows, "big")
        volume = [r["reputation"]["volume"] for r in rows]
        self.assertEqual([round(v, 6) for v in volume[:9]], [round(v, 6) for v in volume[9:]])
        self.assertAlmostEqual(volume[4], 0.5)

    def test_only_one_platform_has_these_signals_so_they_do_not_count(self):
        args = Namespace(budget=None, time=None, genre=None, meal="lunch", date=None)
        row = dict(provider="tabelog", rating=4, reviews=900, area_genre="銀座駅 50m / 鮨")
        read = {"reviews_recent": [{"rating": 5}]}
        alone = _score_parts(dict(row), args, info=read)
        reputation([row], "tabelog")
        mixed = _score_parts(row, args, info=read)
        self.assertGreater(min(alone["distance"], alone["recent_reviews"]), 0.8)
        self.assertEqual((mixed["distance"], mixed["recent_reviews"]), (0.5, 0.5))

    def test_a_point_is_exact_only_for_a_station_of_that_name(self):
        for area in ("京都駅", "名古屋駅", "新宿站"):
            self.assertIsNotNone(exact_point(area), area)
        for area in ("銀座", "新宿", "祇園四条駅", "道頓堀", "", None):
            self.assertIsNone(exact_point(area), area)


class Search(TestCase):
    def search(self, rows, *sellers, scales=None, main_read=None, near=None, **overrides):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        args = Namespace(**{
            **dict(area="銀座", genre=None, keyword=None, limit=5, lang="zh-TW", locale="tw", date=None, time=None),
            **dict(people=2, meal=None, budget=None, out_dir=tmp.name, with_compare=False, search_pages=1,
                   availability_days=1), **overrides})
        main = tabelog.TabelogCatalog(search_fn=lambda q: {"results": rows, "has_next": False})
        catalogs = {s.name: s for s in sellers}
        others = OtherSources(catalogs, SearchQuery(), scales=scales, near=near)
        read = main_read or (lambda row, *_, **__: {"online_booking": True})
        # A search with dietary needs reads whole pages, any other one only what the card shows.
        with patch.object(main, "enrich_shortlist", side_effect=read), patch.object(main, "enrich_for_ranking", side_effect=read), \
                patch.object(main, "menus", return_value={}), \
                patch.object(main, "availability_slots", return_value=[]):
            found = recommend(args, catalog=Routed(main, catalogs), others=others, render_card=_render_card,
                              write_compare=_write_compare)
        self.summary = found
        self.lists = found["discovery"].get("lists_at_choice")
        return found["restaurants"]


class FifthProviderTest(Search):
    WEAK = [listed(i, 3.2, 60) for i in range(8)]
    STRONG = [listed(i, 3.9 + i / 100, 900, f"料理{i}", budget_lunch="JPY 1,000") for i in range(8)]
    GOOD = [{"rating": 4.0 + i / 10, "reviews": 900, "budget_lunch": "JPY 1,000", "budget_lunch_low": 1000}
            for i in range(9)]

    def test_it_can_take_the_first_place_on_merit_with_or_without_a_scale(self):
        for scales in ({"tabelog": (3.4, 4.1), "fifth": (3.0, 4.8)}, {"tabelog": (3.4, 4.1)}):
            found = self.search(self.WEAK, Seller("fifth", *self.GOOD), scales=scales)
            self.assertEqual(found[0]["provider"], "fifth", scales)

    def test_delayed_unique_winner_after_five_primary_results(self):
        gate = Event()
        timer = Timer(.15, gate.set)
        self.addCleanup(timer.cancel)
        timer.start()
        found = self.search(self.WEAK, Seller("late", *self.GOOD, gate=gate),
                            scales={"tabelog": (3.4, 4.1), "late": (3.0, 4.8)})
        self.assertEqual((len(found), found[0]["provider"]), (5, "late"))

    def test_rating_floor_keeps_eligible_secondary_listings_and_freezes_ids(self):
        found = self.search(self.STRONG, Seller("other", *self.GOOD), min_rating=4.2,
                            scales={"other":(3.0,4.8)})
        self.assertTrue(found)
        self.assertTrue(all(r["provider"] == "other" and r["source_rating"] >= 4.2 for r in found))
        self.assertEqual(self.summary["discovery"]["additional_listings"], 7)
        self.assertEqual([r["rank"] for r in found], [r["rank"] for r in self.summary["delivered_ids"]])

    def test_availability_only_can_confirm_a_secondary_listing(self):
        seller = Seller("other", *(dict(r, budget_dinner="JPY 2,000") for r in self.GOOD))
        seller.availability_slots = lambda row, *a, **kw: ["19:00"]
        found = self.search(self.STRONG, seller, date="2099-01-05", time="19:00", available_only=True)
        self.assertTrue(found)
        self.assertTrue(all(r["provider"] == "other" and "19:00" in r["available_times"] for r in found))

    def test_a_poor_platform_gets_one_place_for_variety_at_most_whatever_it_costs(self):
        for price in (500, 90000):
            poor = [{"rating": 2.0, "reviews": 900, "budget_lunch": f"JPY {price:,}", "budget_lunch_low": price}] * 8
            found = self.search(self.STRONG, Seller("fifth", *poor), scales={"tabelog": (3.4, 4.1), "fifth": (3.0, 4.8)})
            self.assertEqual([r["provider"] for r in found], ["tabelog", "tabelog", "tabelog", "fifth", "tabelog"], price)

    def test_prices_move_a_place_only_when_the_user_named_a_budget(self):
        rows = [dict(r, budget_lunch="JPY 900") for r in self.WEAK]
        def slate(price, **asked):
            sold = (dict(r, budget_lunch=f"JPY {price:,}", budget_lunch_low=price) for r in self.GOOD)
            return self.search(rows, Seller("fifth", *sold), **asked)
        self.assertEqual(*([r["url"] for r in slate(price)] for price in (900, 9000)))
        self.assertEqual({r["provider"] for r in slate(9000, budget=1000)}, {"tabelog"})
        self.assertEqual({r["provider"] for r in slate(9000, budget=10000)}, {"tabelog", "fifth"})

    def test_registration_order_changes_nothing(self):
        sellers = [("x", self.GOOD[:3]), ("y", self.GOOD[:3]), ("z", [{}, {}])]
        slates = {tuple(r["url"] for r in self.search(self.WEAK, *(Seller(n, *rows) for n, rows in order)))
                  for order in itertools.permutations(sellers)}
        self.assertEqual(len(slates), 1)

    def test_a_hot_pepper_card_with_a_price_can_win(self):
        rows = hotpepper.parse_web_search("".join(card(i, f"店{i}", ("lunch", "501～1000円")) for i in range(1, 4)))
        found = self.search([listed(i, 3.2, 60, budget_lunch="JPY 5,000") for i in range(8)], Seller("hotpepper", *rows))
        self.assertIn("hotpepper", {r["provider"] for r in found})

    def test_a_rating_found_on_the_page_counts_and_is_shown(self):
        cheap = {"budget_lunch": "JPY 500", "budget_lunch_low": 500}
        plain, rated = (next(r for r in self.search(self.WEAK, Seller("fifth", cheap, page=page))
                             if r["provider"] == "fifth") for page in ({}, {"rating": 4.4, "reviews": 552}))
        self.assertGreater(rated["score"], plain["score"])
        self.assertEqual((rated["source_rating"], rated["source_reviews"], rated["rating"]), (4.4, 552, None))


class DistanceTest(Search):
    HERE = {"lat": 35.0, "lng": 135.0}

    def order(self, near):
        # The first listed place is 1.1 km away, the others are at the station.
        far = {"lat": 35.01, "lng": 135.0}
        rows = [dict(name=n, url=f"https://tabelog.com/tokyo/A1301/A130101/1300000{i}/", rating=3.8, reviews=500,
                     area_genre="駅 10m / " + g, budget_lunch="￥1,000～￥1,999")
                for i, (n, g) in enumerate([("遠", "鮨"), ("近", "天ぷら")], 1)]
        page = lambda row, *_, **__: {"online_booking": True, "geo": far if row["name"] == "遠" else self.HERE}
        found = self.search(rows, Seller("other", {}), main_read=page, near=near)
        return {r["name"]: r["score"] for r in found}

    def test_distance_counts_only_from_a_spot_the_user_named(self):
        district, station = self.order(None), self.order(self.HERE)
        self.assertEqual(district["遠"], district["近"])
        self.assertGreater(station["近"], station["遠"])


class ReadAheadTest(Search):
    ROWS = [listed(i, 4.0 - i / 10, 900, f"料理{i}") for i in range(8)]

    def test_certain_places_are_read_while_a_slow_list_is_awaited_and_only_once(self):
        gate, read = Event(), []

        def page(row, *_, **__):
            read.append(row["url"])
            if len(read) == 1:
                gate.set()  # the slow list is let go by the first page that is read
            return {"online_booking": True}

        found = self.search(self.ROWS, Seller("quick", {}), Seller("slow", {}, gate=gate), main_read=page)
        self.assertEqual(len(found), 5)
        self.assertEqual(len(read), len(set(read)))
        self.assertTrue(gate.is_set())

    def test_the_choice_is_the_same_however_the_lists_arrive(self):
        good = {"rating": 4.5, "reviews": 900, "budget_lunch": "JPY 1,000", "budget_lunch_low": 1000}

        def slate(slow):
            gate = Event()
            sellers = [Seller(n, good, {}, gate=gate if n == slow else None) for n in ("x", "y")]
            Timer(0.2, gate.set).start()
            return [r["url"] for r in self.search(self.ROWS, *sellers)], sellers

        (first, _), (second, sellers) = slate("x"), slate("y")
        self.assertEqual(first, second)
        for seller in sellers:
            self.assertEqual(len(seller.read), len(set(seller.read)))

    def test_a_list_that_never_comes_costs_no_more_than_the_deadline(self):
        gate = Event()
        self.addCleanup(gate.set)
        started = time.monotonic()
        with patch("tabetai.application.recommendation.candidates.SHORT_LIST_S", 0.2):
            found = self.search(self.ROWS, Seller("quick", {}), Seller("stuck", {}, gate=gate))
        self.assertEqual(len(found), 5)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(self.lists, {"quick": "ok", "stuck": "late"})  # at the choice, not afterwards


class DeferredCoursesTest(TestCase):
    """Courses on their own page start once the shop page is read, and still reach the card."""

    LINK = '<a href="/strJ000000001/course_cnod01/">宴会コース</a>'
    COURSES = f'<p class="courseCassetteTitle">{LINK}</p><span class="priceNumber">4,000円</span>'
    PLANS = {"courses": [{"name": "宴会コース", "price_jpy": 4000, "meal": "both"}], "seat_only_plans": []}

    class Host:
        """Chooses the first five and tells when the decision went out."""

        def __init__(self):
            self.decided = Event()

        def publish(self, name, data):
            self.asked = data
            self.decided.set()

        def receive(self, name, limit):
            ids = list(range(self.asked["count"]))
            read = {c["id"] for c in self.asked["candidates"] if c.get("reviews_sample")}
            return {"selection": ids, "summaries": {str(i): "好吃" for i in ids if i in read}, "translations": {}}

    def cards(self, name, catalog, rows, host):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        args = Namespace(area="銀座", genre="izakaya", keyword=None, limit=5, lang="zh-TW", locale="tw", date=None,
                         time=None, people=2, meal=None, budget=None, out_dir=tmp.name, regional_alternatives=True,
                         muse_once=True, muse_assist=True)
        main = tabelog.TabelogCatalog(search_fn=lambda q: {"results": [], "has_next": False})
        with patch.object(catalog, "listing_page", return_value=(rows, 1), create=True):
            others = OtherSources({name: catalog}, SearchQuery(area="銀座", genre="izakaya"))
            others.arrived(3)
            found = recommend(args, selector=lambda _: self.fail("extra call"), assist=host, others=others,
                              catalog=Routed(main, {name: catalog}), render_card=_render_card, write_compare=_write_compare)
        return found["restaurants"]

    def test_hot_pepper_courses_start_after_the_shop_page_and_reach_the_card(self):
        host, seen, started = self.Host(), [], Event()
        publish = host.publish

        def mark(name, data):
            if name == "decision":
                host.course_before_decision = started.wait(2)
            publish(name, data)

        host.publish = mark

        def fetch(url, locale="tw"):
            seen.append(url)
            if url.endswith("/course/"):
                started.set()
                return self.COURSES
            return "<html></html>"

        rows = hotpepper.parse_web_search(card(1, "店舗名", ("dinner", "4001～5000円")))
        found = self.cards("hotpepper", hotpepper.HotPepperCatalog(web_fetch_fn=fetch), rows, host)
        shop = "https://www.hotpepper.jp/strJ000000001/"
        self.assertTrue(host.course_before_decision)
        self.assertEqual(seen.count(shop + "course/"), 1)
        self.assertLess(seen.index(shop), seen.index(shop + "course/"))
        self.assertEqual((found[0]["plan"], found[0]["price_jpy"]), ("宴会コース", 4000))

    def test_a_hot_pepper_course_is_not_read_before_its_shop_page(self):
        seen = []

        def fetch(url, locale="tw"):
            seen.append(url)
            return self.COURSES if url.endswith("/course/") else "<html></html>"

        rows = hotpepper.parse_web_search("".join(
            card(n, f"店{n}", ("dinner", "4001～5000円")) for n in range(1, 10)))
        self.cards("hotpepper", hotpepper.HotPepperCatalog(web_fetch_fn=fetch), rows, self.Host())
        pages = {url for url in seen if url.endswith("/") and not url.endswith("/course/")}
        for url in seen:
            if url.endswith("/course/"):
                shop = url[: -len("course/")]
                self.assertIn(shop, pages)
                self.assertLess(seen.index(shop), seen.index(url))

    def test_a_course_page_that_fails_leaves_the_card_and_says_so(self):
        def fetch(url, locale="tw"):
            if url.endswith("/course/"):
                raise OSError("broken")
            return "<html></html>"

        rows = hotpepper.parse_web_search(card(1, "店舗名", ("dinner", "4001～5000円")))
        found = self.cards("hotpepper", hotpepper.HotPepperCatalog(web_fetch_fn=fetch), rows, self.Host())
        self.assertEqual((found[0]["name"], found[0]["menu_status"]), ("店舗名", "unavailable"))

    def test_a_tabelog_course_list_starts_after_the_shop_page_and_reaches_the_card(self):
        host, seen, started = self.Host(), [], Event()
        publish = host.publish

        def mark(name, data):
            if name == "decision":
                host.course_before_decision = started.wait(2)
            publish(name, data)

        host.publish = mark
        url = "https://tabelog.com/tw/tokyo/A1301/A130101/12345678/"
        page = (
            '<html><head><script type="application/ld+json">'
            '{"@type":"Restaurant","name":"店","aggregateRating":{"ratingValue":"4.2","reviewCount":"80"}}'
            "</script></head><body>"
            '<a href="' + url + 'party/">コース</a>'
            '<p class="rstdtl-course-list-item">宴会コース 4,000円</p>'
            '<a href="' + url + 'party/">もっと見る（1）</a>'
            "</body></html>"
        )
        courses = (
            '<div class="rstdtl-course-list js-rstdtl-course-list">'
            '<a href="' + url + 'party/1/">'
            '<span class="rstdtl-course-list__course-title-text">宴会コース</span></a>'
            '<span data-real-price="4,000"></span>'
            '<dl class="rstdtl-course-list__course-rule"><dd>1 - 6</dd></dl></div>'
        )

        def fetch(target, locale="tw"):
            seen.append(target)
            if target.endswith("/party/"):
                started.set()
                return courses
            return page

        rows = [{"id": "12345678", "url": url, "name": "店", "rating": 4.2, "reviews": 80,
                 "area_genre": "銀座 / 居酒屋", "provider": "tabelog"}]
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        args = Namespace(area="銀座", genre="izakaya", keyword=None, limit=5, lang="zh-TW", locale="tw", date=None,
                         time=None, people=2, meal=None, budget=None, out_dir=tmp.name, regional_alternatives=True,
                         muse_once=True, muse_assist=True)
        catalog = tabelog.TabelogCatalog(
            search_fn=lambda q: {"results": rows, "has_next": False},
            detail_fn=lambda ns: {"url": url, "name": "店", "courses": [], "course_count": 2,
                                  "reviews_recent": [], "hours": None},
        )
        with patch.object(tabelog, "fetch", side_effect=fetch), \
                patch.object(catalog, "search_page", return_value=(rows, False)):
            found = recommend(args, selector=lambda _: self.fail("extra call"), assist=host, catalog=catalog,
                              render_card=_render_card, write_compare=_write_compare)["restaurants"]
        self.assertTrue(host.course_before_decision)
        self.assertEqual(sum(target.endswith("/party/") for target in seen), 1)
        self.assertEqual((found[0]["plan"], found[0]["price_jpy"]), ("宴会コース", 4000))

    def test_ikyu_courses_reach_the_card(self):
        catalog = ikyu.IkyuCatalog(fetch_fn=lambda url, locale="tw": "<html></html>", graphql_fn=lambda *_, **__: {})
        rows = [{"id": "100001", "url": "https://restaurant.ikyu.com/100001/", "name": "店", "area_genre": "銀座 / 居酒屋"}]
        page = lambda *_: (None, {"id": "100001", "name": "店", "online_booking": True})
        with patch.object(catalog, "_detail_page", side_effect=page), \
                patch.object(catalog, "_fetch_plans", return_value=self.PLANS) as plans:
            found = self.cards("ikyu", catalog, rows, self.Host())
        self.assertEqual((found[0]["plan"], plans.call_count), ("宴会コース", 1))


class FakeReply:
    status, reason, will_close = 200, "OK", False

    def __init__(self):
        self.headers = {}

    def read(self, most):
        return b"page"

    def isclosed(self):
        return True


class FakeConnection:
    def __init__(self, host, timeout=None, context=None):
        self.sock, self.sent, self.fails, self.closed = None, [], None, False

    def connect(self):
        # A connected pair: Linux reports a socket that never connected as hung up.
        self.sock, self.peer = socket.socketpair()

    def request(self, method, path, body=None, headers=None):
        self.sent.append((method, path))
        if self.fails:
            raise self.fails

    def getresponse(self):
        return FakeReply()

    def close(self):
        self.closed = True
        if self.sock:
            self.sock.close()
            self.peer.close()


class KeepAliveTest(TestCase):
    def setUp(self):
        self.made = []

        def connect(*args, **kwargs):
            self.made.append(FakeConnection(*args, **kwargs))
            return self.made[-1]

        self.pool = keepalive.Pool(connect)
        self.addCleanup(self.pool.close)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), keepalive._Handler(self.pool))
        patcher = patch.object(urllib.request, "getproxies", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def get(self, path):
        with self.opener.open("https://shop.example" + path, timeout=1) as reply:
            return reply.status, reply.read()

    def test_pages_follow_each_other_on_one_connection(self):
        self.assertEqual([self.get("/a"), self.get("/b")], [(200, b"page")] * 2)
        self.assertEqual([c.sent for c in self.made], [[("GET", "/a"), ("GET", "/b")]])

    def test_a_request_takes_the_connection_that_is_being_opened(self):
        self.pool.warm("shop.example")
        self.get("/a")
        self.assertEqual(len(self.made), 1)

    def test_a_connection_that_was_closed_meanwhile_is_replaced_once(self):
        self.get("/a")
        self.made[0].fails = RemoteDisconnected("closed")
        self.assertEqual(self.get("/b"), (200, b"page"))
        self.assertEqual(len(self.made), 2)
        self.assertTrue(self.made[0].closed)

    def test_a_site_that_asked_us_to_stop_gets_no_early_connection(self):
        with TemporaryDirectory() as cache, patch.dict(os.environ, {"TABETAI_CACHE_DIR": cache, "TABETAI_PAUSE_DIR": cache}):
            keepalive.Cooldown("tablecheck").start()
            keepalive.warm_host("tablecheck", "shop.example", self.pool)
            self.assertEqual([], self.made)
            keepalive.warm_host("omakase", "shop.example", self.pool)
            self.pool.take("shop.example")
            self.assertEqual(1, len(self.made))

    def test_a_post_that_only_reads_reuses_a_connection(self):
        self.get("/a")
        ask = keepalive.read_only(urllib.request.Request("https://shop.example/seats", data=b"x", method="POST"))
        with self.opener.open(ask, timeout=1) as reply:
            self.assertEqual(b"page", reply.read())
        self.assertEqual([[("GET", "/a"), ("POST", "/seats")]], [c.sent for c in self.made])

    def test_any_other_post_never_reuses_a_connection(self):
        self.get("/a")
        with patch.object(urllib.request.HTTPSHandler, "https_open", side_effect=OSError("own connection")):
            with self.assertRaises(OSError):
                self.opener.open(urllib.request.Request("https://shop.example/", data=b"x"), timeout=1)
        self.assertEqual(self.made[0].sent, [("GET", "/a")])

    def test_a_provider_that_asked_us_to_stop_gets_no_connection(self):
        opened, dns = [], []
        pool = Namespace(warm=opened.append)
        with TemporaryDirectory() as tmp, patch.dict("os.environ", TABETAI_CACHE_DIR=tmp), \
                patch.object(keepalive, "_warm_dns", side_effect=dns.append):
            keepalive.Cooldown("hotpepper").refuse()
            keepalive.Cooldown("tablecheck").start()
            keepalive.Cooldown("ikyu").refuse()
            keepalive.Cooldown("omakase").refuse()
            keepalive.Cooldown("opentable").refuse()
            keepalive.warm_sellers("tabelog", pool)
            self.assertEqual((opened, dns), ([], []))
            keepalive.Cooldown("hotpepper")._refused.unlink()
            keepalive.Cooldown("ikyu")._refused.unlink()
            keepalive.warm_sellers("tabelog", pool)
            self.assertEqual(opened, ["www.hotpepper.jp"])
            self.assertEqual(dns, ["restaurant.ikyu.com"])
            opened.clear()
            dns.clear()
            keepalive.warm_provider("hotpepper", pool)
            keepalive.warm_provider("ikyu", pool)
            keepalive.warm_provider("tablecheck", pool)
        self.assertEqual(opened, ["www.hotpepper.jp"])
        self.assertEqual(dns, ["restaurant.ikyu.com"])


class MeasureTest(TestCase):
    def test_every_place_has_one_reason_and_a_late_list_is_named(self):
        def ranked(url, provider, place):
            return {"url": url, "place": place, "name": url, "score": 50, "tier": [0], "reputation": {"source": provider}}
        events = [
            {"t": 0, "event": "lists_requested", "providers": ["a", "b"]},
            {"t": 1, "event": "published", "provider": "a", "state": "ok", "count": 3},
            {"t": 2, "event": "snapshot", "begun": 2, "states": {"a": "ok", "b": "late"},
             "exits": {"a": {"a1": None, "a2": "duplicate", "a3": "no_label"}}},
            {"t": 2, "event": "ordered", "stage": "candidates", "rows": [ranked("a1", "a", 1)]},
            {"t": 3, "event": "published", "provider": "b", "state": "ok", "count": 9},
        ]
        a, b = benchmark_mixed.funnel({"events": events, "result": {"restaurants": []}})[1:]
        self.assertEqual([a[k] for k in ("parsed", "in_snapshot", "labeled", "unseen", "distinct", "eligible")],
                         [3, 3, 2, 2, 1, 1])
        self.assertEqual(a["reasons"], {"duplicate": 1, "no_label": 1})
        self.assertEqual((b["state"], b["parsed"], b["pages_in_time"], b["in_snapshot"]), ("late", 9, 0, 0))

    def test_p90_is_the_ninth_of_ten(self):
        self.assertEqual(benchmark_mixed.p90(list(range(10, 0, -1))), 9)

    def test_an_ordinary_run_has_no_tracing(self):
        found = [p.name for p in (ROOT / "src").rglob("*.py") if "MIXED_TRACE" in p.read_text(encoding="utf-8")]
        self.assertEqual(found, [])
