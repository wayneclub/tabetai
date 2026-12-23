import argparse
from datetime import date, timedelta
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai import cli
from tabetai.application import availability
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import hotpepper

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "hotpepper"

WEB_SEARCH_HTML = """
<div>
  <a href="/strJ000000001/">Fixture Ginza Izakaya</a>
  <img src="https://imgfp.hotp.jp/IMGH/00/01/P000000001/P000000001_238.jpg">
</div>
"""

WEB_DETAIL_HTML = """
<html><head>
<title>Fixture Ginza Izakaya | ホットペッパーグルメ</title>
<script type="application/ld+json">
{"@type":"Restaurant","name":"Fixture Ginza Izakaya","servesCuisine":"居酒屋","telephone":"03-0000-0000","priceRange":"3500円","address":{"addressRegion":"東京都","addressLocality":"中央区","streetAddress":"銀座1-1-1"}}
</script>
</head><body></body></html>
"""

WEB_COURSE_HTML = """
<div class="courseCassetteContent">
  <a href="/strJ000000001/course_cnod01/"></a>
  <ul><li>飲み放題付・季節の刺身コース</li><li>コース品数：8品</li></ul>
  <span class="priceNumber">5,000</span>
</div>
"""

WEB_FOOD_HTML = """
<ul class="menuList">
  <li><h4 class="title">特製だし巻き玉子</h4><p class="text">ふわふわの出汁巻き</p><p class="price">680円</p></li>
</ul>
"""


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class CombinedListingTest(unittest.TestCase):
    def listing(self, area, genre):
        asked = []

        def page(url, locale):
            asked.append(url)
            return WEB_SEARCH_HTML
        catalog = hotpepper.HotPepperCatalog(web_fetch_fn=page)
        try:
            return catalog.listing(SearchQuery(area=area, genre=genre, vacancy_date="2027-01-05")), asked
        except hotpepper.UnsupportedLookupError as error:
            return error.payload["reason"], asked

    def test_one_public_page_and_never_the_disallowed_search(self):
        rows, asked = self.listing("上野", "ramen")
        self.assertEqual(asked, ["https://www.hotpepper.jp/SA11/Y015/X045/G013/"])
        self.assertEqual(len(rows), 1)

    def test_no_exact_page_means_no_request(self):
        self.assertEqual(self.listing("上野", "sushi"), ("no_cuisine", []))
        self.assertEqual(self.listing("東京", "ramen"), ("no_area", []))


class HotPepperUrlTest(unittest.TestCase):
    def test_extracts_id_and_builds_official_handoff(self):
        url = "https://www.hotpepper.jp/strJ000000001/coupon/"
        self.assertTrue(hotpepper.is_hotpepper_url(url))
        self.assertEqual(hotpepper.hotpepper_id(url), "J000000001")
        self.assertEqual(hotpepper.canonical_url(url), "https://www.hotpepper.jp/strJ000000001/")
        self.assertEqual(hotpepper.booking_url(url, "tw"), "https://www.hotpepper.jp/strJ000000001/")

    def test_rejects_non_hotpepper_or_insecure_urls(self):
        self.assertFalse(hotpepper.is_hotpepper_url("http://www.hotpepper.jp/strJ000000001/"))
        self.assertFalse(hotpepper.is_hotpepper_url("https://evil.example/strJ000000001/"))
        self.assertFalse(hotpepper.is_hotpepper_url("https://user:pass@www.hotpepper.jp/strJ000000001/"))
        self.assertIsNone(hotpepper.hotpepper_id("https://restaurant.ikyu.com/116808/"))


class HotPepperUnsupportedWhenWebDisabledTest(unittest.TestCase):
    def test_search_detail_and_vacancy_report_unsupported_without_key_or_web(self):
        with patch.dict(os.environ, {}, clear=True):
            cat = hotpepper.HotPepperCatalog(api_key="", use_web=False)
            self.assertFalse(cat.supports_direct_lookup)
            with self.assertRaises(hotpepper.UnsupportedLookupError):
                cat.search(SearchQuery(area="Ginza", keyword="izakaya"))

            search_res = hotpepper.search(
                argparse.Namespace(area="Ginza", keyword="izakaya", locale="tw", limit=5),
                catalog=cat,
            )
            self.assertEqual(search_res["status"], "unsupported")

            detail_res = hotpepper.detail(
                argparse.Namespace(url="https://www.hotpepper.jp/strJ000000001/", locale="tw"),
                catalog=cat,
            )
            self.assertEqual(detail_res["status"], "unsupported")
            self.assertEqual(detail_res["id"], "J000000001")


class HotPepperWebAndApiTest(unittest.TestCase):
    def test_web_search_detail_courses_menus_and_vacancy(self):
        tomorrow = date.today() + timedelta(days=1)
        rdt = tomorrow.strftime("%Y%m%d")
        cal_html = f'<a href="/strJ000000001/course/?RDT={rdt}"><div class="multiLineList"><p class="cellNumber">{tomorrow.day}</p><p class="cellMark">◎</p></div></a>'

        def fake_web_fetch(url, locale="tw"):
            if "/course/" in url:
                return WEB_COURSE_HTML
            if "/food/" in url:
                return WEB_FOOD_HTML
            if "/strJ" in url:
                return WEB_DETAIL_HTML
            return WEB_SEARCH_HTML

        cat = hotpepper.HotPepperCatalog(
            api_key="",
            web_fetch_fn=fake_web_fetch,
            web_xhr_fn=lambda origin, url: cal_html,
        )
        self.assertTrue(cat.supports_direct_lookup)

        rows = cat.search(SearchQuery(area="Ginza", keyword="izakaya", limit=5))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Fixture Ginza Izakaya")

        detail = cat.detail("https://www.hotpepper.jp/strJ000000001/", "tw")
        self.assertEqual(detail["name"], "Fixture Ginza Izakaya")
        self.assertEqual(len(detail["courses"]), 1)
        self.assertEqual(detail["courses"][0]["price_num"], 5000)
        self.assertEqual(len(detail["menus"]), 1)
        self.assertEqual(detail["menus"][0]["name"], "特製だし巻き玉子")

        vac = availability.vacancy(
            argparse.Namespace(
                name="Fixture Ginza Izakaya",
                url="https://www.hotpepper.jp/strJ000000001/",
                id=None,
                area="Ginza",
                date=tomorrow.isoformat(),
                time="19:00",
                people=2,
                days=1,
                locale="tw",
            ),
            catalog=cat,
        )
        self.assertFalse(vac["available"])
        self.assertEqual(vac["availability_status"], "unknown")
        self.assertEqual(vac["availability_reason"], "slots_not_listed")
        self.assertEqual(cat.calendar_mark({"id": "J000000001"}, tomorrow.isoformat(), 2), "◎")

    def test_authorized_api_mode_with_fixture(self):
        payload = _load_fixture("gourmet_search.json")
        cat = hotpepper.HotPepperCatalog(
            api_key="hp_test_key",
            request_fn=lambda *_: payload,
            use_web=False,
        )
        rows = cat.search(SearchQuery(area="Ginza", keyword="izakaya", limit=5))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["provider_id"], "hotpepper:J000000001")
        self.assertEqual(rows[0]["credit"], hotpepper.CREDIT_TEXT)

        detail = cat.detail("https://www.hotpepper.jp/strJ000000001/", "tw")
        self.assertEqual(detail["name"], "Fixture Ginza Izakaya")
        self.assertEqual(detail["seats"], "48")

    def test_recruit_error_payload_raises_api_error(self):
        err_payload = {"results": {"error": [{"code": 2000, "message": "Invalid key"}]}}
        cat = hotpepper.HotPepperCatalog(api_key="bad_key", request_fn=lambda *_: err_payload)
        with self.assertRaises(hotpepper.HotPepperAPIError):
            cat.search(SearchQuery(keyword="sushi"))


class HotPepperCliTest(unittest.TestCase):
    def test_cli_routes_search_detail_and_vacancy_for_hotpepper(self):
        tomorrow = date.today() + timedelta(days=1)
        rdt = tomorrow.strftime("%Y%m%d")
        cal_html = f'<a href="/strJ000000001/course/?RDT={rdt}"><div class="multiLineList"><p class="cellNumber">{tomorrow.day}</p><p class="cellMark">○</p></div></a>'

        def fake_web_fetch(url, locale="tw"):
            if "/course/" in url:
                return WEB_COURSE_HTML
            if "/food/" in url:
                return WEB_FOOD_HTML
            if "/strJ" in url:
                return WEB_DETAIL_HTML
            return WEB_SEARCH_HTML

        with patch.dict(os.environ, {}, clear=True), patch.object(
            hotpepper, "fetch_web", side_effect=fake_web_fetch
        ), patch.object(hotpepper, "fetch_web_xhr", return_value=cal_html):
            buf = io.StringIO()
            with patch.object(sys, "argv", ["tabetai", "search", "--provider", "hotpepper", "--area", "Ginza"]), patch(
                "sys.stdout", buf
            ):
                cli.main()
            search_out = json.loads(buf.getvalue())
            self.assertEqual(search_out["status"], "ok")
            self.assertEqual(search_out["results"][0]["name"], "Fixture Ginza Izakaya")

            buf = io.StringIO()
            with patch.object(
                sys, "argv", ["tabetai", "detail", "--url", "https://www.hotpepper.jp/strJ000000001/"]
            ), patch("sys.stdout", buf):
                cli.main()
            detail_out = json.loads(buf.getvalue())
            self.assertEqual(detail_out["name"], "Fixture Ginza Izakaya")
            self.assertEqual(len(detail_out["courses"]), 1)
            self.assertEqual(len(detail_out["menus"]), 1)

            buf = io.StringIO()
            with patch.object(
                sys,
                "argv",
                ["tabetai", "vacancy", "--url", "https://www.hotpepper.jp/strJ000000001/", "--date", tomorrow.isoformat(), "--time", "19:00"],
            ), patch("sys.stdout", buf):
                cli.main()
            vac_out = json.loads(buf.getvalue())
            self.assertFalse(vac_out["available"])
            self.assertEqual(vac_out["availability_reason"], "slots_not_listed")

            buf = io.StringIO()
            with patch.object(
                sys,
                "argv",
                ["tabetai", "booking-check", "--url", "https://www.hotpepper.jp/strJ000000001/", "--date", tomorrow.isoformat(), "--time", "19:00"],
            ), patch("sys.stdout", buf):
                cli.main()
            bc_out = json.loads(buf.getvalue())
            self.assertEqual(bc_out["provider"], "hotpepper")
            self.assertTrue(bc_out["date_available"])
            self.assertEqual(bc_out["calendar_mark"], "○")
            self.assertEqual(bc_out["calendar_mark_code"], "instant_available")
            self.assertIn("有空位", bc_out["calendar_mark_meaning"])
            self.assertIsNone(bc_out["slot_available"])
            self.assertEqual(bc_out["availability_status"], "date_only")
            self.assertEqual(bc_out["slots"], [])
            self.assertEqual(len(bc_out["form"]["plans"]), 1)
