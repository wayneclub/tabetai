"""Selected Ikyu native a-la-carte menus need no reservation-plan query."""
from contextlib import nullcontext
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tabetai.application.menu_muse_cache import MenuMuseCache
from tabetai.application.menu_muse_workflow import prepare
from tabetai.cli import _selected_menu_detail
from tabetai.domain.values import full_menu_items
from tabetai.providers.adapters import ikyu
from tabetai.providers.transport.errors import status_error

from test_ikyu import FIXTURES, PLANS_GQL

URL = "https://restaurant.ikyu.com/123456/"
# Sanitized route-shaped fixture with a priced, described native a-la-carte
# row. The separately queried reservation plans are not dish inventory.
NATIVE = json.dumps([
    {"_1": 2}, "routes/$restaurantId", {"_3": 4}, "data", {"_5": 6}, "restaurant",
    {"_7": 8, "_9": 10}, "name", "Fixture Menu Bistro", "menus", {"_11": 12},
    "aLaCarte", {"_13": 14}, "sections", [15], {"_16": 17, "_18": 19},
    "title", "Main", "items", [20, 21], {"_7": 22, "_23": 24, "_25": 26},
    {"_7": 22, "_23": 24, "_25": 26}, "Wagyu Steak", "price", 4900, "description", "200g",
])


class Provider:
    def __init__(self, catalog):
        self._catalog = catalog

    def limits(self):
        return nullcontext()

    def catalog(self):
        return self._catalog


class IkyuSelectedMenuFastPathTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.row = {"rank": 1, "provider": "ikyu", "market": "JP", "url": URL,
                    "name": "Fixture Menu Bistro", "place": {"id": "123456"},
                    "menu_status": "partial"}

    def catalog(self, route=NATIVE, *, refuse=False):
        plans = deepcopy(PLANS_GQL)
        plans["data"]["restaurant"]["restaurantId"] = "123456"

        def route_read(vid):
            self.calls.append("route")
            if refuse:
                raise status_error(URL, 403, "fixture refusal")
            return route

        def page_read(url, locale):
            self.calls.append("html")
            return (FIXTURES / "restaurant_detail.html").read_text(encoding="utf-8")

        def graphql(query, variables, restaurant_id=None):
            self.calls.append("plans")
            self.assertIn("ReservableItemsSearchPlans", query)
            return plans

        return ikyu.IkyuCatalog(fetch_fn=page_read, graphql_fn=graphql, route_data_fn=route_read)

    def test_native_selected_menu_has_same_source_and_no_plan_request(self):
        catalog = self.catalog()
        ordinary = catalog.detail(URL, "en")
        self.assertEqual(self.calls, ["route", "plans"])
        self.assertTrue(ordinary["courses"])
        self.assertTrue(ordinary["seat_only_plans"])
        self.calls.clear()
        selected = _selected_menu_detail(self.row, Provider(catalog), "en")
        self.assertEqual(self.calls, ["route"])
        self.assertEqual(full_menu_items(selected), full_menu_items(ordinary))
        for key in ("id", "provider", "url", "name", "menu", "menu_url", "menu_status", "menu_scope",
                    "menu_links", "menu_files", "menu_photos", "official_menu_url"):
            self.assertEqual(selected.get(key), ordinary.get(key), key)
        self.assertEqual(selected["menu_status"], "loaded")
        self.assertEqual(selected["menu_scope"], "listed_items")
        self.assertNotIn("courses", selected)

    def test_public_workflow_retains_exact_rows_and_honest_partial(self):
        # Compare the actual selected workflow against the previous full
        # detail+plans path, not merely the adapter's direct return.
        class PreviousPath:
            def __init__(self, catalog):
                self.original = catalog

            def detail(self, *args):
                return self.original.detail(*args)

            def selected_menu(self, *args):
                return self.original.selected_menu(*args)

        def replay(adapter):
            with TemporaryDirectory() as folder:
                root = Path(folder)
                summary = root / "summary.json"
                summary.write_text(json.dumps({"restaurants": [self.row]}), encoding="utf-8")
                result = prepare(summary, 1, "en", fetch=lambda *_: self.fail("unexpected image"),
                                 read_detail=lambda row: _selected_menu_detail(row, Provider(adapter), "en"),
                                 cache=MenuMuseCache(root / "cache", enabled=False))
                stored = json.loads((Path(result["run"]) / "result.json").read_text(encoding="utf-8"))
                return {key: value for key, value in result.items() if key != "run"}, stored

        baseline = replay(PreviousPath(self.catalog()))
        self.assertEqual(self.calls, ["route", "plans"])
        self.calls.clear()
        candidate = replay(self.catalog())
        self.assertEqual(self.calls, ["route"])
        self.assertEqual(candidate, baseline)
        response, stored = candidate
        self.assertFalse(response["complete"])  # listed rows are not proof of all dishes
        self.assertEqual(response["source_links"], [URL])
        self.assertEqual(stored["items"][0]["name_original"], "Wagyu Steak")
        self.assertEqual(stored["items"][0]["price_text"], "4,900円")

    def test_absent_native_menu_keeps_plans_only_fallback(self):
        cat = self.catalog(route="")
        selected = _selected_menu_detail(self.row, Provider(cat), "en")
        self.assertEqual(self.calls, ["route", "html", "plans"])
        self.assertEqual(selected["menu_status"], "unavailable")
        self.assertEqual(selected["menu_scope"], "courses_only")
        self.assertTrue(selected["courses"])
        self.assertTrue(selected["seat_only_plans"])
        self.assertFalse(full_menu_items(selected))

    def test_refused_route_does_not_trigger_plan_or_html_and_identity_is_checked(self):
        with self.assertRaises(OSError):
            _selected_menu_detail(self.row, Provider(self.catalog(refuse=True)), "en")
        self.assertEqual(self.calls, ["route"])
        self.calls.clear()
        result = _selected_menu_detail({**self.row, "place": {"id": "987654"}}, Provider(self.catalog()), "en")
        self.assertEqual(result, {})
        self.assertEqual(self.calls, ["route"])


if __name__ == "__main__":
    unittest.main()
