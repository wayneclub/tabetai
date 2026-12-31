"""Unit tests for the read-only Resy provider, adapter, and registry wiring."""

from __future__ import annotations

import json
import os
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.clients import resy
from tabetai.providers.adapters import official_site, resy as resy_adapter

SAMPLE_URL = "https://resy.com/cities/los-angeles-ca/venues/sample-bistro-la?date=2026-12-27&seats=2"
SAMPLE_VENUE = {
    "id": {"resy": 12345, "google": "ChIJSamplePlaceId"},
    "name": "Sample Bistro",
    "type": "Contemporary",
    "price_range_id": 4,
    "url_slug": "sample-bistro-la",
    "location": {
        "url_slug": "los-angeles-ca",
        "address_1": "100 Sample St",
        "neighborhood": "West Hollywood",
        "locality": "Los Angeles",
        "region": "CA",
        "postal_code": "90069",
        "country": "United States",
        "geo": {"lat": 34.08, "lon": -118.38},
    },
    "contact": {"phone_number": "310-555-0100", "url": "https://example.com", "menu_url": "https://example.com/menu"},
    "locale": {"currency": "USD", "time_zone": "PST8PDT"},
    "rater": [{"name": "Resy", "scale": 5, "score": 4.9, "total": 212}],
    "content": [
        {"name": "why_we_like_it", "body": "Tasting menu destination."},
        {"name": "need_to_know", "body": "Reservation only."},
        {"name": "about", "body": "Chef-driven menu."},
    ],
    "images": ["https://image.resy.com/sample/1.jpg", "https://image.resy.com/sample/2.jpg"],
    "min_party_size": 2,
    "max_party_size": 4,
    "award": [],
}


def _fake_opener(payload, capture=None):
    def opener(request, timeout):
        if capture is not None:
            capture.append((request, timeout))
        return json.dumps(payload).encode("utf-8")

    return opener


class ResyClientTest(unittest.TestCase):
    def test_parse_and_canonical_url(self):
        self.assertEqual(resy.parse_venue_url(SAMPLE_URL), ("los-angeles-ca", "sample-bistro-la"))
        self.assertIsNone(resy.parse_venue_url("https://evil.example/cities/ny/venues/x"))
        self.assertIsNone(resy.parse_venue_url("https://resy.com/cities/ny"))
        self.assertEqual(
            resy.canonical_url("los-angeles-ca", "sample-bistro-la"),
            "https://resy.com/cities/los-angeles-ca/venues/sample-bistro-la",
        )
        self.assertEqual(
            resy.canonical_url("los-angeles-ca", "sample-bistro-la", date="2027-01-10", seats=2),
            "https://resy.com/cities/los-angeles-ca/venues/sample-bistro-la?date=2027-01-10&seats=2",
        )

    def test_missing_api_key_raises_clear_error(self):
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.object(resy, "_CACHED_WEB_KEY", None),
            mock.patch.object(resy, "discover_web_api_key", return_value=None),
        ):
            with self.assertRaises(resy.ResyConfigError):
                resy.venue("sample-bistro-la", "los-angeles-ca", opener=_fake_opener(SAMPLE_VENUE))

    def test_configuration_prefix_handles_boundary_and_complete_gzip_json(self):
        import gzip
        import io
        import urllib.request
        data = b"x" * 65534 + b'apiKey:"SamplePublicKey1234567890"' + b"y" * 200000
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for suffix in ("js", "json"):
            stream = io.BytesIO(gzip.compress(data))
            stream.headers = {"Content-Encoding": "gzip"}
            with (
                mock.patch.dict(os.environ, {"TABETAI_CACHE_DIR": tmp.name}),
                mock.patch("tabetai.providers.transport.web.keepalive.warm_host"),
                mock.patch("urllib.request.urlopen", return_value=stream),
            ):
                raw = resy._default_open(urllib.request.Request("https://resy.com/app." + suffix), 1)
            self.assertEqual(raw, data[:131072] if suffix == "js" else data)
        self.assertEqual(resy._configuration_prefix(io.BytesIO(b"other")), b"other")

    def test_discover_web_api_key_from_public_bundle(self):
        html = b'<script src="modules/app.deadbeef.js"></script>'
        js = b'const cfg={apiKey:"SamplePublicKey1234567890"};'

        def opener(req, timeout):
            return js if req.full_url.endswith("app.deadbeef.js") else html

        self.assertEqual(resy.discover_web_api_key(opener=opener), "SamplePublicKey1234567890")

    def test_api_requests_include_authorization_header(self):
        calls = []
        with mock.patch.dict(os.environ, {"RESY_API_KEY": "test-key"}, clear=False):
            out = resy.venue("sample-bistro-la", "los-angeles-ca", opener=_fake_opener(SAMPLE_VENUE, calls))
            self.assertEqual(out["id"]["resy"], 12345)
            req, _ = calls[0]
            self.assertEqual(req.get_header("Authorization"), 'ResyAPI api_key="test-key"')
            self.assertIn("url_slug=sample-bistro-la", req.full_url)

            cal = resy.calendar(
                12345,
                start_date="2026-12-27",
                end_date="2027-01-31",
                num_seats=2,
                opener=_fake_opener({"scheduled": []}, calls),
            )
            self.assertEqual(cal["scheduled"], [])
            self.assertIn("/4/venue/calendar?", calls[1][0].full_url)

            slots = resy.find_slots(12345, day="2026-12-27", party_size=2, opener=_fake_opener({"results": {"venues": []}}, calls))
            self.assertEqual(slots["results"]["venues"], [])
            self.assertEqual(calls[2][0].get_method(), "POST")
            self.assertEqual(json.loads(calls[2][0].data.decode("utf-8"))["venue_id"], 12345)

    def test_blog_venue_requires_no_api_key(self):
        calls = []
        with mock.patch.dict(os.environ, {}, clear=True):
            rows = resy.blog_venue(12345, opener=_fake_opener([{"name": "Sample Bistro"}], calls))
        self.assertEqual(rows[0]["name"], "Sample Bistro")
        self.assertIsNone(calls[0][0].get_header("Authorization"))


class ResyAdapterAndRegistryTest(unittest.TestCase):
    def test_registry_resolves_resy_without_jp_booking_compare(self):
        provider = registry.resolve(name="resy")
        self.assertEqual(provider.name, "resy")
        self.assertEqual(registry.resolve(url=SAMPLE_URL).name, "resy")
        self.assertEqual(registry.resolve(url="https://www.resy.com/cities/ny/venues/sample").name, "resy")
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("booking-check"))
        self.assertFalse(provider.supports("session-sync"))
        self.assertNotIn("resy", registry.booking_sources("tabelog"))

    def test_adapter_detail_gallery_and_search(self):
        catalog = resy_adapter.ResyCatalog(api_key="test-key", opener=_fake_opener(SAMPLE_VENUE))
        self.assertEqual(catalog.restaurant_id(SAMPLE_URL), "los-angeles-ca/sample-bistro-la")
        self.assertEqual(
            catalog.booking_link(SAMPLE_URL),
            "https://resy.com/cities/los-angeles-ca/venues/sample-bistro-la",
        )
        info = catalog.detail(SAMPLE_URL)
        self.assertEqual(info["provider"], "resy")
        self.assertEqual(info["google_place_id"], "ChIJSamplePlaceId")
        self.assertEqual(info["telephone"], "310-555-0100")
        self.assertEqual(info["menu_url"], "https://example.com/menu")
        self.assertEqual(info["rating"], 4.9)
        self.assertEqual(info["rating_scale"], 5)
        self.assertEqual(info["reviews"], 212)
        self.assertEqual(info["currency"], "USD")
        self.assertEqual(info["time_zone"], "PST8PDT")
        self.assertEqual(info["need_to_know"], "Reservation only.")
        self.assertEqual(info["about"], "Chef-driven menu.")
        self.assertEqual(info["geo"], {"lat": 34.08, "lng": -118.38})
        self.assertEqual(len(info["images"]), 2)

        gal = catalog.gallery({"url": SAMPLE_URL})
        self.assertEqual(gal["count"], 2)

        col_catalog = resy_adapter.ResyCatalog(
            api_key="test-key",
            opener=_fake_opener({"collections": [{"id": 1, "name": "New on Resy"}, {"id": 2, "name": "Top Rated"}]}),
        )
        rows = col_catalog.collections(SearchQuery(area="la", keyword="new", limit=5))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "New on Resy")

    def test_independent_search_excludes_neighboring_cities_and_duplicates(self):
        calls = []
        hit = {"location": {"url_slug": "los-angeles-ca"}, "locality": "Los Angeles",
               "country": "United States", "region": "CA", "id": {"resy": 12},
               "url_slug": "demo", "name": "Demo", "cuisine": ["Sushi"],
               "rating": {"average": 4.7, "count": 23}, "_geoloc": {"lat": 34, "lng": -118}}
        hits = [dict(hit, locality="Glendale", id={"resy": 13}), hit, hit, dict(hit, url_slug="../invalid")]
        catalog = resy_adapter.ResyCatalog(api_key="test-key", opener=_fake_opener({"search": {"hits": hits}}, calls))
        rows = catalog.listing(SearchQuery(area="Los Angeles", market="US", genre="sushi", people=3))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["area_genre"], "Los Angeles / Sushi")
        self.assertEqual(rows[0]["reviews"], 23)
        self.assertEqual(catalog.enrich_shortlist(rows[0])["rating"], 4.7)
        self.assertEqual(len(calls), 1)
        payload = json.loads(calls[0][0].data)
        self.assertEqual(payload["query"], "sushi")
        self.assertNotIn("party_size", payload)
        with self.assertRaises(ValueError):
            catalog.listing(SearchQuery(area="Los Angeles", market="JP"))

    def test_collection_arrays_are_not_restaurant_rows(self):
        catalog = resy_adapter.ResyCatalog(api_key="test-key", opener=_fake_opener([{"info":{"name":"Top"}}]))
        self.assertEqual(catalog.collections(SearchQuery(area="1"))[0]["type"], "collection")

    def test_official_site_detects_resy_readable_link(self):
        html = f'<a href="{SAMPLE_URL}">Reserve on Resy</a>'
        found = official_site._links("resy", html)
        self.assertIn(("cities/los-angeles-ca/venues/sample-bistro-la",), found)
        self.assertIn("resy", official_site.READABLE)

    def test_booking_check_reads_slots_from_find_endpoint(self):
        from types import SimpleNamespace

        find_payload = {
            "results": {
                "venues": [{
                    "slots": [
                        {"date": {"start": "2027-01-13 18:00:00"}},
                        {"date": {"start": "2027-01-13 19:30:00"}},
                    ]
                }]
            }
        }
        import json
        responses = iter([SAMPLE_VENUE, find_payload])
        catalog = resy_adapter.ResyCatalog(api_key="test-key", opener=lambda req, timeout=None: json.dumps(next(responses)).encode("utf-8"))
        checked = resy_adapter.booking_check(
            SimpleNamespace(url=SAMPLE_URL, date="2027-01-13", time="19:30", people=2, locale="en"),
            catalog=catalog,
        )
        self.assertEqual(checked["provider"], "resy")
        self.assertTrue(checked["slot_available"])
        self.assertEqual([s["time"] for s in checked["slots"]], ["18:00", "19:30"])


if __name__ == "__main__":
    unittest.main()


class MenuLinkScopeTests(unittest.TestCase):
    def test_link_is_not_native_menu_inventory(self):
        catalog = resy_adapter.ResyCatalog()
        result = catalog.menus({"url": "https://resy.com/cities/la/sample"},
                               info={"menu_status": "partial", "menu_url": "https://example.org/menu.pdf"})
        self.assertEqual(result["menu"], [])
        self.assertEqual(result["menu_scope"], "menu_link")
        self.assertEqual(result["menu_status"], "partial")
        self.assertEqual(result["official_menu_url"], "https://example.org/menu.pdf")
