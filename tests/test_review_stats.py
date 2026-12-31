"""Anonymous review cache contracts for listing and detail paths."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
import os

from tabetai.application.recommendation import review_stats as stats
from tabetai.domain.platforms import PLATFORMS
from tabetai.domain.market_directory import MARKET_DIRECTORY
from tabetai.providers.markets import route


class ReviewStats(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, TABETAI_CACHE_DIR=tmp.name, TABETAI_NO_CACHE="0")
        env.start()
        self.addCleanup(env.stop)
        self.row = dict(provider="yelp", id="secret-place-id", name="secret-venue")
        self.info = dict(review_integrity={"yelp": dict(
            records=12, long_texts=10, largest_group=3, week=8, prior_28=2,
            author="secret", text="secret", signals=["burst", "repeated_text", "secret"])})

    def test_scope_anonymity_and_expiry(self):
        with patch.object(stats.time, "time", return_value=100):
            stats.remember("US", self.row, self.info)
            rows = [self.row, dict(self.row, id=2), dict(self.row, provider="other"),
                    dict(self.row, rating_source="other"), dict(self.row, market="GB")]
            stats.attach("US", rows)
            self.assertEqual([bool(r.get("_review_stats")) for r in rows], [True, False, False, False, False])
            self.assertEqual(self.row["_review_stats"]["signals"], ["burst", "repeated_text"])
            stats.attach("GB", [self.row])
            self.assertNotIn("_review_stats", self.row)
        path = stats._path("US", self.row)
        self.assertNotIn("secret", path.name + path.read_text())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with patch.object(stats.time, "time", return_value=100+stats.DAY):
            stats.attach("US", [self.row])
            self.assertEqual(self.row["_review_stats"]["signals"], ["repeated_text"])
            self.assertNotIn("week", self.row["_review_stats"])
        with patch.object(stats.time, "time", return_value=100+stats.TTL):
            stats.attach("US", [self.row])
            self.assertNotIn("_review_stats", self.row)

    def test_market_provider_matrix(self):
        pairs = {(m, p) for m in MARKET_DIRECTORY for t in ("discover", "partners", "seats", "name")
                 for p in route(m, t).direct}
        pairs.update(("US", p) for p in PLATFORMS)
        paths = {stats._path(m, dict(provider=p, id="123")) for m,p in pairs}
        self.assertNotIn(None, paths)
        self.assertEqual(len(paths), len(pairs))
        for p in PLATFORMS:
            stats.remember("US", dict(provider=p, id="123"), {"review_integrity": {p: {"records": 12}}})
            row = dict(provider=p, provider_id=p+":123")
            stats.attach("US", [row])
            self.assertEqual(row["_review_stats"]["records"], 12)

    def test_disabled_failed_and_malformed(self):
        path = stats._path("US", self.row)
        with patch.dict(os.environ, TABETAI_NO_CACHE="1"):
            stats.remember("US", self.row, self.info)
        stats.remember("US", self.row, dict(self.info, _enrich_failed=True))
        self.assertFalse(path.exists())
        path.parent.mkdir(parents=True, exist_ok=True)
        for value in ("{", "[]", json.dumps({"at": "no"})):
            path.write_text(value)
            stats.attach("US", [self.row])
            self.assertNotIn("_review_stats", self.row)
        with patch.object(stats, "save", side_effect=OSError):
            stats.remember("US", self.row, self.info)

    def test_rating_votes_not_text_count(self):
        page = dict(review_counts_by_rating=[0,0,0,0,120], reviews=600)
        stats.remember("US", self.row, page)
        stats.attach("US", [self.row])
        self.assertNotIn("_review_stats", self.row)
        stats.remember("US", self.row, dict(page, rating_vote_count=120))
        stats.attach("US", [self.row])
        self.assertEqual(self.row["_review_stats"]["signals"], ["concentrated"])

    def test_wrong_branch_and_cross_feed_are_ignored(self):
        for fields in ({"id":"other"}, {"provider":"other"}, {"market":"TW"}, {"rating_source":"other"},
                       {"_detail_deferred": True}, {"review_integrity": ["bad"]}):
            stats.remember("US", self.row, {**self.info, **fields})
        stats.attach("US", [self.row])
        self.assertNotIn("_review_stats", self.row)

    def test_cutoff_and_no_refresh_from_an_old_google_observation(self):
        with patch.object(stats.time, "time", return_value=10*stats.DAY):
            stats.remember("US", self.row, self.info, collected=8*stats.DAY)
            stats.attach("US", [self.row], before=7*stats.DAY)
            self.assertNotIn("_review_stats", self.row)
            stats.attach("US", [self.row])
            self.assertEqual(self.row["_review_stats"]["signals"], ["repeated_text"])
            with patch.dict(os.environ, TABETAI_NO_CACHE="1"):
                stats.attach("US", [self.row])
                self.assertNotIn("_review_stats", self.row)
        with patch.object(stats.time, "time", return_value=16*stats.DAY):
            stats.remember("US", self.row, self.info, collected=8*stats.DAY)
            stats.attach("US", [self.row])
            self.assertNotIn("_review_stats", self.row)

    def test_native_review_fields(self):
        from tabetai.providers.adapters.yelp import _normalize_business
        author = dict(encid="one", reviewCount=3)
        reviews = [dict(encid=str(i), author=author, text=dict(full="An original long restaurant review with enough text."))
                   for i in range(4)]
        row = _normalize_business(dict(encid="123", name="Sample"), review_data=dict(reviews=reviews))
        self.assertEqual(row["review_integrity"]["yelp"]["known_history"], 1)
        self.assertEqual(row["review_integrity"]["yelp"]["largest_group"], 1)
        self.assertEqual(row["review_integrity"]["yelp"]["signals"], [])
