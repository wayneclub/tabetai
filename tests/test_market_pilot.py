"""Market regressions from the direct CLI pilot. Synthetic observations only."""
from unittest import TestCase
from tabetai.providers.adapters.inline import _normalize_venue
from tabetai.domain.signals.policies import _house_rules


class MarketPilotTest(TestCase):
    def test_inline_weekday_list_is_card_text(self):
        row = _normalize_venue({"name":"Demo","weekdayDescriptions":["Monday: 10–12","Tuesday: closed"]})
        self.assertEqual(row["hours"], "Monday: 10–12\nTuesday: closed")
        self.assertEqual(_house_rules(row), [])

    def test_unknown_hours_are_not_invented(self):
        for hours in ([], [None, {}], {"unknown":True}):
            self.assertNotIn("hours", _normalize_venue({"name":"Demo","weekdayDescriptions":hours}))

    def test_coverage_counts_include_unrated_rows_without_exporting_identity(self):
        from tools.market_pilot import rating_summary
        from tabetai.domain.discovery_rank import reputation
        rows = [dict(provider="inline", rating_source="google_maps", name="Private", url="private",
                     source_rating=4.1, source_reviews=100),
                dict(provider="inline", rating_source="google_maps")]
        reputation(rows, "google_maps", {"google_maps": (4.2, 5)})
        result = rating_summary(rows, "google_maps")
        self.assertEqual(result["inline"], dict(
            origins={"google_maps": 2}, rows=2, rated=1, reviews_known=1, median_rating=4.1,
            median_reviews=100, scaled=1, below=1, above=0, pass_default=1))

    def test_inline_branch_is_counted_once_even_without_a_maps_hit(self):
        from tabetai.application.integration.combined import OtherSources
        from unittest.mock import patch
        sources = OtherSources({}, None)
        rows = [dict(provider="inline", google_place_id=pid, area_genre="TW", url=str(index))
                for index, pid in enumerate(("same", "same", None, None))]
        with patch.object(sources, "_listed", return_value=rows):
            self.assertEqual([x["url"] for x in sources.new_places([])], ["0", "2", "3"])

    def test_origin_comparison_preserves_real_scores_and_excludes_other_feeds(self):
        from tools.market_pilot import origin_effect
        from tabetai.domain.discovery_rank import reputation
        from copy import deepcopy
        rows = [dict(provider="google_maps", rating=4.8, reviews=100),
                dict(provider="inline", rating_source="google_maps", source_rating=4.2, source_reviews=100),
                dict(provider="tripadvisor", source_rating=4.5, source_reviews=100)]
        scales = {"google_maps": (4.2, 5), "inline": (4.2, 5)}
        reputation(rows, "google_maps", scales)
        before = deepcopy(rows)
        changes = origin_effect(rows, "google_maps", scales)
        self.assertEqual(rows, before)
        self.assertEqual(set(changes), {"inline", "google_maps"})
        self.assertGreater(changes["google_maps"]["mean_delta"], 0)
        self.assertLess(changes["inline"]["mean_delta"], 0)
