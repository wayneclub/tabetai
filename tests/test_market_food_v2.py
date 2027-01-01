"""Public vocabulary, cross-market preferences and private-data boundaries."""
import json
import re
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from food_fixtures import wish
from tabetai.application.food import world
from tabetai.application.food.memory import Preferences
from tabetai.commands.arguments import parse_args
from tabetai.commands.food import execute
from tabetai.domain.market_food import BUNDLED, PACK_PATH, Vocabulary
from tabetai.domain.taste import cuisines_in
from tabetai.providers import food_release, food_trend_feed
from tabetai.storage.food_knowledge import decode, validate_search_pack


def run(*args):
    with patch.object(food_trend_feed, "read", return_value=None):
        return execute(parse_args(["food", *args]))


class VocabularyTest(unittest.TestCase):
    def test_all_markets_and_references(self):
        data = decode(PACK_PATH.read_text())
        validate_search_pack(data)
        book = Vocabulary(data)
        self.assertLess(PACK_PATH.stat().st_size, food_release.LIMIT)
        self.assertTrue({"TW", "KR", "US", "JP", "TH", "FR", "SG", "HK"} <= book.markets.keys())
        for market, pack in book.markets.items():
            result = run("guide", "--market", market)
            self.assertEqual(result["status"], "ok", market)
            for key in pack["picks"]:
                self.assertEqual(book.identify(book.word(key, market), market), key)
        self.assertIn("grilled_meat", book.lineage["samgyeopsal"])

    def test_explicit_destination_and_language_are_independent(self):
        first = run("guide", "--area", "釜山", "--language", "zh-TW")["directions"][0]
        self.assertEqual((first["scope"], first["search"], first["name"]), ("city", "국밥", "湯飯"))
        self.assertEqual(run("guide", "--area", "Boston")["directions"][0]["id"], "clam_chowder")
        self.assertEqual(run("guide", "--area", "首爾", "--topic", "light")["directions"][0]["id"], "juk")
        self.assertEqual(run("guide", "--area", "Paris", "--topic", "no_such_tag")["directions"], [])
        with self.assertRaises(ValueError):
            run("guide", "--area", "台北", "--market", "KR")

    def test_legacy_vocabulary_is_addressable_without_draft_claims(self):
        result = run("resolve", "--market", "TW", "--term", "火鍋", "--term", "日式火鍋")
        broad, specific = result["matches"]
        self.assertEqual((broad["entity"]["id"], specific["entity"]["id"]), ("hot_pot", "nabe"))
        self.assertIn("dish_family:hot_pot_chinese", broad["legacy_ids"])
        self.assertEqual(result["evidence"], "search_only")

    def test_names_only_candidates_expose_locale_labels_without_claims(self):
        result = run("resolve", "--market", "JP", "--language", "en", "--term", "柚子",
                     "--term", "抹茶", "--term", "not_a_dish")
        yuzu, matcha, unknown = result["matches"]
        self.assertIsNone(yuzu["entity"])
        self.assertEqual(yuzu["legacy_ids"], ["ingredient:yuzu"])
        self.assertEqual(yuzu["lexical_candidates"], [{"id": "ingredient:yuzu", "kind": "ingredient",
            "name": "Yuzu", "language": "en", "evidence": "names_only"}])
        self.assertEqual(matcha["lexical_candidates"][0]["name"], "Matcha")
        self.assertIsNone(matcha["entity"])
        self.assertFalse(unknown["lexical_candidates"])
        self.assertEqual(result["evidence"], "search_only")
        korean = run("resolve", "--market", "JP", "--language", "ko", "--term", "柚子")["matches"][0]
        self.assertEqual(korean["legacy_ids"], yuzu["legacy_ids"])
        self.assertEqual(korean["lexical_candidates"][0]["language"], "ko")
        self.assertNotEqual(korean["lexical_candidates"][0]["name"], "Yuzu")

    def test_unsafe_or_inconsistent_release_falls_back_atomically(self):
        for mutate in (
            lambda d: d.update(private="leak"),
            lambda d: d.update(revision=0),
            lambda d: d["entities"]["sushi"].update(parents=["sushi"]),
            lambda d: d["entities"]["sushi"].update(aliases=["ramen"]),
            lambda d: d["entities"]["sushi"]["labels"].update(fr=[]),
            lambda d: d["markets"]["TW"].update(picks=["missing"]),
            lambda d: d["markets"].pop("KR"),
        ):
            data = decode(PACK_PATH.read_text())
            data["revision"] += 1
            mutate(data)
            self.assertEqual(world.release(lambda _: json.dumps(data).encode()), (BUNDLED, "fallback"))
        for raw in (None, b"{", b'{"x":1,"x":2}', b"[]", b"\xff"):
            self.assertEqual(world.release(lambda _: raw), (BUNDLED, "fallback"))

    def test_only_a_public_revision_is_requested(self):
        with patch.object(food_release, "urlopen", side_effect=HTTPError(food_release.URL, 304, "", {}, None)) as send:
            result = run("guide", "--area", "Seoul", "--refresh", "--no-memory")
        self.assertEqual(result["source"], "current")
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, food_release.URL)
        self.assertIsNone(request.data)
        self.assertEqual(request.header_items(), [("User-agent", "Tabetai/2.0"), ("If-none-match", f'"food-v2-{BUNDLED.revision}"'),
                                                 ("Accept", "application/json")])

    def test_new_release_is_run_local(self):
        data = decode(PACK_PATH.read_text())
        data["revision"] += 1
        data["entities"]["juk"]["labels"]["vi"] = "Cháo"
        with patch.object(food_release, "read", return_value=json.dumps(data).encode()):
            result = run("guide", "--market", "KR", "--language", "vi", "--topic", "light", "--refresh")
        self.assertEqual(result["directions"][0]["name"], "Cháo")
        self.assertEqual(result["source"], "shared")
        self.assertNotIn("vi", BUNDLED.entities["juk"]["labels"])

    def test_user_history_and_preferences_stay_local(self):
        self.assertIn("samgyetang", cuisines_in("삼계탕"))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "preferences.json"
            store = Preferences(path)
            store.record(wish("food:grilled_meat", "avoid", hard=True, scope="persistent", expires_at=None),
                         consent=True)
            store.record({"type": "no_raw"})
            args = ["--preferences", str(path), "--personalize"]
            for flag in ("--feedback-file", "--profile-file", "--consent-file"):
                args += [flag, str(Path(directory) / flag)]
            for market in ("KR", "US"):
                result = run("guide", "--market", market, *args)
                self.assertTrue(result["requires_menu_check"])
                self.assertTrue(result["directions"])
                self.assertFalse(any("grilled" in x["tags"] for x in result["directions"]))
                self.assertNotIn("member:user", json.dumps(result))
            for extra in (["--no-memory"], ["--person", "other"]):
                result = run("guide", "--market", "KR", *args, *extra)
                self.assertEqual(result["directions"][0]["id"], "korean_bbq")
            with patch("tabetai.commands.food.food_memory.Preferences", side_effect=AssertionError):
                run("guide", "--market", "KR", *args, "--no-memory")


class RegionalFoodTest(unittest.TestCase):
    def test_regional_names_and_city_guides(self):
        for area, alias, expected in (("台中", "boba tea", "珍珠奶茶"),
                                      ("Nashville", "納許維爾辣炸雞", "Nashville hot chicken"),
                                      ("春川", "辣炒雞排", "닭갈비")):
            direction = run("guide", "--area", area, "--topic", alias)["directions"][0]
            self.assertEqual((direction["scope"], direction["search"]), ("city", expected))
        for market, topic in (("TW", "飲品"), ("US", "drinks"), ("KR", "음료")):
            choices = run("guide", "--market", market, "--topic", topic)["directions"]
            self.assertEqual(len(choices), 4)
            for choice in choices:
                self.assertIn("drink", choice["tags"])
                self.assertNotIn("alcohol", choice["tags"])
            self.assertTrue(run("guide", "--market", market, "--topic", "酒類")["directions"])
            blocked = world.suggestions(BUNDLED, {"market": market}, "en", topic="alcohol",
                                        rules=[{"key": "no_alcohol", "hard": True}])
            self.assertFalse(blocked["directions"])

    def test_every_chinese_name_resolves_in_both_scripts(self):
        """Naver answers Taiwanese readers with menus in Simplified Chinese."""
        from tabetai.localization.i18n import to_simplified
        for key, row in BUNDLED.entities.items():
            names = [row["labels"].get("zh-TW"), *row["aliases"]]
            for name in names:
                if name and re.search("[一-鿿]", name) and not re.search("[ぁ-ヿ]", name):
                    self.assertEqual(BUNDLED.identify(to_simplified(name), "XX"), key, name)

    def test_drink_names_and_spiked_variants(self):
        from tabetai.domain.food_policy import contains_alcohol
        from tabetai.domain.market_food import listing_matcher, menu_match
        for row in BUNDLED.entities.values():
            if "drink" in row["tags"]:
                for word in (*row["labels"].values(), *row["aliases"]):
                    self.assertEqual(bool(contains_alcohol(word)), "alcohol" in row["tags"], word)
        self.assertTrue(contains_alcohol("Root beer float with rum"))
        menu = {"menu": [{"name": "Boozy Milkshake Shot"}, {"name": "Vanilla milkshake"}]}
        self.assertEqual(menu_match(listing_matcher("奶昔", "US"), menu), "Vanilla milkshake")

    def test_source_is_bound_to_food_market_branch_and_observation_window(self):
        from datetime import timedelta
        from tabetai.providers import menu_evidence as source
        from tabetai.domain.market_food import listing_matcher
        for ident, (market, food, name, scope, title, url) in source._MENUS.items():
            venue = {"name": name, "id": ident}
            day = source._OBSERVED
            evidence = source.observation(venue, market, food, day)
            self.assertEqual(evidence["source"], url)
            self.assertIn(food, BUNDLED.entities)
            self.assertTrue(url.startswith("https://"))
            self.assertIsNone(source.observation(venue, "XX", food, day))
            self.assertIsNone(source.observation(dict(venue, name="Other"), market, food, day))
            self.assertIsNone(source.observation(venue, market, food, day + timedelta(days=91)))
            self.assertIsNone(source.observation(venue, market, "other", day))
            self.assertFalse(listing_matcher("sushi", market)({"food_match": evidence}))
            self.assertEqual("item" in evidence, scope in ("item", "delivery_item", "option"))

    def test_korea_search_fallback_respects_provider_choice_and_refusal(self):
        from contextlib import redirect_stdout
        import io
        import os
        from tabetai import cli
        from tabetai.providers.transport.errors import status_error
        for status, flags in ((429, []), (429, ["--provider", "naver"]), (403, [])):
            out = io.StringIO()
            with TemporaryDirectory() as tmp, patch.dict(os.environ, {"TABETAI_CACHE_DIR": tmp}), \
                    patch("tabetai.providers.adapters.naver.NaverCatalog.search",
                          side_effect=status_error("", status, "limited")), \
                    patch("tabetai.providers.adapters.kakao.KakaoCatalog.search", return_value=[]) as other, \
                    redirect_stdout(out):
                try:
                    cli.main(["search", "--area", "Seoul", "--keyword", "떡볶이", *flags])
                except SystemExit:
                    pass
            result = json.loads(out.getvalue())
            if status == 429 and not flags:
                self.assertEqual(result["provider"], "kakao")
                self.assertEqual(result["fallback_from"]["status"], status)
                other.assert_called_once()
            else:
                self.assertEqual(result["status"], status)
                other.assert_not_called()

    def test_kakao_local_spellings_do_not_rewrite_mixed_requests(self):
        from tabetai.providers.adapters import kakao
        from tabetai.ports.catalog import SearchQuery
        with patch.object(kakao.client, "list_restaurants", return_value=[]) as read:
            for word, genre, expected in (("아이스 아메리카노", None, "아이스아메리카노"),
                                          ("떡볶이", None, "떡볶이 맛집"), ("떡볶이", "bar", "떡볶이")):
                kakao.KakaoCatalog().search(SearchQuery(area="서울", market="KR", genre=genre, keyword=word))
                self.assertIn(kakao.client.search_text("서울", expected), [call.args[0] for call in read.call_args_list])
                read.reset_mock()

    def test_kakao_all_unrated_only_on_implicit_floor(self):
        from tabetai.providers.adapters import kakao
        from tabetai.ports.catalog import SearchQuery
        def search(*flags):
            args = parse_args(["search", "--area", "서울", "--keyword", "아이스 아메리카노", *flags])
            return kakao.KakaoCatalog().search(SearchQuery.from_args(args))

        items = [{"id": "12345", "name": "Cafe"}]
        with patch.object(kakao.client, "list_restaurants", return_value=items):
            self.assertTrue(search()[0]["unrated"])
            self.assertEqual(search("--min-rating", "3.6"), [])
            items.append({"id": "67890", "name": "Second", "rating": 3.2})
            self.assertEqual(search(), [])
