"""Public restaurant links, mixed discovery and deferred card details."""
from concurrent.futures import Future
from dataclasses import replace
import inspect
import json
import os
from pathlib import Path
import time
from unittest import TestCase
from unittest.mock import MagicMock, patch

from tabetai.application.recommendation.preparation import _Reads
from tabetai.domain.market_places import PLACES
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry, shared_pool
from tabetai.providers.adapters.grab_dineout import _format_hours
from tabetai.providers.clients import hungry_hub
from tabetai.providers.markets import route
from tabetai.providers.profiles import PROFILES


class DirectoryContracts(TestCase):
    def test_every_public_catalog_has_a_pool_route_and_branch_reader(self):
        for profile in PROFILES:
            if not profile.hosts or "detail" not in profile.commands:
                continue
            with self.subTest(provider=profile.name):
                self.assertIn(profile.name, shared_pool._PROVIDERS)
                catalog = registry.resolve(profile.name).module.create_catalog()
                self.assertTrue(callable(catalog.restaurant_id))
                markets = [m for m in shared_pool._PUBLIC if profile.name in route(m, "discover").direct]
                self.assertTrue(markets or profile.directory_markets or
                                any(profile.name in route(m, "partners").direct for m in shared_pool._PUBLIC),
                                "Register a public market or directory route for this provider")

    def test_southeast_asian_routes_and_card_methods(self):
        for name, markets in (("grab_dineout", "SG TH MY VN ID PH"), ("chope", "SG TH ID"),
                              ("eatigo", "SG TH"), ("hungry_hub", "SG TH MY VN")):
            catalog = registry.resolve(name).module.create_catalog()
            inspect.signature(catalog.enrich).bind({}, "en", include_gallery=False, menu_mode="quick")
            inspect.signature(catalog.gallery).bind({}, "en", categories=(1,))
            inspect.signature(catalog.menus).bind({}, "en", {})
            for market in markets.split():
                with self.subTest(provider=name, market=market):
                    self.assertIn(name, route(market, "discover").direct)
                    self.assertIn(name, route(market, "name").direct)
                    area = PLACES[market][shared_pool._PUBLIC[market][0]][0]
                    self.assertTrue(catalog.supports_area(market, area))

    def test_production_directory_only_supplements_and_rejects_cross_market_links(self):
        seeds = json.loads((Path(__file__).parents[1] / "infra/pool/sources.json").read_text())
        links = [(s["provider"], s["url"]) for s in seeds if s["scope"].startswith("SG/singapore/")]
        self.assertTrue({"eatigo", "hungry_hub"} <= {p for p, _ in links})
        links += [("chope", "https://www.chope.co/singapore-restaurants/restaurant/demo"),
                  ("grab_dineout", "https://dineout.grab.com/sg/en/restaurants/demo--4-SAMPLESHOP01")]
        query = SearchQuery(area="新加坡", market="SG")
        path = "/v2/pool/SG/singapore/all/tw"
        self.enterContext(patch.dict(os.environ, TABETAI_POOL_ORIGIN=shared_pool.ORIGIN, TABETAI_NO_CACHE="0"))
        http = self.enterContext(patch.object(shared_pool, "urlopen"))
        thread = self.enterContext(patch.object(shared_pool, "Thread"))
        thread.side_effect = lambda target, daemon: MagicMock(start=target)
        response = http.return_value.__enter__.return_value
        response.status = 200
        response.geturl.return_value = shared_pool.ORIGIN + path
        for name, link in links:
            with self.subTest(name=name, link=link):
                catalog = registry.resolve(name).module.create_catalog()
                row = dict(listing="test", name="Demo", url=link, address="", cuisine="Indian",
                           rating=None, reviews=None, photo_url=None)
                rows = [row, dict(row, url=link+"?private=1"), dict(row, reviews=12)]
                if name in ("chope", "grab_dineout"):
                    rows.append(dict(row, url=link.replace("/sg/", "/ph/").replace("singapore-", "jakarta-").replace("demo", "other")))
                source = dict(provider=name, mode="supplement", generation=1, until=int(time.time())+60, rows=rows)
                response.read.return_value = json.dumps(dict(schema=1, path=path, sources=[source])).encode()
                read = shared_pool.start(query, {name: catalog})
                self.assertIsNone(read(name))
                self.assertEqual([x["url"] for x in read.supplements()[name][0]], [link])
                self.assertIsNone(shared_pool.start(replace(query, keyword="private"), {name: catalog}))

    def test_hungry_hub_rejects_default_city_on_later_pages(self):
        catalog = registry.resolve("hungry_hub").module.create_catalog()
        def branch(city, country):
            return dict(id=str(city), attributes=dict(city_id=city, country_code=country, name="Example"))
        with patch.object(hungry_hub, "search_restaurants", return_value={
                "restaurants": [branch(1, "th"), branch(2, "vn"), branch(89, "vn")]}):
            rows = catalog.search(SearchQuery(area="胡志明市", market="VN"))
        self.assertEqual([r["id"] for r in rows], ["89"])
        self.assertIsNone(hungry_hub.resolve_city("VN", "Hanoi"))
        self.assertIsNone(hungry_hub.resolve_city("MY", "Penang"))

    def test_card_retains_partial_page_when_menu_is_late(self):
        reads = _Reads(None, None, None)
        reads.details["shop"] = Future()
        reads.partial["shop"] = dict(address="City Hall", reviews=12, menu_status="unavailable")
        row, info = reads._with_detail(({"url": "shop"}, {"_detail_deferred": True}))
        self.assertEqual((row["reviews"], info["address"], info["menu_status"]), (12, "City Hall", "unavailable"))
        self.assertEqual(_format_hours({"day_hours": [dict(day="Monday", open_time="10:00", close_time="21:30")]}),
                         "Mon 10:00-21:30")
