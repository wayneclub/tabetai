"""Every platform searches the place asked for, or says that it cannot."""
from argparse import Namespace
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.search import availability
from tabetai.providers.adapters import hotpepper, tablecheck


def ask(area, **more):
    return Namespace(area=area, locale="tw", limit=5, **more)


class ProviderAreaTest(unittest.TestCase):
    def hotpepper(self, area, **more):
        urls = []
        catalog = hotpepper.HotPepperCatalog(web_fetch_fn=lambda url, locale: urls.append(url) or "")
        return hotpepper.search(ask(area, **more), catalog=catalog), urls

    def tablecheck(self, area):
        urls = []
        catalog = tablecheck.TableCheckCatalog(
            api_key="", request_fn=lambda url, headers, timeout: urls.append(url) or {})
        return tablecheck.search(ask(area), catalog=catalog), urls

    def test_hotpepper_searches_the_right_prefecture(self):
        for area, code in {"濱松": "SA32", "上野": "SA11", "橫濱": "SA12", "Kanazawa": "SA63", "博多": "SA91",
                           "福岡縣": "SA91", "河口湖": "SA65", "奈良公園": "SA25", "oita/A4401": "SA95"}.items():
            result, urls = self.hotpepper(area, genre="yakiniku")
            self.assertEqual(result["status"], "ok", area)
            self.assertEqual(parse_qs(urlsplit(urls[0]).query)["SA"], [code], area)

    def test_hotpepper_searches_the_district_in_japanese(self):
        for area, middle, small in (("上野", "Y015", "X045"), ("Ueno", "Y015", "X045"), ("吉祥寺", "Y100", "X200"),
                                    ("橫濱", "Y135", None), ("濱松", "Y800", None)):
            result, urls = self.hotpepper(area, genre="yakiniku")
            query = parse_qs(urlsplit(urls[0]).query)
            self.assertEqual((query["MA"], query.get("SMA")), ([middle], small and [small]), area)
            self.assertEqual(query["FWT"], ["焼肉"])
            self.assertFalse(result["area_searched"]["wider_than_asked"], area)
        self.assertEqual(self.hotpepper("上野")[1], ["https://www.hotpepper.jp/SA11/Y015/X045/"])

    def test_hotpepper_uses_the_japanese_place_name_without_a_district_code(self):
        result, urls = self.hotpepper("洞爺", keyword="拉麵")
        query = parse_qs(urlsplit(urls[0]).query)
        self.assertEqual((query["SA"], query["FWT"], query.get("MA")), (["SA41"], ["洞爺 ラーメン"], None))
        # Nothing mentions the place, so the prefecture is searched and reported.
        self.assertEqual(parse_qs(urlsplit(urls[1]).query)["FWT"], ["ラーメン"])
        self.assertEqual(result["area_searched"], {"name": "北海道", "wider_than_asked": True})

    def test_hotpepper_says_when_it_searched_a_wider_area(self):
        self.assertEqual(self.hotpepper("靜岡縣")[0]["area_searched"], {"name": "静岡", "wider_than_asked": False})
        self.assertEqual(self.hotpepper("oita/A4401")[0]["area_searched"], {"name": "大分", "wider_than_asked": True})

    def test_hotpepper_rows_carry_area_and_cuisine(self):
        page = ('<a href="/strJ000000001/"><img src="x.jpg"></a><p class="parentGenreName">焼肉・ホルモン｜上野</p>'
                '<h3><a href="/strJ000000001/">Fixture Yakiniku</a></h3>'
                '<a href="/strJ000000002/">Fixture Bar</a>')
        rows = hotpepper.parse_web_search(page)
        self.assertEqual([r["area_genre"] for r in rows], ["上野 / 焼肉・ホルモン", None])

    def test_tablecheck_searches_around_the_place(self):
        for area, (lat, lng) in {"上野": (35.71, 139.78), "淺草": (35.71, 139.80), "神戶": (34.69, 135.19),
                                 "難波": (34.67, 135.50), "博多": (33.59, 130.42), "Ginza": (35.67, 139.76)}.items():
            result, urls = self.tablecheck(area)
            self.assertEqual(result["status"], "ok", area)
            query = parse_qs(urlsplit(urls[0]).query)
            self.assertAlmostEqual(float(query["lat"][0]), lat, delta=0.02, msg=area)
            self.assertAlmostEqual(float(query["lng"][0]), lng, delta=0.02, msg=area)

    def test_unknown_area_is_reported_and_nothing_is_sent(self):
        for name, run in (("hotpepper", self.hotpepper), ("tablecheck", self.tablecheck)):
            for area in ("京橋", "Atlantis", None):
                result, urls = run(area)
                self.assertEqual((result["status"], result["reason"], result["results"]),
                                 ("unsupported", "no_area", []), (name, area))
                self.assertEqual(urls, [])
        # A whole prefecture is no point on the map.
        self.assertEqual(self.tablecheck("靜岡縣")[0]["reason"], "no_area")

    def test_tablecheck_uses_the_same_district_when_a_place_has_no_position(self):
        def searched(area):
            result, urls = self.tablecheck(area)
            query = parse_qs(urlsplit(urls[0]).query)
            return round(float(query["lat"][0]), 1), round(float(query["lng"][0]), 1), result["area_searched"]
        self.assertEqual(searched("吉祥寺"), (35.7, 139.6, {"name": "吉祥寺", "wider_than_asked": False}))
        self.assertEqual(searched("稚內"), (45.4, 141.7, {"name": "稚内", "wider_than_asked": False}))
        self.assertEqual(searched("Nemuro"), (43.3, 145.6, {"name": "根室", "wider_than_asked": False}))
        self.assertEqual(searched("河口湖站")[2]["name"], "河口湖")
        # No station of that name, so a place in the same district stands in.
        self.assertEqual(searched("伊豆")[2]["wider_than_asked"], True)
        # A resort or island has the position of its centre.
        self.assertEqual(searched("上高地"), (36.2, 137.6, {"name": "上高地", "wider_than_asked": False}))
        self.assertEqual(searched("宮古島"), (24.8, 125.3, {"name": "宮古島", "wider_than_asked": False}))
        self.assertEqual(searched("河原町"), (35.0, 135.8, {"name": "河原町", "wider_than_asked": False}))
        # A capital that shares its prefecture's name means the city, unless the prefecture is spelled out.
        self.assertEqual(searched("靜岡"), (35.0, 138.4, {"name": "静岡", "wider_than_asked": False}))
        self.assertEqual(searched("長崎"), (32.8, 129.9, {"name": "長崎", "wider_than_asked": False}))
        self.assertEqual(searched("清水寺")[2]["name"], "祇園")  # a sight uses its own area

    def test_tablecheck_gets_its_own_cuisine_codes(self):
        for word, code in {"日本料理": "japanese", "涮涮鍋": "shabu_shabu", "燒肉": "yakiniku", "甜點": "sweets"}.items():
            urls = []
            catalog = tablecheck.TableCheckCatalog(api_key="", request_fn=lambda url, *_: urls.append(url) or {})
            tablecheck.search(ask("上野", genre=word), catalog=catalog)
            self.assertEqual(parse_qs(urlsplit(urls[0]).query)["cuisine"], [code])

    def test_vacancy_by_name_asks_for_the_area(self):
        catalog = tablecheck.TableCheckCatalog(api_key="", request_fn=lambda *_: self.fail("sent a request"))
        result = availability.vacancy(Namespace(name="Fixture Sushi", url=None, id=None, area=None, people=2, days=1,
                                                date="2099-01-05", time="19:00", locale="tw"), catalog=catalog)
        self.assertEqual((result["available"], result["availability_reason"]), (False, "no_area"))

    def test_tablecheck_reads_the_large_reply_of_a_busy_area(self):
        body = json.dumps({"root": {}, "padding": "x" * (5 * 1024 * 1024)}).encode()
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with (
            patch.dict(os.environ, {"TABETAI_CACHE_DIR": tmp.name}),
            patch("tabetai.providers.transport.paced.keepalive.warm_host"),
            patch("urllib.request.urlopen", return_value=io.BytesIO(body)),
        ):
            self.assertEqual(tablecheck._default_request("https://example.test/", {}, 1)["root"], {})


if __name__ == "__main__":
    unittest.main()
