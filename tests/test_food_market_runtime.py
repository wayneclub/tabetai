"""Actual CLI with a selected immutable SQLite preview; no public feed."""
from contextlib import redirect_stdout, redirect_stderr, ExitStack
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from food_db_compiler import compile_database
from tests.food_release_fixtures import preview_release_args
from tabetai import cli
from tabetai.application.food.memory import Preferences
from tabetai.domain.market_food import BUNDLED
from tabetai.domain.regional_profiles import CatalogProfileView, concerns, names, profile, recipe_topic
from tabetai.providers import food_trend_feed
from tabetai.knowledge.catalog import bundled_catalog

LOCALES = ("en", "ja", "ko", "zh-TW", "zh-CN", "es")


def stage(dest, *, selected=ROOT, sequence_offset=2):
    plan = compile_database(selected, **preview_release_args(selected, sequence_offset=sequence_offset))
    dest.mkdir()
    for name in ("food.db", "food-manifest.json"):
        (dest / name).write_bytes(plan["src/tabetai/knowledge/" + name])
    return dest / "food.db"


def run(*args, expected_exit=None):
    out, err = io.StringIO(), io.StringIO()
    with ExitStack() as stack:
        stack.enter_context(redirect_stdout(out)); stack.enter_context(redirect_stderr(err))
        stack.enter_context(patch("socket.socket.connect", side_effect=AssertionError("network forbidden")))
        stack.enter_context(patch("socket.getaddrinfo", side_effect=AssertionError("network forbidden")))
        stack.enter_context(patch.object(food_trend_feed, "read", side_effect=AssertionError("knowledge feed forbidden")))
        try:
            cli.main(["food", *map(str, args)])
        except SystemExit as error:
            if error.code != expected_exit:
                raise AssertionError(f"unexpected exit {error.code}: {out.getvalue()} {err.getvalue()}") from error
        else:
            if expected_exit is not None:
                raise AssertionError(f"expected exit {expected_exit}")
    return json.loads(out.getvalue()) if out.getvalue().strip() else {}


def semantics(result):
    return {key: value for key, value in result.items() if key not in {"source", "knowledge"}}


class FoodMarketRuntimeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory(); cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.base = stage(cls.root / "baseline")
        changed = cls.root / "selected-authority"
        copytree(ROOT / "editorial/food-authoring", changed / "editorial/food-authoring")
        core_path = changed / "editorial/food-authoring/core.json"
        data = json.loads(core_path.read_text()); picks = data["markets"]["TW"]["picks"]
        picks[0], picks[1] = picks[1], picks[0]
        core_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        cls.next = stage(cls.root / "changed-order", selected=changed, sequence_offset=3)

    def test_selected_preview_order_and_provenance(self):
        result = run("guide", "--market", "TW", "--language", "ja", "--knowledge-db", self.next)
        self.assertEqual((result["source"], result["knowledge"]["channel"], result["knowledge"]["status"], result["knowledge"]["sequence"]),
                         ("local_preview", "local_preview", "activated", preview_release_args(ROOT, sequence_offset=3)["sequence"]))
        self.assertEqual(result["knowledge"]["db_sha256"], sha256(self.next.read_bytes()).hexdigest())
        item = result["directions"][0]
        self.assertEqual((item["id"], item["name"], item["search"]),
                         ("braised_pork_rice", BUNDLED.label("braised_pork_rice", "ja"), BUNDLED.word("braised_pork_rice", "TW")))
        self.assertTrue(item["recipe"]["confirm_with_venue"])
        self.assertEqual(item["recipe"]["dietary_status"], "unverified")
        normal = run("guide", "--market", "TW", "--language", "ja")
        self.assertEqual(normal["directions"][0]["id"], "beef_noodle_soup")

    def test_same_database_origin_and_ambiguity_are_not_market_defaults(self):
        result = run("resolve", "--market", "TW", "--term", "火鍋", "--term", "日式火鍋", "--term", "柚子",
                     "--language", "ko", "--knowledge-db", self.base)
        broad, nabe, yuzu = result["matches"]
        self.assertEqual((broad["status"], broad["entity"]), ("ambiguous", None))
        self.assertEqual({r["id"] for r in broad["candidates"]}, {"hot_pot", "dish_family:hot_pot_chinese"})
        self.assertEqual(nabe["entity"]["id"], "nabe")
        self.assertEqual(nabe["entity"]["recipe"]["market"], "JP")
        self.assertEqual(nabe["entity"]["recipe"]["profile_source"], "same_release_cross_market")
        self.assertEqual(yuzu["entity"]["evidence"], "names_only")
        self.assertNotIn("recipe", yuzu["entity"])

    def test_locale_label_and_explicit_fallback_are_same_source(self):
        for language in ("en", "ko", "fr"):
            flags = ("resolve", "--market", "TW", "--language", language, "--term", "braised_pork_rice")
            normal = run(*flags); local = run(*flags, "--knowledge-db", self.base)
            self.assertEqual(semantics(normal), semantics(local))
            row = local["matches"][0]["entity"]
            self.assertEqual(row["id"], "braised_pork_rice")
            self.assertEqual(row["name_fallback"], row["name_language"] != language)
            self.assertEqual(row["recipe"]["language"], "zh-TW")

    def test_every_market_and_five_locales_same_semantics_in_preview(self):
        for market, configuration in BUNDLED.markets.items():
            for language in LOCALES:
                with self.subTest(market=market, language=language):
                    flags = ("--market", market, "--language", language)
                    for operation, extra in (("guide", ()), ("resolve", ("--term", configuration["picks"][0]))):
                        baseline = run(operation, *flags, *extra)
                        local = run(operation, *flags, *extra, "--knowledge-db", self.base)
                        self.assertEqual(local["source"], "local_preview")
                        if operation == "resolve":
                            self.assertEqual(semantics(local), semantics(baseline))
                            continue
                        # All preexisting guide fields retain exact semantic
                        # parity. Advisory context is separately checked:
                        # immutable-installed trust is deliberately absent
                        # from a local preview, even with the same evidence
                        # ledger embedded, and database digests must differ.
                        extra_context = {"context_guidance", "context_directions"}
                        self.assertEqual({k: v for k, v in semantics(local).items() if k not in extra_context},
                                         {k: v for k, v in semantics(baseline).items() if k not in extra_context})
                        self.assertEqual(local["context_directions"], [])
                        preview = local["context_guidance"]
                        self.assertEqual(preview, {
                            "status": "fallback", "enabled": False,
                            "unknowns": ["context_preview_untrusted"],
                            "reviewed_directions": 0, "provisional_directions": 0,
                            "rank_impact": "none",
                            "release_sha256": local["knowledge"]["db_sha256"],
                        })
                        trusted = baseline["context_guidance"]
                        self.assertEqual(baseline["context_directions"], [])
                        self.assertEqual(trusted["status"], "fallback")
                        self.assertEqual(trusted["rank_impact"], "none")
                        self.assertEqual((trusted["reviewed_directions"],trusted["provisional_directions"]),(0,0))
                        if "release_sha256" in trusted:
                            self.assertEqual(trusted["release_sha256"], baseline["knowledge"]["db_sha256"])
                            self.assertNotEqual(trusted["release_sha256"], preview["release_sha256"])

    def test_preview_cannot_admit_an_applicable_installed_direction(self):
        flags = ("guide", "--market", "JP", "--area", "Tokyo", "--date", "2027-01-05",
                 "--occasion-id", "occasion:new_year", "--language", "en", "--no-memory")
        with patch("tabetai.application.food.context_guidance.now_utc", return_value="2027-01-03T00:00:00Z"):
            installed = run(*flags)
            local = run(*flags, "--knowledge-db", self.base)
        self.assertEqual([d["claim_id"] for d in installed["context_directions"]],
                         ["claim:regional:jp:p8-tokyo-ozoni-new-year"])
        self.assertTrue(all(d["evidence_tier"] == "provisional" and d["rank_impact"] == "none"
                            for d in installed["context_directions"]))
        self.assertEqual(local["context_directions"], [])
        self.assertEqual(local["context_guidance"]["unknowns"], ["context_preview_untrusted"])
        self.assertEqual(local["context_guidance"]["release_sha256"], local["knowledge"]["db_sha256"])
        self.assertFalse(local["context_guidance"]["enabled"])

    def test_spanish_display_uses_actual_label_or_attributed_fallback(self):
        for extra in ((), ("--knowledge-db", self.base)):
            guide = run("guide", "--market", "ES", "--language", "es", "--no-memory", *extra)
            self.assertEqual([(r["id"], r["name"], r["name_language"], r["name_fallback"]) for r in guide["directions"]],
                             [("tapas", "tapas", "es", False), ("paella", "paella", "es", False),
                              ("gazpacho", "gazpacho", "es", False), ("patatas_bravas", "patatas bravas", "es", False)])
            result = run("resolve", "--market", "KR", "--language", "es", "--term", "콩나물국밥", "--term", "火鍋", *extra)
            fallback, ambiguous = result["matches"]
            row = fallback["entity"]
            self.assertEqual((row["id"], row["name"], row["name_language"], row["name_fallback"], row["evidence"]),
                             ("dish_variant:kongnamul_gukbap", "콩나물국밥", "ko", True, "names_only"))
            self.assertNotIn("recipe", row)
            self.assertEqual((ambiguous["status"], ambiguous["entity"]), ("ambiguous", None))
            self.assertEqual({c["id"] for c in ambiguous["candidates"]}, {"hot_pot", "dish_family:hot_pot_chinese"})
            self.assertTrue(all(c["name_fallback"] and c["name_language"] != "es" for c in ambiguous["candidates"]))

    def test_preview_trends_are_bundled_local_rows_and_malformed_preview_falls_back(self):
        for market in ("JP", "TW", "KR", "US"):
            result = run("guide", "--market", market, "--topic", "trending", "--knowledge-db", self.base)
            self.assertEqual(result["source"], "local_preview")
            self.assertEqual(result["situation"]["id"], "trending")
            self.assertEqual(result["dietary_status"], "unverified")
        for bad in (self.root / "missing" / "food.db", self.root / "bad" / "food.db"):
            if bad.parent.name == "bad":
                copytree(self.base.parent, bad.parent); bad.write_bytes(b"corrupt")
            result = run("guide", "--market", "TW", "--topic", "ingredients:牛肉", "--knowledge-db", bad)
            self.assertEqual(result["source"], "bundled")
            self.assertEqual(result["knowledge"]["fallback"], "bundled")
            self.assertTrue(result["knowledge"]["reason"])
            self.assertTrue(result["requires_menu_check"])

    def test_hard_restrictions_are_unreviewed_in_preview_not_assumed_safe(self):
        prefs = self.root / "test_preferences.json"
        Preferences(prefs).record({"type": "allergy", "ingredient": "wheat"})
        flags = ("--market", "TW", "--topic", "ingredients:牛肉")
        normal = run("guide", *flags, "--knowledge-db", self.base)
        self.assertIn("beef_noodle_soup", [r["id"] for r in normal["directions"]])
        personalized = ("--personalize", "--preferences", prefs, "--consent-file", self.root / "consent.json",
                        "--profile-file", self.root / "profile.json", "--feedback-file", self.root / "feedback.json")
        guarded = run("guide", *flags, *personalized, "--knowledge-db", self.base)
        self.assertEqual((guarded["status"], guarded["restriction_status"], guarded["directions"]),
                         ("no_match", "unreviewed_preview", []))
        self.assertTrue(guarded["requires_menu_check"])
        default = run("guide", *flags, *personalized)
        self.assertNotIn("beef_noodle_soup", [r["id"] for r in default["directions"]])
        self.assertEqual(default["dietary_status"], "unverified")

    def test_incompatible_options_fail_without_network(self):
        run("guide", "--knowledge-db", self.base, "--refresh", expected_exit=2)
        result = run("guide", "--knowledge-cache", self.root / "not-created", expected_exit=1)
        self.assertIn("requires --knowledge-db", result["error"])
        self.assertFalse((self.root / "not-created").exists())


class PinnedProfileViewTest(unittest.TestCase):
    def test_every_predicate_reads_same_selected_profile_and_no_cross_release_fallback(self):
        baseline = bundled_catalog().profiles()
        selected = deepcopy(baseline["beef_noodle_soup"])
        selected.update(ingredients=["synthetic-example"], check=["milk"])
        calls = []
        def point(key, requested_market=None):
            calls.append((key, requested_market))
            return {"beef_noodle_soup": selected, "nabe": baseline["nabe"]}.get(key)
        view = CatalogProfileView(SimpleNamespace(profile=point, trusted_dietary_policy=False), "TW")
        key = "beef_noodle_soup"
        self.assertEqual(profile(key, view=view)["recipe"]["ingredients"], ["synthetic-example"])
        self.assertTrue(names(key, "synthetic-example", view=view))
        self.assertFalse(names(key, "牛肉", view=view))
        self.assertTrue(recipe_topic(key, "ingredients:synthetic-example", view=view))
        self.assertFalse(recipe_topic(key, "ingredients:牛肉", view=view))
        self.assertEqual(concerns(key, view=view), {"milk"})
        self.assertFalse(profile("braised_pork_rice", view=view))
        self.assertEqual(concerns("braised_pork_rice", view=view), set())
        self.assertEqual(profile("nabe", view=view)["recipe"]["profile_source"], "same_release_cross_market")
        self.assertEqual(calls.count((key, "TW")), 1)
