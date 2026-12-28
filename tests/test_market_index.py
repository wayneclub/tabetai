"""Which platforms serve which country."""
from unittest import TestCase

from tabetai.providers import registry
from tabetai.providers.markets import route


class Markets(TestCase):
    def test_japan_keeps_its_platforms(self):
        for task in ("name", "discover", "compare"):
            self.assertEqual(route("JP", task).direct, ("tabelog", "tablecheck", "ikyu", "hotpepper", "omakase"))
            self.assertEqual(route("JP", task).host, ())
        self.assertEqual(route("JP", "after_pick").host, ("opentable",))

    def test_google_finds_places_everywhere_else_and_opentable_joins_after_a_pick_in_the_us(self):
        self.assertEqual(route("US", "discover").direct, ("google_maps", "opentable"))
        self.assertEqual(route("TW", "discover").direct, ("google_maps", "inline"))
        self.assertEqual(set(registry.beside("google_maps", market="TW")[0]), {"inline"})
        for market in ("KR", "BR"):
            self.assertEqual(route(market, "discover").direct, ("google_maps",))
        for market in ("US", "TW", "KR", "BR"):
            self.assertEqual(route(market, "compare").direct, ())
        self.assertEqual(route("US", "after_pick").host, ("opentable",))
        self.assertEqual(route("KR", "after_pick").host, ())
        self.assertEqual(route("US", "name").direct, ("google_maps", "opentable"))
        self.assertEqual(route("KR", "name").direct, ("google_maps",))
        with self.assertRaises(ValueError):
            route("US", "unknown")

    def test_the_us_and_taiwan_have_partners_that_complete_a_card(self):
        self.assertEqual(route("US", "partners").direct, ("opentable", "yelp", "resy"))
        self.assertEqual(set(registry.partners("TW")), {"inline"})
        for market in ("JP", "KR"):
            self.assertEqual(registry.partners(market), {})

    def test_a_japanese_platform_is_never_asked_abroad(self):
        catalogs, states = registry.beside("google_maps", market="US")
        self.assertEqual(set(catalogs), {"opentable"})
        self.assertFalse({"tabelog", "tablecheck", "ikyu", "hotpepper", "omakase"} & states.keys())
        self.assertEqual(registry.booking_sources(market="US"), {})

    def test_a_name_in_the_us_is_asked_on_opentable_too_and_in_japan_it_is_not(self):
        self.assertEqual(set(registry.beside("google_maps", market="US", task="name")[0]), {"opentable"})
        self.assertNotIn("opentable", registry.beside("tabelog", market="JP", task="name")[0])
