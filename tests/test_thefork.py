"""Offline unit tests for the TheFork GraphQL client and adapter."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tabetai.domain.food_hours import at_visit
from tabetai.ports.catalog import SearchQuery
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


REVIEWS = {"restaurantReviewsList": {"reviews": [
    {"id": "one", "mealDate": "2026-12-29T20:00:00.000Z", "dinerRating": {"globalRating": 9.5},
     "comment": {"content": "Exemple  de texte.", "translatedContent": "Sample text.", "language": "fr"}},
    {"id": "two", "mealDate": None, "dinerRating": None, "comment": {"content": "Second", "translatedContent": None, "language": "en"}},
    {"id": "three", "mealDate": "2026-12-28T20:00:00.000Z", "dinerRating": {"globalRating": 8}, "comment": None},
]}}


class _FakeClient:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def fetch_detail_bundle(self, rid: str, locale: str = "en", timezone: str = "Europe/Paris", uuid: str | None = None) -> dict:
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
            **({"ReviewsList": REVIEWS} if uuid else {}),
        }

    def fetch_reviews(self, rid: str, uuid: str, locale: str = "en") -> dict:
        self.calls.append(("reviews", {"uuid": uuid}))
        return {"ReviewsList": REVIEWS}

    def fetch_photos(self, rid: str, locale: str = "en", limit: int = 18) -> dict:
        self.calls.append(("photos", {"rid": rid, "locale": locale}))
        return {"RestaurantAndDinersPhotos": _load("photos.json")}

    def fetch_availability(self, rid: str, day: str, people: int, *, timezone: str = "Europe/Paris") -> dict:
        self.calls.append(("availability", {"rid": rid, "day": day, "people": people, "timezone": timezone}))
        times = {("2027-01-06", 2): ("12:00", "19:00", "19:15"), ("2027-01-06", 6): ("12:00",)}.get((day, people), ())
        return {
            "AvailabilityDatesSlots": _load("availability_dates.json"),
            "AvailabilityTimeSlots": {"availabilityTimeSlots": [
                {"dateTime": f"{day} {clock}:00", "hasNormalStock": clock != "19:15"} for clock in times]},
            "AvailabilityPartySizes": {"availabilityPartySizes": list(range(1, 9))},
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

    def _check(self, day, people=2, time="19:00", url="https://www.thefork.com/restaurant/le-train-bleu-r4712"):
        return adapter.booking_check(SimpleNamespace(url=url, date=day, time=time, people=people, locale="en"), catalog=self.catalog)

    def test_the_times_are_for_the_size_of_the_party(self):
        two, six, twelve = (self._check("2027-01-06", people) for people in (2, 6, 12))
        self.assertEqual(([slot["time"] for slot in two["slots"]], two["slot_available"]), (["12:00", "19:00"], True))
        self.assertEqual(([slot["time"] for slot in six["slots"]], six["slot_available"]), (["12:00"], False))
        self.assertEqual((twelve["slot_available"], twelve["availability_status"]), (False, "unavailable"))
        self.assertEqual(twelve["availability_reason"], "party_too_large")  # it takes eight at most

    def test_a_day_off_the_list_is_full_only_when_later_days_are_on_it(self):
        listed = _load("availability_dates.json")
        listed["availabilityDates"] = [row for row in listed["availabilityDates"] if row["date"] != "2027-01-20"]
        found = {**self.fake.fetch_availability("4712", "2027-01-20", 2), "AvailabilityDatesSlots": listed}
        with patch.object(self.fake, "fetch_availability", return_value=found):
            self.assertEqual(self._check("2027-01-20")["availability_status"], "unavailable")
        self.assertEqual(self._check("2029-01-06")["availability_status"], "not_open_yet")

    def test_a_place_that_sells_nothing_and_a_weekday_that_never_has_a_table_are_not_full(self):
        def check(day, dates, sizes=(1, 2)):
            found = {"AvailabilityTimeSlots": {"availabilityTimeSlots": []}, "AvailabilityPartySizes": {"availabilityPartySizes": list(sizes)},
                     "AvailabilityDatesSlots": {"availabilityDates": [{"date": one} for one in dates]}}
            with patch.object(self.fake, "fetch_availability", return_value=found):
                return self._check(day).get("availability_reason")
        self.assertEqual(check("2027-01-06", [], sizes=()), "no_online_booking")
        self.assertEqual(check("2027-01-06", ["2027-01-07", "2027-01-14", "2027-02-11"]), "no_booking_day")
        self.assertIsNone(check("2027-01-06", ["2027-01-07", "2027-01-13", "2027-02-11"]))  # full, since other Wednesdays have a table

    def test_the_hours_of_the_week_are_read_in_any_language_and_a_dash_is_a_day_off(self):
        days = ["12:00 - 15:00, 19:00 - 22:00"] * 6
        for names in (("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
                      ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")):
            hours = adapter._week("\r\n".join(f"{name} {spans}" for name, spans in zip(names, ["-", *days])) + "\r\n")
            self.assertEqual(hours.split(" / ")[:2], ["Monday closed", "Tuesday 12:00 - 15:00, 19:00 - 22:00"])
            for day, clock, status in (("2027-01-11", "12:30", "closed"), ("2027-01-12", "12:30", "open"), ("2027-01-12", "16:00", "closed")):
                self.assertEqual(at_visit(hours, day, clock, "FR")["status"], status)
        for text in (None, "", "Tuesday 12:00 - 15:00", "\r\n".join(["Monday -"] * 7)):
            self.assertIsNone(adapter._week(text))
        self.assertIn("openingHours", client.QUERY_DETAIL)

    def test_a_filtered_search_reads_on_where_the_last_page_ended(self):
        asked = []
        def page(query, number, locale=None):
            asked.append(number)
            return ([{"id": str(number), "name": f"Crêperie {number}"}] if number in (4, 12) else []), min(number + 1, 13)
        with patch.object(self.catalog, "listing_page", page):
            found = [self.catalog.search_page(SearchQuery(area="Paris", market="FR", genre="crepe", start_page=n)) for n in (1, 2, 3)]
            self.assertEqual([([row["id"] for row in rows], more) for rows, more in found], [(["4"], True), ([], True), (["12"], False)])
            self.assertEqual(asked, list(range(1, 14)))
            asked.clear()
            self.catalog.search_page(SearchQuery(area="Paris", market="FR", start_page=2))
            self.assertEqual(asked, [2])  # without a filter each page is whole

    def test_a_word_is_found_without_its_accents(self):
        rows = [{"name": "Creperie des pecheurs", "genre": "Creperie"}, {"name": "Le Drapeau", "genre": "French"}]
        for word in ("crêpe", "crepe"):
            self.assertEqual(client.filter_and_sort_rows(rows, keyword=word), rows[:1])

    def test_the_link_keeps_the_name_of_the_place(self):
        self.assertEqual(self._check("2027-01-06")["form_url"], "https://www.thefork.com/restaurant/le-train-bleu-r4712")

    def test_an_answer_without_times_is_a_failed_read(self):
        with patch.object(self.fake, "fetch_availability", return_value={}), self.assertRaises(ValueError):
            self._check("2027-01-06")

    def test_a_known_place_is_found_by_its_spot(self):
        listed = _load("seo_list.json")
        entry = listed["seoCrossSellRestaurants"]["list"][0]["restaurant"]
        entry.update(geolocation={"latitude": 48.8450, "longitude": 2.3730},
                     address={"street": "1 rue Exemple", "zipCode": "75012", "locality": "Paris", "country": "France"})
        place = {"name": entry["name"], "geo": {"lat": 48.8450, "lng": 2.3730}, "address": "1 rue Exemple, 75012 Paris"}
        with patch.object(self.fake, "fetch_seo_list", return_value={"SeoCrossSellRestaurants": listed}):
            self.assertEqual(self.catalog.counterpart(place, "FR")["id"], str(entry["legacyId"]))
            self.assertIsNone(self.catalog.counterpart({**place, "name": "Somewhere Else"}, "FR"))
            # Another pin and no house number: only the phone on its page tells.
            far = {**place, "geo": {"lat": 48.8460, "lng": 2.3730}, "address": "Place Exemple, 75012 Paris", "telephone": "01 99 00 00 01"}
            for phone, found in (("+33199000001", True), ("+33199000002", False)):
                with patch.object(self.catalog, "detail", return_value={"name": entry["name"], "telephone": phone}):
                    self.assertEqual(bool(self.catalog.counterpart(far, "FR")), found, phone)

    def test_catalog_methods_expose_id_and_booking_link(self):
        self.assertEqual(self.catalog.restaurant_id("https://www.thefork.com/restaurant/le-train-bleu-r4712"), "4712")
        self.assertEqual(self.catalog.booking_link("4712"), "https://www.thefork.com/restaurant/r4712")

    def test_detail_then_gallery_reuses_photos_with_zero_extra_calls(self):
        url = "https://www.thefork.com/restaurant/le-train-bleu-r4712"
        self.catalog.detail(url, locale="en")
        urls = self.catalog.gallery({"url": url}, locale="en")
        self.assertEqual(len(urls), 9)
        self.assertEqual([c[0] for c in self.fake.calls], ["detail", "reviews"])

    def test_the_newest_reviews_come_with_the_page(self):
        link = "https://www.thefork.com/restaurant/le-train-bleu-r4712"
        found = self.catalog.enrich({"url": link, "uuid": "known"}, "en")["reviews_recent"]
        self.assertEqual([call[0] for call in self.fake.calls], ["detail"])  # the list knew the UUID, so one request is enough
        self.assertEqual(found, [
            {"id": "one", "rating": 9.5, "created_at": "2026-12-29", "excerpt": "Sample text.", "language": "fr"},
            {"id": "two", "rating": None, "created_at": None, "excerpt": "Second", "language": "en"}])
        self.assertEqual(self.catalog.detail(link, "tw")["reviews_recent"][0]["excerpt"], "Exemple de texte.")  # not the English translation

    def test_a_failed_read_of_the_reviews_keeps_the_page(self):
        with patch.object(self.fake, "fetch_reviews", side_effect=OSError("down")):
            info = self.catalog.detail("https://www.thefork.com/restaurant/le-train-bleu-r4712")
        self.assertEqual((info["name"], info["reviews_recent"]), ("Le Train Bleu", []))

    def test_the_week_and_its_discounts_come_with_the_times(self):
        dates = {f"2027-01-{day:02}": None for day in range(5, 32) if day not in (8, 10, 17, 24, 31)}
        dates.update({f"2027-02-{day:02}": None for day in range(1, 10) if day != 7})
        found = {"AvailabilityPartySizes": {"availabilityPartySizes": [1, 2]},
                 "AvailabilityDatesSlots": {"availabilityDates": [
                     {"date": day, "bestOffer": {"discountPercentage": 30} if day in ("2027-01-06", "2027-01-20") else None} for day in dates]},
                 "AvailabilityTimeSlots": {"availabilityTimeSlots": [
                     {"dateTime": "2027-01-06 12:00:00", "hasNormalStock": True, "bestOffer": None},
                     {"dateTime": "2027-01-06 19:00:00", "hasNormalStock": True, "bestOffer": {"discountPercentage": 20}}]}}
        with patch.object(self.fake, "fetch_availability", return_value=found):
            checked = self._check("2027-01-06")
            place = {"url": "https://www.thefork.com/restaurant/le-train-bleu-r4712"}
            self.assertEqual(self.catalog.calendar(place, "2027-01-06", 2)["time_offers"], {"2027-01-06": {"19:00": 20}})
            self.assertEqual(self.catalog.calendar(place, "2027-01-06", 3), {})  # another party was not asked
        self.assertEqual([slot.get("discount_percent") for slot in checked["slots"]], [None, 20])
        self.assertEqual(checked["day_offers"], {"2027-01-06": 30, "2027-01-20": 30})  # its best discount is at another time
        self.assertEqual((checked["day_states"]["2027-01-07"], checked["day_states"]["2027-01-08"], checked["day_states"]["2027-01-10"]),
                         ("open", "full", "closed"))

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
                else:
                    payload.append({"data": {}})
            return 200, json.dumps(payload)

        c1 = client.TheForkClient(opener=fake_opener, cache=cache)
        c2 = client.TheForkClient(opener=fake_opener, cache=cache)
        c1.fetch_detail_bundle("4712", locale="en")
        c2.fetch_detail_bundle("4712", locale="en")
        # Detail + Menu + Photos sent once in a single batched POST, then served from cache.
        self.assertEqual(sent, [["RestaurantDetail", "RestaurantMenuOverview", "RestaurantAndDinersPhotos"]])

        c1.fetch_availability("4712", "2027-01-06", 2)
        c2.fetch_availability("4712", "2027-01-06", 2)
        # Availability is always live (two batched POSTs).
        self.assertEqual(len(sent), 3)
        self.assertEqual(sent[1], ["AvailabilityDatesSlots", "AvailabilityTimeSlots", "AvailabilityPartySizes"])
        self.assertEqual(sent[2], ["AvailabilityDatesSlots", "AvailabilityTimeSlots", "AvailabilityPartySizes"])

    def test_challenge_json_reports_429_without_writing_cooldown(self):
        def fake_opener(referer, url, *, method, headers, body):
            return 403, json.dumps({"url": "https://geo.captcha-delivery.com/interstitial/?cid=abc"})

        c = client.TheForkClient(opener=fake_opener, cache=_MemoryCache())
        with patch("tabetai.providers.transport.web.limited") as limited:
            with self.assertRaises(Exception) as ctx:
                c.fetch_availability("4712", "2027-01-06", 2)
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
            c.fetch_availability("4712", "2027-01-06", 2)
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

        self._check("2027-01-06", url="https://www.thefork.co.uk/restaurant/foo-r123")
        self.assertEqual(self.fake.calls[-1][1]["timezone"], "Europe/London")


if __name__ == "__main__":
    unittest.main()


class SelectedMenuCoverageTests(unittest.TestCase):
    def test_selected_menu_paginates_restaurant_assets_without_guest_photos(self):
        from unittest.mock import Mock
        from tabetai.providers.adapters import thefork as adapter
        picked = {"id": "4712", "url": "https://www.thefork.com/restaurant/le-train-bleu-r4712",
                  "menu": [{"name": "Dish"}], "menu_status": "partial", "menu_scope": "provider_menu",
                  "menu_photos": ["https://cdn.thefork.com/menu/1.jpg"], "menu_photo_total": 4,
                  "menu_photo_offset": 1, "pdf_menu_pages": 6}
        fake = Mock()
        def next_page(_rid, locale, offset):
            self.assertIn(offset, (1, 3))
            rows = ([{"__typename": "CustomerPhoto", "imageUrl": "https://cdn.thefork.com/menu/guest.jpg"},
                     {"__typename": "RestaurantPhoto", "imageUrl": "https://cdn.thefork.com/menu/2.jpg"}] if offset == 1
                    else [{"__typename": "RestaurantPhoto", "imageUrl": "https://cdn.thefork.com/menu/3.jpg"}])
            return {"SelectedMenuPhotos": {"restaurant": {"legacyId": 4712, "menu": {"menuPhotos": {"list": rows}}}}}
        fake.fetch_menu_photos.side_effect = next_page
        got = adapter.create_catalog(fake).selected_menu(picked, "en", picked)
        self.assertEqual(got["menu_photos"], [f"https://cdn.thefork.com/menu/{n}.jpg" for n in (1, 2, 3)])
        self.assertEqual(got["menu_photo_offset"], 4)
        self.assertEqual(got["menu_status"], "partial")  # PDF pages exist but no source URL is published.
        self.assertTrue(got["menu_assets_partial"])
        self.assertEqual(fake.fetch_menu_photos.call_count, 2)
        fake.fetch_detail_bundle.assert_not_called()

    def test_minor_unit_price_and_unknown_scale(self):
        from tabetai.providers.adapters.thefork import _menu_money
        self.assertEqual(_menu_money({"value": 12345, "currency": {"isoCurrency": "KWD", "decimalPosition": 3}}),
                         (12.345, "KWD", "KWD 12.345"))
        self.assertEqual(_menu_money({"value": 123, "currency": {"isoCurrency": "JPY"}}),
                         (None, "JPY", None))
