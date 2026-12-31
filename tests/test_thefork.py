"""Offline unit tests for the TheFork GraphQL client and adapter."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tabetai.providers import registry
from tabetai.providers.adapters import thefork as adapter
from tabetai.providers.clients import thefork as client


class _MemoryCache:
    def __init__(self):
        self.store: dict[str, tuple[str, float]] = {}

    def read(self, key: str):
        return self.store.get(key)

    def write(self, key: str, value: str, seconds: float) -> None:
        self.store[key] = (value, seconds)

FIXTURES = Path(__file__).parent / "fixtures" / "thefork"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class _FakeClient:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def fetch_detail_bundle(self, rid: str, locale: str = "en", timezone: str = "Europe/Paris") -> dict:
        self.calls.append(("detail", {"rid": rid, "locale": locale}))
        menu = _load("menu.json")
        photos = _load("photos.json")
        tracking = _load("tracking.json")
        addr = _load("map_details.json")["restaurant"]["address"]
        country = _load("country.json")["restaurant"]["country"]
        # Synthesize a detail object from the real captured fixtures.
        detail_rest = {
            **tracking["restaurant"],
            "legacyId": menu["restaurant"]["legacyId"],
            "slug": menu["restaurant"]["slug"],
            "servesCuisine": menu["restaurant"]["servesCuisine"],
            "chefName": menu["restaurant"]["chefName"],
            "foodRequirements": menu["restaurant"]["foodRequirements"],
            "avgPrice": menu["restaurant"]["avgPrice"],
            "address": {**addr, "country": country["name"]},
            "country": country,
            "mainPhotoUrl": photos["restaurant"]["photos"][0]["src"],
            "awardsV2": _load("info_awards.json")["restaurant"]["awardsV2"],
            "topChart": _load("info_awards.json")["restaurant"]["topChart"],
            "additionalProperty": {
                **_load("map_details.json")["restaurant"]["additionalProperty"],
                **_load("additional_info.json")["restaurant"]["additionalProperty"],
            },
        }
        return {
            "RestaurantDetail": {"restaurant": detail_rest},
            "RestaurantMenuOverview": menu,
            "RestaurantAndDinersPhotos": photos,
        }

    def fetch_photos(self, rid: str, locale: str = "en", limit: int = 18) -> dict:
        self.calls.append(("photos", {"rid": rid, "locale": locale}))
        return {"RestaurantAndDinersPhotos": _load("photos.json")}

    def fetch_availability(
        self,
        rid: str,
        *,
        date_time: str | None = None,
        n_days: int = 3,
        locale: str = "en",
        timezone: str = "Europe/Paris",
    ) -> dict:
        self.calls.append(("availability", {"rid": rid, "date_time": date_time, "locale": locale}))
        return {
            "AvailabilityDatesSlots": _load("availability_dates.json"),
            "BookableIntervals": _load("bookable_intervals.json"),
            "AvailabilityOptimalDhp": _load("optimal_dhp.json"),
        }

    def fetch_seo_list(
        self,
        country_id: str,
        latitude: float,
        longitude: float,
        *,
        locale: str = "en",
        timezone: str = "Europe/Paris",
        exclude_uuids: list[str] | None = None,
    ) -> dict:
        self.calls.append(("seo_list", {"country_id": country_id, "locale": locale}))
        return {"SeoCrossSellRestaurants": _load("seo_list.json")}


class TheForkClientTests(unittest.TestCase):
    def test_restaurant_id_and_url(self):
        self.assertEqual(client.restaurant_id("https://www.thefork.com/restaurant/le-train-bleu-r4712"), "4712")
        self.assertEqual(client.restaurant_id("https://www.thefork.fr/restaurant/le-train-bleu-r4712?date=2027-01-05"), "4712")
        self.assertEqual(client.restaurant_id("https://www.thefork.co.uk/restaurant/example-r99999"), "99999")
        self.assertEqual(client.restaurant_id("4712"), "4712")
        self.assertEqual(client.restaurant_id("r4712"), "4712")
        self.assertIsNone(client.restaurant_id("https://example.com/restaurant/le-train-bleu-r4712"))
        self.assertIsNone(client.restaurant_id("https://www.thefork.com/restaurants/paris-c415144"))
        self.assertEqual(client.restaurant_url("4712", "le-train-bleu"), "https://www.thefork.com/restaurant/le-train-bleu-r4712")

    def test_accept_language_mapping(self):
        self.assertEqual(client.accept_language("en"), "en-US")
        self.assertEqual(client.accept_language("fr"), "fr-FR")
        self.assertEqual(client.accept_language("es"), "es-ES")
        self.assertEqual(client.accept_language("it"), "it-IT")
        self.assertEqual(client.accept_language("de"), "de-DE")
        self.assertEqual(client.accept_language("tw"), "zh-TW")
        self.assertEqual(client.accept_language("zh-TW"), "zh-TW")
        self.assertEqual(client.accept_language("ja"), "ja-JP")

    def test_resolve_city_point(self):
        self.assertEqual(client.resolve_city_point("Paris"), client.CITY_POINTS["paris"])
        self.assertEqual(client.resolve_city_point("巴黎"), client.CITY_POINTS["paris"])
        self.assertEqual(client.resolve_city_point("倫敦"), client.CITY_POINTS["london"])
        self.assertEqual(client.resolve_city_point("roma"), client.CITY_POINTS["rome"])
        self.assertEqual(client.resolve_city_point(None, "FR"), client.CITY_POINTS["paris"])
        self.assertIsNone(client.resolve_city_point("Unknown City", None))

    def test_money_formatting(self):
        eur = {"value": 8700, "currency": {"isoCurrency": "EUR", "decimalPosition": 2}}
        self.assertEqual(client.money_value(eur), (87.0, "EUR"))
        self.assertEqual(client.format_money(eur), "€87")
        cents = {"value": 660, "currency": {"isoCurrency": "EUR", "decimalPosition": 2}}
        self.assertEqual(client.format_money(cents), "€6.60")

    def test_expand_intervals_by_meal(self):
        intervals = [{"start": 675, "end": 885}, {"start": 1140, "end": 1350}]
        lunch = client.expand_intervals(intervals, meal="lunch")
        dinner = client.expand_intervals(intervals, meal="dinner")
        self.assertIn("11:15", lunch)
        self.assertIn("14:45", lunch)
        self.assertNotIn("19:00", lunch)
        self.assertIn("19:00", dinner)
        self.assertIn("22:30", dinner)
        self.assertNotIn("11:15", dinner)

    def test_registry_wiring(self):
        self.assertEqual(registry.owner("https://www.thefork.com/restaurant/le-train-bleu-r4712"), "thefork")
        provider = registry.resolve(url="https://www.thefork.fr/restaurant/le-train-bleu-r4712")
        self.assertEqual(provider.name, "thefork")
        for cmd in ("search", "detail", "card", "gallery", "recommend", "vacancy", "booking-check"):
            self.assertTrue(provider.supports(cmd), f"missing command: {cmd}")


class TheForkAdapterTests(unittest.TestCase):
    def setUp(self):
        self.fake = _FakeClient()
        self.catalog = adapter.create_catalog(self.fake)

    def test_detail_menu_and_photos_from_real_fixtures(self):
        info = self.catalog.detail("https://www.thefork.com/restaurant/le-train-bleu-r4712", locale="fr")
        self.assertEqual(info["provider"], "thefork")
        self.assertEqual(info["id"], "4712")
        self.assertEqual(info["name"], "Le Train Bleu")
        self.assertEqual(info["url"], "https://www.thefork.com/restaurant/le-train-bleu-r4712")
        self.assertEqual(info["locale"], "fr-FR")
        self.assertEqual(info["area"], "Paris")
        self.assertEqual(info["country"], "FR")
        self.assertEqual(info["genre"], "French")
        self.assertEqual(info["rating"], 8.9)
        self.assertEqual(info["rating_scale"], 10.0)
        self.assertEqual(info["average_price"], 87.0)
        self.assertEqual(info["currency"], "EUR")
        self.assertEqual(info["average_price_text"], "€87")
        self.assertEqual(len(info["hero_photo_urls"]), 9)
        self.assertTrue(all(u.startswith("https://cdn.thefork.com/") for u in info["hero_photo_urls"]))
        self.assertEqual(len(info["menu_sections"]), 13)
        self.assertEqual(len(info["dishes"]), 37)
        self.assertEqual(info["pdf_menu_pages"], 6)
        self.assertTrue(info["dishes"][0]["price_text"].startswith("€"))
        self.assertEqual(info["geo"], {"lat": 48.844267, "lng": 2.374353})
        self.assertEqual(info["reviews"], 12851)
        self.assertEqual(info["area_genre"], "Paris / French")
        self.assertIn("menu_description", info["dishes"][0])

    def test_booking_check_timezone_and_far_future_date(self):
        self.assertTrue(adapter._format_local_datetime("2026-12-31", "Europe/London").endswith("+00:00"))
        self.assertTrue(adapter._format_local_datetime("2026-12-31", "Europe/Paris").endswith("+01:00"))
        self.assertTrue(adapter._format_local_datetime("2027-07-15", "Europe/Paris").endswith("+02:00"))

        checked = adapter.booking_check(
            SimpleNamespace(
                url="https://www.thefork.com/restaurant/le-train-bleu-r4712",
                date="2027-01-10",
                people=2,
                locale="en",
                market="FR",
            ),
            catalog=self.catalog,
        )
        self.assertTrue(checked["date_available"])
        self.assertFalse(checked["date_covered_by_intervals"])
        self.assertTrue(checked["available"])

    def test_gallery_returns_official_shop_photos(self):
        urls = self.catalog.gallery({"url": "https://www.thefork.com/restaurant/le-train-bleu-r4712"})
        self.assertEqual(len(urls), 9)
        self.assertEqual(len(urls), len(set(urls)))

    def test_search_filter_and_sort(self):
        rows = self.catalog.search(SimpleNamespace(area="Paris", market="FR", locale="en"))
        self.assertEqual(len(rows), 20)
        self.assertTrue(all(r["provider"] == "thefork" and r["rating_scale"] == 10.0 for r in rows))

        rated = self.catalog.search(SimpleNamespace(area="Paris", market="FR", locale="en", sort="rating"))
        ratings = [r["rating"] for r in rated if r["rating"] is not None]
        self.assertEqual(ratings, sorted(ratings, reverse=True))

        cheap = self.catalog.search(SimpleNamespace(area="Paris", market="FR", locale="en", max_price=30.0, sort="price_asc"))
        self.assertTrue(cheap)
        self.assertTrue(all((r["average_price"] or 0) <= 30.0 for r in cheap))

        min_r = self.catalog.search(SimpleNamespace(area="Paris", market="FR", locale="en", min_rating=9.0))
        self.assertTrue(min_r)
        self.assertTrue(all((r["rating"] or 0) >= 9.0 for r in min_r))

    def test_a_cuisine_finds_the_label_thefork_files_it_under(self):
        rows = [{"name": str(i), "genre": genre} for i, genre in enumerate(
            ("Pizzeria", "Burger Joint", "Japanese", "Steakhouse", "Italian", None))]
        for cuisine, found in (("pizza", ["0"]), ("hamburger", ["1"]), ("washoku", ["2"]), ("steak", ["3"]), ("italian", ["4"])):
            self.assertEqual([r["name"] for r in client.filter_and_sort_rows(rows, cuisine=cuisine)], found, cuisine)

    def test_area_and_address_read_the_local_way(self):
        self.assertEqual([adapter._city(text) for text in ("75004, Paris", "1250-139, Lisboa", "WC2H 7BN, London", "Roma", None)],
                         ["Paris", "Lisboa", "London", "Roma", None])
        self.assertEqual(adapter._format_address({"street": "Av. Sample 29", "zipCode": "1250-139", "locality": "Lisboa",
                                                  "country": "Portugal"}), "Av. Sample 29, 1250-139 Lisboa, Portugal")

    def test_availability_and_booking_check(self):
        slots = self.catalog.availability_slots(
            "https://www.thefork.com/restaurant/le-train-bleu-r4712",
            "2026-12-31",
            people=2,
            meal="dinner",
        )
        self.assertIn("19:00", slots)
        self.assertNotIn("11:15", slots)

        checked = adapter.booking_check(
            SimpleNamespace(url="https://www.thefork.com/restaurant/le-train-bleu-r4712", date="2026-12-31", people=2, meal="lunch", locale="en"),
            catalog=self.catalog,
        )
        self.assertEqual(checked["provider"], "thefork")
        self.assertTrue(checked["is_bookable"])
        self.assertTrue(checked["has_stock"])
        self.assertGreater(len(checked["available_dates"]), 30)
        self.assertIn("11:15", checked["slots"])
        self.assertEqual(checked["optimal_dhp"]["partySize"], 2)

    def test_catalog_methods_expose_id_and_booking_link(self):
        self.assertEqual(self.catalog.restaurant_id("https://www.thefork.com/restaurant/le-train-bleu-r4712"), "4712")
        self.assertEqual(self.catalog.booking_link("4712"), "https://www.thefork.com/restaurant/r4712")

    def test_detail_then_gallery_reuses_photos_with_zero_extra_calls(self):
        url = "https://www.thefork.com/restaurant/le-train-bleu-r4712"
        self.catalog.detail(url, locale="en")
        urls = self.catalog.gallery({"url": url}, locale="en")
        self.assertEqual(len(urls), 9)
        self.assertEqual([c[0] for c in self.fake.calls], ["detail"])

    def test_client_caches_read_only_ops_but_never_availability(self):
        cache = _MemoryCache()
        sent: list[list[str]] = []

        def fake_opener(referer, url, *, method, headers, body):
            ops = json.loads(body)
            sent.append([op["operationName"] for op in ops])
            payload = []
            for op in ops:
                name = op["operationName"]
                if name == "RestaurantMenuOverview":
                    payload.append({"data": _load("menu.json")})
                elif name == "RestaurantAndDinersPhotos":
                    payload.append({"data": _load("photos.json")})
                elif name == "RestaurantDetail":
                    payload.append({"data": _load("tracking.json")})
                elif name == "AvailabilityDatesSlots":
                    payload.append({"data": _load("availability_dates.json")})
                elif name == "BookableIntervals":
                    payload.append({"data": _load("bookable_intervals.json")})
            return 200, json.dumps(payload)

        c1 = client.TheForkClient(opener=fake_opener, cache=cache)
        c2 = client.TheForkClient(opener=fake_opener, cache=cache)
        c1.fetch_detail_bundle("4712", locale="en")
        c2.fetch_detail_bundle("4712", locale="en")
        # Detail + Menu + Photos sent once in a single batched POST, then served from cache.
        self.assertEqual(sent, [["RestaurantDetail", "RestaurantMenuOverview", "RestaurantAndDinersPhotos"]])

        c1.fetch_availability("4712", locale="en")
        c2.fetch_availability("4712", locale="en")
        # Availability is always live (two batched POSTs).
        self.assertEqual(len(sent), 3)
        self.assertEqual(sent[1], ["AvailabilityDatesSlots", "BookableIntervals"])
        self.assertEqual(sent[2], ["AvailabilityDatesSlots", "BookableIntervals"])

    def test_challenge_json_reports_429_without_writing_cooldown(self):
        def fake_opener(referer, url, *, method, headers, body):
            return 403, json.dumps({"url": "https://geo.captcha-delivery.com/interstitial/?cid=abc"})

        c = client.TheForkClient(opener=fake_opener, cache=_MemoryCache())
        with patch("tabetai.providers.transport.web.limited") as limited:
            with self.assertRaises(Exception) as ctx:
                c.fetch_availability("4712")
            limited.assert_called_once_with("thefork")
            self.assertEqual(getattr(ctx.exception, "status", None) or getattr(ctx.exception, "code", None), 429)

    def test_place_id_rejects_url_with_username(self):
        self.assertIsNone(client.restaurant_id("https://user@www.thefork.com/restaurant/le-train-bleu-r4712"))

    def test_default_client_calls_browser_http_fetch_text(self):
        class _FakeSession:
            def __init__(self):
                self.calls = []

            def fetch_text(self, origin_url, target_url, *, method="GET", headers=None, body=None):
                self.calls.append((origin_url, target_url, method))
                return 200, json.dumps([{"data": _load("availability_dates.json")}])

        fake_session = _FakeSession()
        c = client.TheForkClient(cache=_MemoryCache())
        with patch("tabetai.providers.transport.browser_http.get_session", return_value=fake_session):
            c.fetch_availability("4712", locale="fr")
        self.assertEqual(len(fake_session.calls), 1)
        self.assertEqual(fake_session.calls[0][1], client.GRAPHQL_URL)
        self.assertEqual(fake_session.calls[0][2], "POST")

    def test_search_honors_limit_budget_min_and_sort_aliases(self):
        rows = self.catalog.search(SimpleNamespace(area="Paris", market="FR", locale="en", budget_min=25, limit=5, sort="highest_rated"))
        self.assertLessEqual(len(rows), 5)
        self.assertTrue(all((r["average_price"] or 0) >= 25 for r in rows))
        ratings = [r["rating"] for r in rows if r["rating"] is not None]
        self.assertEqual(ratings, sorted(ratings, reverse=True))

    def test_market_from_regional_url_sets_timezone(self):
        self.assertEqual(client.market_from_url("https://www.thefork.co.uk/restaurant/foo-r123"), "GB")
        self.assertEqual(client.market_from_url("https://www.thefork.fr/restaurant/le-train-bleu-r4712"), "FR")
        self.assertEqual(client.market_from_url("https://www.thefork.it/restaurant/bar-r55"), "IT")
        self.assertIsNone(client.market_from_url("https://www.thefork.com/restaurant/le-train-bleu-r4712"))

        checked = adapter.booking_check(
            SimpleNamespace(url="https://www.thefork.co.uk/restaurant/foo-r123", date="2026-12-31", people=2, locale="en"),
            catalog=self.catalog,
        )
        last_dt = self.fake.calls[-1][1]["date_time"]
        self.assertTrue(last_dt.endswith("+00:00"), f"expected Europe/London offset, got {last_dt}")


if __name__ == "__main__":
    unittest.main()
