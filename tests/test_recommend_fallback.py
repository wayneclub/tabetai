"""A mixed recommend keeps going when the main catalog is limited."""
from pathlib import Path
import io
import json
import os
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai import cli
from tabetai.application.search.regional import _scope
from tabetai.application.recommendation.retry import RecommendFailed, recommend_with_retry
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import kakao as kakao_adapter
from tabetai.providers.adapters import naver as naver_adapter
from tabetai.providers.adapters import tripadvisor as trip_adapter
from tabetai.providers import registry
from tabetai.providers.transport.cooldown import Cooldown, failure
from tabetai.providers.transport.errors import status_error

HERE = {"lat": 37.5445, "lng": 127.0559}
os.environ["TABETAI_GOOGLE"] = "0"


def _kakao_rows():
    return [
        {
            "id": str(1000 + i),
            "name": name,
            "url": f"https://place.map.kakao.com/{1000 + i}",
            "provider": "kakao",
            "market": "KR",
            "rating": 4.5,
            "reviews": 200,
            "source_rating": 4.5,
            "source_reviews": 200,
            "geo": HERE,
            "area_genre": "성수동 / 라멘",
            "genre_listed": True,
            "photo_url": None,
            "available_times": [],
        }
        for i, name in enumerate(("Kakao A", "Kakao B", "Kakao C", "Kakao D", "Kakao E"), 1)
    ]


def _kakao_page(url):
    ident = str(url).rstrip("/").split("/")[-1]
    page = f"https://place.map.kakao.com/{ident}"
    return {
        "name": f"Kakao {ident}",
        "url": page,
        "rating": 4.5,
        "reviews": 200,
        "geo": HERE,
        "photos": [],
        "reviews_recent": [{"text": "맛있다", "rating": 5, "excerpt": "맛있다"}],
        "menu": [],
        "hours": "11:00-21:00",
        "address": "Seongsu",
    }


class KoreaRecommendFallbackTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = tmp.name
        env = patch.dict(os.environ, {"TABETAI_CACHE_DIR": self.cache, "TABETAI_GOOGLE": "0"})
        env.start()
        self.addCleanup(env.stop)
        # The fallback fixture supplies its own results, not public learned evidence.
        overlay = patch("tabetai.providers.learned_menu.read", return_value={})
        overlay.start()
        self.addCleanup(overlay.stop)

    def command(self, *argv):
        out = io.StringIO()
        with patch.object(sys, "argv", ["tabetai", *argv]), patch("sys.stdout", out):
            try:
                cli.main()
            except SystemExit:
                pass
        return json.loads(out.getvalue())

    def recommend(self, *extra):
        cards = Path(self.cache) / "cards"
        cards.mkdir(exist_ok=True)
        return self.command(
            "recommend", "--area", "Seongsu", "--genre", "ramen", "--locale", "en",
            "--limit", "3", "--out-dir", str(cards), *extra
        )

    def kakao_answers(self):
        def rows(*_args, **_kwargs):
            return _kakao_rows()

        def page(target, *_args, **_kwargs):
            url = target.get("url") or target.get("id") if isinstance(target, dict) else target
            return _kakao_page(url)

        return (
            patch.object(kakao_adapter.KakaoCatalog, "search", side_effect=rows),
            patch.object(kakao_adapter.KakaoCatalog, "listing", side_effect=rows),
            patch.object(kakao_adapter.KakaoCatalog, "detail", side_effect=page),
            patch.object(kakao_adapter.KakaoCatalog, "enrich_shortlist", side_effect=page),
            patch.object(kakao_adapter.KakaoCatalog, "enrich", side_effect=page),
            patch.object(trip_adapter.TripadvisorCatalog, "search", return_value=[]),
            patch.object(trip_adapter.TripadvisorCatalog, "listing", return_value=[]),
            patch("tabetai.providers.adapters.catchtable.CatchtableCatalog.counterpart", return_value=None),
            patch("tabetai.providers.transport.images.fetch_image", side_effect=OSError("offline")),
        )

    def with_kakao(self, *extra_patches):
        patches = [*self.kakao_answers(), *extra_patches]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def names(self, result):
        return [row["name"] for row in result.get("restaurants") or []]

    def test_kakao_answers_when_naver_search_is_limited(self):
        def limited(*_args, **_kwargs):
            raise status_error("https://api.place.naver.com/graphql", 429, "Naver Place HTTP 429", None)

        self.with_kakao(patch.object(naver_adapter.NaverCatalog, "search", side_effect=limited))
        result = self.recommend()
        self.assertGreaterEqual(len(self.names(result)), 1, result)
        self.assertTrue(all(name.startswith("Kakao") for name in self.names(result)), result)
        self.assertEqual(result.get("sources", {}).get("naver"), "limited")
        self.assertGreater(Cooldown("naver").remaining(), 0)
        self.assertEqual(Cooldown("kakao").remaining(), 0)

    def test_the_next_recommend_still_uses_kakao_while_naver_is_paused(self):
        Cooldown("naver").start()
        self.with_kakao(patch.object(
            naver_adapter.NaverCatalog, "search",
            side_effect=AssertionError("paused Naver must not be asked"),
        ))
        result = self.recommend()
        self.assertGreaterEqual(len(self.names(result)), 1, result)
        self.assertTrue(all(name.startswith("Kakao") for name in self.names(result)), result)
        self.assertEqual(Cooldown("kakao").remaining(), 0)

    def test_a_named_naver_recommend_still_stops_on_the_pause(self):
        Cooldown("naver").start()
        result = self.recommend("--provider", "naver")
        self.assertEqual((result.get("status"), result.get("provider")), (429, "naver"))


class PausedMainListTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"TABETAI_CACHE_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def test_a_paused_platform_still_says_which_area_it_covers(self):
        """The host's flow asks for the area first. An error there stopped the other sources too."""
        for name, area in (("naver", "부산"), ("tabelog", "新宿"), ("openrice", "香港")):
            catalog = registry.resolve(name).catalog()
            Cooldown(name).start()
            self.assertTrue(_scope(catalog, area), name)
            if name != "tabelog":  # its own transport holds the pause
                with self.assertRaises(OSError):
                    catalog.search(SearchQuery(area=area))

    def test_the_failure_names_the_platform_that_paused(self):
        def run():
            error = status_error("", 429, "Waiting after a recent request limit", None)
            error.payload = {"error": str(error), "provider": "naver"}
            raise error
        with self.assertRaises(RecommendFailed) as caught:
            recommend_with_retry(run)
        told = failure(caught.exception)["next_step"]
        self.assertIn("Naver", told)
        self.assertNotIn("Tabelog", told)
