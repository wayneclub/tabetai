"""Offline tests for the pure-HTTP Hungry Hub provider."""

from argparse import Namespace
import json
from pathlib import Path
from unittest import TestCase
from urllib.parse import parse_qs, urlsplit

from tabetai.ports.catalog import SearchQuery
from tabetai.presentation.muse.assets import platform_icon_data_uri
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.providers import registry
from tabetai.providers.adapters.hungry_hub import HungryHubCatalog, booking_link, restaurant_id
from tabetai.providers.clients import hungry_hub as client

FIXTURES = Path(__file__).parent / "fixtures" / "hungry_hub"


class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self, _size: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class HungryHubClientTest(TestCase):
    def test_url_parsing_and_canonical_links(self):
        self.assertEqual(
            restaurant_id("https://web.hungryhub.com/en/restaurants/sample-buffet-gaysorn-bangkok?locale=en"),
            "sample-buffet-gaysorn-bangkok",
        )
        self.assertEqual(
            restaurant_id("https://hungryhub.com/cn/restaurants/sample-sushi-bar-bangkok"),
            "sample-sushi-bar-bangkok",
        )
        self.assertEqual(
            restaurant_id("https://web.hungryhub.com/restaurants/sample-sushi-bar-bangkok?locale=en"),
            "sample-sushi-bar-bangkok",
        )
        self.assertEqual(restaurant_id("4503"), "4503")
        self.assertIsNone(restaurant_id("https://user:pass@web.hungryhub.com/en/restaurants/sample-buffet"))
        self.assertIsNone(restaurant_id("https://evil.example/en/restaurants/sample-buffet"))
        self.assertEqual(
            booking_link("sample-buffet-gaysorn-bangkok", locale="tw"),
            "https://web.hungryhub.com/cn/restaurants/sample-buffet-gaysorn-bangkok",
        )

    def test_city_and_locale_resolution(self):
        self.assertEqual(client.resolve_city("TH", "Bangkok"), (1, "Bangkok"))
        self.assertEqual(client.resolve_city("TH", "Chiang Mai"), (2, "Chiang Mai"))
        self.assertEqual(client.resolve_city("TH", "Phuket"), (3, "Phuket"))
        self.assertEqual(client.resolve_city("TH", "Pattaya"), (4, "Pattaya"))
        self.assertEqual(client.resolve_city("SG", "Singapore"), (34, "Singapore"))
        self.assertEqual(client.resolve_city("MY", "Kuala Lumpur"), (61, "Kuala Lumpur"))
        self.assertEqual(client.resolve_city("VN", "Ho Chi Minh City"), (89, "Ho Chi Minh City"))
        self.assertEqual(client.locale_code("tw"), "cn")
        self.assertEqual(client.locale_code("cn"), "zh")
        self.assertEqual(client.locale_code("zh_TW"), "cn")
        self.assertEqual(client.locale_code("zh-Hant-HK"), "cn")
        self.assertEqual(client.locale_code("zh-Hans-CN"), "zh")
        self.assertEqual(client.locale_code("zh-SG"), "zh")
        self.assertEqual(client.locale_code("ja-JP"), "ja")
        self.assertEqual(client.locale_code("kr"), "ko")
        self.assertEqual(client.locale_code("ko-KR"), "ko")
        self.assertEqual(client.locale_code("th-TH"), "th")
        self.assertEqual(client.locale_code("ms-MY"), "ms")
        self.assertEqual(client.locale_code("vi-VN"), "vi")
        self.assertEqual(client.locale_code("en-US"), "en")
        self.assertEqual(client.cuisine_id("日料"), 11)
        self.assertEqual(client.cuisine_id("일식"), 11)
        self.assertEqual(client.cuisine_id("อาหารญี่ปุ่น"), 11)
        self.assertEqual(client.cuisine_id("中餐"), 7)
        self.assertEqual(client.dining_style_id("吃到饱"), 1647)
        self.assertEqual(client.dining_style_id("บุฟเฟ่ต์"), 1647)
        self.assertEqual(client.dining_style_id("ビュッフェ"), 1647)
        self.assertEqual(client.dining_style_id("뷔페"), 1647)
        self.assertEqual(client.sort_key("rating"), "highest_rating")
        self.assertEqual(client.sort_key("reviews"), "most_reviewed")
        self.assertEqual(client.sort_key("popular"), "most_popular")
        self.assertEqual(client.sort_key("new"), "new")
        self.assertEqual(client.cuisine_id("chinese"), 7)
        self.assertEqual(client.cuisine_id("italian"), 8)
        self.assertEqual(client.cuisine_id("japanese"), 11)
        self.assertEqual(client.cuisine_id("isaan"), 208)
        self.assertEqual(client.cuisine_id("steakhouse"), 1411)
        self.assertEqual(client.cuisine_id("american"), 32)
        self.assertEqual(client.parse_price_amount("฿1,399.5"), 1399.5)
        self.assertEqual(client.parse_price_amount("S$64"), 64.0)
        self.assertEqual(client.parse_price_amount("RM61"), 61.0)
        self.assertIsNone(client.parse_price_amount("free"))

    def test_photo_url_validation(self):
        self.assertEqual(
            client.photo_url("/uploads/restaurants/1001/cover.jpg"),
            "https://images.hungryhub.com/uploads/restaurants/1001/cover.jpg",
        )
        self.assertEqual(
            client.photo_url({"thumb": "/uploads/t.jpg", "large": "/uploads/l.jpg"}),
            "https://images.hungryhub.com/uploads/l.jpg",
        )
        self.assertIsNone(client.photo_url("https://untrusted.example/cover.jpg"))
        self.assertIsNone(client.photo_url("https://user:pass@images.hungryhub.com/cover.jpg"))

    def test_registry_resolves_hungry_hub_url(self):
        provider = registry.resolve(url="https://web.hungryhub.com/en/restaurants/sample-buffet-gaysorn-bangkok")
        self.assertEqual(provider.name, "hungry_hub")


class HungryHubCatalogTest(TestCase):
    def _make_opener(self, calls: list[str] | None = None):
        routes = {
            "/api/v5/restaurants/search.json": (FIXTURES / "search.json").read_bytes(),
            "/api/v5/restaurants/sample-buffet-gaysorn-bangkok/slug.json": (FIXTURES / "detail.json").read_bytes(),
            "/api/v5/restaurants/1001.json": (FIXTURES / "detail.json").read_bytes(),
            "/api/v5/restaurant_packages.json": (FIXTURES / "packages.json").read_bytes(),
            "/api/v5/reviews.json": (FIXTURES / "reviews.json").read_bytes(),
        }

        def opener(req, timeout=None):
            url = req.full_url
            if calls is not None:
                calls.append(url)
            path = urlsplit(url).path
            if path in routes:
                return routes[path]
            raise AssertionError(f"Unexpected URL: {url}")

        return opener

    def test_search_passes_filters_and_sorts(self):
        calls: list[str] = []
        catalog = HungryHubCatalog(opener=self._make_opener(calls))
        rows = catalog.search(SearchQuery(
            area="Bangkok",
            market="TH",
            genre="buffet",
            min_rating=4.5,
            sort="rating",
            limit=5,
            locale="tw",
        ))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "Sample Sushi Bar")
        self.assertEqual(rows[0]["rating"], 4.9)
        self.assertEqual(rows[1]["name"], "Sample Buffet Gaysorn")
        self.assertEqual(rows[1]["provider"], "hungry_hub")
        self.assertEqual(
            rows[1]["photo_url"],
            "https://images.hungryhub.com/uploads/restaurants/1001/photos/cover_large.png",
        )
        qs = parse_qs(urlsplit(calls[0]).query)
        self.assertEqual(qs["city_id"], ["1"])
        self.assertEqual(qs["dining_style_ids"], ["1647"])
        self.assertEqual(qs["sort_by"], ["highest_rating"])
        self.assertEqual(qs["locale"], ["cn"])

    def test_search_supports_price_sort(self):
        catalog = HungryHubCatalog(opener=self._make_opener())
        asc = catalog.search(SearchQuery(area="Bangkok", market="TH", sort="price_low", limit=5))
        self.assertEqual([r["price_amount"] for r in asc], [299.0, 659.0, 1890.0])
        desc = catalog.search(SearchQuery(area="Bangkok", market="TH", sort="price_high", limit=5))
        self.assertEqual([r["price_amount"] for r in desc], [1890.0, 659.0, 299.0])

    def test_exact_cuisine_keyword_omits_name_like_and_respects_flags(self):
        calls: list[str] = []
        catalog = HungryHubCatalog(opener=self._make_opener(calls))
        rows = catalog.search(SearchQuery(
            area="Bangkok",
            market="TH",
            keyword="japanese",
            ayce_food=True,
            kid_friendly=True,
            budget_min=500,
            budget_max=1000,
            limit=5,
        ))
        qs = parse_qs(urlsplit(calls[0]).query)
        self.assertEqual(qs["cuisine_ids"], ["11"])
        self.assertEqual(qs["dining_style_ids"], ["1647,1645"])
        self.assertNotIn("name_like", qs)
        self.assertEqual([r["name"] for r in rows], ["Sample Buffet Gaysorn"])

    def test_detail_loads_hours_reviews_menus_and_photos(self):
        catalog = HungryHubCatalog(opener=self._make_opener())
        detail = catalog.detail(
            "https://web.hungryhub.com/en/restaurants/sample-buffet-gaysorn-bangkok",
            locale="en",
            include_menu=True,
            include_photos=True,
        )
        self.assertEqual(detail["hours"], "Daily 10:00 - 22:00")
        self.assertEqual(detail["reviews"], 5000)
        self.assertEqual(detail["rating"], 4.8)
        self.assertEqual(detail["reviews_recent"][0]["author"], "Sample Diner")
        self.assertEqual(detail["menu_status"], "partial")
        self.assertEqual(
            [d["name"] for d in detail["dishes"]],
            ["Weekday International Buffet", "Wagyu Boat Noodles", "Truffle Soup"],
        )
        self.assertEqual(detail["dishes"][0]["price_text"], "฿1,299")
        self.assertEqual(detail["dishes"][0]["currency"], "THB")
        self.assertEqual(detail["dishes"][0]["source"], "section")
        self.assertEqual(detail["dishes"][0]["price_original"], "฿1,599")
        self.assertEqual(detail["dishes"][1]["menu"], "Weekday International Buffet")
        self.assertNotIn("https://images.hungryhub.com/uploads/packages/501/cover.jpg", detail["menu_photos"])
        self.assertIn(
            "https://images.hungryhub.com/uploads/packages/501/menu_full.jpg",
            detail["menu_photos"],
        )
        self.assertIn(
            "https://images.hungryhub.com/uploads/restaurants/1001/photos/cover_large.png",
            detail["photos"],
        )
        self.assertIn(
            "https://images.hungryhub.com/uploads/packages/501/cover.jpg",
            detail["photos"],
        )

    def test_gallery_returns_photos(self):
        catalog = HungryHubCatalog(opener=self._make_opener())
        gallery = catalog.gallery({"url": "https://web.hungryhub.com/en/restaurants/sample-buffet-gaysorn-bangkok"})
        self.assertEqual(gallery["provider"], "hungry_hub")
        self.assertGreaterEqual(gallery["count"], 3)
        self.assertFalse(any("logo" in url for url in gallery["photos"]))

    def test_decimal_prices_and_district_routing(self):
        from tabetai.providers.adapters.hungry_hub import _price_info
        self.assertEqual(
            _price_info({
                "currency_code": "SGD",
                "price_and_pricing_type": {"amount": 31, "amount_cents": 3167, "currency": "SGD", "format": "S$31.67"},
            }),
            ("S$31.67", 31.67),
        )
        self.assertEqual(
            _price_info({
                "currency_code": "VND",
                "price_and_pricing_type": {"amount": 1925000, "amount_cents": 1925000, "currency": "VND", "format": "1,925,000 ₫"},
            }),
            ("1,925,000 ₫", 1925000.0),
        )
        calls: list[str] = []

        def opener(req, timeout=None):
            calls.append(req.full_url)
            if "/agents/v1/search_restaurants" in req.full_url:
                return (
                    b'{"total":1,"page":1,"has_more":false,"results":[{'
                    b'"id":5149,"slug":"sample-sukhumvit-bangkok","name":"Sample Sukhumvit",'
                    b'"cuisine":"Japanese","dining_style":"Buffet","area":"Sukhumvit",'
                    b'"rating":4.6,"review_count":250,"price_from":"\\u0e3f1,399.5",'
                    b'"url":"https://web.hungryhub.com/en/restaurants/sample-sukhumvit-bangkok"}]}'
                )
            raise AssertionError(f"Unexpected URL: {req.full_url}")

        rows = HungryHubCatalog(opener=opener).search(SearchQuery(
            area="Sukhumvit",
            market="TH",
            genre="japanese",
            budget_max=1500,
            limit=5,
        ))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["price_amount"], 1399.5)
        qs = parse_qs(urlsplit(calls[0]).query)
        self.assertEqual(qs["city"], ["Bangkok"])
        self.assertIn("Sukhumvit", qs["query"][0])
        self.assertIn("japanese", qs["query"][0].casefold())
        self.assertEqual(qs["max_price"], ["1500"])

    def test_availability_and_booking_check(self):
        from tabetai.providers import markets
        from tabetai.providers.adapters.hungry_hub import booking_check

        detail_calls = 0

        def opener(req, timeout=None):
            nonlocal detail_calls
            path = urlsplit(req.full_url).path
            if path == "/api/v5/restaurants/sample-buffet-gaysorn-bangkok/slug.json":
                detail_calls += 1
                return (FIXTURES / "detail.json").read_bytes()
            if path == "/agents/v1/get_availability":
                qs = parse_qs(urlsplit(req.full_url).query)
                if qs.get("days") == ["7"]:
                    return (
                        b'{"dates":[{"date":"2027-01-10","status":"available"},'
                        b'{"date":"2027-01-11","status":"full"}]}'
                    )
                return (
                    b'{"date":"2027-01-10","times":['
                    b'{"time":"11:45","status":"available"},'
                    b'{"time":"12:00","status":"available"},'
                    b'{"time":"12:30","status":"full"}]}'
                )
            if path == "/agents/v1/get_packages":
                return (
                    b'{"restaurant":{"id":1001,"name":"Sample Buffet Gaysorn"},'
                    b'"packages":[{"id":59241,"name":"Korean Crab Paste D.I.Y.",'
                    b'"type":"All You Can Eat","pricing_type":"per_person",'
                    b'"price":"\\u0e3f2,299","min_party_size":1,"duration_minutes":120,'
                    b'"payment":"prepaid","description":"Includes buffet.",'
                    b'"booking_url":"https://web.hungryhub.com/en/restaurants/sample-buffet-gaysorn-bangkok/package/59241"}]}'
                )
            raise AssertionError(f"Unexpected URL: {req.full_url}")

        cat = HungryHubCatalog(opener=opener)
        slots = cat.availability_slots(
            {"url": "https://web.hungryhub.com/en/restaurants/sample-buffet-gaysorn-bangkok"},
            "2027-01-10",
            2,
        )
        self.assertEqual(slots, ["11:45", "12:00"])

        days = cat.availability_days({"id": "1001"}, "2027-01-10", 2, days=7)
        self.assertEqual(len(days), 2)
        self.assertEqual(days[0]["status"], "available")

        checked = booking_check(
            Namespace(
                url="https://web.hungryhub.com/en/restaurants/sample-buffet-gaysorn-bangkok",
                id=None,
                date="2027-01-10",
                time="12:00",
                people=2,
                plan_id="59241",
                locale="en",
            ),
            catalog=cat,
        )
        self.assertEqual(checked["provider"], "hungry_hub")
        self.assertTrue(checked["slot_available"])
        self.assertEqual([s["time"] for s in checked["slots"]], ["11:45", "12:00"])
        self.assertEqual(checked["form"]["requires_card"], True)
        self.assertEqual(checked["form"]["plans"][0]["payment"], "prepaid")
        self.assertEqual(checked["form"]["plans"][0]["price"], 2299.0)
        self.assertEqual(checked["form"]["plans"][0]["plan_id"], "59241")
        self.assertIn("/package/59241", checked["form_url"])

        # Second call with the same slug reuses cached numeric id without another slug.json fetch.
        self.assertEqual(detail_calls, 1)

        # Unavailable requested time returns False when times were shown.
        full_check = booking_check(
            Namespace(
                url=None,
                id="1001",
                date="2027-01-10",
                time="12:30",
                people=2,
                plan_id=None,
                locale="en",
            ),
            catalog=cat,
        )
        self.assertFalse(full_check["slot_available"])
        self.assertEqual(full_check["times_status"], "shown")

        # Unknown plan_id reports plan_not_sold and sets slot_available=False.
        missing_plan = booking_check(
            Namespace(
                url="https://web.hungryhub.com/en/restaurants/sample-buffet-gaysorn-bangkok",
                id=None,
                date="2027-01-10",
                time="12:00",
                people=2,
                plan_id="999999",
                locale="en",
            ),
            catalog=cat,
        )
        self.assertFalse(missing_plan["slot_available"])
        self.assertEqual(missing_plan["reason"], "plan_not_sold")
        self.assertEqual(detail_calls, 1)

        # Profile & market selection expose booking-check and vacancy.
        self.assertIn("hungry_hub", registry.names("vacancy"))
        self.assertIn("hungry_hub", registry.names("booking-check"))
        self.assertEqual(markets.select_provider("TH", "Bangkok", provider="hungry_hub", command="vacancy"), ("TH", "hungry_hub"))
        self.assertEqual(markets.select_provider("SG", "Singapore", provider="hungry_hub", command="vacancy"), ("SG", "hungry_hub"))

    def test_a_comparison_does_not_read_the_page_for_the_number_again(self):
        from tabetai.providers.adapters.hungry_hub import booking_check

        def opener(req, timeout=None):
            if "get_availability" in req.full_url and "1001" in req.full_url:
                return b'{"date":"2027-01-10","times":[{"time":"12:00","status":"available"}]}'
            if "get_packages" in req.full_url:
                return b'{"packages":[]}'
            raise AssertionError(f"Unexpected URL: {req.full_url}")

        checked = booking_check(
            Namespace(url="https://web.hungryhub.com/en/restaurants/sample-buffet-bangkok", id=None, date="2027-01-10", time="12:00",
                      people=2, plan_id=None, locale="en", matched={"provider_id": "hungry_hub:1001"}),
            catalog=HungryHubCatalog(opener=opener))
        self.assertTrue(checked["slot_available"])

    def test_a_name_is_asked_in_one_quick_request(self):
        asked = []

        def opener(req, timeout=None):
            asked.append(req.full_url)
            return json.dumps({"results": [{"id": 1001, "slug": "sample-tree-bangkok", "name": "Sample Tree Bangkok"}]}).encode()

        rows = HungryHubCatalog(opener=opener).by_name(SearchQuery(area="Bangkok", market="TH", keyword="Sample Tree Bangkok", limit=5))
        self.assertEqual([(row["name"], row["provider_id"]) for row in rows], [("Sample Tree Bangkok", "hungry_hub:1001")])
        self.assertEqual((len(asked), "/agents/v1/search_restaurants" in asked[0]), (1, True))

    def test_a_day_without_times_says_why(self):
        from tabetai.providers.adapters.hungry_hub import booking_check
        from tabetai.providers.transport.errors import status_error

        def check(*, times=None, two=None, states=(), page=None, date="2027-01-10", people=2):
            def opener(req, timeout=None):
                query = parse_qs(urlsplit(req.full_url).query)
                if "get_packages" in req.full_url:
                    return b'{"packages":[]}'
                if "get_availability" not in req.full_url:
                    return json.dumps({"data": {"id": "4503", "attributes": page or {}}}).encode()
                if query["days"] != ["1"]:
                    return json.dumps({"dates": [{"date": date, "status": state} for state in states]}).encode()
                state = two if two and query["party_size"] == ["2"] else times
                if state is None:
                    raise status_error(req.full_url, 502, "Hungry Hub API request failed", None)
                return json.dumps({"date": date, "times": [{"time": "12:00", "status": state}]}).encode()

            found = booking_check(Namespace(url=None, id="4503", date=date, time="12:00", people=people, plan_id=None, locale="en"),
                                  catalog=HungryHubCatalog(opener=opener))
            return found["slot_available"], found["availability_status"], found.get("availability_reason"), found.get("read_failed")

        self.assertEqual(check(times="full"), (False, "unavailable", None, None))
        self.assertEqual(check(times="full", two="available", people=30), (False, "unavailable", "no_table_for_this_party", None))
        page = {"allow_booking": True, "days_in_advance": 90, "expiry_date": "2027-03-31"}
        self.assertEqual(check(page=page, date="2027-04-01"), (None, "not_open_yet", "after_the_last_day_on_sale", None))
        self.assertEqual(check(page=page, states=["full"])[1:], ("unavailable", "no_booking_day", None))
        self.assertEqual(check(page=page, states=["available"]), (None, "unknown", "slots_not_listed", ["availability"]))
        self.assertEqual(check(page={"allow_booking": False})[1:], ("unsupported", "no_online_booking", None))
        self.assertEqual(check(page=page), (None, "unknown", "slots_not_listed", ["availability"]))

    def test_booking_check_handles_availability_502_gracefully(self):
        from tabetai.providers.adapters.hungry_hub import booking_check
        from tabetai.providers.transport.errors import status_error

        def opener(req, timeout=None):
            raise status_error(req.full_url, 502, "Hungry Hub API request failed", None)

        checked = booking_check(
            Namespace(
                url=None,
                id="4503",
                date="2027-06-15",
                time="12:00",
                people=2,
                plan_id=None,
                locale="en",
            ),
            catalog=HungryHubCatalog(opener=opener),
        )
        self.assertIsNone(checked["slot_available"])
        self.assertEqual(checked["times_status"], "times_not_shown")
        self.assertEqual(checked["availability_status"], "unknown")
        self.assertEqual(checked["read_failed"], ["availability"])

    def test_non_english_cuisine_keyword_translates_for_district_agent_search(self):
        calls: list[str] = []

        def opener(req, timeout=None):
            calls.append(req.full_url)
            if "/agents/v1/search_restaurants" in req.full_url:
                return (
                    b'{"total":1,"page":1,"has_more":false,"results":[{'
                    b'"id":5149,"slug":"sample-sukhumvit-bangkok","name":"Sample Sukhumvit",'
                    b'"cuisine":"Japanese","dining_style":"Buffet","area":"Sukhumvit",'
                    b'"rating":4.6,"review_count":250,"price_from":"\\u0e3f1,399.5",'
                    b'"url":"https://web.hungryhub.com/en/restaurants/sample-sukhumvit-bangkok"}]}'
                )
            raise AssertionError(f"Unexpected URL: {req.full_url}")

        rows = HungryHubCatalog(opener=opener).search(SearchQuery(
            area="Sukhumvit",
            market="TH",
            keyword="日式",
            limit=3,
            locale="tw",
        ))
        self.assertEqual(len(rows), 1)
        self.assertIn("/cn/restaurants/", rows[0]["url"])
        qs = parse_qs(urlsplit(calls[0]).query)
        self.assertEqual(qs["query"], ["japanese Sukhumvit"])

    def test_detail_marks_menu_failed_and_search_handles_blank_market(self):
        from tabetai.providers.transport.errors import status_error

        def opener(req, timeout=None):
            path = urlsplit(req.full_url).path
            if path == "/api/v5/restaurants/sample-buffet-gaysorn-bangkok/slug.json":
                return (FIXTURES / "detail.json").read_bytes()
            if path == "/api/v5/reviews.json":
                return (FIXTURES / "reviews.json").read_bytes()
            if path == "/api/v5/restaurant_packages.json":
                raise status_error(req.full_url, 500, "boom", None)
            if path == "/api/v5/restaurants/search.json":
                return (FIXTURES / "search.json").read_bytes()
            raise AssertionError(f"Unexpected URL: {req.full_url}")

        cat = HungryHubCatalog(opener=opener)
        detail = cat.detail("sample-buffet-gaysorn-bangkok", include_menu=True)
        self.assertEqual(detail["menu_status"], "unavailable")
        self.assertTrue(detail.get("_menu_failed"))
        self.assertEqual(detail["read_failed"], ["packages"])
        # Blank market should not drop valid Bangkok rows.
        rows = cat.search(SearchQuery(area="Bangkok", market="", limit=3))
        self.assertEqual(len(rows), 3)

    def test_recommendation_card_shows_hungry_hub_logo_and_rating(self):
        uri = platform_icon_data_uri("hungry_hub")
        self.assertTrue(uri.startswith("data:image/webp;base64,"))
        row = {
            "provider": "hungry_hub",
            "market": "TH",
            "name": "Sample Buffet Gaysorn",
            "url": "https://web.hungryhub.com/en/restaurants/sample-buffet-gaysorn-bangkok",
            "rating": 4.8,
            "reviews": 5000,
        }
        html = _render_card(1, row, dict(row), None, Namespace(lang="en", date=None, time=None, people=None, budget=None), "")
        value = html.split('<span class="st-k">Hungry Hub</span><span class="st-v">', 1)[1].split('</div>', 1)[0]
        self.assertIn(uri, value)
        self.assertTrue(value.endswith('4.80</span>'))
        self.assertNotIn("Tabelog", html)
