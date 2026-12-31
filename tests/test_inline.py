"""Unit tests for the read-only Taiwan inline.app provider, adapter, and registry wiring."""

from __future__ import annotations

import json
import unittest

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.clients import google_booking_menu, inline
from tabetai.providers.adapters import inline as inline_adapter

SAMPLE_COMPANY = "-SampleCompanyId:inline-live-2"
SAMPLE_BRANCH = "-SampleBranchId"
SAMPLE_URL = f"https://inline.app/booking/-SampleCompanyId%3Ainline-live-2/{SAMPLE_BRANCH}?language=zh-tw"


class InlineClientTest(unittest.TestCase):
    def test_malformed_current_menu_response_is_failure_not_empty(self):
        with self.assertRaises(ValueError):
            inline.branch_menus(SAMPLE_COMPANY,SAMPLE_BRANCH,opener=lambda *_: b'{"unexpected":true}')

    def test_cuisine_codes_are_named(self):
        from tabetai.providers.adapters.inline import _cuisines
        self.assertEqual(_cuisines(["chinese", "sichuanCuisine"]), ["中式料理", "四川料理"])
        self.assertEqual(_cuisines(["any", "", None, "germanCuisine", "餐酒館, 義式料理"]), ["German Cuisine", "餐酒館, 義式料理"])

    def test_parse_and_canonical_url(self):
        self.assertEqual(inline.parse_booking_url(SAMPLE_URL), (SAMPLE_COMPANY, SAMPLE_BRANCH))
        self.assertEqual(inline.photo_url("https://inline.imgix.net/menus/m1.jpg"), "https://inline.imgix.net/menus/m1.jpg")
        self.assertIsNone(inline.photo_url("https://evil.example/menus/m1.jpg"))
        self.assertIsNone(inline.parse_booking_url("https://evil.example/booking/a/b"))
        self.assertIsNone(inline.parse_booking_url("https://inline.app/booking/only-one"))
        self.assertEqual(
            inline.canonical_url(SAMPLE_COMPANY, SAMPLE_BRANCH, language="zh-tw"),
            f"https://inline.app/booking/-SampleCompanyId%3Ainline-live-2/{SAMPLE_BRANCH}?language=zh-tw",
        )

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

    def test_branch_menus_send_the_required_time(self):
        captured: list[str] = []

        def opener(req, timeout):
            captured.append(req.full_url)
            return json.dumps({"result": [{"url": "https://inline.imgix.net/menus/m1.jpg", "sorting": 1}]}).encode("utf-8")

        rows = inline.branch_menus(SAMPLE_COMPANY, SAMPLE_BRANCH, when="2026-12-28T12:00:00.000Z", opener=opener)
        self.assertEqual(rows[0]["url"], "https://inline.imgix.net/menus/m1.jpg")
        self.assertIn("/api/menus?", captured[0])
        self.assertIn("time=2026-12-28T12%3A00%3A00.000Z", captured[0])
        self.assertIn("branchId=-SampleBranchId", captured[0])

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
        self.assertTrue(provider.supports("booking-check"))
        self.assertNotIn("inline", registry.booking_sources("tabelog"))
        found = google_booking_menu.extract_booking_links(f'["{SAMPLE_URL}"]')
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

    def test_open_ranges_are_rejected_only_when_disjoint(self):
        bands = [("floor", "startPrice", 500), ("ceiling", "endPrice", 3000),
                 ("expensive", "startPrice", 2001), ("cheap", "endPrice", 999),
                 ("at_min", "endPrice", 1000), ("at_max", "startPrice", 2000)]
        venues = [dict(name=name, branchId=f"-BranchTest{i:02d}",
                       priceRange={field: {"units": str(value)}})
                  for i, (name, field, value) in enumerate(bands)]

        def opener(req, timeout):
            return json.dumps(dict(total=len(venues), hasMore=False, result=venues)).encode()

        catalog = inline_adapter.InlineCatalog(opener=opener)
        rows = catalog.search(SearchQuery(area="台北", budget_min=1000, budget_max=2000, limit=10))
        self.assertEqual({r["name"] for r in rows}, {"floor", "ceiling", "at_min", "at_max"})

    def test_abroad_only_places_of_the_asked_country_are_listed(self):
        asked = []

        def opener(request, timeout):
            asked.append(request.full_url)
            rows = [] if "Hong" in request.full_url and "Hotpot" in request.full_url else [
                {"placeId": "a", "name": "Sample Hotpot", "location": {"latitude": 22.28, "longitude": 114.15}},
                {"placeId": "b", "name": "Sample Hotpot @ The Central", "location": {"latitude": 1.289, "longitude": 103.846}}]
            return json.dumps({"result": rows}).encode()

        catalog = inline_adapter.InlineCatalog(opener=opener)
        self.assertEqual([r["name"] for r in catalog.search(SearchQuery(area="Hong Kong", market="HK"))], ["Sample Hotpot"])
        asked.clear()  # a name without the city's name in it is searched again by itself
        self.assertEqual([r["name"] for r in catalog.search(SearchQuery(area="Hong Kong", market="HK", keyword="Hotpot"))], ["Sample Hotpot"])
        self.assertEqual(len(asked), 2)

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
        def opener(req, timeout):
            if "bookable-timeslots" in req.full_url:
                return json.dumps({"result": [{"date": "2026-12-30", "status": "open", "times": {"12:00": [2]}}]}).encode("utf-8")
            return html

        catalog = inline_adapter.InlineCatalog(opener=opener)
        info = catalog.detail(SAMPLE_URL)
        self.assertEqual(info["provider"], "inline")
        self.assertEqual(info["name"], "Sample Bistro")
        self.assertEqual(info["photo_url"], "https://inline.imgix.net/sample.jpg")
        self.assertEqual(catalog.gallery({"url": SAMPLE_URL})["count"], 1)
        self.assertEqual(catalog.availability_slots({"url": SAMPLE_URL}, "2026-12-30"), ["12:00"])

    def test_current_menu_preserves_new_schedule_group_and_failure(self):
        from unittest.mock import patch
        catalog=inline_adapter.InlineCatalog()
        old="https://inline.imgix.net/menus/old.jpg"
        new="https://inline.imgix.net/menus/current.jpg"
        menus={"default":{"all":{"galleries":[{"url":old}]}}}
        info={"company_id":SAMPLE_COMPANY,"branch_id":SAMPLE_BRANCH}
        with patch.object(inline,"branch_menus",return_value=[{"url":old},{"url":new}]):
            result=catalog._menu_fields_for(info,menus)
        self.assertEqual(result["menu_photos"],[old,new])
        self.assertEqual(result["menus"][-1]["type"],"current")
        self.assertEqual(result["menus"][-1]["photos"],[old,new])
        with patch.object(inline,"branch_menus",side_effect=OSError("failed")):
            result=catalog._menu_fields_for(info,menus)
        self.assertEqual(result["menu_status"],"partial")
        self.assertEqual(result["menu_photos"],[old])
        self.assertEqual(catalog.menus({},info=result)["menu_status"],"partial")

    def test_detail_and_menus_keep_every_photo_from_branch_and_schedule(self):
        preview = {
            "name": "Sample Yakiniku",
            "companyId": SAMPLE_COMPANY,
            "branchId": SAMPLE_BRANCH,
            "placeId": "ChIJSamplePlaceId123",
            "bookingLink": SAMPLE_URL,
            "photos": ["https://inline.imgix.net/p1.jpg"],
            "menus": {
                "default": {
                    "00:00:00 - 23:59:59": {
                        "start": "00:00:00",
                        "end": "23:59:59",
                        "galleries": [
                            {"url": "https://inline.imgix.net/menus/dinner.jpg", "sorting": 2},
                            {"url": "https://inline.imgix.net/menus/lunch.jpg", "sorting": 1},
                        ],
                    }
                },
                "time_limit": {
                    "2026-12-31": {
                        "17:00:00 - 21:00:00": {
                            "start": "17:00:00",
                            "end": "21:00:00",
                            "galleries": [{"url": "https://inline.imgix.net/menus/nye.jpg", "sorting": 1}],
                        }
                    }
                },
                "repeat_weekly": {
                    "week_mon": {
                        "00:00:00 - 23:59:59": {
                            "galleries": [{"url": "https://inline.imgix.net/menus/lunch.jpg", "sorting": 1}]
                        }
                    }
                },
            },
        }
        branch = {
            "fullName": "Sample Yakiniku",
            "address": "Taipei",
            "phoneNumber": "02 1234 5678",
            "location": {"lat": 25.04, "lng": 121.54},
            "images": ["https://inline.imgix.net/p1.jpg"],
            "cuisineTypes": "japanese",
        }
        current = {
            "result": [
                {"url": "https://inline.imgix.net/menus/lunch.jpg", "sorting": 1},
                {"url": "https://inline.imgix.net/menus/dinner.jpg", "sorting": 2},
                {"url": "https://inline.imgix.net/menus/nye.jpg", "sorting": 3},
                {"url": "https://evil.example/skip.jpg", "sorting": 4},
            ]
        }

        def opener(req, timeout):
            if "restaurant-card-preview" in req.full_url:
                return json.dumps(preview).encode("utf-8")
            if "/booking/api/branch/" in req.full_url:
                return json.dumps(branch).encode("utf-8")
            if "/api/menus?" in req.full_url:
                self.assertIn("time=", req.full_url)
                return json.dumps(current).encode("utf-8")
            raise AssertionError(req.full_url)

        catalog = inline_adapter.InlineCatalog(opener=opener)
        info = catalog.detail(SAMPLE_URL, place_id="ChIJSamplePlaceId123")
        self.assertEqual(
            info["menu_photos"],
            [
                "https://inline.imgix.net/menus/lunch.jpg",
                "https://inline.imgix.net/menus/dinner.jpg",
                "https://inline.imgix.net/menus/nye.jpg",
            ],
        )
        self.assertEqual(info["menu_status"], "loaded")
        self.assertEqual([book["type"] for book in info["menus"]], ["default", "time_limit", "repeat_weekly"])
        by_url = catalog.detail(SAMPLE_URL)
        self.assertEqual(by_url["name"], "Sample Yakiniku")
        self.assertEqual(by_url["menu_photos"], info["menu_photos"])
        menus = catalog.menus({"url": SAMPLE_URL})
        self.assertEqual(menus["menu_photos"], info["menu_photos"])
        self.assertEqual(catalog.gallery({"url": SAMPLE_URL})["menu_photos"], info["menu_photos"])


if __name__ == "__main__":
    unittest.main()
