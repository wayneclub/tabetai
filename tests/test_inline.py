"""Unit tests for the read-only Taiwan inline.app provider, adapter, and registry wiring."""

from __future__ import annotations

import json
import unittest

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import google_maps, inline, registry
from tabetai.providers.adapters import inline as inline_adapter

SAMPLE_COMPANY = "-SampleCompanyId:inline-live-2"
SAMPLE_BRANCH = "-SampleBranchId"
SAMPLE_URL = f"https://inline.app/booking/-SampleCompanyId%3Ainline-live-2/{SAMPLE_BRANCH}?language=zh-tw"


class InlineClientTest(unittest.TestCase):
    def test_parse_and_canonical_url(self):
        self.assertEqual(inline.parse_booking_url(SAMPLE_URL), (SAMPLE_COMPANY, SAMPLE_BRANCH))
        self.assertIsNone(inline.parse_booking_url("https://evil.example/booking/a/b"))
        self.assertIsNone(inline.parse_booking_url("https://inline.app/booking/only-one"))
        self.assertEqual(
            inline.canonical_url(SAMPLE_COMPANY, SAMPLE_BRANCH, language="zh-tw"),
            f"https://inline.app/booking/-SampleCompanyId%3Ainline-live-2/{SAMPLE_BRANCH}?language=zh-tw",
        )

    def test_parse_capacities_filters_open_slots_and_closed_days(self):
        payload = {
            "default": {
                "2026-12-30": {
                    "status": "open",
                    "periods": [
                        {
                            "name": "Dinner",
                            "slots": [
                                {"time": "18:00", "status": "open", "capacityStatus": "available"},
                                {"time": "18:30", "status": "full", "capacityStatus": "full"},
                            ],
                        }
                    ],
                },
                "2026-12-31": {"status": "closed", "periods": []},
            }
        }
        self.assertEqual(
            inline.parse_capacities(payload, date="2026-12-30"),
            [{"date": "2026-12-30", "time": "18:00", "period": "Dinner", "status": "open"}],
        )
        self.assertEqual(inline.parse_capacities(payload, date="2026-12-31"), [])

    def test_bookable_timeslots_and_parse(self):
        captured: list[bytes | None] = []
        response = json.dumps(
            {
                "branchId": SAMPLE_BRANCH,
                "result": [
                    {
                        "date": "2026-12-30",
                        "status": "open",
                        "times": {
                            "11:30": [1, 2, 3, 4],
                            "17:00": [1],
                        },
                        "events": {},
                    }
                ],
            }
        ).encode("utf-8")

        def opener(req, timeout):
            captured.append(req.data)
            self.assertEqual(req.get_method(), "POST")
            self.assertIn("discover/bookable-timeslots", req.full_url)
            self.assertEqual(req.headers.get("Origin"), "https://dining.inline.app")
            return response

        data = inline.bookable_timeslots(SAMPLE_BRANCH, "2026-12-30", people=2, opener=opener)
        body = json.loads(captured[0].decode("utf-8"))
        self.assertEqual(body["flexibleGroupSize"], [2])
        self.assertEqual(
            inline.parse_bookable_timeslots(data, date="2026-12-30", people=2),
            [{"date": "2026-12-30", "time": "11:30", "status": "open", "party_sizes": [1, 2, 3, 4]}],
        )

    def test_parse_booking_html(self):
        html = (
            '<meta property="og:title" content="Sample Bistro | Book Now! - inline" />'
            '<meta property="og:description" content="Seasonal tasting menu in Taipei." />'
            '<meta property="og:image" content="https://inline.imgix.net/sample.jpg" />'
        )
        self.assertEqual(
            inline.parse_booking_html(html),
            {
                "name": "Sample Bistro",
                "description": "Seasonal tasting menu in Taipei.",
                "photo_url": "https://inline.imgix.net/sample.jpg",
            },
        )


class InlineAdapterAndRegistryTest(unittest.TestCase):
    def test_dining_search_suggestions_and_preview(self):
        captured: list[str] = []

        def opener(req, timeout):
            captured.append(req.full_url)
            self.assertEqual(req.headers.get("Origin"), "https://dining.inline.app")
            if "search-suggestions" in req.full_url:
                return json.dumps({"result": [{"name": "Sample Bistro"}]}).encode("utf-8")
            if "restaurant-card-preview" in req.full_url:
                return json.dumps(
                    {
                        "name": "Sample Bistro",
                        "companyId": SAMPLE_COMPANY,
                        "branchId": SAMPLE_BRANCH,
                        "placeId": "ChIJSamplePlaceId123",
                        "bookingLink": SAMPLE_URL,
                        "rating": 4.6,
                        "ratingCount": 120,
                        "photos": ["https://inline.imgix.net/sample-1.jpg"],
                        "reviews": [{"author": "A", "text": "Great broth.", "rating": 5, "publishTime": "2026-10-01"}],
                    }
                ).encode("utf-8")
            return json.dumps(
                {
                    "total": 1,
                    "hasMore": False,
                    "result": [
                        {
                            "name": "Sample Bistro",
                            "branchId": SAMPLE_BRANCH,
                            "placeId": "ChIJSamplePlaceId123",
                            "bookingLink": SAMPLE_URL + "&utm_source=diner-network-web",
                            "rating": 4.6,
                            "ratingCount": 120,
                            "priceRange": {
                                "startPrice": {"units": "400", "currencyCode": "TWD"},
                                "endPrice": {"units": "800", "currencyCode": "TWD"},
                            },
                            "location": {"latitude": 25.04, "longitude": 121.54},
                            "photos": ["https://inline.imgix.net/sample-1.jpg"],
                        }
                    ],
                }
            ).encode("utf-8")

        self.assertEqual(inline.search_suggestions("Sample", opener=opener)[0]["name"], "Sample Bistro")
        res = inline.search("台北 拉麵", language="tw", limit=5, opener=opener)
        self.assertEqual(res["total"], 1)
        prev = inline.restaurant_card_preview("ChIJSamplePlaceId123", opener=opener)
        self.assertEqual(prev["companyId"], SAMPLE_COMPANY)
        self.assertTrue(any("query=%E5%8F%B0%E5%8C%97" in u for u in captured))

    def test_registry_and_google_maps_recognize_inline_urls(self):
        provider = registry.resolve(url=SAMPLE_URL)
        self.assertEqual(provider.name, "inline")
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("search"))
        self.assertFalse(provider.supports("booking-check"))
        self.assertNotIn("inline", registry.booking_sources("tabelog"))
        found = google_maps.extract_booking_links(f'["{SAMPLE_URL}"]')
        self.assertEqual(len(found), 1)
        self.assertIn("inline.app/booking/", found[0])

    def test_adapter_search_and_preview_enrich(self):
        search_payload = json.dumps(
            {
                "total": 1,
                "hasMore": False,
                "result": [
                    {
                        "name": "Sample Yakiniku",
                        "branchId": SAMPLE_BRANCH,
                        "placeId": "ChIJSamplePlaceId123",
                        "bookingLink": SAMPLE_URL + "&utm_source=diner-network-web",
                        "rating": 4.5,
                        "ratingCount": 250,
                        "address": "Taipei",
                        "phoneNumber": "02 1234 5678",
                        "location": {"latitude": 25.047, "longitude": 121.542},
                        "priceRange": {
                            "startPrice": {"units": "800", "currencyCode": "TWD"},
                            "endPrice": {"units": "1600", "currencyCode": "TWD"},
                        },
                        "photos": ["https://inline.imgix.net/p1.jpg", "https://inline.imgix.net/p2.jpg"],
                        "menus": {
                            "default": {
                                "00:00:00 - 23:59:59": {
                                    "galleries": [
                                        {"url": "https://inline.imgix.net/menus/m2.jpg", "sorting": 2},
                                        {"url": "https://inline.imgix.net/menus/m1.jpg", "sorting": 1},
                                        {"url": "https://inline.imgix.net/menus/m1.jpg", "sorting": 3},
                                    ]
                                }
                            }
                        },
                        "mainCuisineType": "japanese",
                    }
                ],
            }
        ).encode("utf-8")
        preview_payload = json.dumps(
            {
                "name": "Sample Yakiniku",
                "companyId": SAMPLE_COMPANY,
                "branchId": SAMPLE_BRANCH,
                "placeId": "ChIJSamplePlaceId123",
                "bookingLink": SAMPLE_URL,
                "rating": 4.5,
                "ratingCount": 250,
                "photos": ["https://inline.imgix.net/p1.jpg"],
                "reviews": [{"author": "Bob", "text": "Solid value.", "rating": 4, "publishTime": "2026-10-07"}],
            }
        ).encode("utf-8")

        def opener(req, timeout):
            return preview_payload if "restaurant-card-preview" in req.full_url else search_payload

        catalog = inline_adapter.InlineCatalog(opener=opener)
        rows = catalog.search(SearchQuery(area="台北", keyword="燒肉", limit=5))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["provider"], "inline")
        self.assertEqual(row["name"], "Sample Yakiniku")
        self.assertEqual(row["url"], f"https://inline.app/booking/-SampleCompanyId%3Ainline-live-2/{SAMPLE_BRANCH}?language=zh-tw")
        self.assertEqual(row["rating"], 4.5)
        self.assertEqual(row["reviews"], 250)
        self.assertEqual(row["price_range"], "TWD 800-1600")
        self.assertEqual(row["geo"], {"lat": 25.047, "lng": 121.542})
        self.assertEqual(row["price_min"], 800)
        self.assertEqual(row["price_max"], 1600)
        self.assertEqual(
            row["menu_photos"],
            ["https://inline.imgix.net/menus/m1.jpg", "https://inline.imgix.net/menus/m2.jpg"],
        )
        gal = catalog.gallery(row)
        self.assertEqual(gal["count"], 2)
        self.assertEqual(len(gal["menu_photos"]), 2)
        enriched = catalog.enrich(row)
        self.assertEqual(enriched["reviews_recent"][0]["excerpt"], "Solid value.")

    def test_search_filters_and_sorting(self):
        urls: list[str] = []
        payload = json.dumps(
            {
                "total": 3,
                "hasMore": False,
                "result": [
                    {
                        "name": "Low Rated",
                        "branchId": "-BranchLow001",
                        "rating": 3.8,
                        "ratingCount": 500,
                        "priceRange": {"startPrice": {"units": "500"}, "endPrice": {"units": "800"}},
                    },
                    {
                        "name": "High Priced",
                        "branchId": "-BranchHigh02",
                        "rating": 4.9,
                        "ratingCount": 120,
                        "priceRange": {"startPrice": {"units": "2500"}, "endPrice": {"units": "3500"}},
                    },
                    {
                        "name": "Best Match",
                        "branchId": "-BranchBest03",
                        "rating": 4.6,
                        "ratingCount": 800,
                        "priceRange": {"startPrice": {"units": "600"}, "endPrice": {"units": "1000"}},
                    },
                ],
            }
        ).encode("utf-8")

        def opener(req, timeout):
            urls.append(req.full_url)
            if "discover-filter-options" in req.full_url:
                return json.dumps({"filterOptions": {"cities": [{"value": "taipeiCity"}]}}).encode("utf-8")
            return payload

        opts = inline.discover_filter_options(opener=opener)
        self.assertEqual(opts["cities"][0]["value"], "taipeiCity")

        catalog = inline_adapter.InlineCatalog(opener=opener)
        rows = catalog.search(
            SearchQuery(
                area="台北",
                keyword="燒肉",
                kid_friendly=True,
                vacancy_date="2026-12-30",
                people=2,
                min_rating=4.5,
                budget_max=1500,
                sort="reviews",
                limit=5,
            )
        )
        self.assertEqual([r["name"] for r in rows], ["Best Match"])
        search_url = urls[-1]
        self.assertIn("cities=taipeiCity", search_url)
        self.assertIn("others=familyWithKids", search_url)
        self.assertIn("startTime=2026-12-30", search_url)
        self.assertIn("flexibleGroupSize=2", search_url)

    def test_adapter_detail_gallery_and_availability(self):
        html = (
            b'<meta property="og:title" content="Sample Bistro | Book Now!" />'
            b'<meta property="og:image" content="https://inline.imgix.net/sample.jpg" />'
        )
        cap = json.dumps(
            {
                "default": {
                    "2026-12-30": {
                        "status": "open",
                        "periods": [{"name": "Lunch", "slots": [{"time": "12:00", "status": "open"}]}],
                    }
                }
            }
        ).encode("utf-8")

        def opener(req, timeout):
            if "bookable-timeslots" in req.full_url:
                return json.dumps({"branchId": SAMPLE_BRANCH, "result": []}).encode("utf-8")
            return cap if "booking-capacitiesV3" in req.full_url else html

        catalog = inline_adapter.InlineCatalog(opener=opener)
        info = catalog.detail(SAMPLE_URL)
        self.assertEqual(info["provider"], "inline")
        self.assertEqual(info["name"], "Sample Bistro")
        self.assertEqual(info["photo_url"], "https://inline.imgix.net/sample.jpg")
        self.assertEqual(catalog.gallery({"url": SAMPLE_URL})["count"], 1)
        self.assertEqual(catalog.availability_slots(SAMPLE_URL, "2026-12-30")[0]["time"], "12:00")


if __name__ == "__main__":
    unittest.main()
