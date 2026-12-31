"""Offline tests for the signed-out Naver Place GraphQL provider."""

from __future__ import annotations

import json
import os
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from tabetai.localization.i18n import in_traditional_script
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.clients import naver
from tabetai.providers.adapters import naver as adapter
from tabetai.providers.transport import host_turn
from tabetai.providers.transport.cooldown import Cooldown, cache_dir

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "naver"
SAMPLE_ID = "1000000001"
SAMPLE_URL = f"https://m.place.naver.com/restaurant/{SAMPLE_ID}/home"


def _load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _fake_opener(capture=None):
    routes = {
        "getRestaurants": _load("list.json"),
        "getDetail": _load("detail.json"),
        "getVisitorReviews": _load("reviews.json"),
        "getVisitorReviewPhotosInVisitorReviewTab": _load("photos.json"),
    }

    def opener(request, timeout):
        if capture is not None:
            capture.append((request, timeout))
        payload = json.loads(request.data.decode("utf-8"))
        blocks = []
        for item in payload:
            fixture = routes[item["operationName"]]
            blocks.extend(fixture if isinstance(fixture, list) else [fixture])
        return json.dumps(blocks, ensure_ascii=False).encode("utf-8")

    return opener


class NaverHelpersTest(unittest.TestCase):
    def test_restaurant_ids_from_urls(self):
        self.assertEqual(naver.restaurant_id(SAMPLE_URL), SAMPLE_ID)
        self.assertEqual(naver.restaurant_id(SAMPLE_ID), SAMPLE_ID)
        self.assertEqual(
            naver.restaurant_id(f"https://pcmap.place.naver.com/restaurant/{SAMPLE_ID}/home"),
            SAMPLE_ID,
        )
        self.assertIsNone(naver.restaurant_id("https://example.com/restaurant/" + SAMPLE_ID))
        self.assertEqual(
            naver.restaurant_id(f"https://map.naver.com/p/entry/place/{SAMPLE_ID}"),
            SAMPLE_ID,
        )
        self.assertIsNone(naver.restaurant_id("https://map.naver.com/p/search/성수동"))
        self.assertIsNone(naver.restaurant_id("12345"))
        self.assertEqual(naver.restaurant_url(SAMPLE_ID), SAMPLE_URL)
        self.assertEqual(registry.resolve(url=f"https://map.naver.com/p/entry/place/{SAMPLE_ID}").name, "naver")
        self.assertIsNone(registry.owner("https://map.naver.com/p/search/성수동"))

    def test_search_aliases_prefer_korean_place_words(self):
        self.assertEqual(naver.place_query("Seoul"), "서울")
        self.assertEqual(naver.place_query("聖水洞"), "성수동")
        self.assertEqual(naver.place_query("弘大"), "홍대")
        self.assertEqual(naver.cuisine_query("ramen"), "라멘")
        self.assertEqual(naver.cuisine_query("라면"), "라면")
        self.assertEqual(naver.cuisine_query("壽司"), "초밥")
        self.assertEqual(naver.search_text("Seongsu", "ramen"), "성수동 라멘")
        self.assertEqual(naver.search_text("성수동"), "성수동 맛집")
        self.assertEqual(naver.place_query("서울숲"), "서울숲")
        self.assertEqual(naver.place_query("Seoul Forest"), "서울숲")
        self.assertEqual(naver.place_query("성수동 연무장길"), "성수동 연무장길")
        self.assertEqual(naver.place_query("Seongsu Yeonmujang"), "성수동 Yeonmujang")
        self.assertEqual(naver.cuisine_query("spicy ramen"), "spicy 라멘")
        self.assertIsNone(naver.photo_url("https://evil.example/x.jpg"))
        self.assertEqual(
            naver.photo_url("http://ldb-phinf.pstatic.net/sample/ramen.jpg"),
            "https://ldb-phinf.pstatic.net/sample/ramen.jpg",
        )
        self.assertEqual(naver.accept_language("tw"), "zh-TW,zh;q=0.9")
        self.assertEqual(naver.accept_language("en"), "en-US,en;q=0.9")
        self.assertEqual(naver.parse_count("1,740"), 1740)
        self.assertEqual(naver.parse_rating("4.93"), 4.93)

    def test_graphql_posts_json_without_cookies(self):
        calls = []
        data = naver.gql(
            "getRestaurants",
            naver.LIST_QUERY,
            {"input": {"query": "성수동 맛집"}},
            locale="en",
            opener=_fake_opener(calls),
        )
        self.assertEqual(data["restaurants"]["businesses"]["items"][0]["name"], "Sample Ramen")
        request, timeout = calls[0]
        self.assertEqual(request.full_url, "https://api.place.naver.com/graphql")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(request.get_header("Accept-language"), "en-US,en;q=0.9")
        self.assertIsNone(request.get_header("Cookie"))
        self.assertEqual(timeout, 20.0)


class NaverCatalogTest(unittest.TestCase):
    def test_local_name_and_road_address_share_one_request(self):
        catalog = adapter.NaverCatalog()
        base = {"name": "식당", "roadAddress": "서울 1-2 3층", "address": "Lot"}
        with patch.object(naver, "gql_many", return_value=[{"business": {"base": base}}]) as query, \
             patch.object(catalog, "detail", return_value={"name": "Shop", "address": "Seoul 1-2 3F"}):
            info = catalog.enrich_shortlist({"url": SAMPLE_URL})
        query.assert_called_once()
        self.assertIn("roadAddress", query.call_args.args[0][0][1])
        self.assertEqual((info["name_ko"], info["address"], info["address_display"]),
                         ("식당", "서울 1-2 3층", "Seoul 1-2 3F"))

    def test_search_uses_visitor_rating_and_count(self):
        rows = adapter.NaverCatalog(opener=_fake_opener()).search(
            SearchQuery(area="Seongsu", genre="ramen", locale="en", min_rating=4.0)
        )
        self.assertEqual(rows[0]["name"], "Sample Ramen")
        self.assertEqual(rows[0]["rating"], 4.8)
        self.assertEqual(rows[0]["reviews"], 88)
        self.assertEqual(rows[0]["provider"], "naver")
        self.assertEqual(rows[0]["telephone"], "02-0000-0001")
        self.assertEqual(len(rows), 1)

    def test_detail_reads_reviews_and_gallery_collects_photos(self):
        catalog = adapter.NaverCatalog(opener=_fake_opener())
        info = catalog.detail(SAMPLE_URL, "en")
        self.assertEqual(info["rating"], 4.8)
        self.assertEqual(info["telephone"], "02-0000-0001")
        self.assertEqual(info["reviews_recent"][0]["excerpt"], "The broth was clear and the noodles were firm.")
        self.assertEqual(info["reviews_recent"][0]["author"], "Sample Guest")
        self.assertNotIn("cursor", info["reviews_recent"][0])
        self.assertTrue(info.get("hours") is None or isinstance(info.get("hours"), str))
        gallery = catalog.gallery({"url": SAMPLE_URL}, "en")
        self.assertGreaterEqual(gallery["count"], 2)
        self.assertTrue(all(url.startswith("https://") for url in gallery["photos"]))

    def test_menu_id_only_uses_exact_branch_and_marks_provider_scope(self):
        catalog=adapter.NaverCatalog(opener=_fake_opener())
        parsed=catalog.menus({"id":"1000000001"},"en")
        self.assertEqual(parsed["menu_scope"],"provider_menu")
        self.assertEqual(parsed["menu"][0]["price_text"],"₩12,000")
        self.assertEqual(parsed["menu"][0]["currency"],"KRW")
        self.assertEqual(parsed["menu"][0]["desc"],"Clear soy broth.")
        self.assertEqual(parsed["menu"][0]["source"],"official_menu")
        self.assertNotIn("menu_photos",parsed)

    def test_a_card_uses_the_smaller_copy_of_a_photo(self):
        self.assertEqual(naver.card_photo("https://ldb-phinf.pstatic.net/a/b.jpg"),
                         "https://search.pstatic.net/common/?type=w560_sharpen&src=https%3A%2F%2Fldb-phinf.pstatic.net%2Fa%2Fb.jpg")
        self.assertEqual(naver.card_photo("https://other.example/a.jpg"), "https://other.example/a.jpg")

    def test_a_candidate_brings_its_photos_reviews_and_menu(self):
        catalog, seen = adapter.NaverCatalog(opener=_fake_opener()), []
        info = catalog.enrich_shortlist({"url": SAMPLE_URL}, "en", on_photos=seen.extend)
        self.assertTrue(info["reviews_recent"] and info["hero_photo_urls"])
        self.assertEqual(seen, info["hero_photo_urls"])
        self.assertEqual(info["hero_photo_url"], seen[0])
        self.assertIn("menu", catalog.menus({"url": SAMPLE_URL}, "en", info))

    def test_simplified_text_is_shown_in_traditional_characters(self):
        shown = in_traditional_script({
            "name": "海洋生鱼片爱弘大店", "address": "首尔特别市 松坡区 西面里 1", "url": "https://x.example/鱼",
            "dishes": [{"name": "平壤冷面"}, {"name": "石锅拌饭"}], "note": "国産の魚", "rating": 4.5, "body": "맛있어요"})
        self.assertEqual(shown, {
            "name": "海洋生魚片愛弘大店", "address": "首爾特別市 松坡區 西面里 1", "url": "https://x.example/鱼",
            "dishes": [{"name": "平壤冷麵"}, {"name": "石鍋拌飯"}], "note": "国産の魚", "rating": 4.5, "body": "맛있어요"})

    def test_registry_resolves_naver_urls(self):
        provider = registry.resolve(name="naver")
        self.assertEqual(provider.name, "naver")
        self.assertEqual(registry.resolve(url=SAMPLE_URL).name, "naver")
        self.assertTrue(provider.supports("search"))
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("gallery"))
        self.assertTrue(provider.supports("booking-check"))
        self.assertTrue(provider.supports("recommend"))
        self.assertIn("naver", registry.names("search"))
        self.assertIn("naver", registry.names("recommend"))

    def test_detail_asks_for_the_page_and_reviews_together(self):
        calls = []
        info = adapter.NaverCatalog(opener=_fake_opener(calls)).detail(SAMPLE_URL, "en")
        self.assertEqual(len(calls), 1)
        payload = json.loads(calls[0][0].data.decode("utf-8"))
        self.assertEqual([item["operationName"] for item in payload], ["getDetail", "getVisitorReviews"])
        self.assertEqual(info["reviews_recent"][0]["excerpt"], "The broth was clear and the noodles were firm.")

    def test_search_asks_for_planned_pages_together(self):
        calls = []
        adapter.NaverCatalog(opener=_fake_opener(calls)).search(
            SearchQuery(area="Seongsu", genre="ramen", locale="en", pages=3, limit=60)
        )
        self.assertEqual(len(calls), 1)
        payload = json.loads(calls[0][0].data.decode("utf-8"))
        self.assertEqual([item["operationName"] for item in payload], ["getRestaurants"] * 3)
        self.assertEqual([item["variables"]["input"]["start"] for item in payload], [1, 21, 41])


class NaverTransportTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = tmp.name
        env = patch.dict(os.environ, {"TABETAI_CACHE_DIR": self.cache, "TABETAI_PAUSE_DIR": self.cache, "TABETAI_NO_CACHE": ""})
        env.start()
        self.addCleanup(env.stop)
        warm = patch("tabetai.providers.transport.web.keepalive.warm_host")
        warm.start()
        self.addCleanup(warm.stop)

    def test_home_override_keeps_the_account_pause_directory(self):
        with patch.dict(os.environ, {"HOME": self.cache, "TABETAI_CACHE_DIR": ""}):
            os.environ.pop("TABETAI_CACHE_DIR", None)
            self.assertNotEqual(cache_dir(), os.path.join(self.cache, ".cache", "tabetai", "http"))
            self.assertTrue(cache_dir().endswith(os.path.join(".cache", "tabetai", "http")))

    def test_a_paused_naver_does_not_send_another_graphql_call(self):
        Cooldown("naver").start()
        with patch("urllib.request.urlopen", side_effect=AssertionError("paused Naver must not be asked")):
            with self.assertRaises(HTTPError) as raised:
                naver.gql("getRestaurants", naver.LIST_QUERY, {"input": {"query": "서울 맛집"}})
        self.assertEqual(raised.exception.code, 429)

    def test_a_cached_list_does_not_ask_naver_again(self):
        body = json.dumps(_load("list.json"), ensure_ascii=False).encode("utf-8")

        class Response:
            def read(self, _limit):
                return body
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        with patch("urllib.request.urlopen", return_value=Response()) as opened:
            first = naver.list_restaurants("성수동 라멘", locale="en")
            second = naver.list_restaurants("성수동 라멘", locale="en")
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(first["items"][0]["name"], second["items"][0]["name"])

    def test_answers_are_kept_as_long_as_their_shortest_lived_part(self):
        self.assertEqual(naver._cache_ttl(["getRestaurants"] * 3), 3600)
        self.assertEqual(naver._cache_ttl(["getDetail", "getVisitorReviews"]), 900)
        self.assertEqual(naver._cache_ttl(["getVisitorReviews"]), 12 * 3600)

    def _read_pages(self, idents, answer):
        """Read these places at the same time. Returns the results by id and the ids in each request."""
        sent, found = [], {}

        class Response:
            def __init__(self, body): self.body = body
            def read(self, _limit): return self.body
            def __enter__(self): return self
            def __exit__(self, *_args): return False

        def opened(request, timeout=None):
            operations = json.loads(request.data)
            ids = [o["variables"]["id"] for o in operations if o["operationName"] == "getDetail"]
            sent.append(ids)
            return Response(json.dumps(answer(ids, operations)).encode("utf-8"))

        def ask(ident):
            try:
                found[ident] = naver.place_page(ident)
            except (OSError, ValueError) as error:
                found[ident] = error

        with patch("urllib.request.urlopen", side_effect=opened):
            workers = [threading.Thread(target=ask, args=(ident,)) for ident in idents]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
        return found, sent

    @staticmethod
    def _pages(operations):
        return [{"data": {"business": {"base": {"id": o["variables"]["id"]}}}} if o["operationName"] == "getDetail"
                else {"data": {"visitorReviews": {"total": 1, "items": [{"id": o["variables"]["input"]["businessId"]}]}}}
                for o in operations]

    def test_places_read_at_the_same_time_share_one_request(self):
        idents = [f"100000000{n}" for n in range(5)]
        with patch.object(naver, "_GATHER_S", 0.3):
            found, sent = self._read_pages(idents, lambda ids, operations: self._pages(operations))
        self.assertEqual([sorted(ids) for ids in sent], [idents])
        for ident in idents:
            business, reviews, _ = found[ident]
            self.assertEqual((business["base"]["id"], reviews["items"][0]["id"]), (ident, ident))
        with patch("urllib.request.urlopen", side_effect=AssertionError("each place is kept on its own")):
            self.assertEqual(naver.place_page(idents[3])[0]["base"]["id"], idents[3])

    def test_one_unreadable_place_does_not_cost_the_others(self):
        def answer(ids, operations):
            return {"errors": ["bad"]} if len(ids) > 1 else self._pages(operations)

        idents = ["1000000001", "1000000002"]
        with patch.object(naver, "_GATHER_S", 0.3):
            found, _ = self._read_pages(idents, answer)
        self.assertEqual([found[ident][0]["base"]["id"] for ident in idents], idents)

    def test_a_limit_on_a_shared_request_stops_every_reader(self):
        def answer(ids, operations):
            raise HTTPError(naver.GQL_URL, 429, "limited", None, None)

        with patch.object(naver, "_GATHER_S", 0.3):
            found, sent = self._read_pages(["1000000001", "1000000002", "1000000003"], answer)
        self.assertEqual(len(sent), 1)
        self.assertEqual({error.code for error in found.values()}, {429})
        self.assertFalse(Cooldown("naver").repeated)

    def test_two_callers_keep_the_machine_gap(self):
        body = json.dumps(_load("list.json"), ensure_ascii=False).encode("utf-8")
        starts = []

        class Response:
            def read(self, _limit):
                return body
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        def ask():
            with patch.dict(os.environ, {"TABETAI_NO_CACHE": "1"}):
                naver.list_restaurants("성수동 라멘", locale="en")

        def opened(_request, timeout=None):
            starts.append(time.monotonic())
            return Response()

        with patch("urllib.request.urlopen", side_effect=opened):
            workers = [threading.Thread(target=ask) for _ in range(2)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
        self.assertEqual(len(starts), 2)
        self.assertGreaterEqual(max(starts) - min(starts), host_turn.rule_for("api.place.naver.com").interval * 0.8)
