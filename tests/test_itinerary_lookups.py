"""Names an itinerary uses, resolved without any request."""
import unittest
from unittest import mock

from tabetai.commands.itinerary import Lookups


class LookupTests(unittest.TestCase):
    def setUp(self):
        with mock.patch("tabetai.commands.itinerary.registry.beside", return_value=({}, {})):
            self.lookups = Lookups()
        self.addCleanup(self.lookups.close)

    def test_travel_spellings_of_a_station(self):
        self.assertEqual(self.lookups.position("京都駅"), self.lookups.position("京都車站"))
        self.assertTrue(self.lookups.searchable("京都車站"))

    def test_airports_have_a_position(self):
        # Without one, a meal across the city could follow a landing.
        missing = [name for name in ("羽田空港", "成田空港", "関西空港", "新千歳空港", "福岡空港", "那覇空港",
                                "關西機場", "成田機場", "名古屋機場", "Narita Airport", "Kansai International Airport", "하네다공항") if not self.lookups.position(name)]
        self.assertEqual([], missing)

    def test_unknown_and_shared_names(self):
        self.assertIsNone(self.lookups.position("架空の丘"))
        self.assertFalse(self.lookups.searchable("架空の丘"))
        self.assertTrue(self.lookups.choices("京橋"))
        self.assertFalse(self.lookups.searchable("京橋"))

    def test_a_calendar_of_days_is_not_an_empty_list_of_times(self):
        from tabetai.providers.adapters.hotpepper import HotPepperCatalog
        self.lookups.catalogs["hotpepper"] = HotPepperCatalog()
        with self.assertRaises(ValueError):
            self.lookups.slots({"provider": "hotpepper", "url": "https://www.hotpepper.jp/strJ000000001/"}, "2030-03-04", 2)

    def test_cuisines_and_specialties(self):
        self.assertEqual("tofu", self.lookups.cuisine("湯豆腐", None)[0])
        self.assertIsNone(self.lookups.cuisine("謎の料理", None))
        self.assertTrue(self.lookups.regional("嵐山", "tofu"))
        self.assertFalse(self.lookups.regional("祇園", "tofu"))
