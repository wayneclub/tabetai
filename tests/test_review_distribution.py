"""Distribution evidence must stay on its own rating source and scale."""
from unittest import TestCase

from tabetai.domain.platforms import DEFAULT, MAP_SOURCE
from tabetai.domain.review_distribution import counts, distribution, evidence
from tabetai.providers.adapters.tabelog import rating_bands


class ReviewDistribution(TestCase):
    def test_invalid_partial_or_unrepresentative_counts(self):
        for raw in ([], [0]*5, [-1,0,0,0,100], [0,0,False,0,100], {"five": 100}, [0]*4):
            self.assertIsNone(counts(raw, 5))
        for raw, total in (([0,0,0,0,8], 8), ([0,0,0,0,100], 500), ([0,0,0,10,90], 100)):
            self.assertNotIn("signal", distribution(DEFAULT, raw, total))
        self.assertIsNone(distribution("thefork", [20,0,0,0,20]))

    def test_real_response_shapes(self):
        bins = [40,37,94,565,3772]
        for suffix in ("RatingCount", ""):
            raw = dict(zip([w+suffix for w in ("one","two","three","four","five")], bins))
            self.assertEqual(distribution(DEFAULT, raw, 4508)["counts"], bins)
        self.assertNotIn("signal", distribution("yelp", [211,209,415,1131,5621], 7587))
        self.assertTrue(distribution("ifoodie", [2,1,0,8,14], 57)["different_total"])

    def test_source_and_sample_separation(self):
        row = {"provider": DEFAULT, "rating": 3.4, "reviews": 100}
        info = {"reviews_recent": [{"rating": 5}] * 100,
                "google": {"rating": 4.8, "reviews": 100, "histogram": [0,0,0,4,96]}}
        google, sample = evidence(row, info)
        self.assertEqual((google["source"],google["signal"]), (MAP_SOURCE,"concentrated"))
        self.assertNotIn("signal", sample)
        self.assertEqual(sample["basis"], "sample")
        self.assertEqual(len(evidence(dict(row, rating_source=MAP_SOURCE), info)), 1)

    def test_tabelog_half_point_bins_require_all_labels(self):
        page = '<div class="ratings-contents__graph"><ul>'
        for i, n in zip(range(50, 5, -5), (145,209,392,426,108,12,9,1,4)):
            label = "5.0" if i == 50 else f"{i/10:.1f} - {(i+4)/10:.1f}"
            page += (f'<li class="ratings-contents__item"><b class="ratings-contents__item-score">{label}</b>'
                     f'<strong class="ratings-contents__item-num-strong">{n}</strong></li>')
        bins = rating_bands(page+"</ul>")
        self.assertEqual(bins, [4,1,9,12,108,426,392,209,145])
        self.assertEqual(distribution(DEFAULT, bins, bands=True)["high"], 746)
        self.assertIsNone(rating_bands(page.replace("5.0","4.9")))

    def test_gap_keeps_independent_feeds_and_matching_scales(self):
        from tabetai.domain.review_distribution import rating_gap
        row = dict(provider=DEFAULT, rating=3.6, reviews=300)
        google = dict(google=dict(rating=4.6, reviews=80))
        self.assertEqual(rating_gap(row, google)["difference"], 1)
        self.assertIsNone(rating_gap(dict(row, rating_source=MAP_SOURCE), google))
        self.assertIsNone(rating_gap(dict(row, reviews=5), google))
        self.assertIsNone(rating_gap(dict(row, provider="thefork", rating=8.8), google))

    def test_identical_means_can_have_different_shapes(self):
        narrow = distribution(DEFAULT, [0,0,200,0,0])
        split = distribution(DEFAULT, [100,0,0,0,100])
        self.assertGreater(narrow["same_bucket"], split["same_bucket"])
        self.assertEqual(split["signal"], "split")
        self.assertNotIn("signal", narrow)


class OpenTableDistribution(TestCase):
    def test_vote_population_is_separate_from_text_reviews(self):
        from unittest.mock import patch
        from tabetai.providers.adapters import opentable
        raw = dict(one=0, two=0, three=0, four=0, five=150, __typename="OverallRatingsDistribution")
        ratings = dict(count=150, overallRatingsDistribution=raw)
        reviews = dict(allTimeTextReviewCount=900, ratings=ratings)
        state = dict(restaurantProfile=dict(restaurant=dict(statistics=dict(reviews=reviews))))
        with patch.object(opentable, "parse_initial_state", return_value=state):
            profile = opentable.parse_profile_html("<html></html>")
            self.assertEqual(profile["review_count"], 900)
            result = evidence(dict(provider="opentable", reviews=900), profile)[0]
            self.assertEqual(result["signal"], "concentrated")
            self.assertEqual(result["n"], 150)
            ratings["count"] = 149
            self.assertNotIn("review_counts_by_rating", opentable.parse_profile_html("<html></html>"))
            ratings["count"] = 150
            del raw["one"]
            self.assertNotIn("review_counts_by_rating", opentable.parse_profile_html("<html></html>"))
