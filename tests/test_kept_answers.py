"""Every platform has the protection Naver has: one request for one question, a pause, and a slower pace after a limit."""
import json
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

from tabetai.providers.adapters import kakao, naver, opentable, yelp
from tabetai.providers.clients import catchtable, google_places, ifoodie, inline, openrice, resy, tripadvisor
from tabetai.providers.clients import kakao as kakao_client, yelp as yelp_client
from tabetai.providers.transport import host_turn, web
from tabetai.providers.transport.cooldown import Cooldown
from tabetai.providers.transport.errors import status_error
from tabetai.providers.transport.reading import reader

BODY = json.dumps({"data": "x" * 400}).encode()


class Page:
    headers = {}

    def __init__(self, body=BODY):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, _=None):
        return self.body


class KeptAnswersTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patcher in (patch.dict(os.environ, {"TABETAI_CACHE_DIR": folder.name, "TABETAI_PAUSE_DIR": folder.name, "TABETAI_NO_CACHE": "0"}),
                        patch.dict(web._BLOCKED, clear=True), patch.dict(web._PAGES, clear=True),
                        patch.object(host_turn, "_wait"), patch("tabetai.providers.transport.keepalive.warm_host")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def asked(self, opener, url, data=None, body=BODY, times=2):
        with patch("urllib.request.urlopen", side_effect=lambda *_, **__: Page(body)) as sent:
            for n in range(times):
                opener(Request(url, data=data, headers={"Cookie": str(n), "X-made-anew": str(n)}), 5)
        return sent.call_count

    def test_each_platform_keeps_its_plain_pages_and_never_its_seats(self):
        for opener, page, seats in (
            (catchtable._default_open, "https://api.catchtable.net/api/v5/shop/detail?a=1", "https://api.catchtable.net/api/v5/shop/timeslot-enc?a=1"),
            (inline._default_open, "https://diner-network-api.inline.app/diner-network/search?a=1", "https://inline.app/api/booking-capacitiesV3?a=1"),
            (inline._default_open, "https://inline.app/booking/api/branch/a/b?c", "https://diner-network-api.inline.app/diner-network/discover/bookable-timeslots"),
            (kakao_client._default_open, "https://place-api.map.kakao.com/places/panel3/1", None),
            (ifoodie._default_open, "https://ifoodie.tw/api/restaurant/1/", None),
            (openrice._default_open, "https://www.openrice.com/api/v2/search?a=1", None),
            (yelp_client._default_open, "https://www.yelp.com/gql/batch", None),
            (tripadvisor._default_open, "https://www.tripadvisor.com/data/graphql/ids", None),
            (resy._default_open, "https://api.resy.com/3/venue?a=1", "https://api.resy.com/4/find"),
            (resy._default_open, "https://api.resy.com/3/venuesearch/search", "https://api.resy.com/4/venue/calendar?a=1"),
            (opentable._default_open, "https://www.opentable.com/dapi/fe/gql?opname=photoGallery",
             "https://www.opentable.com/dapi/fe/gql?opname=RestaurantsAvailability"),
        ):
            with self.subTest(page):
                self.assertEqual(self.asked(opener, page, b"{}"), 1)
                self.assertEqual(self.asked(opener, page, b'{"another": "question"}'), 1)
                if seats:
                    self.assertEqual(self.asked(opener, seats, b"{}"), 2)

    def test_an_error_a_page_and_an_empty_answer_are_not_kept(self):
        opener = reader("yelp", 10_000, keep={"/a": 60})
        for body in (b"<html>" + b"x" * 400, b"{}", json.dumps([{"errors": ["x" * 400]}]).encode()):
            self.assertEqual(self.asked(opener, "https://demo.example/a", body=body), 2)

    def test_a_limit_makes_later_requests_to_the_host_slower(self):
        usual = host_turn.rule_for("www.google.com")
        self.assertEqual(host_turn._careful("www.google.com", usual), usual)
        limit = status_error("https://www.google.com/x", 429, "busy", 5)
        for provider in (None, "resy"):
            with self.subTest(provider), patch("urllib.request.urlopen", side_effect=limit), self.assertRaises(HTTPError):
                with web.urlopen(Request(f"https://{provider or 'www.google.com'}/x"), 5, provider):
                    pass
            self.assertGreater(host_turn._careful(provider or "www.google.com", usual).interval, 2 * usual.interval)

    def test_a_refused_album_leaves_places_and_ratings_working(self):
        feature = "0x1:0x2"
        with patch("urllib.request.urlopen", side_effect=status_error("https://www.google.com/x", 403, "no")) as sent:
            for _ in range(2):
                with self.assertRaises(HTTPError):
                    google_places.album(feature)
        self.assertEqual(sent.call_count, 1)
        self.assertFalse(Cooldown("google_maps").remaining())
        with patch("urllib.request.urlopen", side_effect=lambda *_, **__: Page(b")]}'[null,null,null,null,null,null,[]]")) as sent:
            self.assertEqual(google_places.review_meta(feature), {})
        self.assertEqual(sent.call_count, 1)

    def test_google_facts_are_kept_and_what_guests_wrote_is_not(self):
        record = [None] * 5
        record[4] = [None] * 7 + [4.5, 120]
        answer = (")]}'" + json.dumps([None] * 6 + [record])).encode()
        with patch("urllib.request.urlopen", side_effect=lambda *_, **__: Page(answer)) as sent:
            for _ in range(2):
                self.assertEqual(google_places.review_meta("0x1:0x2"), {"rating": 4.5, "reviews": 120})
                web._PAGES.clear()  # another command
            self.assertEqual(sent.call_count, 1)
            for _ in range(2):
                google_places.highlights("0x1:0x2")
                web._PAGES.clear()
            self.assertEqual(sent.call_count, 3)


class PlatformPhotosTest(unittest.TestCase):
    def test_naver_adds_its_priced_dishes(self):
        def dish(name, price, n):
            return {"name": name, "price": {"displayText": price}, "images": [{"url": f"https://ldb-phinf.pstatic.net/{n}.jpg"}]}
        row = naver._detail_row({"base": {"id": "1", "name": "a"}, "images": {"images": [{"origin": "https://ldb-phinf.pstatic.net/door.jpg"}]},
                                 "placeMenus": {"items": [dish("notice", None, "n"), dish("noodles", "9,000", "d")]}})
        self.assertEqual(naver.list_workflow.shop_photos(row), ["https://ldb-phinf.pstatic.net/door.jpg", "https://ldb-phinf.pstatic.net/d.jpg"])

    def test_guests_and_menu_boards_take_no_place_of_a_shop_photo(self):
        own, guest = "https://t1.kakaocdn.net/place/{}", "https://t1.kakaocdn.net/kakaomapPhoto/review/{}"
        info = {"photos": [*(guest.format(n) for n in range(5)), own.format("a"), own.format("board")],
                "menu_photos": [own.format("board"), own.format("dish")], "dish_photos": [own.format("dish")]}
        self.assertEqual(kakao.shop_photos(info), [own.format("a"), own.format("dish")])

    def test_yelp_names_its_page_photos_without_another_request(self):
        nodes = [{"encid": "kpDOyzp1-3sbCQDat2vajg", "__typename": "BusinessPhoto"}, {"encid": "b" * 22, "__typename": "BusinessVideo"}]
        self.assertEqual(yelp._page_photos({"media": {"orderedMediaItems": {"edges": [{"node": node} for node in nodes]}}}),
                         ["https://s3-media0.fl.yelpcdn.com/bphoto/kpDOyzp1-3sbCQDat2vajg/l.jpg"])


if __name__ == "__main__":
    unittest.main()
