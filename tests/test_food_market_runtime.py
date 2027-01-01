"""Opt-in local market canary enters the real guide/resolve command without network."""

from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from hashlib import sha256
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tabetai import cli
from tabetai.application.food import world
from tabetai.application.food.market_release import PILOT_MARKETS, build_release
from tabetai.application.food.memory import Preferences
from tabetai.domain.market_food import BUNDLED
from tabetai.domain.regional_profiles import MarketProfileView, concerns, names, profile, recipe_topic
from tabetai.providers import food_release, food_trend_feed

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = ROOT / "src/tabetai/knowledge"
LOCALES = ("en", "ja", "ko", "zh-TW", "zh-CN")
BUILD_TIME = "2026-12-31T00:00:00Z"


def source(name):
    return json.loads((KNOWLEDGE / name).read_text(encoding="utf-8"))


def stage(directory, *, sequence, reorder=False):
    vocabulary = source("food-v2.json")
    if reorder:
        vocabulary["revision"] += 1
        picks = vocabulary["markets"]["TW"]["picks"]
        picks[0], picks[1] = picks[1], picks[0]
    raw, objects = build_release(vocabulary, source("regional-profiles.json"),
                                 json.loads((ROOT / "docs/development/food-id-map.json").read_text()),
                                 source("food_names.json"), sequence=sequence, built_at=BUILD_TIME)
    directory.mkdir()
    (directory / "objects").mkdir()
    (directory / "manifest.json").write_bytes(raw)
    for key, value in objects.items():
        (directory / key).write_bytes(value)
    return json.loads(raw), sha256(raw).hexdigest()


def run(*args, expected_exit=None):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            cli.main(["food", *map(str, args)])
        except SystemExit as error:
            if error.code != expected_exit:
                raise AssertionError(f"unexpected exit {error.code}: {out.getvalue()} {err.getvalue()}") from error
        else:
            if expected_exit is not None:
                raise AssertionError(f"expected exit {expected_exit}")
    return json.loads(out.getvalue())


def without_opt_in(result):
    """Ignore only the explicit canary provenance when comparing a baseline release."""
    result = deepcopy(result)
    result.pop("market_pack", None)
    result["source"] = "bundled"
    items = result.get("directions", []) + [match["entity"] for match in result.get("matches", []) if match["entity"]]
    for item in items:
        item.pop("name_language", None)
        item.pop("name_fallback", None)
        if "recipe" in item:
            item["recipe"].pop("profile_source", None)
    return result


class FoodMarketRuntimeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.base = cls.root / "baseline"
        cls.next = cls.root / "changed-order"
        cls.bad = cls.root / "corrupt"
        cls.manifest, cls.digest = stage(cls.base, sequence=1)
        cls.next_manifest, cls.next_digest = stage(cls.next, sequence=2, reorder=True)
        bad, _ = stage(cls.bad, sequence=3)
        (cls.bad / bad["markets"]["TW"]["key"]).write_bytes(b"corrupted selected market")

    def setUp(self):
        self.enterContext(patch.object(food_release, "read", side_effect=AssertionError("unexpected vocabulary network")))
        self.enterContext(patch.object(food_trend_feed, "read", side_effect=AssertionError("unexpected trend network")))
        self.enterContext(patch.dict(os.environ, {"TABETAI_NO_CACHE": "0"}))

    def test_real_guide_uses_selected_pair_revision_and_pick_order(self):
        result = run("guide", "--market", "TW", "--language", "ja", "--market-pack-dir", self.next)
        self.assertEqual(result["source"], "local_market_pack")
        self.assertEqual(result["evidence"], "search_only")
        self.assertEqual(result["revision"], BUNDLED.revision + 1)
        self.assertEqual(result["directions"][0]["id"], "braised_pork_rice")
        self.assertEqual(result["directions"][0]["name"], BUNDLED.label("braised_pork_rice", "ja"))
        self.assertEqual(result["directions"][0]["search"], BUNDLED.word("braised_pork_rice", "TW"))
        recipe = result["directions"][0]["recipe"]
        self.assertEqual((recipe["scope"], recipe["dietary_status"], recipe["profile_source"]),
                         ("typical_example", "unverified", "market_pack"))
        self.assertTrue(recipe["confirm_with_venue"])
        provenance = result["market_pack"]
        self.assertEqual((provenance["mode"], provenance["market"], provenance["status"], provenance["sequence"]),
                         ("local_canary", "TW", "activated", 2))
        self.assertEqual(provenance["manifest_sha256"], self.next_digest)
        self.assertEqual(provenance["core_sha256"], self.next_manifest["global"]["sha256"])
        self.assertEqual(provenance["market_sha256"], self.next_manifest["markets"]["TW"]["sha256"])
        normal = run("guide", "--market", "TW", "--language", "ja")
        self.assertNotIn("market_pack", normal)
        self.assertEqual(normal["directions"][0]["id"], "beef_noodle_soup")

    def test_real_resolve_preserves_exact_identity_and_cross_origin_examples(self):
        result = run("resolve", "--market", "TW", "--term", "火鍋", "--term", "日式火鍋",
                     "--term", "柚子", "--language", "ko", "--market-pack-dir", self.base)
        hotpot, nabe, yuzu = result["matches"]
        self.assertEqual(hotpot["entity"]["id"], "hot_pot")
        self.assertEqual(hotpot["entity"]["recipe"]["market"], "TW")
        self.assertEqual(hotpot["entity"]["recipe"]["profile_source"], "market_pack")
        self.assertEqual(nabe["entity"]["id"], "nabe")
        self.assertEqual(nabe["entity"]["recipe"]["market"], "JP")
        self.assertEqual(nabe["entity"]["recipe"]["profile_source"], "bundled_cross_market")
        self.assertEqual(nabe["entity"]["recipe"]["dietary_status"], "unverified")
        self.assertIsNone(yuzu["entity"])
        self.assertEqual(yuzu["lexical_candidates"][0]["evidence"], "names_only")
        self.assertEqual(result["market_pack"]["market"], "TW")

    def test_display_language_fallback_is_explicit_only_in_local_canary(self):
        args = ("resolve", "--market", "TW", "--language", "ko", "--term", "braised_pork_rice")
        local = run(*args, "--market-pack-dir", self.base)["matches"][0]["entity"]
        old = run(*args)["matches"][0]["entity"]
        self.assertEqual(local["id"], "braised_pork_rice")
        self.assertEqual(local["name"], old["name"])
        self.assertEqual(local["name_language"], "en")
        self.assertTrue(local["name_fallback"])
        self.assertNotIn("name_language", old)
        exact = run("resolve", "--market", "TW", "--language", "en", "--term", "braised_pork_rice",
                    "--market-pack-dir", self.base)["matches"][0]["entity"]
        self.assertNotIn("name_language", exact)
        self.assertNotIn("name_fallback", exact)
        self.assertEqual(exact["recipe"]["language"], "zh-TW")

    def test_existing_fourteen_markets_and_five_locales_keep_their_output(self):
        for market, configuration in BUNDLED.markets.items():
            term = configuration["picks"][0]
            for language in LOCALES:
                with self.subTest(market=market, language=language):
                    flags = ("--market", market, "--language", language)
                    baseline = run("resolve", *flags, "--term", term)
                    local = run("resolve", *flags, "--term", term, "--market-pack-dir", self.base)
                    self.assertEqual(without_opt_in(local), baseline)
                    self.assertEqual(local["market_pack"]["market"], market)
                    if market in PILOT_MARKETS:
                        self.assertEqual(local["source"], "local_market_pack")
                    else:
                        self.assertEqual(local["source"], "bundled")
                        self.assertEqual(local["market_pack"]["status"], "unsupported")
                        self.assertEqual(local["market_pack"]["fallback"], "bundled")
                    base_guide = run("guide", *flags)
                    local_guide = run("guide", *flags, "--market-pack-dir", self.base)
                    self.assertEqual(without_opt_in(local_guide), base_guide)

    def test_trend_questions_and_fallback_are_local_only(self):
        for market in ("JP", "TW", "KR", "US"):
            with self.subTest(market=market):
                result = run("guide", "--market", market, "--topic", "trending", "--market-pack-dir", self.base)
                self.assertEqual(result["market_pack"]["market"], market)
                self.assertEqual(result["situation"]["id"], "trending")
                self.assertEqual(result["dietary_status"], "unverified")
        for directory in (self.bad, self.root / "missing"):
            fallback = run("guide", "--market", "TW", "--topic", "ingredients:牛肉",
                           "--market-pack-dir", directory)
            self.assertEqual(fallback["source"], "bundled")
            self.assertEqual(fallback["market_pack"]["fallback"], "bundled")
            self.assertTrue(fallback["market_pack"]["reason"])
            self.assertTrue(fallback["requires_menu_check"])
            self.assertNotIn("sequence", fallback["market_pack"])

    def test_local_recipe_filter_and_remembered_allergy_stay_unverified(self):
        prefs = self.root / "test_preferences.json"
        Preferences(prefs).record({"type": "allergy", "ingredient": "wheat"})
        local = ("--market-pack-dir", self.base, "--market", "TW")
        normal = run("guide", *local, "--topic", "ingredients:牛肉")
        self.assertIn("beef_noodle_soup", [row["id"] for row in normal["directions"]])
        guarded = run("guide", *local, "--topic", "ingredients:牛肉", "--personalize", "--preferences", prefs,
                      "--consent-file", self.root / "consent.json", "--profile-file", self.root / "profile.json",
                      "--feedback-file", self.root / "feedback.json")
        self.assertTrue(guarded["requires_menu_check"])
        self.assertEqual(guarded["dietary_status"], "unverified")
        self.assertNotIn("beef_noodle_soup", [row["id"] for row in guarded["directions"]])
        for row in guarded["directions"]:
            self.assertNotIn("wheat", row["recipe"]["check"])
            self.assertTrue(row["recipe"]["confirm_with_venue"])

    def test_only_explicit_local_cache_can_persist_and_no_cache_does_not_create_it(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, {"TABETAI_CACHE_DIR": root}):
            local = ("resolve", "--market", "TW", "--term", "火鍋", "--market-pack-dir", self.base)
            result = run(*local)
            self.assertEqual(result["market_pack"]["status"], "activated")
            self.assertEqual(list(Path(root).iterdir()), [])
            disabled = Path(root) / "disabled"
            with patch.dict(os.environ, {"TABETAI_NO_CACHE": "1"}):
                result = run(*local, "--market-pack-cache", disabled)
            self.assertEqual(result["market_pack"]["status"], "activated")
            self.assertFalse(disabled.exists())
            enabled = Path(root) / "enabled"
            result = run(*local, "--market-pack-cache", enabled)
            self.assertEqual(result["market_pack"]["status"], "activated")
            self.assertTrue(enabled.is_dir())
            hit = run(*local, "--market-pack-cache", enabled)
            self.assertEqual(hit["market_pack"]["status"], "not_modified")
            self.assertEqual(hit["market_pack"]["manifest_sha256"], self.digest)

    def test_incompatible_options_fail_without_attempting_network(self):
        result = run("guide", "--market-pack-dir", self.base, "--refresh", expected_exit=2)
        self.assertIn("--refresh", result["error"])
        result = run("guide", "--market-pack-cache", self.root / "not-created", expected_exit=1)
        self.assertIn("requires --market-pack-dir", result["error"])
        self.assertFalse((self.root / "not-created").exists())


class PinnedProfileViewTest(unittest.TestCase):
    def test_every_profile_predicate_uses_same_view_and_missing_origin_stays_missing(self):
        # Synthetic unit-only example: the compiler rejects changed recipe data.
        baseline = source("regional-profiles.json")
        selected = deepcopy(baseline["beef_noodle_soup"])
        selected.update(ingredients=["synthetic-example"], check=["milk"])
        view = MarketProfileView("TW", {"beef_noodle_soup": selected}, legacy=baseline)
        key = "beef_noodle_soup"
        self.assertEqual(profile(key, view=view)["recipe"]["ingredients"], ["synthetic-example"])
        self.assertTrue(names(key, "synthetic-example", view=view))
        self.assertFalse(names(key, "牛肉", view=view))
        self.assertTrue(recipe_topic(key, "ingredients:synthetic-example", view=view))
        self.assertFalse(recipe_topic(key, "ingredients:牛肉", view=view))
        self.assertEqual(concerns(key, view=view), {"milk"})
        self.assertFalse(profile("braised_pork_rice", view=view))
        self.assertEqual(concerns("braised_pork_rice", view=view), set())
        self.assertEqual(profile("nabe", view=view)["recipe"]["profile_source"], "bundled_cross_market")
        self.assertIn("pork", concerns("nabe", view=view))

        target = {"market": "TW"}
        visible = world.suggestions(BUNDLED, target, "en", topic="ingredients:synthetic-example", profile_view=view)
        self.assertEqual([row["id"] for row in visible["directions"]], [key])
        rules = [{"key": "milk", "hard": True}]
        self.assertFalse(world.suggestions(BUNDLED, target, "en", rules=rules,
                                          topic="ingredients:synthetic-example", profile_view=view)["directions"])
        rules = [{"key": "synthetic-example", "hard": False}]
        self.assertFalse(world.suggestions(BUNDLED, target, "en", rules=rules,
                                          topic="ingredients:synthetic-example", profile_view=view)["directions"])
        strict = world.suggestions(BUNDLED, target, "en", rules=[{"key": "pork", "hard": True}], profile_view=view)
        self.assertNotIn("braised_pork_rice", [row["id"] for row in strict["directions"]])
