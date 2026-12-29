"""Only a current, approved, complete public list can replace a network read."""
from dataclasses import replace
import json
import os
import time
from unittest import TestCase
from unittest.mock import MagicMock, patch

from tabetai.application.integration.combined import OtherSources
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import shared_pool, registry

BASE = "https://fixture.throbbing-morning-8c2b.workers.dev"
PATH = "/v2/pool/US/nyc/all/tw"
ROW = dict(listing="demo", name="Example", address="", cuisine="Soup", rating=4.5, reviews=30,
           url="https://resy.com/cities/new-york-ny/venues/demo", photo_url=None)


LINK = dict(ROW, rating=None, reviews=None)


class PublicPool(TestCase):
    def setUp(self):
        self.query = SearchQuery(area="New York", market="US")
        self.catalog = registry.resolve("resy").module.create_catalog()
        self.catalog.listing = MagicMock(return_value=[])
        self.catalogs = {"resy": self.catalog}
        self.enterContext(patch.dict(os.environ, TABETAI_POOL_ORIGIN=BASE, TABETAI_NO_CACHE="0"))
        self.read = self.enterContext(patch.object(shared_pool, "urlopen"))
        self.response = self.read.return_value.__enter__.return_value
        self.response.status = 200
        self.response.geturl.return_value = BASE + PATH

    def test_sensitive_or_out_of_scope_queries_never_open_the_worker(self):
        for change in (dict(area="New York private"), dict(keyword="private"), dict(dish=("soup",)),
                       dict(people=3), dict(spend=12), dict(vacancy_date="2030-01-01"),
                       dict(genre="unlisted"), dict(market="GB"), dict(start_page=2)):
            self.assertIsNone(shared_pool.start(replace(self.query, **change), self.catalogs))
        for env in ({"TABETAI_NO_CACHE": "1"}, {"TABETAI_POOL_ORIGIN": ""},
                    {"TABETAI_POOL_ORIGIN": BASE + ".example.org"}):
            with patch.dict(os.environ, env):
                self.assertIsNone(shared_pool.start(self.query, self.catalogs))
        self.read.assert_not_called()

    def test_directory_only_is_not_a_live_slot(self):
        shared = MagicMock()
        shared.supplements.return_value = {"tablecheck": ([dict(LINK, provider="tablecheck",
            area_genre="Seoul / Soup")], 1, int(time.time())+60)}
        others = OtherSources({}, SearchQuery(market="KR", area="서울"), shared=shared, primary="naver")
        report = others.freeze()
        self.assertEqual(report["directory_only"]["tablecheck"]["added"], 1)
        self.assertEqual(report["eligible"], 1)
        self.assertEqual(report["current"], 0)
        self.assertEqual(len(others.new_places([])), 1)
        self.assertEqual(shared_pool._AREAS["KR"]["首爾"], "seoul")
        self.assertNotEqual(shared_pool._AREAS["TW"]["新北市"], shared_pool._AREAS["TW"]["臺北市"])

    def run_pool(self, rows, *, path=PATH, ttl=60, mode="full"):
        source = dict(provider="resy", mode=mode, rows=rows, generation=1, until=int(time.time())+ttl)
        self.response.read.return_value = json.dumps(dict(schema=1, path=path, sources=[source])).encode()
        lookup = shared_pool.start(self.query, self.catalogs)
        others = OtherSources(self.catalogs, self.query, shared=lookup)
        others.arrived(1)
        return others

    def test_production_genre_is_local_and_cannot_replace_live_discovery(self):
        self.query = replace(self.query, genre="sushi")
        self.response.geturl.return_value = shared_pool.ORIGIN + PATH
        cards = [dict(LINK, cuisine="Sushi"), dict(LINK, url=ROW["url"]+"-other", cuisine="Pizza")]
        with patch.dict(os.environ, TABETAI_POOL_ORIGIN=shared_pool.ORIGIN), patch.object(shared_pool, "Thread") as thread:
            thread.side_effect = lambda target, daemon: MagicMock(start=target)
            others = self.run_pool(cards, mode="supplement")
            self.assertEqual(self.read.call_args.args[0].full_url, shared_pool.ORIGIN + PATH)
            slot = others.freeze()["slots"]["resy"]
            self.assertEqual((slot["state"], slot["directory"]["added"]), ("empty", 1))
            self.assertEqual(others.new_places([])[0]["url"], ROW["url"])
            self.assertNotIn("directory", self.run_pool(cards, ttl=-1, mode="supplement").freeze()["slots"]["resy"])
            self.assertEqual(self.run_pool([ROW]).freeze()["slots"]["resy"]["state"], "empty")
            self.assertEqual(self.catalog.listing.call_count, 3)
            for change in (dict(genre="private"), dict(keyword="private"), dict(people=3), dict(dish=("fish",))):
                self.assertIsNone(shared_pool.start(replace(self.query, **change), self.catalogs))
            self.assertEqual(self.read.call_count, 3)

    def test_invalid_missing_or_expired_lists_fall_back_live(self):
        for rows in ([], [ROW, ROW], [dict(ROW, people=3)], [dict(ROW, rating=7)],
                     [dict(ROW, url="https://resy.com.example.org/cities/ny/venues/demo")]):
            self.assertEqual(self.run_pool(rows).freeze()["slots"]["resy"]["state"], "empty")
        self.run_pool([ROW], ttl=-1)
        self.run_pool([ROW], ttl=1)
        self.run_pool([ROW], path="/v2/pool/US/la/all/tw")
        self.read.side_effect = TimeoutError
        self.run_pool([ROW])
        self.assertEqual(self.catalog.listing.call_count, 9)

    def test_shared_is_not_a_live_seat_check(self):
        others = self.run_pool([ROW])
        slot = others.freeze()["slots"]["resy"]
        self.assertEqual((slot["state"], slot["generation"]), ("shared", 1))
        self.assertNotIn("available_times", others.new_places([])[0])
        self.assertEqual(self.read.call_args.args[0].full_url, BASE+PATH)
        self.catalog.listing.assert_not_called()

    def test_expired_during_ranking_is_removed(self):
        others = self.run_pool([ROW])
        with patch("time.time", return_value=time.time()+120):
            self.assertEqual(others.freeze()["nonempty"], 0)
            self.assertEqual(others.new_places([]), [])

    def test_supplement_keeps_live_discovery_and_separate_coverage(self):
        others = self.run_pool([LINK], mode="supplement")
        self.catalog.listing.assert_called_once()
        slot = others.freeze()["slots"]["resy"]
        self.assertEqual(slot["state"], "empty")
        self.assertEqual(slot["directory"]["added"], 1)
        self.assertEqual(others.new_places([])[0]["name"], "Example")
        self.assertEqual(others.new_places([ROW]), [])

    def test_wide_supplements_keep_the_twenty_first_branch(self):
        rows = [dict(LINK, url=LINK["url"]+str(i)) for i in range(21)]
        others = self.run_pool(rows, mode="supplement")
        self.assertEqual(others.freeze()["slots"]["resy"]["directory"]["added"], 21)
        self.assertEqual(self.read.call_args.args[0].get_header("X-directory-limit"), "80")
        self.assertNotIn("directory", self.run_pool(rows*4, mode="supplement").freeze()["slots"]["resy"])

    def test_stale_link_is_a_candidate_without_inventory(self):
        others = self.run_pool([dict(LINK, link_status="unconfirmed")], mode="supplement")
        others.freeze()
        row, = others.new_places([])
        self.assertEqual(row["link_status"], "unconfirmed")
        self.assertNotIn("available_times", row)

    def test_unrelated_bad_supplements_do_not_hide_good_links(self):
        cards = [None, {"url": "bad"}, dict(LINK, people=3), dict(LINK, url="https://bad.invalid/"),
                 dict(ROW, url=ROW["url"]+"-rated"), LINK, LINK]
        sources = self.run_pool(cards, mode="supplement")
        self.assertEqual(sources.freeze()["slots"]["resy"]["directory"]["total"], 1)
        with patch("tabetai.application.integration.combined.same_place") as match:
            rows = sources.new_places([dict(name="Example", url="other", geo={"lat": 0, "lng": 0})])
            match.assert_not_called()
        self.assertEqual([row["url"] for row in rows], [LINK["url"]])
        self.assertEqual(sources.new_places([], skip=[LINK["url"]]), [])
        self.assertNotIn("directory", self.run_pool([ROW], mode="supplement").freeze()["slots"]["resy"])

    def test_location_or_street_and_phone_still_deduplicate(self):
        sources = self.run_pool([LINK], mode="supplement")
        sources.freeze()
        for evidence in (dict(geo={"lat": 40.71, "lng": -74.0}),
                         dict(address="東京都中央区銀座1-2-3", telephone="03-1234-5678")):
            sources._choice_rows[0].update(evidence)
            other = dict(sources._choice_rows[0], url="other", provider="other")
            self.assertEqual(sources.new_places([other]), [])
            sources._choice_rows[0].pop("geo", None)
