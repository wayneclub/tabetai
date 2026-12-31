"""Which platforms serve which country."""
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tabetai.providers import registry
from tabetai.providers.markets import route


class Markets(TestCase):
    def setUp(self):
        # Routing fixtures must not inherit a live provider's temporary pause.
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict("os.environ", TABETAI_PAUSE_DIR=folder))

    def test_japan_keeps_its_platforms(self):
        for task in ("name", "discover", "compare"):
            self.assertEqual(route("JP", task).direct, ("tabelog", "tablecheck", "ikyu", "hotpepper", "omakase")
                             + (("opentable", "tripadvisor") if task == "discover" else ()))
            self.assertEqual(route("JP", task).host, ())
        self.assertEqual(route("JP", "after_pick").host, ("opentable",))

    def test_google_finds_places_everywhere_else_and_opentable_joins_after_a_pick_in_the_us(self):
        self.assertEqual(route("US", "discover").direct, ("google_maps", "opentable", "resy", "tripadvisor", "yelp"))
        self.assertEqual(route("TW", "discover").direct, ("google_maps", "inline", "ifoodie", "tripadvisor", "opentable"))
        self.assertEqual(set(registry.beside("google_maps", market="TW")[0]), {"inline", "ifoodie", "tripadvisor", "opentable"})
        self.assertEqual(route("BR", "discover").direct, ("google_maps", "opentable"))
        self.assertEqual(route("AU", "discover").direct, ("google_maps", "tripadvisor", "yelp", "opentable"))
        for market in ("GB", "FR"):
            self.assertEqual(route(market, "discover").direct, ("google_maps", "tripadvisor", "thefork", "yelp", "opentable"))
        self.assertEqual(route("SG", "discover").direct, ("google_maps", "tripadvisor", "eatigo", "hungry_hub", "chope", "grab_dineout", "opentable"))
        self.assertEqual(route("KR", "discover").direct, ("naver", "kakao", "tripadvisor"))
        self.assertEqual(route("TH", "discover").direct, ("wongnai", "google_maps", "tripadvisor", "eatigo", "hungry_hub", "chope", "grab_dineout", "opentable"))
        self.assertEqual(route("HK", "discover").direct, ("openrice", "google_maps", "tripadvisor", "eatigo", "opentable"))
        self.assertEqual(route("TH", "name").direct, ("wongnai", "google_maps", "eatigo", "hungry_hub", "chope", "grab_dineout"))
        self.assertEqual(route("ID", "discover").direct, ("google_maps", "chope", "grab_dineout", "tripadvisor", "opentable"))
        self.assertEqual(route("ID", "name").direct, ("google_maps", "chope", "grab_dineout"))
        for market, more in (("MY", ("eatigo",)), ("VN", ())):
            self.assertEqual(route(market, "discover").direct, ("google_maps", "grab_dineout", "hungry_hub", *more, "tripadvisor", "opentable"))
            self.assertEqual(route(market, "name").direct, ("google_maps", "grab_dineout", "hungry_hub", *more))
        for market in ("PH",):
            self.assertEqual(route(market, "discover").direct, ("google_maps", "grab_dineout", "eatigo", "tripadvisor", "opentable"))
            self.assertEqual(route(market, "name").direct, ("google_maps", "grab_dineout", "eatigo"))
        self.assertEqual(route("HK", "name").direct, ("openrice", "google_maps", "eatigo"))
        for market, seats in (("US", ("resy", "opentable")), ("TW", ("inline", "opentable")), ("KR", ("catchtable", "naver")), ("BR", ("opentable",))):
            self.assertEqual(route(market, "seats").direct, seats)
            self.assertEqual(route(market, "compare").direct, (*seats, "sevenrooms"))
        self.assertEqual(route("CN", "compare").direct, ())
        self.assertEqual(route("US", "after_pick").host, ("opentable",))
        self.assertEqual(route("KR", "after_pick").host, ())
        self.assertEqual(route("US", "name").direct, ("google_maps", "opentable", "yelp"))
        self.assertEqual(route("KR", "name").direct, ("naver", "kakao"))
        with self.assertRaises(ValueError):
            route("US", "unknown")

    def test_the_us_and_taiwan_have_partners_that_complete_a_card(self):
        self.assertEqual(route("US", "partners").direct, ("opentable", "yelp", "resy"))
        self.assertEqual(set(registry.partners("TW")), {"inline", "opentable"})
        self.assertEqual(set(registry.partners("KR")), {"catchtable"})
        self.assertEqual(registry.partners("JP"), {})

    def test_a_japanese_platform_is_never_asked_abroad(self):
        catalogs, states = registry.beside("google_maps", market="US")
        self.assertEqual(set(catalogs), {"opentable", "resy", "tripadvisor", "yelp"})
        self.assertFalse({"tabelog", "tablecheck", "ikyu", "hotpepper", "omakase"} & states.keys())
        self.assertEqual(set(registry.booking_sources(market="US")), {"resy", "opentable", "sevenrooms"})

    def test_unverified_district_does_not_widen_to_a_city(self):
        catalogs, states = registry.beside("google_maps", market="US", area="Paris, TX")
        for name in ("resy", "tripadvisor"):
            self.assertNotIn(name, catalogs)
            self.assertEqual(states[name], "unsupported_city")
        self.assertIn("yelp", catalogs)
        self.assertIn("resy", registry.beside("google_maps", market="US", area="紐約")[0])

    def test_a_name_in_the_us_is_asked_on_opentable_too_and_in_japan_it_is_not(self):
        self.assertEqual(set(registry.beside("google_maps", market="US", task="name")[0]), {"opentable", "yelp"})
        self.assertNotIn("opentable", registry.beside("tabelog", market="JP", task="name")[0])
        self.assertEqual(set(registry.beside("naver", market="KR")[0]), {"kakao", "tripadvisor"})
        self.assertEqual(set(registry.beside("naver", market="KR", task="name")[0]), {"kakao"})
        self.assertEqual(set(registry.beside("wongnai", market="TH")[0]), {"tripadvisor", "opentable", "google_maps", "eatigo", "hungry_hub", "chope", "grab_dineout"})
        self.assertEqual(set(registry.beside("openrice", market="HK")[0]), {"tripadvisor", "opentable", "google_maps", "eatigo"})
        self.assertEqual(set(registry.beside("wongnai", market="TH", task="name")[0]), {"google_maps", "eatigo", "hungry_hub", "chope", "grab_dineout"})
        self.assertEqual(set(registry.beside("openrice", market="HK", task="name")[0]), {"google_maps", "eatigo"})
