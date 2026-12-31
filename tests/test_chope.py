"""Unit tests for the pure HTTP Chope client and adapter."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.adapters import chope as adapter
from tabetai.providers.clients import chope as client
from tabetai.providers.transport import reading

SEARCH_HTML = """
<div class="merchants_trending">
  <ul class="right_card_box">
    <li type_id="1" v-rank="1" location="River Valley"
        class="card_container v-new-search-item-mixpanel-info"
        data-scribe-restaurant-id="hakusushisample01"
        data-scribe-menu-avail="true" data-scribe-deal-avail="false"
        vendor_type="reservable" rezid="hakusushisample01">
      <a href="/singapore-restaurants/restaurant/haku-sushi">
        <img data-src="https://static.chope.co/uploads/2024/10/s-324x182x80xo_Haku.jpg"/>
      </a>
      <a class="res_name" href="/singapore-restaurants/restaurant/haku-sushi">
        <h2>Haku Sushi</h2>
      </a>
      <div class="content_sec">
        <span>4.7</span>
        <span>(117 reviews)</span>
      </div>
      <ul class="content_thi">
        <li><span class="price"><b class="select-price">$$$$</b></span></li>
        <li>Japanese</li>
        <li>River Valley</li>
      </ul>
      <div class="content_fif">
        <div class="deals">On the Menu: Hon Maguro <strong>Sushi</strong></div>
      </div>
      <div class="menu_list">
        <div class="menu_btn"><a href="https://static.chope.co/uploads/2026/03/Haku-Menu.pdf">Menu</a></div>
      </div>
    </li>
    <li type_id="1" v-rank="2" location="Orchard"
        class="card_container"
        data-scribe-restaurant-id="shabujinsample02"
        data-scribe-menu-avail="false" data-scribe-deal-avail="true"
        vendor_type="reservable" rezid="shabujinsample02">
      <a href="/singapore-restaurants/restaurant/shabu-jin-sg">
        <img src="https://static.chope.co/uploads/2022/10/s-324x182x80xo_Shabu.jpg"/>
      </a>
      <h2>Shabu Jin</h2>
      <div class="content_sec">
        <span>5.0</span>
        <span>(13 reviews)</span>
      </div>
      <span class="price"><b class="select-price">$$$$$</b></span>
    </li>
  </ul>
</div>
"""

DETAIL_HTML = """
<html>
<head>
<script type="application/ld+json">
{
  "@context": "http://schema.org",
  "@type": "Restaurant",
  "@id": "https://www.chope.co/singapore-restaurants/restaurant/haku-sushi",
  "name": "Haku Sushi",
  "image": "https://static.chope.co/uploads/2024/10/Haku-Cover.jpg",
  "address": {
    "@type": "PostalAddress",
    "streetAddress": "1 Kim Seng Promenade #B1-135",
    "addressLocality": "Singapore"
  },
  "geo": {"@type": "GeoCoordinates", "latitude": "1.293984", "longitude": "103.832088"},
  "telephone": "+6562351645",
  "priceRange": "$$$$",
  "aggregateRating": {"@type": "AggregateRating", "ratingValue": "4.7", "reviewCount": 117},
  "review": [
    {
      "@type": "Review",
      "reviewRating": {"@type": "Rating", "ratingValue": "5.0"},
      "author": {"@type": "Person", "name": "Alice"},
      "reviewBody": "Fresh tuna and lovely counter service."
    }
  ]
}
</script>
</head>
<body>
  <input type="hidden" id="rid" value="hakusushisample01" />
  <li class="price-range-scribe"><a href="#"><font color='#6C6F95'>$$$$</font></a></li>
  <img data-original="https://static.chope.co/uploads/2024/10/Haku-Nigiri.jpg" src="https://static.chope.co/static/mainwebsite5.0/img/zw.png" />
  <img data-original="https://static.chope.co/uploads/2024/10/Haku-Nigiri.jpg?date=2026081315" />
  <img data-original="https://static.chope.co/uploads/2024/10/s-296x148x80xo_Haku-Nigiri.jpg" />
  <a href="https://www.chope.co/singapore-restaurants/restaurant-search/cuisine/japanese-16">Japanese</a>
  <a href="https://www.chope.co/singapore-restaurants/restaurant-search/location/river-valley-1">River Valley</a>
  <div class="dishes_box" data-url="https://static.chope.co/uploads/2026/03/Lunch-Menu.pdf">
    <div class="dishes_box_pos mdp-menu-scribe" data-menu-name-scribe="Lunch Menu">
      <img data-original="https://static.chope.co/uploads/2026/03/p-1x0x0x85_Lunch-Menu.pdf" />
    </div>
    <p>Lunch Menu</p>
  </div>
  <div class="love_dishes">
    <div class="love_dishes_nav">
      <div class="love_dishes_box">
        <div class="love_dishes_box_a">
          <img data-original="https://static.chope.co/uploads/2024/09/jewel.jpg" src="https://static.chope.co/static/mainwebsite5.0/img/zw.png" />
        </div>
        <p>Haku Signature Jewel Sushi</p>
        <p class="scr">3 jewels of bluefin tuna.</p>
      </div>
    </div>
  </div>
  <div>Monday 11:30 AM-03:00 PM,06:00 PM-10:00 PM Tuesday 11:30 AM-03:00 PM,06:00 PM-10:00 PM</div>
  <div class="list_review_item">
    <div class="list_review_item_star">
      <span class="stars_nav_num">5.0</span>
      <span class="data_review">6 days ago</span>
    </div>
    <span class="name_review">Alice</span>
    <p class="nav_review_no_shide">Fresh tuna and lovely counter service.</p>
  </div>
</body>
</html>
"""

TIMES_HTML = (
    "<option reservation_charge='0' vocate_time=\"\" value=\"11:30 am\">11:30 am</option>"
    "<option reservation_charge='0' vocate_time=\"\" value=\"7:00 pm\">7:00 pm</option>"
    "<option reservation_charge='50' vocate_time=\"\" value=\"8:30 pm\">8:30 pm</option>"
)


class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self, n: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ChopeTest(unittest.TestCase):
    def test_url_and_city_resolution(self):
        self.assertEqual(
            client.parse_url("https://www.chope.co/singapore-restaurants/restaurant/haku-sushi"),
            ("singapore", "haku-sushi"),
        )
        self.assertEqual(
            client.parse_url("https://www.chope.co/bangkok-restaurants/restaurant/coca-surawong"),
            ("bangkok", "coca-surawong"),
        )
        self.assertIsNone(client.restaurant_id("https://example.com/singapore-restaurants/restaurant/foo"))
        self.assertEqual(client.resolve_city("SG", "Orchard"), "singapore")
        self.assertEqual(client.resolve_city("TH", "Phuket"), "phuket")
        self.assertEqual(client.resolve_city("ID", "Bali"), "bali")
        self.assertEqual(client.resolve_city("CN", "上海"), "shanghai")
        self.assertEqual(client.cuisine_id("singapore", "Japanese"), "16")
        self.assertEqual(client.cuisine_id("bangkok", "Thai"), "1337")
        self.assertEqual(client.cuisine_id("phuket", "Seafood"), "1206")
        self.assertEqual(client.cuisine_id("jakarta", "Indonesian"), "819")
        self.assertEqual(client.cuisine_id("bali", "Japanese"), "900")
        self.assertEqual(client.cuisine_id("shanghai", "Chinese"), "390")
        self.assertEqual(
            client.booking_url("hakusushisample01"),
            "https://book.chope.co/booking?rid=hakusushisample01",
        )

    def test_search_filters_sorting_and_parsing(self):
        seen_urls: list[str] = []

        def opener(req, timeout=20):
            seen_urls.append(req.full_url)
            payload = {"content": SEARCH_HTML, "page": 1, "loadmore": 0, "is_empty": 0}
            return json.dumps(payload).encode("utf-8")

        cat = adapter.ChopeCatalog(opener=opener)
        rows = cat.search(
            SearchQuery(
                market="SG",
                area="Singapore",
                genre="Japanese",
                sort="rating",
                budget_max=70,
                vacancy_date="2027-01-02",
                vacancy_time="19:00",
                people=2,
                pages=1,
            )
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["provider"], "chope")
        self.assertEqual(rows[0]["name"], "Shabu Jin")  # 5.0 ranked ahead of 4.7
        self.assertEqual(rows[1]["name"], "Haku Sushi")
        self.assertEqual(rows[1]["cuisine"], "Japanese")
        self.assertEqual(rows[1]["categories"], ["Japanese"])
        self.assertEqual(rows[1]["area_genre"], "River Valley / Japanese")
        self.assertEqual(rows[1]["highlight"], "On the Menu: Hon Maguro Sushi")
        self.assertEqual(rows[1]["menu_links"][0]["url"], "https://static.chope.co/uploads/2026/03/Haku-Menu.pdf")
        self.assertTrue(rows[1]["menu_available"])

        parsed = urlparse(seen_urls[0])
        qs = parse_qs(parsed.query)
        self.assertEqual(qs["cuids"], ["16"])
        self.assertNotIn("ops", qs)
        self.assertEqual(qs["order"], ["8"])
        self.assertEqual(qs["date"], ["2027-01-02"])
        self.assertNotIn("time", qs)  # Chope's get_merchant_result returns 0 results when time= is set
        self.assertEqual(qs["adults"], ["2"])

    def test_detail_gallery_and_menu(self):
        def opener(req, timeout=20):
            return DETAIL_HTML.encode("utf-8")

        cat = adapter.ChopeCatalog(opener=opener)
        detail = cat.detail(
            "https://www.chope.co/singapore-restaurants/restaurant/haku-sushi",
            include_menu=True,
            include_photos=True,
        )
        self.assertEqual(detail["name"], "Haku Sushi")
        self.assertEqual(detail["rid"], "hakusushisample01")
        self.assertEqual(detail["booking_url"], "https://book.chope.co/booking?rid=hakusushisample01")
        self.assertEqual(cat.menus({}, info=detail)["menu_url"], detail["menu_links"][0]["url"])
        self.assertEqual(detail["rating"], 4.7)
        self.assertEqual(detail["reviews"], 117)
        self.assertEqual(detail["telephone"], "+6562351645")
        self.assertEqual(detail["geo"], {"lat": 1.293984, "lng": 103.832088})
        self.assertEqual(detail["categories"], ["Japanese"])
        self.assertEqual(detail["cuisine"], "Japanese")
        self.assertEqual(detail["area_genre"], "River Valley / Japanese")
        self.assertIn("Mon 11:30 AM", detail["hours"])
        self.assertEqual(detail["reviews_recent"][0]["author"], "Alice")
        self.assertEqual(detail["reviews_recent"][0]["rating"], 5.0)
        self.assertEqual(detail["reviews_recent"][0]["created_at"], "6 days ago")
        self.assertEqual(detail["reviews_recent"][0]["excerpt"], "Fresh tuna and lovely counter service.")
        # Excludes thumbnails (s-296x...) and PDFs from gallery photos
        self.assertEqual(
            detail["photos"],
            [
                "https://static.chope.co/uploads/2024/10/Haku-Cover.jpg",
                "https://static.chope.co/uploads/2024/10/Haku-Nigiri.jpg",
                "https://static.chope.co/uploads/2024/09/jewel.jpg",
            ],
        )
        # Menu highlights + PDF links
        self.assertEqual(detail["menu_status"], "partial")
        self.assertEqual(detail["dishes"][0]["name"], "Haku Signature Jewel Sushi")
        self.assertEqual(detail["dishes"][0]["description"], "3 jewels of bluefin tuna.")
        self.assertEqual(detail["menu_links"][0]["name"], "Lunch Menu")
        self.assertTrue(detail["menu_links"][0]["url"].endswith("Lunch-Menu.pdf"))
        self.assertEqual(detail["menu_scope"], "menu_highlights")
        self.assertEqual(detail["menu_photos"], [])
        self.assertEqual(detail["menu_files"], [detail["menu_links"][0]["url"]])

    def test_a_restaurant_page_is_not_taken_for_a_check_of_visitors(self):
        """Through the real opener: the other tests replace it, so they missed that every page became a 429."""
        def answer(body):
            response = _FakeResponse(b"<!DOCTYPE html>" + body.encode())
            response.headers = {}
            return response

        with patch.object(reading.web, "urlopen", side_effect=lambda *_: answer(DETAIL_HTML)), \
                patch.object(reading, "Cooldown") as pause:
            pause.return_value.remaining.return_value = 0
            detail = client.restaurant_detail("haku-sushi")
            self.assertEqual(detail["slug"], "haku-sushi")
            self.assertEqual(detail["rid"], "hakusushisample01")
            pause.return_value.start.assert_not_called()
            with self.assertRaises(HTTPError):  # a list is data, so a page in its place is still a check
                client.search_restaurants("singapore")

    def test_availability_and_booking_check(self):
        def opener(req, timeout=20):
            url = req.full_url
            if "/categories/get_times" in url:
                return json.dumps({"data": TIMES_HTML}).encode("utf-8")
            if "/categories/get_availability_section" in url:
                return json.dumps({
                    "code": 200,
                    "data": {
                        "message": "",
                        "result": [
                            {"section_id": "s1", "section_name": "Counter Seats", "status": 1, "section_desc": ""},
                            {"section_id": "s2", "section_name": "Dining Table", "status": 0, "section_desc": ""},
                        ],
                    },
                }).encode("utf-8")
            return DETAIL_HTML.encode("utf-8")

        cat = adapter.ChopeCatalog(opener=opener)
        args = SimpleNamespace(
            url="https://www.chope.co/singapore-restaurants/restaurant/haku-sushi",
            id=None,
            date="2027-01-02",
            time="19:00",
            people=2,
        )
        res = adapter.booking_check(args, catalog=cat)
        self.assertEqual(res["provider"], "chope")
        self.assertEqual(res["rid"], "hakusushisample01")
        self.assertTrue(res["slot_available"])
        self.assertEqual(res["times_status"], "shown")
        self.assertEqual(res["times_source"], "chope_get_times")
        self.assertEqual([s["time"] for s in res["slots"]], ["11:30", "19:00", "20:30"])
        self.assertEqual(res["sections"][0]["name"], "Counter Seats")
        self.assertTrue(res["sections"][0]["available"])
        self.assertFalse(res["sections"][1]["available"])
        self.assertFalse(res["form"]["requires_card"])  # 19:00 slot has reservation_charge='0'
        self.assertEqual(res["form_url"], "https://book.chope.co/booking?rid=hakusushisample01")

    def test_a_day_without_times_is_never_called_full(self):
        section_calls = 0

        def opener(req, timeout=20):
            nonlocal section_calls
            if "/categories/get_times" in req.full_url:
                return json.dumps({"data": "undefined", "code": 400}).encode("utf-8")
            if "/categories/get_availability_section" in req.full_url:
                section_calls += 1
                return json.dumps({"code": 200, "data": {"result": []}}).encode("utf-8")
            return DETAIL_HTML.encode("utf-8")

        cat = adapter.ChopeCatalog(opener=opener)
        args = SimpleNamespace(
            url="https://www.chope.co/singapore-restaurants/restaurant/haku-sushi",
            id=None,
            date="2020-01-01",
            time="19:00",
            people=2,
        )
        res = adapter.booking_check(args, catalog=cat)
        self.assertEqual(res["slots"], [])
        self.assertEqual(res["times_status"], "times_not_shown")
        # The site answers a full day, a day off and a day that is not open yet in the same way.
        self.assertEqual(res["availability_status"], "unknown")
        self.assertIsNone(res["slot_available"])
        self.assertEqual(section_calls, 0)

    def test_a_table_for_two_says_that_only_this_party_finds_none(self):
        def times(rid, date, *, adults, **_):
            return [{"time": "19:00"}] if adults == 2 else []

        args = SimpleNamespace(url="https://www.chope.co/singapore-restaurants/restaurant/haku-sushi", id=None, date="2027-01-08", time="19:00", people=12)
        with patch.object(adapter.client, "get_times", side_effect=times):
            res = adapter.booking_check(args, catalog=adapter.ChopeCatalog(opener=lambda req, timeout=20: DETAIL_HTML.encode("utf-8")))
        self.assertEqual((res["slot_available"], res["availability_reason"]), (False, "no_table_for_this_party"))

    def test_menus_gallery_and_availability_helpers(self):
        def opener(req, timeout=20):
            url = req.full_url
            if "/categories/get_times" in url:
                return json.dumps({"data": TIMES_HTML}).encode("utf-8")
            if "/categories/get_availability_section" in url:
                return json.dumps({
                    "code": 200,
                    "data": {"result": [{"section_id": "s1", "section_name": "Counter", "status": 1, "section_desc": ""}]},
                }).encode("utf-8")
            return DETAIL_HTML.encode("utf-8")

        cat = adapter.ChopeCatalog(opener=opener)
        venue = {"url": "https://www.chope.co/singapore-restaurants/restaurant/haku-sushi", "rid": "hakusushisample01"}
        # menus() reuses known info when provided
        known = cat.menus(venue, info={
            "menu_status": "loaded",
            "menu": [],
            "menu_links": [{"name": "Cached", "url": "https://static.chope.co/a.pdf"}],
        })
        self.assertEqual(known["menu_links"][0]["name"], "Cached")
        # gallery() returns deduped photos
        gal = cat.gallery(venue)
        self.assertEqual(gal["provider"], "chope")
        self.assertEqual(gal["count"], 3)
        # availability_slots() and availability_sections()
        slots = cat.availability_slots(venue, "2027-01-02", people=2)
        self.assertEqual(slots, ["11:30", "19:00", "20:30"])
        sections = cat.availability_sections(venue, "2027-01-02", "19:00", people=2)
        self.assertEqual(sections[0]["name"], "Counter")
        self.assertTrue(sections[0]["available"])

    def test_non_sg_price_labels_parsed_separately_from_categories(self):
        samples = [
            ("bangkok", "BBB (&lt;B1500)", "Thai", "Silom", "BBB (<B1500)"),
            ("jakarta", "$$ (Rp 100.000 - 250.000)", "Indonesian", "SCBD", "$$ (Rp 100.000 - 250.000)"),
            ("shanghai", "￥100 - ￥200", "Chinese", "Huangpu", "￥100 - ￥200"),
        ]
        for city, raw_price, cuisine, area, expected_price in samples:
            html = f"""
            <li type_id="1" location="{area}" class="card_container" rezid="sample12345">
              <a href="/{city}-restaurants/restaurant/sample-place"><h2>Sample Place</h2></a>
              <ul class="content_thi">
                <li>{raw_price}</li>
                <li>{cuisine}</li>
                <li>{area}</li>
              </ul>
            </li>
            """
            items = client.parse_search_cards(html, city=city)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["price_range"], expected_price)
            self.assertEqual(items[0]["categories"], [cuisine])

    def test_book_url_rid_and_multicity_price_ops(self):
        self.assertEqual(
            client.booking_rid_from_url("https://book.chope.co/booking?rid=hakusushisample01"),
            "hakusushisample01",
        )
        self.assertIsNone(client.booking_rid_from_url("https://example.com/booking?rid=hakusushisample01"))
        for city, market, ceiling in (("Bangkok", "TH", 450), ("Jakarta", "ID", 350000)):
            from unittest.mock import patch
            with patch.object(client, "search_restaurants", return_value={"items": []}) as search:
                adapter.ChopeCatalog().search(SearchQuery(market=market, area=city, budget_max=ceiling))
                self.assertIsNone(search.call_args.kwargs["ops"])

        def opener(req, timeout=20):
            if "/categories/get_times" in req.full_url:
                return json.dumps({"data": TIMES_HTML}).encode("utf-8")
            if "/categories/get_availability_section" in req.full_url:
                return json.dumps({"code": 200, "data": {"result": []}}).encode("utf-8")
            raise AssertionError(f"Should not fetch detail HTML for book.chope.co rid URL: {req.full_url}")

        res = adapter.booking_check(
            SimpleNamespace(url="https://book.chope.co/booking?rid=hakusushisample01", id=None, date="2027-01-02", time="7:00 pm", people=2),
            catalog=adapter.ChopeCatalog(opener=opener),
        )
        self.assertEqual(res["rid"], "hakusushisample01")
        self.assertEqual(res["time"], "19:00")
        self.assertTrue(res["slot_available"])

    def test_compact_hours_fallback(self):
        html = "<html><body><div>Mon-Thu: 10am-10pm Fri-Sun: 8am-11pm</div></body></html>"
        parsed = client.parse_detail_html(html, city="jakarta", slug="sample-jkt")
        self.assertEqual(parsed["hours"], "Mon-Thu 10am-10pm / Fri-Sun 8am-11pm")
        html2 = "<html><body><div>Mon-Sun: 11am-11pm</div></body></html>"
        parsed2 = client.parse_detail_html(html2, city="bali", slug="sample-bali")
        self.assertEqual(parsed2["hours"], "Mon-Sun 11am-11pm")

    def test_multilingual_lang_codes_and_review_labels(self):
        self.assertEqual(client.lang_code("en"), "en_US")
        self.assertEqual(client.lang_code("th"), "th_TH")
        self.assertEqual(client.lang_code("id"), "id_ID")
        self.assertEqual(client.lang_code("cn"), "zh_CN")
        self.assertEqual(client.lang_code("zh-CN"), "zh_CN")
        # Chope has no zh_TW bundle; falls back to en_US cleanly.
        self.assertEqual(client.lang_code("tw"), "en_US")
        self.assertEqual(
            client.restaurant_url("blue-elephant-restaurant-bkk", city="bangkok", locale="th"),
            "https://www.chope.co/bangkok-restaurants/restaurant/blue-elephant-restaurant-bkk?lang=th_TH",
        )
        self.assertEqual(
            client.restaurant_url("haku-sushi", city="singapore", locale="en"),
            "https://www.chope.co/singapore-restaurants/restaurant/haku-sushi",
        )
        for city, label in (
            ("bangkok", "รีวิว"),
            ("jakarta", "Ulasan"),
            ("shanghai", "评论"),
        ):
            html = (
                f'<li type_id="1" class="card_container" rezid="s123">'
                f'<a href="/{city}-restaurants/restaurant/sample-place"><h2>Sample</h2></a>'
                f'<div class="content_sec"><span>4.8</span><span>(42 {label})</span></div></li>'
            )
            items = client.parse_search_cards(html, city=city)
            self.assertEqual(items[0]["rating"], 4.8)
            self.assertEqual(items[0]["reviews"], 42)

        seen: list[str] = []

        def opener(req, timeout=20):
            seen.append(req.full_url)
            return json.dumps({"content": SEARCH_HTML, "page": 1, "loadmore": 0, "is_empty": 0}).encode("utf-8")

        rows = adapter.ChopeCatalog(opener=opener).search(
            SearchQuery(market="TH", area="Bangkok", locale="th", pages=1)
        )
        self.assertEqual(parse_qs(urlparse(seen[0]).query)["lang"], ["th_TH"])
        self.assertTrue(rows[0]["url"].endswith("?lang=th_TH"))

        # Detail page without JSON-LD falls back to <h1>, v-latitude/v-longitude, location block, and 营业时间
        sh_html = (
            '<html><body><h1>艾美轩中餐厅</h1>'
            '<li v-latitude="31.2345" v-longitude="121.4762"></li>'
            '<h3 class="fl">位置</h3><span class="fl">'
            '<p><a href="/shanghai-restaurants/restaurant-search/location/Huangpu-462">黄浦区</a></p>'
            '<p>上海市黄浦区南京东路789号<br>世贸艾美皇家酒店8楼</p>'
            '<a href="https://api.map.baidu.com/marker?location=31.24,121.48">地图</a></span>'
            '<h3>营业时间</h3><span>周一至周日：上午11点30分至下午2点30分，下午5点30分至晚上10点</span>'
            '</body></html>'
        )
        sh_detail = adapter._normalize_detail(
            client.parse_detail_html(sh_html, city="shanghai", slug="ai-mei-chinese-restaurant"),
            locale="cn",
        )
        self.assertEqual(sh_detail["name"], "艾美轩中餐厅")
        self.assertEqual(sh_detail["geo"], {"lat": 31.2345, "lng": 121.4762})
        self.assertEqual(sh_detail["address"], "上海市黄浦区南京东路789号 世贸艾美皇家酒店8楼")
        self.assertEqual(sh_detail["hours"], "周一至周日：上午11点30分至下午2点30分，下午5点30分至晚上10点")
        self.assertTrue(sh_detail["url"].endswith("?lang=zh_CN"))

        # JSON-LD streetAddress with embedded HTML tags is stripped cleanly
        th_html = (
            '<script type="application/ld+json">{"@type":"Restaurant","name":"Sample TH",'
            '"address":{"streetAddress":"233 ถนน <span>สุรศักดิ์</span> กรุงเทพฯ"}}</script>'
            '<ul class="v-category_bar"><li>BBBB (&gt;B1500)</li><li>สาทร</li><li>ฮาลาล</li></ul>'
            '<div>Senin-Kamis: 10.00-22.00 Jumat-Minggu: 08.00-23.00</div>'
        )
        th_detail = adapter._normalize_detail(
            client.parse_detail_html(th_html, city="bangkok", slug="sample-th"),
            locale="th",
        )
        self.assertEqual(th_detail["address"], "233 ถนน สุรศักดิ์ กรุงเทพฯ")
        self.assertEqual(th_detail["categories"], ["ฮาลาล"])
        self.assertEqual(th_detail["area_genre"], "สาทร / ฮาลาล")
        self.assertEqual(th_detail["hours"], "Senin-Kamis 10.00-22.00 / Jumat-Minggu 08.00-23.00")

    def test_location_id_filtering_uses_loids_not_keyword(self):
        self.assertEqual(client.location_id("singapore", "Orchard"), "120")
        self.assertEqual(client.location_id("singapore", "烏節路"), "120")
        self.assertEqual(client.location_id("singapore", "牛車水"), "105")
        self.assertEqual(client.location_id("singapore", "濱海灣"), "108")
        self.assertEqual(client.location_id("singapore", "River Valley"), "123")
        self.assertEqual(client.location_id("bangkok", "Thong Lo"), "642")
        self.assertEqual(client.location_id("bangkok", "thonglor"), "642")
        self.assertEqual(client.location_id("bangkok", "通羅"), "642")
        self.assertEqual(client.location_id("bangkok", "暹羅"), "615")
        self.assertEqual(client.location_id("bangkok", "是隆"), "633")
        self.assertEqual(client.location_id("bangkok", "素坤逸"), "636")
        self.assertIsNone(client.location_id("jakarta", "SCBD"))

        seen_urls: list[str] = []

        def opener(req, timeout=20):
            seen_urls.append(req.full_url)
            return json.dumps({"content": SEARCH_HTML, "page": 1, "loadmore": 0, "is_empty": 0}).encode("utf-8")

        adapter.ChopeCatalog(opener=opener).search(
            SearchQuery(market="SG", area="Orchard", genre="Japanese", pages=1)
        )
        qs = parse_qs(urlparse(seen_urls[0]).query)
        self.assertEqual(qs["loids"], ["120"])
        self.assertEqual(qs["cuids"], ["16"])
        self.assertEqual(qs.get("restaurant_keyword", [""])[0], "")

    def test_registry_and_profile_wiring(self):
        self.assertIn("chope", registry.names("search"))
        self.assertIn("chope", registry.names("vacancy"))
        self.assertEqual(
            registry.owner("https://www.chope.co/singapore-restaurants/restaurant/haku-sushi"),
            "chope",
        )


if __name__ == "__main__":
    unittest.main()
