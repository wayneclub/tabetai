"""Sanitized unit tests for the OMAKASE provider adapter and registry wiring."""

import json
import sys
from argparse import Namespace
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.adapters import omakase

LISTING_HTML = """
<div class='c-rList_grid'>
  <div>
    <div class='c-restaurant_item'>
      <a href="/r/aa100001">
        <div class='c-restaurant_item_img'>
          <img alt="鮨 見本" class="c-restaurant_item_thumbnail" src="/r/thumb_image/aa100001/1/521x310%3E" />
        </div>
        <div class='c-restaurant_item_detail'>
          <h3 class='c-restaurant_item_title'>鮨 見本</h3>
          <span>寿司 / 東京都</span>
        </div>
      </a>
    </div>
  </div>
  <div>
    <div class='c-restaurant_item'>
      <a href="/r/bb200002">
        <div class='c-restaurant_item_img'>
          <img alt="焼鳥 見本" class="c-restaurant_item_thumbnail" src="/r/thumb_image/bb200002/2/521x310%3E" />
        </div>
        <div class='c-restaurant_item_detail'>
          <h3 class='c-restaurant_item_title'>焼鳥 見本</h3>
          <span>焼き鳥 / 大阪府</span>
        </div>
      </a>
    </div>
  </div>
</div>
"""

DETAIL_LD = {
    "@context": "https://schema.org",
    "@type": "Restaurant",
    "name": "鮨 見本(銀座)",
    "description": "江戸前鮨のカウンター店。",
    "address": {
        "@type": "PostalAddress",
        "streetAddress": "銀座1-2-3 見本ビル 2F",
        "addressLocality": "中央区",
        "addressRegion": "東京都",
        "postalCode": "1040061",
        "addressCountry": "JP",
    },
    "geo": {"@type": "GeoCoordinates", "latitude": 35.67, "longitude": 139.77},
    "priceRange": "¥22,000 - 33,000",
    "servesCuisine": "sushi",
    "image": ["https://omakase.in/rails/active_storage/blobs/proxy/sample/sushi.jpg"],
    "hasMenu": {
        "@type": "Menu",
        "hasMenuSection": {
            "@type": "MenuSection",
            "name": "Courses",
            "hasMenuItem": [
                {
                    "@type": "MenuItem",
                    "name": "おまかせコース",
                    "description": "季節の握りとつまみ",
                    "offers": {"@type": "Offer", "price": 22000, "priceCurrency": "JPY"},
                },
                {
                    "@type": "MenuItem",
                    "name": "特上おまかせ",
                    "offers": {"@type": "Offer", "price": 33000, "priceCurrency": "JPY"},
                },
            ],
        },
    },
    "acceptsReservations": True,
}
DETAIL_HTML = f'<script type="application/ld+json">{json.dumps(DETAIL_LD, ensure_ascii=False)}</script>'


class OmakaseTest(TestCase):
    def test_registry_resolves_omakase_urls_and_commands(self):
        provider = registry.resolve(url="https://omakase.in/r/aa100001")
        self.assertEqual(provider.name, "omakase")
        self.assertEqual(registry.resolve(url="https://omakase.in/en/r/aa100001").name, "omakase")
        self.assertTrue(provider.supports("search"))
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("booking-check"))
        self.assertTrue(provider.supports("session-sync"))

    def test_restaurant_id_and_booking_link(self):
        self.assertEqual(omakase.restaurant_id("https://omakase.in/r/aa100001"), "aa100001")
        self.assertEqual(omakase.restaurant_id("https://omakase.in/en/r/aa100001/"), "aa100001")
        self.assertEqual(omakase.restaurant_id("aa100001"), "aa100001")
        self.assertIsNone(omakase.restaurant_id("https://evil.example/r/aa100001"))
        self.assertEqual(omakase.booking_link("aa100001", "tw"), "https://omakase.in/r/aa100001")
        self.assertEqual(omakase.booking_link("aa100001", "en"), "https://omakase.in/en/r/aa100001")

    def test_search_parses_listing_and_builds_query_url(self):
        with patch.object(omakase.web, "page", return_value=LISTING_HTML) as mock_fetch:
            rows = omakase.create_catalog().search(SearchQuery(area="tokyo", genre="sushi", keyword="銀座", limit=5))
        called_url = mock_fetch.call_args.args[0]
        self.assertIn("area=kanto", called_url)
        self.assertIn("cuisine=sushi", called_url)
        self.assertIn("search_keywords=", called_url)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["provider"], "omakase")
        self.assertEqual(rows[0]["id"], "aa100001")
        self.assertEqual(rows[0]["name"], "鮨 見本")
        self.assertEqual(rows[0]["genre"], "寿司")
        self.assertEqual(rows[0]["area"], "東京都")

    def test_detail_parses_schema_org_json_ld_and_courses(self):
        with patch.object(omakase.web, "page", return_value=DETAIL_HTML):
            detail = omakase.create_catalog().detail("https://omakase.in/r/aa100001", "tw")
        self.assertEqual(detail["name"], "鮨 見本(銀座)")
        self.assertEqual(detail["address"], "東京都中央区銀座1-2-3 見本ビル 2F")
        self.assertEqual((detail["latitude"], detail["longitude"]), (35.67, 139.77))
        self.assertEqual((detail["budget_min"], detail["budget_max"]), (22000, 33000))
        self.assertEqual(len(detail["courses"]), 2)
        self.assertEqual(detail["courses"][0]["price_jpy"], 22000)
        self.assertTrue(detail["accepts_reservations"])

    def test_booking_check_reports_auth_required_without_token(self):
        args = Namespace(url="https://omakase.in/r/aa100001", date="2027-01-19", time="18:00", people=2, locale="tw")
        with patch.dict("os.environ", {"OMAKASE_API_TOKEN": ""}), \
             patch.object(omakase.web, "page", return_value=DETAIL_HTML):
            checked = omakase.booking_check(args)
        self.assertEqual(checked["provider"], "omakase")
        self.assertEqual(checked["availability_status"], "auth_required")
        self.assertEqual(checked["booking_url"], "https://omakase.in/r/aa100001")
        self.assertEqual(len(checked["courses"]), 2)

    def test_booking_check_uses_api_when_token_is_set(self):
        args = Namespace(url="https://omakase.in/r/aa100001", date="2027-01-19", time="18:00", people=2, locale="tw")
        api_json = json.dumps({"available_seats": [{"time": "18:00", "seats": 2}]})
        with patch.dict("os.environ", {"OMAKASE_API_TOKEN": "demo-token"}), \
             patch.object(omakase.web, "page", side_effect=[DETAIL_HTML, api_json]):
            checked = omakase.booking_check(args)
        self.assertEqual(checked["status"], "ok")
        self.assertEqual(checked["availability_status"], "checked")
        self.assertEqual(checked["slots"], [{"time": "18:00", "seats": 2}])

    def test_search_uses_en_prefix_and_paginates(self):
        self.assertEqual(
            omakase._search_url(SearchQuery(area="tokyo", genre="sushi", locale="en"), page=2),
            "https://omakase.in/en/r?area=kanto&cuisine=sushi&page=2",
        )
        page1 = '<div class="c-restaurant_item"><a href="/en/r/aa111111"><h3 class="c-restaurant_item_title">First</h3></a></div>'
        page2 = '<div class="c-restaurant_item"><a href="/en/r/bb222222"><h3 class="c-restaurant_item_title">Second</h3></a></div>'
        asked = []

        def fake_fetch(url, *, locale="tw", **kwargs):
            asked.append(url)
            return page2 if "page=2" in url else page1

        with patch.object(omakase, "_fetch", side_effect=fake_fetch):
            rows = omakase.OmakaseCatalog().search(SearchQuery(area="tokyo", genre="sushi", locale="en", pages=2, limit=5))
        self.assertEqual([r["name"] for r in rows], ["First", "Second"])
        self.assertTrue(asked[0].startswith("https://omakase.in/en/r?"))
        self.assertIn("page=2", asked[1])


class PublicSeatsTest(TestCase):
    """The days need a login, but the page says whether any seat is on sale, until when, and when more come."""

    def told(self, button, period="2027年1月31日(日)まで", more="未定"):
        return omakase._public_seats(f"<div class='p-r_reserve_btn'>{button}</div><th>現在の予約受付期間</th><td>{period}</td>"
                                     f"<th>次回枠の受付開始日時</th><td> {more} </td><th>最大予約頻度</th>")

    def test_the_button_the_period_and_the_next_sale_are_read(self):
        self.assertEqual(self.told("このお店を予約する", more="2027年1月1日 9:00"), {"state": "open", "until": "2027-01-31", "next_sale": "2027-01-01 09:00"})
        self.assertEqual(self.told("ご予約可能な枠がありません", "不定期"), {"state": "none"})
        self.assertEqual(self.told("ご予約開始までお待ちください", "期間未定"), {"state": "waiting"})
        self.assertEqual(self.told("ログインして空き枠を確認", "不定期"), {"state": "login"})
        self.assertEqual(omakase._public_seats("<p>changed</p>"), {})

    def test_a_check_without_a_login_carries_them(self):
        page = "このお店を予約する 現在の予約受付期間 2027年1月31日(日)まで"
        with patch.object(omakase, "_fetch", return_value=page):
            check = lambda day: omakase.booking_check(Namespace(url="https://omakase.in/r/aa100001", date=day, people=2, locale="tw"))
            near, far = check("2027-01-20"), check("2027-02-02")
        self.assertEqual((near["public_seats"]["state"], near.get("open_until"), near["availability_status"]), ("open", None, "auth_required"))
        self.assertEqual(far["open_until"], "2027-01-31")
