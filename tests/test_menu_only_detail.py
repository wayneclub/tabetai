"""Selected menu requests keep native source material without review endpoints."""

import io
import json
import time
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

from tabetai.application.menu_muse_workflow import collect
from tabetai.cli import main, _selected_menu_detail
from tabetai.domain.values import full_menu_items
from tabetai.providers.adapters import (
    catchtable, eatigo, hungry_hub, ifoodie, kakao, naver, opentable,
    thefork, tripadvisor, wongnai, yelp,
)
from tabetai.providers.clients import tripadvisor as trip_client

# Reuse the sanitized provider router fixtures and record real adapter requests.
import test_catchtable as catch_fixtures
import test_eatigo as eatigo_fixtures
import test_hungry_hub as hungry_fixtures
import test_ifoodie as ifoodie_fixtures
import test_kakao as kakao_fixtures
import test_naver as naver_fixtures
import test_thefork as fork_fixtures
import test_tripadvisor as trip_fixtures
import test_wongnai as wong_fixtures


class SelectedProvider:
    def __init__(self, catalog):
        self.reader = catalog

    def limits(self):
        return nullcontext()

    def supports(self, command):
        return command == "detail"

    def catalog(self):
        return self.reader


class MenuOnlyDetailTest(unittest.TestCase):
    def same_source_menu(self, before, after):
        self.assertEqual(full_menu_items(before), full_menu_items(after))
        for key in ("id", "name", "address", "url", "menu", "menu_status", "menu_scope",
                    "menu_url", "menu_photos", "menu_files", "menu_links", "official_menu_url",
                    "menu_hints_only", "menu_source"):
            self.assertEqual(before.get(key), after.get(key), key)

    def test_separate_review_endpoints_are_not_requested(self):
        for fixtures, catalog_type, marker in (
            (kakao_fixtures, kakao.KakaoCatalog, "/places/tab/reviews/"),
            (catch_fixtures, catchtable.CatchtableCatalog, "/api/v5/review/"),
            (ifoodie_fixtures, ifoodie.IFoodieCatalog, "/api/checkin/"),
        ):
            with self.subTest(provider=fixtures.__name__):
                calls = []
                catalog = catalog_type(opener=fixtures._fake_opener(calls))
                before = catalog.detail(fixtures.SAMPLE_URL, "en")
                self.assertTrue(before["reviews_recent"])
                self.assertEqual(sum(marker in req.full_url for req, _ in calls), 1)
                baseline_count = len(calls)
                calls.clear()
                after = catalog.menu_detail(fixtures.SAMPLE_URL, "en")
                self.same_source_menu(before, after)
                self.assertTrue(after["menu"])
                self.assertEqual(len(calls), baseline_count - 1)
                self.assertFalse(any(marker in req.full_url for req, _ in calls))
                self.assertFalse(after.get("reviews_recent"))

    def test_bundled_naver_request_contains_only_detail_operation(self):
        calls = []
        catalog = naver.NaverCatalog(opener=naver_fixtures._fake_opener(calls))
        before = catalog.detail(naver_fixtures.SAMPLE_URL, "en")
        self.assertTrue(before["reviews_recent"])
        self.assertEqual(len(calls), 1)
        self.assertEqual([item["operationName"] for item in json.loads(calls[0][0].data)],
                         ["getDetail", "getVisitorReviews"])
        calls.clear()
        after = catalog.menu_detail(naver_fixtures.SAMPLE_URL, "en")
        self.same_source_menu(before, after)
        self.assertTrue(after["menu"])
        self.assertEqual(len(calls), 1)
        self.assertEqual([item["operationName"] for item in json.loads(calls[0][0].data)], ["getDetail"])

    def test_thefork_skips_only_second_review_bundle(self):
        url = "https://www.thefork.com/restaurant/le-train-bleu-r4712"
        fake = fork_fixtures._FakeClient()
        catalog = thefork.create_catalog(fake)
        before = catalog.detail(url, "en")
        self.assertEqual([call[0] for call in fake.calls], ["detail", "reviews"])
        self.assertTrue(before["reviews_recent"])
        fake.calls.clear()
        after = catalog.menu_detail(url, "en")
        self.same_source_menu(before, after)
        self.assertTrue(after["menu"])
        self.assertEqual([call[0] for call in fake.calls], ["detail"])

    def test_opentable_keeps_native_variants_and_profile_without_review_fetch(self):
        html = (Path(__file__).parent / "fixtures/opentable/profile.html").read_text()
        catalog = opentable.OpenTableCatalog()
        session = Mock()
        session.fetch_text.return_value = (200, html)
        url = "https://www.opentable.jp/restaurant/profile/53258"
        with patch.object(opentable.browser_http, "get_session", return_value=session), patch.object(
            catalog, "reviews", return_value={"reviews": [{"excerpt": "Fixture"}], "total_count": 1}
        ) as reviewed:
            before = catalog.detail(url, "ja")
            reviewed.assert_called_once()
            reviewed.reset_mock()
            session.fetch_text.reset_mock()
            after = catalog.menu_detail(url, "ja")
            reviewed.assert_not_called()
            session.fetch_text.assert_called_once()
        self.same_source_menu(before, after)
        self.assertEqual(len(after["menu"]), 5)
        self.assertEqual(after["menu"][1]["name"], "Omakase / Counter")

    def test_eatigo_and_hungry_hub_keep_packages_not_review_payloads(self):
        opener, calls = eatigo_fixtures.EatigoAdapterTest()._router()
        catalog = eatigo.EatigoCatalog(opener=opener)
        url = "https://eatigo.com/en/branches/3371000000001"
        before = catalog.detail(url, "en")
        self.assertTrue(before["reviews_recent"])
        self.assertTrue(any("/comments" in u for u in calls))
        calls.clear()
        after = catalog.menu_detail(url, "en")
        self.same_source_menu(before, after)
        self.assertEqual(len(calls), 2)
        self.assertFalse(any("/comments" in u for u in calls))
        calls = []
        catalog = hungry_hub.HungryHubCatalog(opener=hungry_fixtures.HungryHubCatalogTest()._make_opener(calls))
        url = "https://web.hungryhub.com/en/restaurants/sample-buffet-gaysorn-bangkok"
        before = catalog.detail(url, "en")
        self.assertTrue(before["reviews_recent"])
        self.assertTrue(any("/reviews.json" in u for u in calls))
        calls.clear()
        after = catalog.menu_detail(url, "en")
        self.same_source_menu(before, after)
        self.assertEqual(len(calls), 2)
        self.assertFalse(any("/reviews.json" in u for u in calls))

    def test_wongnai_skips_review_fallback_only_for_selected_menu(self):
        calls = []
        catalog = wongnai.WongnaiCatalog(opener=wong_fixtures._fake_opener(calls))
        original = wongnai.client.restaurant

        def without_review_samples(*args, **kwargs):
            return {**original(*args, **kwargs), "reviews": []}

        with patch.object(wongnai.client, "restaurant", side_effect=without_review_samples):
            before = catalog.detail(wong_fixtures.SAMPLE_URL, "en")
            self.assertTrue(any("/reviews" in req.full_url for req, _ in calls))
            calls.clear()
            after = catalog.menu_detail(wong_fixtures.SAMPLE_URL, "en")
        self.same_source_menu(before, after)
        self.assertEqual(after["menu_photos"], before["menu_photos"])
        self.assertEqual(len(calls), 1)
        self.assertFalse(any("/reviews" in req.full_url for req, _ in calls))

    def test_tripadvisor_omits_rating_and_review_graphql_operations(self):
        calls = []
        routes = {trip_client.QUERIES[key]: trip_fixtures._load(key + ".json")
                  for key in ("content", "detail", "ratings", "reviews")}
        routes.update({key: trip_fixtures._load(key + ".json") for key in ("overview", "menus")})
        opener = trip_fixtures._fake_opener(routes, calls)
        trip_client.reset_session()
        catalog = tripadvisor.TripadvisorCatalog(opener=opener)
        before = catalog.detail(trip_fixtures.SAMPLE_URL, "en")
        full_queries = [item["extensions"]["preRegisteredQueryId"] for req, _ in calls if req.data
                        for item in json.loads(req.data)]
        self.assertIn(trip_client.QUERIES["ratings"], full_queries)
        self.assertIn(trip_client.QUERIES["reviews"], full_queries)
        self.assertTrue(before["reviews_recent"])
        calls.clear()
        after = catalog.menu_detail(trip_fixtures.SAMPLE_URL, "en")
        self.same_source_menu(before, after)
        queries = [item["extensions"]["preRegisteredQueryId"] for req, _ in calls if req.data
                   for item in json.loads(req.data)]
        self.assertEqual(queries, [trip_client.QUERIES["content"], trip_client.QUERIES["detail"]])

    def test_yelp_keeps_alias_proof_and_falls_back_when_identity_requires_reviews(self):
        ident = "AbCdEfGhIjKlMnOpQrStUv"
        alias = "sample-ramen-shibuya"
        biz = {"encid": ident, "alias": alias, "name": "Sample Ramen"}
        details = {"encBizId": ident, "jsonld": biz}
        native = {"menu": [{"name": "Tea", "price_text": "$4"}], "menu_status": "loaded"}
        catalog = yelp.YelpCatalog()
        with patch.object(yelp.client, "business_details", return_value=details) as read, patch.object(
            yelp.client, "all_reviews", return_value={"alias": alias, "name": biz["name"], "reviews": []},
        ) as reviews, patch.object(yelp.client, "restaurant_menu", return_value=native) as menu:
            normal = catalog.detail(ident, "en")
            reviews.assert_called_once()
            reviews.reset_mock()
            after = catalog.menu_detail(ident, "en")
            self.same_source_menu(normal, after)
            reviews.assert_not_called()
            self.assertFalse(read.call_args.kwargs["include_not_recommended"])
            self.assertEqual(menu.call_args.args, (ident,))
            read.return_value = {"encBizId": ident, "jsonld": None}
            fallback = catalog.menu_detail(ident, "en")
            self.assertEqual(fallback["alias"], alias)
            reviews.assert_called_once()

    def test_user_menu_prepare_bypasses_reviews_and_retains_exact_price(self):
        opener, calls = eatigo_fixtures.EatigoAdapterTest()._router()
        catalog = eatigo.EatigoCatalog(opener=opener)
        url = "https://eatigo.com/en/branches/3371000000001"
        row = {"rank": 1, "provider": "eatigo", "name": "Selected Restaurant", "market": "SG",
               "url": url, "place": {"id": "3371000000001"}, "menu_status": "partial"}
        with TemporaryDirectory() as root, patch("tabetai.cli.registry.resolve", return_value=SelectedProvider(catalog)):
            summary = Path(root) / "summary.json"
            summary.write_text(json.dumps({"restaurants": [row]}))
            output = io.StringIO()
            with redirect_stdout(output):
                main(["menu-prepare", "--summary", str(summary), "--index", "1", "--lang", "en"])
            result = json.loads(output.getvalue())
            self.assertIn(result["status"], ("native", "translation_required", "native_partial"))
            state = json.loads((Path(result["run"]) / "result.json").read_text())
            self.assertEqual(state["items"][0]["price_text"], "HKD 258.00")
            self.assertEqual(len(calls), 2)
            self.assertFalse(any("/comments" in u for u in calls))
            self.assertEqual(_selected_menu_detail({**row, "place": {"id": "another"}}, SelectedProvider(catalog), "en"), {})

    def test_complete_native_avoids_extra_official_read_but_partial_does_not(self):
        row = {"name": "Selected Restaurant", "provider": "eatigo", "url": "https://eatigo.com/en/branches/1",
               "official_url": "https://example.invalid", "menu_items": [{"name": "Tea"}],
               "menu_status": "complete", "menu_checked_at": time.time()}
        detail, official = Mock(), Mock(return_value={})
        native, _, _, _, complete, _ = collect(row, detail, official)
        self.assertEqual(native, row["menu_items"])
        self.assertTrue(complete)
        detail.assert_not_called()
        official.assert_not_called()
        detail.return_value = {**row, "menu_status": "partial"}
        collect({**row, "menu_status": "partial"}, detail, official)
        official.assert_called_once()

    def test_user_complete_native_menu_prepare_never_fetches_detail_official_or_images(self):
        row = {"rank": 1, "provider": "eatigo", "name": "Selected Restaurant", "market": "SG",
               "url": "https://eatigo.com/en/branches/3371000000001",
               "official_url": "https://example.invalid",
               "menu_status": "complete", "menu_checked_at": time.time(),
               "menu_items": [{"name": "Tea", "price_text": "SGD 4.00"}],
               "menu_photos": ["https://example.invalid/menu.png"]}
        with TemporaryDirectory() as root, patch("tabetai.cli.registry.resolve") as detail, patch(
            "tabetai.providers.official_menu.read_site"
        ) as official, patch("tabetai.providers.transport.plain.fetch_menu_asset") as image, patch(
            "tabetai.providers.transport.plain.fetch_menu_asset_response"
        ) as conditional_image:
            summary = Path(root) / "summary.json"
            summary.write_text(json.dumps({"restaurants": [row]}))
            output = io.StringIO()
            with redirect_stdout(output):
                main(["menu-prepare", "--summary", str(summary), "--index", "1", "--lang", "en"])
            result = json.loads(output.getvalue())
            self.assertIn(result["status"], ("native", "translation_required"))
            self.assertTrue(result["complete"])
            self.assertNotIn("assets", result)
            detail.assert_not_called()
            official.assert_not_called()
            image.assert_not_called()
            conditional_image.assert_not_called()
