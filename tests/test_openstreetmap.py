"""Offline tests for the names that OpenStreetMap knows."""
from contextlib import contextmanager
import io
import json
import unittest
from unittest.mock import patch

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.clients import openstreetmap
from tabetai.providers.transport import host_turn, web

ITEM = {"osm_type": "node", "osm_id": 11, "name": "Sample Bistro", "type": "restaurant", "lat": "41.9", "lon": "12.5",
        "display_name": "Sample Bistro, 5, Via Sample, Roma, Italia", "extratags": {"phone": "+39 06 0000 0000"}}


class OpenStreetMapTest(unittest.TestCase):
    def test_only_places_to_eat_come_back_with_their_credit(self):
        asked = []

        @contextmanager
        def urlopen(request, timeout, provider=None):
            asked.append(request.full_url)
            yield io.BytesIO(json.dumps([ITEM, {**ITEM, "type": "museum"}, {**ITEM, "name": ""}]).encode())
        query = SearchQuery(area="Rome", keyword="Sample Bistro", market="IT", limit=5)
        with patch.object(web, "urlopen", urlopen), patch.object(web, "_PAGES", {}):
            rows = [openstreetmap.OpenStreetMap().by_name(query) for _ in range(2)][1]
        self.assertEqual(len(asked), 1)  # the second answer is the kept one
        self.assertIn("countrycodes=it", asked[0])
        self.assertEqual([(row["name"], row["address"], row["telephone"], row["geo"], row["credit"]) for row in rows],
                         [("Sample Bistro", "5, Via Sample, Roma, Italia", "+39 06 0000 0000", {"lat": 41.9, "lng": 12.5}, "© OpenStreetMap contributors")])

    def test_it_is_asked_once_a_second_at_most_and_never_in_japan(self):
        rule = host_turn.rule_for("nominatim.openstreetmap.org")
        self.assertEqual((rule.interval, rule.alone), (1.0, True))
        self.assertEqual(registry.witnesses("JP", "tabelog")(), {})
        self.assertIn("openstreetmap", registry.witnesses("IT", "google_maps")())
