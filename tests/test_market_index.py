"""Destination-specific routing checks."""
from unittest import TestCase

from tabetai.providers import registry
from tabetai.providers.markets import route


class Markets(TestCase):
    def test_host_roles_are_scoped(self):
        for task in ("name", "discover", "compare"):
            self.assertNotIn("opentable", route("JP", task).direct + route("JP", task).host)
            self.assertEqual(route("US", task, preview=True).host, ("opentable",))
            self.assertFalse(route("US", task, preview=True).direct)
        self.assertEqual(route("JP", "after_pick").host, ("opentable",))
        for market in ("US", "ZZ"):
            with self.assertRaises(ValueError):
                registry.beside("tabelog", market=market)
            with self.assertRaises(ValueError):
                registry.booking_sources(market=market)
