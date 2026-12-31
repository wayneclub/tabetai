"""Offline unit tests for the pure-HTTP Eat App provider."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import eatapp as adapter
from tabetai.providers.clients import eatapp as client
from tabetai.providers.markets import route, select_provider
from tabetai.providers.registry import resolve

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "eatapp"


class _FakeEatAppClient:
    def __init__(self, *, directory: str = "", detail: str = "", availability: str = ""):
        self.directory = directory
        self.detail = detail
        self.availability = availability
        self.calls: list[tuple[str, dict]] = []

    def fetch_search(self, **kwargs) -> str:
        self.calls.append(("search", kwargs))
        return self.directory

    def fetch_category(self, **kwargs) -> str:
        self.calls.append(("category", kwargs))
        return self.directory

    def fetch_detail(self, slug: str, **kwargs) -> str:
        self.calls.append(("detail", {"slug": slug, **kwargs}))
        return self.detail

    def fetch_availability(self, slug: str, **kwargs) -> str:
        self.calls.append(("availability", {"slug": slug, **kwargs}))
        return self.availability


class EatAppTest(TestCase):
    def setUp(self):
        self.dir_html = (FIXTURES / "directory_dubai.html").read_text(encoding="utf-8")
        self.detail_html = (FIXTURES / "detail_ashas.html").read_text(encoding="utf-8")
        self.reserve_html = (FIXTURES / "reserve_ashas.html").read_text(encoding="utf-8")

    def test_slug_parsing_and_username_rejection(self):
        self.assertEqual(client.slug_of("ashas-pyramids-at-wafi-umm-hurair"), "ashas-pyramids-at-wafi-umm-hurair")
        self.assertEqual(
            client.slug_of("https://eatapp.co/ashas-pyramids-at-wafi-umm-hurair#bb469450-2f83-4808-9d1c-d870895ce645"),
            "ashas-pyramids-at-wafi-umm-hurair",
        )
        self.assertEqual(
            client.slug_of("https://eatapp.co/ar/il-pastaio-dubai"),
            "il-pastaio-dubai",
        )
        self.assertEqual(
            client.slug_of("https://eatapp.co/reserve/roberto-s-dubai-gate-village-difc?locale=ar"),
            "roberto-s-dubai-gate-village-difc",
        )
        self.assertIsNone(client.slug_of("https://user:pass@eatapp.co/il-pastaio-dubai"))
        self.assertIsNone(client.slug_of("https://eatapp.co/dubai"))
        self.assertIsNone(client.slug_of("https://eatapp.co/sign-in"))
        self.assertIsNone(client.slug_of("https://other.example/il-pastaio-dubai"))

    def test_a_search_goes_on_to_the_next_page(self):
        cat = adapter.EatAppCatalog(_FakeEatAppClient(directory=self.dir_html))
        with patch.object(client, "parse_directory_html", return_value=([], 2)):
            more = [cat.search_page(SearchQuery(area="Dubai", market="AE", start_page=n))[1] for n in (1, 2)]
        self.assertEqual(more, [True, False])
        self.assertEqual([call["page"] for _, call in cat._client.calls], [1, 2])

    def test_locale_mapping(self):
        self.assertEqual(client.reserve_locale("en"), "en")
        self.assertEqual(client.reserve_locale("ar-AE"), "ar")
        self.assertEqual(client.reserve_locale("tw"), "zh")
        self.assertEqual(client.reserve_locale("zh-TW"), "zh")
        self.assertEqual(client.reserve_locale("zh-CN"), "zh")
        self.assertEqual(client.reserve_locale("ja-JP"), "ja")
        self.assertEqual(client.reserve_locale("ko-KR"), "ko")
        self.assertEqual(client.reserve_locale("fr-FR"), "fr")
        self.assertEqual(client.reserve_locale("de"), "de")
        self.assertEqual(client.reserve_locale("es"), "es")
        self.assertEqual(client.reserve_locale("it"), "it")
        self.assertEqual(client.reserve_locale("nl"), "nl")
        self.assertEqual(client.reserve_locale("tr"), "tr")
        self.assertEqual(client.reserve_locale("vi"), "vi")
        self.assertEqual(client.reserve_locale("xx"), "en")
        self.assertEqual(client.directory_locale("ar"), "ar")
        self.assertEqual(client.directory_locale("en"), "en")
        self.assertEqual(client.directory_locale("tw"), "en")

    def test_directory_parsing_and_pagination(self):
        rows, total_pages = client.parse_directory_html(self.dir_html, locale="en")
        self.assertEqual(len(rows), 7)
        self.assertGreaterEqual(total_pages, 9)
        roberto = next(r for r in rows if r["id"] == "roberto-s-dubai-gate-village-difc")
        self.assertEqual(roberto["provider"], "eatapp")
        self.assertEqual(roberto["source"], "Eat App")
        self.assertEqual(roberto["area"], "DIFC")
        self.assertEqual(roberto["cuisine"], "Italian")
        self.assertEqual(roberto["price_tier"], 2)
        self.assertEqual(roberto["price_level"], "$$")
        self.assertEqual(roberto["price_text"], "$$")
        self.assertTrue(roberto["has_deal"])
        self.assertIsNone(roberto["rating"])
        self.assertTrue(roberto["photo_url"].startswith("https://ucarecdn.com/"))
        self.assertEqual(roberto["url"], "https://eatapp.co/roberto-s-dubai-gate-village-difc")
        self.assertEqual(roberto["booking_url"], "https://eatapp.co/reserve/roberto-s-dubai-gate-village-difc?locale=en")

    def test_filter_and_sort_rows(self):
        rows, _ = client.parse_directory_html(self.dir_html)
        deals = client.filter_and_sort_rows(rows, deals_only=True)
        self.assertTrue(all(r["has_deal"] for r in deals))
        self.assertGreaterEqual(len(deals), 1)
        by_name = client.filter_and_sort_rows(rows, sort="name", limit=3)
        self.assertEqual(len(by_name), 3)
        self.assertEqual([r["name"] for r in by_name], sorted(r["name"] for r in by_name))
        limited = client.filter_and_sort_rows(rows, min_price=2, max_price=3)
        self.assertTrue(all(2 <= r["price_tier"] <= 3 for r in limited))

    def test_detail_parsing_gallery_menus_and_geo(self):
        info = client.parse_detail_html(self.detail_html, "ashas-pyramids-at-wafi-umm-hurair")
        self.assertEqual(info["name"], "Asha's Restaurant")
        self.assertEqual(info["phone"], "+97143244100")
        self.assertIn("Wafi Mall", info["address"])
        self.assertEqual(info["country"], "AE")
        self.assertEqual(info["price_tier"], 2)
        self.assertEqual(info["geo"], {"lat": 25.229945, "lng": 55.319642})
        self.assertIn("Sunday: 12:30pm - 12:00am", info["hours"])
        self.assertIsInstance(info["hours"], str)
        self.assertIn("sunday", info["hours_by_day"])
        # Small height=100 thumbnail must be excluded; full-size gallery images kept.
        self.assertGreaterEqual(len(info["hero_photo_urls"]), 4)
        self.assertTrue(all("height=100" not in u for u in info["hero_photo_urls"]))
        # Menu link extracted from <h2>Menu</h2>
        self.assertEqual(info["menu_status"], "link_only")
        self.assertEqual(info["menu"], [])
        self.assertEqual(info["menu_links"][0]["label"], "Food menu")
        self.assertIn("ucarecdn.com", info["menu_files"][0])
        # Experiences extracted from <h2>Experiences</h2>
        self.assertGreaterEqual(len(info["experiences"]), 1)

    def test_gallery_reuses_detail_cache_without_extra_fetch(self):
        fake = _FakeEatAppClient(detail=self.detail_html)
        cat = adapter.create_catalog(fake)
        info = cat.detail("ashas-pyramids-at-wafi-umm-hurair")
        photos = cat.gallery({"id": "ashas-pyramids-at-wafi-umm-hurair"})
        self.assertEqual(photos, info["hero_photo_urls"])
        self.assertEqual(len([c for c in fake.calls if c[0] == "detail"]), 1)

    def test_availability_parsing_meal_filter_and_bounds(self):
        avail = client.parse_availability_html(
            self.reserve_html,
            date="2027-01-05",
            people=2,
            locale="ar",
        )
        self.assertEqual(avail["status"], "available")
        self.assertTrue(avail["available"])
        self.assertEqual(avail["locale"], "ar")
        self.assertIn("12:30", avail["slots"])
        self.assertIn("20:00", avail["slots"])
        self.assertEqual(avail["slots"], sorted(set(avail["slots"])))
        self.assertEqual(avail["timezone"], "Asia/Dubai")

        dinner = client.parse_availability_html(
            self.reserve_html,
            date="2027-01-05",
            people=2,
            meal="dinner",
        )
        self.assertTrue(all(int(s[:2]) >= 16 for s in dinner["slots"]))
        self.assertNotIn("12:30", dinner["slots"])

        out_of_range = client.parse_availability_html(
            self.reserve_html,
            date="2028-06-01",
            people=2,
        )
        self.assertEqual(out_of_range["status"], "outside_range")
        self.assertFalse(out_of_range["available"])

    def test_a_time_that_cannot_be_chosen_is_not_free(self):
        def check(html, date="2027-01-05"):
            cat = adapter.create_catalog(_FakeEatAppClient(directory=self.dir_html, detail=self.detail_html, availability=html))
            return adapter.booking_check(SimpleNamespace(
                url="https://eatapp.co/sample-bistro", restaurant_id=None, date=date, time="12:30", people=2, meal=None, locale="en"), catalog=cat)

        self.assertTrue(check(self.reserve_html)["slot_available"])
        full = check(self.reserve_html.replace('name="start_time"', 'name="start_time" disabled'))
        self.assertEqual((full["slots"], full["slot_available"], full["availability_status"]), ([], False, "unavailable"))
        far = check(self.reserve_html, "2028-06-01")
        self.assertEqual((far["slots"], far["slot_available"], far["availability_status"]), ([], None, "not_open_yet"))
        self.assertLess(far["open_until"], "2028-06-01")

    def test_a_name_is_searched_without_its_apostrophe(self):
        rows = [{"name": "Robertos Dubai"}, {"name": "Café & Bar"}]
        self.assertEqual(client.filter_and_sort_rows(rows, keyword="Roberto's"), rows[:1])
        self.assertEqual(client.filter_and_sort_rows(rows, keyword="cafe and bar"), rows[1:])

    def test_catalog_search_and_booking_check(self):
        fake = _FakeEatAppClient(
            directory=self.dir_html,
            detail=self.detail_html,
            availability=self.reserve_html,
        )
        cat = adapter.create_catalog(fake)
        rows = cat.search(SearchQuery(area="Dubai", market="AE", genre="Italian"))
        self.assertEqual(fake.calls[0][0], "category")
        self.assertEqual(fake.calls[0][1]["slug"], "italian")
        self.assertEqual(len(rows), 7)

        args = SimpleNamespace(
            url="https://eatapp.co/ashas-pyramids-at-wafi-umm-hurair",
            restaurant_id=None,
            date="2027-01-05",
            people=2,
            meal="dinner",
            locale="tw",
        )
        check = adapter.booking_check(args, catalog=cat)
        self.assertEqual(check["source"], "eatapp")
        self.assertTrue(check["available"])
        self.assertEqual(check["locale"], "zh")
        self.assertIn("locale=zh", check["booking_url"])

    def test_default_transport_uses_web_page(self):
        http = client.EatAppClient()
        with patch("tabetai.providers.transport.web.page", return_value=self.reserve_html) as mock_fetch:
            text = http.fetch_availability("ashas-pyramids-at-wafi-umm-hurair", date="2027-01-05", people=2, locale="ar")
        self.assertEqual(text, self.reserve_html)
        mock_fetch.assert_called_once()
        args, kwargs = mock_fetch.call_args
        self.assertIn("https://eatapp.co/reserve/ashas-pyramids-at-wafi-umm-hurair?", args[0])
        self.assertIn("locale=ar", args[0])
        self.assertEqual(kwargs["provider"], "eatapp")
        self.assertFalse(kwargs["cache"])

    def test_registry_and_market_routing(self):
        self.assertEqual(resolve("eatapp").name, "eatapp")
        self.assertEqual(resolve(url="https://eatapp.co/il-pastaio-dubai").name, "eatapp")
        self.assertIn("eatapp", route("AE", "discover").direct)
        self.assertIn("eatapp", route("AE", "seats").direct)
        market, provider = select_provider("AE", "Dubai", provider="eatapp", command="search")
        self.assertEqual((market, provider), ("AE", "eatapp"))

    def test_address_deduplicates_non_adjacent_segments(self):
        html = (
            '<html><head><script type="application/ld+json">'
            '{"@context":"https://schema.org","@type":"Restaurant","name":"Claypot",'
            '"address":{"@type":"PostalAddress","streetAddress":"Citymax Hotel, Bur Dubai",'
            '"addressLocality":"Dubai","addressRegion":"Bur Dubai","addressCountry":"AE"}}'
            '</script></head><body><h1>Claypot</h1></body></html>'
        )
        info = client.parse_detail_html(html, "claypot-citymax-hotel-bur-dubai")
        self.assertEqual(info["address"], "Citymax Hotel, Bur Dubai, Dubai")

    def test_the_district_of_a_listed_address(self):
        for address, district in (("Rixos Premium JBR - Dubai Marina - Dubai", "Dubai Marina"), ("Al Wasl Road, Dubai", "Al Wasl Road"), ("Dubai", "Dubai")):
            self.assertEqual(client._district(address), district)

    def test_enrich_preserves_specific_listing_cuisine(self):
        fake = _FakeEatAppClient(detail=self.detail_html)
        cat = adapter.create_catalog(fake)
        row = {
            "id": "ashas-pyramids-at-wafi-umm-hurair",
            "url": "https://eatapp.co/ashas-pyramids-at-wafi-umm-hurair",
            "cuisine": "Indian",
            "genre": "Indian / Fine Dining",
            "area_genre": "Wafi Mall, Oud Metha / Indian",
        }
        enriched = cat.enrich(row)
        self.assertEqual(enriched["cuisine"], "Indian")
        self.assertEqual(enriched["genre"], "Indian / Fine Dining")
        self.assertEqual(enriched["area_genre"], "Wafi Mall, Oud Metha / Indian")

    def test_cuisine_resolution_prefers_specific_match(self):
        self.assertEqual(client.resolve_cuisine("Contemporary Italian"), "contemporary-italian")
        self.assertEqual(client.resolve_cuisine("Wine Bar"), "wine-bar")
        self.assertEqual(client.resolve_cuisine("Modern Italian"), "italian")
        self.assertEqual(client.resolve_cuisine("Barbecue"), "barbecue")

    def test_combined_neighborhood_and_genre_filters_area(self):
        fake = _FakeEatAppClient(directory=self.dir_html)
        cat = adapter.create_catalog(fake)
        rows = cat.search(SearchQuery(area="DIFC", market="AE", genre="Italian"))
        self.assertEqual(fake.calls[0][0], "category")
        self.assertEqual(fake.calls[0][1]["slug"], "italian")
        self.assertTrue(len(rows) >= 1)
        self.assertTrue(all("difc" in (r.get("area") or "").lower() for r in rows))

    def test_challenge_html_raises_limit_error(self):
        http = client.EatAppClient()
        with (
            patch("tabetai.providers.transport.web.page", return_value="<html>Just a moment...</html>"),
            patch("tabetai.providers.transport.web.limited") as mock_limited,
        ):
            with self.assertRaises(Exception):
                http.fetch_availability("ashas-pyramids-at-wafi-umm-hurair", date="2027-01-05", people=2)
        mock_limited.assert_called_once_with("eatapp")
