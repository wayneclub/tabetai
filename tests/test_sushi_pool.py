from threading import Event
from unittest import TestCase

from tabetai.application.integration.combined import OtherSources
from tabetai.application.recommendation.candidates import _short_food_list
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.google_maps import GoogleMapsCatalog


class SushiPoolTest(TestCase):
    def test_count_only_first_five_and_respect_small_limit(self):
        self.assertFalse(_short_food_list([1] * 4 + [0], bool, 5))
        self.assertTrue(_short_food_list([1] * 3 + [0, 0, 1], bool, 5))
        self.assertFalse(_short_food_list([1, 1], bool, 2))

    def test_local_first_then_english_with_same_center(self):
        calls = []

        def find(word, near=None, **kw):
            calls.append(word)
            if not near:
                return [dict(lat=1, lng=2)]
            if word != "sushi":
                return []
            return [dict(place_id="a", name="A", kinds=["Sushi restaurant"], lat=1, lng=2,
                         url="https://example.org/a", rating=4, reviews=30, address="", telephone=None)]

        query = SearchQuery(market="TH", area="City", genre="sushi")
        sources = OtherSources({"google_maps": GoogleMapsCatalog(find=find)}, query)
        sources.arrived(1)
        sources.freeze()
        self.assertTrue(sources.expand_food())
        self.assertFalse(sources.expand_food())
        self.assertEqual(calls[1], "ซูชิ")
        self.assertEqual(calls.count("sushi"), 1)
        self.assertEqual([r["name"] for r in sources.new_places([])], ["A"])

    def test_shared_pool_hydrates_center_without_repeating_first_search(self):
        calls = []

        def find(word, near=None, **kw):
            calls.append(word)
            return [] if near else [dict(lat=1, lng=2)]

        query = SearchQuery(market="TW", area="City", keyword="sushi")
        sources = OtherSources({"google_maps": GoogleMapsCatalog(find=find)}, query,
                               shared=lambda name: ([], "g", 10**11))
        sources.arrived(1)
        sources.freeze()
        self.assertFalse(sources.expand_food())
        self.assertEqual(calls, ["City", "sushi"])

    def test_late_result_cannot_change_pool(self):
        release = Event()

        class Slow:
            def expand_food(self, query, deadline):
                release.wait(1)
                return [dict(name="A", url="a", area_genre="Sushi")]

        sources = OtherSources({}, SearchQuery(), primary="google_maps", primary_catalog=Slow())
        sources.freeze()
        self.assertFalse(sources.expand_food(.01))
        release.set()
        self.assertFalse(sources.new_places([]))
