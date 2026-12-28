"""Unit tests for the read-only Taiwan inline.app provider, adapter, and registry wiring."""

from __future__ import annotations

import json
import unittest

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
    def test_registry_and_google_maps_recognize_inline_urls(self):
        provider = registry.resolve(url=SAMPLE_URL)
        self.assertEqual(provider.name, "inline")
        self.assertTrue(provider.supports("detail"))
        self.assertFalse(provider.supports("search"))
        self.assertFalse(provider.supports("booking-check"))
        self.assertNotIn("inline", registry.booking_sources("tabelog"))
        found = google_maps.extract_booking_links(f'["{SAMPLE_URL}"]')
        self.assertEqual(len(found), 1)
        self.assertIn("inline.app/booking/", found[0])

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
