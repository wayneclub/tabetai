"""Menu scope, advertised pages and explicit starting-price regression fixtures."""

from argparse import Namespace
from collections import Counter
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

from PIL import Image

from tabetai.application.integration.combined import completed
from tabetai.application.recommendation.publication import _page_fields
from tabetai.cli import _selected_menu_detail, main
from tabetai.domain.ranking import _pick_menu_fallback
from tabetai.domain.values import full_menu_items, menu_price_range
from tabetai.presentation.muse.recommendation import _unified_plan_menu, _price_words
from tabetai.providers.adapters import hotpepper, inline, opentable
from test_inline import SAMPLE_COMPANY, SAMPLE_BRANCH, SAMPLE_URL
from test_menu_only_detail import SelectedProvider


JP_URL = "https://www.hotpepper.jp/strJ000000001/"
PLACE_ID = "ChIJSamplePlaceId123"
LUNCH = "https://inline.imgix.net/menus/lunch.jpg"
DINNER = "https://inline.imgix.net/menus/dinner.jpg"
NYE = "https://inline.imgix.net/menus/nye.jpg"


def dish(name, amount):
    return f'<li><h4 class="title">{name}</h4><p class="price">{amount}円</p></li>'


def image(color):
    out = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(out, format="PNG")
    return out.getvalue()


class MenuProviderRound2(unittest.TestCase):
    def hotpepper_reader(self, fail=None):
        calls = []
        pages = {
            JP_URL: '<h1>Exact Restaurant</h1><a href="/strJ000000001/drink/">Drinks</a>'
                    '<a href="/strJ000000001/lunch/">Lunch</a>',
            JP_URL + "food/": dish("Rice", 500),
            JP_URL + "drink/": dish("Tea", 300),
            JP_URL + "lunch/": dish("Lunch set", 1000),
            JP_URL + "course/": "",
        }

        def fetch(url, _locale):
            calls.append(url)
            if url == fail:
                raise OSError("source unavailable")
            if url == JP_URL + "drink/" and fail == "empty":
                return "<html><body>No parsed rows</body></html>"
            return pages[url]

        return hotpepper.HotPepperCatalog(web_fetch_fn=fetch), calls

    def test_hotpepper_overview_advertises_pages_missing_from_food_navigation(self):
        catalog, calls = self.hotpepper_reader()
        row = {"provider": "hotpepper", "url": JP_URL, "name": "Exact Restaurant",
               "place": {"id": "J000000001"}}
        data = _selected_menu_detail(row, SelectedProvider(catalog), "en")
        self.assertEqual(Counter(calls), Counter(JP_URL + part for part in ("", "food/", "drink/", "lunch/")))
        self.assertEqual(data["menu_status"], "loaded")
        self.assertEqual({(item["name"], item["menu_group"], item["price_jpy"]) for item in full_menu_items(data)},
                         {("Rice", "menu", 500), ("Tea", "drink_menu", 300), ("Lunch set", "lunch_menu", 1000)})
        self.assertNotIn("menu_checked_at", data)  # a cached HTML read has no original observation time
        calls.clear()
        ordinary = catalog.detail(JP_URL, "en")
        self.assertEqual(full_menu_items(data), full_menu_items(ordinary))
        self.assertEqual(Counter(calls), Counter(JP_URL + part for part in ("", "food/", "drink/", "lunch/", "course/")))

    def test_hotpepper_unreadable_advertised_page_stays_partial(self):
        for failed in (JP_URL + "drink/", "empty"):
            with self.subTest(failed=failed):
                catalog, calls = self.hotpepper_reader(fail=failed)
                data = catalog.menu_detail(JP_URL, "en")
                self.assertEqual(data["menu_status"], "partial")
                self.assertEqual(data["drink_menu"], [])
                self.assertIn(JP_URL + "drink/", data["menu_links"])
                self.assertEqual(data["lunch_menu"][0]["name"], "Lunch set")
                self.assertNotIn("menu_checked_at", data)

    def test_hotpepper_user_menu_prepare_returns_all_advertised_rows(self):
        catalog, calls = self.hotpepper_reader()
        row = {"rank": 1, "provider": "hotpepper", "url": JP_URL, "name": "Exact Restaurant",
               "place": {"id": "J000000001"}, "market": "JP", "menu_status": "partial"}
        with TemporaryDirectory() as root, patch("tabetai.cli.registry.resolve", return_value=SelectedProvider(catalog)):
            summary = Path(root) / "summary.json"
            summary.write_text(json.dumps({"restaurants": [row]}))
            output = io.StringIO()
            with redirect_stdout(output):
                main(["menu-prepare", "--summary", str(summary), "--index", "1", "--lang", "en"])
            result = json.loads(output.getvalue())
            stored = json.loads((Path(result["run"]) / "result.json").read_text())
            self.assertEqual({x["name_original"] for x in stored["items"]}, {"Rice", "Tea", "Lunch set"})
            self.assertNotIn(JP_URL + "course/", calls)
            self.assertEqual(len(calls), 4)

    def inline_reader(self, mismatch=False):
        calls = []
        preview = {
            "name": "Exact Restaurant", "companyId": SAMPLE_COMPANY,
            "branchId": "-DifferentBranch" if mismatch else SAMPLE_BRANCH,
            "placeId": PLACE_ID, "bookingLink": SAMPLE_URL,
            "menus": {
                "default": {"00:00:00 - 23:59:59": {"start": "00:00:00", "end": "23:59:59",
                    "galleries": [{"url": LUNCH}, {"url": DINNER}]}},
                "time_limit": {"2026-12-31": {"17:00:00 - 21:00:00": {
                    "start": "17:00:00", "end": "21:00:00", "galleries": [{"url": NYE}]}}},
                "repeat_weekly": {"week_mon": {"Lunch": {"galleries": [{"url": LUNCH}]}}},
            }
        }

        def opener(req, _timeout):
            url = req.full_url
            calls.append(url)
            if "restaurant-card-preview" in url:
                return json.dumps(preview).encode()
            if "/booking/api/branch/" in url:
                return b'{"fullName":"Exact Restaurant","address":"Taipei"}'
            if "/api/menus?" in url:
                return json.dumps({"result": [{"url": LUNCH}, {"url": DINNER}]}).encode()
            raise AssertionError(url)

        return inline.InlineCatalog(opener=opener), calls

    def inline_row(self):
        return {"rank": 1, "provider": "inline", "url": SAMPLE_URL, "name": "Exact Restaurant",
                "place": {"id": f"{SAMPLE_COMPANY}/{SAMPLE_BRANCH}", "google_place_id": PLACE_ID},
                "market": "TW", "menu_status": "partial"}

    def test_inline_schedule_survives_selected_source_summary_and_partner(self):
        catalog, calls = self.inline_reader()
        row = self.inline_row()
        data = _selected_menu_detail(row, SelectedProvider(catalog), "en")
        self.assertEqual(data["menu_photos"], [LUNCH, DINNER, NYE])
        self.assertEqual(data["menu_current_assets"], [LUNCH, DINNER])
        self.assertTrue(data["menu_current_checked_at"].endswith("Z"))
        self.assertEqual(data["menu_asset_schedule"][NYE][0]["day"], "2026-12-31")
        self.assertEqual(data["menu_asset_schedule"][NYE][0]["start"], "17:00:00")
        self.assertEqual([g["type"] for g in data["menu_asset_schedule"][LUNCH]], ["default", "repeat_weekly"])
        self.assertEqual(data["menu_asset_schedule"][LUNCH][-1]["day"], "week_mon")
        self.assertEqual(len(calls), 3)
        self.assertEqual(sum("/api/menus?" in u for u in calls), 1)
        published = _page_fields(Namespace(lang="en"), SimpleNamespace(
            row=row, info=data, path="fixture.html", gallery_status="ok"))
        self.assertEqual(published["menu_asset_schedule"], data["menu_asset_schedule"])
        partner = completed({"provider": "google_maps"}, [{**data, "proven": True}])
        self.assertEqual(partner["menu_asset_sources"][NYE]["schedule_groups"], data["menu_asset_schedule"][NYE])
        self.assertNotIn("current_checked_at", partner["menu_asset_sources"][NYE])
        self.assertEqual(partner["menu_asset_sources"][LUNCH]["current_checked_at"], data["menu_current_checked_at"])

    def test_inline_unmatched_preview_never_supplies_other_branch_schedule(self):
        catalog, calls = self.inline_reader(mismatch=True)
        data = _selected_menu_detail(self.inline_row(), SelectedProvider(catalog), "en")
        self.assertEqual(data["menu_photos"], [LUNCH, DINNER])
        self.assertNotIn(NYE, data["menu_asset_schedule"])
        self.assertEqual(data["menu_status"], "partial")
        self.assertTrue(data["menu_assets_partial"])
        self.assertEqual(len(calls), 3)

    def test_inline_user_menu_prepare_sends_distinct_schedule_provenance_to_muse(self):
        catalog, calls = self.inline_reader()
        data = {LUNCH: image("white"), DINNER: image("red"), NYE: image("blue")}

        def fetch(url, **kwargs):
            return {"status": 200, "data": data[url], "etag": None, "last_modified": None, "exact_url": True}

        with TemporaryDirectory() as root, patch("tabetai.cli.registry.resolve", return_value=SelectedProvider(catalog)), patch(
            "tabetai.providers.transport.plain.fetch_menu_asset_response", side_effect=fetch
        ):
            summary = Path(root) / "summary.json"
            summary.write_text(json.dumps({"restaurants": [self.inline_row()]}))
            output = io.StringIO()
            with redirect_stdout(output):
                main(["menu-prepare", "--summary", str(summary), "--index", "1", "--lang", "en"])
            result = json.loads(output.getvalue())
            self.assertEqual(result["status"], "review_required")
            self.assertEqual(len(result["assets"]), 3)
            source = result["source_attribution"]
            self.assertEqual(source[NYE]["schedule_groups"][0]["day"], "2026-12-31")
            self.assertEqual(source[NYE]["schedule_groups"][0]["end"], "21:00:00")
            self.assertEqual(source[LUNCH]["schedule_groups"][-1]["day"], "week_mon")
            self.assertTrue(source[LUNCH]["current_checked_at"].endswith("Z"))
            self.assertNotIn("current_checked_at", source[NYE])
            self.assertEqual(len(calls), 3)

    def test_opentable_fixture_starting_price_is_not_an_exact_menu_plan(self):
        html = (Path(__file__).parent / "fixtures/opentable/profile.html").read_text()
        data = opentable.parse_menus(html)
        minimum = data["menu"][0]
        self.assertEqual(minimum["name"], "Omakase")
        self.assertEqual(minimum["price_original"], "12000.00")
        self.assertEqual(minimum["price_qualifier_original"], "から")
        self.assertEqual(minimum["price_min"], 12000)
        self.assertIsNone(minimum["price_jpy"])
        self.assertEqual(minimum["price_text"], "12000.00 JPY から")
        self.assertIsNone(_pick_menu_fallback({"menu": [minimum]}, "dinner", 12000))
        self.assertEqual(data["menu"][1]["price_jpy"], 15000)
        row = full_menu_items({"menu": [minimum]})[0]
        self.assertEqual(row["price_min"], 12000)
        self.assertEqual(row["price_qualifier_original"], "から")
        args = Namespace(lang="en", market="JP", date=None, time=None, budget=None, people=None)
        rendered = _unified_plan_menu(None, {"menu": [minimum]}, args, [], "", {"provider": "opentable"}, {})
        self.assertIn(_price_words(minimum, args, source_menu=True), rendered)
        self.assertTrue(any(v in rendered for v in ("から", "+", "≥", "from", "starting")))
        self.assertNotIn(">¥12,000</b>", rendered)

    def test_opentable_us_from_variant_excluded_from_exact_price_range(self):
        _, rows = opentable._flatten_menu_item(
            {"title": "Tasting", "variationGroups": [{"items": [{"title": "from", "price": "25.50"}]}]},
            book="Dinner", currency="USD", section="Mains")
        self.assertEqual(rows[0]["price_min"], 25.5)
        self.assertEqual(rows[0]["price_qualifier_original"], "from")
        self.assertEqual(rows[0]["price_text"], "from 25.50 USD")
        self.assertIsNone(menu_price_range({"menu": rows * 4}))

    def test_opentable_book_metadata_reaches_native_cli_once_not_as_item_description(self):
        html = (Path(__file__).parent / "fixtures/opentable/profile.html").read_text()
        url = "https://www.opentable.jp/restaurant/profile/53258"
        catalog = opentable.OpenTableCatalog()
        session = Mock()
        session.fetch_text.return_value = (200, html)
        row = {"rank": 1, "provider": "opentable", "url": url, "name": "Sample Sushi",
               "place": {"id": "53258"}, "market": "JP", "menu_status": "partial"}
        data = opentable.parse_menus(html)
        published = _page_fields(Namespace(lang="en"), SimpleNamespace(
            row=row, info=data, path="fixture.html", gallery_status="ok"))
        self.assertEqual(published["menu_book_metadata"][0]["description"], "Evening menu")
        self.assertEqual(published["menu_items"][0]["menu_book_order"], 1)
        self.assertEqual(published["menu_items"][0]["menu_updated"], "2026-12-01T00:00:00Z")
        self.assertNotIn("Evening menu", json.dumps(published["menu_items"]))
        self.assertNotIn("menu_checked_at", published)
        with TemporaryDirectory() as root, patch("tabetai.cli.registry.resolve", return_value=SelectedProvider(catalog)), patch.object(
            opentable.browser_http, "get_session", return_value=session
        ), patch.object(catalog, "photo_gallery", return_value={"photos": [], "total_count": 0}) as gallery:
            summary = Path(root) / "summary.json"
            summary.write_text(json.dumps({"restaurants": [row]}))
            output = io.StringIO()
            with redirect_stdout(output):
                main(["menu-prepare", "--summary", str(summary), "--index", "1", "--lang", "en"])
            result = json.loads(output.getvalue())
            book_sources = [value for value in result["source_attribution"].values() if "menu_books" in value]
            self.assertEqual(len(book_sources), 1)
            books = book_sources[0]["menu_books"]
            self.assertEqual([book["title"] for book in books], ["Dinner", "Lunch"])
            self.assertEqual(books[0]["scope"], "menu_book")
            self.assertEqual(books[0]["description"], "Evening menu")
            self.assertEqual(books[0]["updated"], "2026-12-01T00:00:00Z")
            self.assertFalse(result["complete"])
            stored = json.loads((Path(result["run"]) / "result.json").read_text())
            self.assertNotIn("Evening menu", json.dumps(stored["items"]))
            gallery.assert_called_once()
