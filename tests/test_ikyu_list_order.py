"""Ikyu's default order changes between requests, so 20 of a thousand places would be a random draw."""

from unittest import TestCase

from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.ikyu import IkyuCatalog


class IkyuListOrderTest(TestCase):
    def order(self, **query):
        asked = []
        catalog = IkyuCatalog(restaurants_fn=lambda params, **_: asked.append(params) or {})
        catalog.listing(SearchQuery(area="銀座", limit=20, **query))
        return asked[0]["sortOrder"]

    def test_the_best_reviewed_places_come_first(self):
        self.assertEqual(self.order(), "REVIEW")

    def test_an_asked_order_is_kept(self):
        self.assertEqual(self.order(sort="distance"), "DISTANCE")
