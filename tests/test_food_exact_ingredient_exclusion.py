"""Specific cross-language ingredients are positive exclusion evidence only."""
from contextlib import ExitStack, redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tabetai import cli
from tabetai.application.food.memory import Preferences, check_menu
from tabetai.application.food.world import suggestions
from tabetai.domain.food_policy import constraint, check_text
from tabetai.domain.signals.diet import _allergy_list, _allergy_warnings
from tabetai.localization.i18n import FOOD_I18N
from tabetai.domain.market_food import vocabulary_for
from tabetai.domain.regional_profiles import CatalogProfileView, mentions_ingredient_label
from tabetai.knowledge.catalog import bundled_catalog
from tabetai.providers import food_trend_feed
from tabetai.storage.food_catalog import exact_label, resolve_identity


def guide(*args):
    out, err = io.StringIO(), io.StringIO()
    with ExitStack() as stack:
        stack.enter_context(redirect_stdout(out)); stack.enter_context(redirect_stderr(err))
        stack.enter_context(patch.dict(os.environ, {"TABETAI_NO_CACHE": "1"}))
        stack.enter_context(patch("socket.socket.connect", side_effect=AssertionError("network forbidden")))
        stack.enter_context(patch("socket.getaddrinfo", side_effect=AssertionError("network forbidden")))
        stack.enter_context(patch.object(food_trend_feed, "read", side_effect=AssertionError("feed forbidden")))
        try:
            cli.main(["food", "guide", *map(str, args)])
        except SystemExit as error:
            if error.code not in (None, 0):
                raise AssertionError(err.getvalue()) from error
    return json.loads(out.getvalue())


class ExactIngredientExclusionTest(unittest.TestCase):
    def test_actual_priority_market_cli_explicit_ingredient_is_excluded(self):
        # These are existing exact stored labels and ingredients, not newly
        # inferred food facts or hypothetical examples.
        cases = (
            ("JP", "cabbage", "高麗菜", "okonomiyaki", {"okonomiyaki"}),
            ("US", "tomato", "番茄", "pizza", {"pizza", "deep_dish", "ny_pizza"}),
            ("KR", "ginger", "薑", "sujeonggwa", {"sujeonggwa"}),
            ("TW", "mango", "芒果", "mango_ice", {"mango_ice"}),
        )
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for market, term, stored, topic, offending in cases:
                with self.subTest(market=market):
                    self.assertEqual(exact_label(term, "ingredient", "zh-TW"), stored)
                    args = ("--market", market, "--language", "en", "--topic", topic)
                    ordinary = guide(*args, "--no-memory")
                    self.assertTrue(offending <= {row["id"] for row in ordinary["directions"]})
                    for row in ordinary["directions"]:
                        if row["id"] in offending:
                            self.assertTrue(any(stored in ingredient for ingredient in row["recipe"]["ingredients"]))
                            self.assertEqual(row["recipe"]["scope"], "typical_example")
                            self.assertEqual(row["recipe"]["dietary_status"], "unverified")
                    directory = root / market; directory.mkdir()
                    preferences = directory / "preferences.json"
                    Preferences(preferences).record({"type": "allergy", "ingredient": term})
                    restricted = guide(*args, "--personalize", "--preferences", preferences,
                                       "--feedback-file", directory / "feedback.json", "--profile-file", directory / "profile.json",
                                       "--consent-file", directory / "consent.json")
                    self.assertFalse(offending & {row["id"] for row in restricted["directions"]})
                    self.assertEqual(restricted["status"], "no_match")
                    self.assertEqual(restricted["not_filtered"], [term])
                    self.assertTrue(restricted["requires_menu_check"])
                    self.assertEqual(restricted["dietary_status"], "unverified")

    def test_explicit_gluten_preference_keeps_distinct_key_and_excludes_barley_examples(self):
        with TemporaryDirectory() as folder:
            for index, term in enumerate(("gluten", "麩質", "麸质", "グルテン", "글루텐", "wheat")):
                directory = Path(folder) / str(index); directory.mkdir()
                preferences = directory / "preferences.json"
                Preferences(preferences).record({"type": "allergy", "ingredient": term})
                key = "wheat" if term == "wheat" else "gluten"
                self.assertEqual(_allergy_list(SimpleNamespace(allergy=term)), [key])
                stored = Preferences(preferences)
                self.assertEqual(stored.dietary()[0]["ingredient"], key)
                self.assertEqual(stored.constraints()[0]["key"], key)
                self.assertEqual(stored.dietary()[0]["label_ja"], "小麦" if key == "wheat" else "グルテン")
                # Korean bundled guide has explicit barley/gluten checks,
                # neither wheat nor a claimed absence from a real menu.
                for topic in ("barley_tea", "sikhye"):
                    result = guide("--market", "KR", "--language", "en", "--topic", topic,
                                   "--personalize", "--preferences", preferences,
                                   "--feedback-file", directory / "feedback.json", "--profile-file", directory / "profile.json",
                                   "--consent-file", directory / "consent.json")
                    self.assertEqual(result["status"], "ok" if key == "wheat" else "no_match")
                    self.assertEqual(topic in {row["id"] for row in result["directions"]}, key == "wheat")
                    self.assertEqual(result.get("not_filtered", []), [])
                    self.assertTrue(result["requires_menu_check"])
                    self.assertEqual(result["dietary_status"], "unverified")
                checked = check_menu(stored.constraints(), ["barley tea", "black rye", "small wheat roll", "rice", "buckwheat"])
                self.assertEqual([r["blocked"] for r in checked["items"]],
                                 [key == "gluten", key == "gluten", True, False, False])
                self.assertEqual(checked["still_confirm"], ["hidden_ingredients", "stocks_and_sauces", "cross_contact"])
                self.assertIn("小麦" if key == "wheat" else "グルテン", checked["booking_note_ja"])
                self.assertEqual(checked["items"][0]["checks"][0]["key"], key)

    def test_gluten_labeled_ingredients_not_unrelated_grains_or_absence_guarantees(self):
        rule = constraint("allergy", "gluten", source="test")
        for item in ("barley tea", "rye bread", "wheat flour", "麩質", "大麥", "黑麦", "グルテン", "ライ麦", "보리", "호밀"):
            self.assertEqual(check_text(rule, item)["outcome"], "conflict", item)
            self.assertEqual(_allergy_warnings({"menu": [{"name": item}]}, None, ["gluten"])[0]["allergen"], "gluten")
        for item in ("air fryer", "buckwheat", "Buchweizen", "rice", "rice noodles"):
            self.assertEqual(check_text(rule, item)["outcome"], "requires_confirmation", item)
            self.assertEqual(_allergy_warnings({"menu": [{"name": item}]}, None, ["gluten"]), [], item)
        self.assertEqual(check_text(rule, "gluten-free bread")["outcome"], "requires_confirmation")
        self.assertEqual(check_text(rule, "buckwheat and wheat flour")["outcome"], "conflict")
        self.assertEqual(check_text(constraint("allergy", "buckwheat", source="test"), "buckwheat")["outcome"], "conflict")
        self.assertEqual(FOOD_I18N["gluten"], {"zh-TW": "麩質", "zh-CN": "麸质", "en": "gluten", "ja": "グルテン", "ko": "글루텐"})

    def test_only_named_ingredient_components_and_transparent_preparations(self):
        def view(ingredients):
            return CatalogProfileView(SimpleNamespace(profile=lambda *args, **kwargs: {
                "market": "TW", "ingredients": ingredients, "method": "加入薑、芒果、高麗菜",
                "flavor": "番茄香", "check": ["soy"]}, trusted_dietary_policy=True), "TW")
        false = view(["薑黃", "芒果味糖漿", "不含番茄", "高麗菜以外", "champagne"])
        for word in ("薑", "芒果", "番茄", "高麗菜", "ham"):
            self.assertFalse(mentions_ingredient_label("sample", word, view=false), word)
        exact = view(["薑絲", "辣番茄醬", "芒果", "肉片或豆腐", "高麗菜、青菜"])
        for word in ("薑", "番茄", "芒果", "豆腐", "高麗菜"):
            self.assertTrue(mentions_ingredient_label("sample", word, view=exact), word)
        self.assertFalse(mentions_ingredient_label("sample", "", view=exact))

    def test_names_only_alias_and_ambiguous_word_do_not_authorize_translation(self):
        catalog = bundled_catalog()
        # Existing Korean word has two distinct canonical candidates; the
        # names-only ingredient cannot turn it into a general offal label.
        self.assertEqual({row["id"] for row in resolve_identity("곱창", catalog=catalog)},
                         {"gopchang", "ingredient:offal"})
        self.assertIsNone(exact_label("곱창", "ingredient", "zh-TW", catalog=catalog))
        # An existing search alias, even the English plural, is not the
        # deliberately exact tagged display label used by this repair.
        self.assertIsNone(exact_label("Tomatoes", "ingredient", "zh-TW", catalog=catalog))
        for market, term, topic, known in (("JP", "곱창", "yakiniku", "yakiniku"),
                                            ("US", "Tomatoes", "pizza", "pizza")):
            book = vocabulary_for(catalog, market)
            rule = constraint("allergy", term, source="test")
            result = suggestions(book, {"market": market}, "en", rules=[rule], topic=topic, catalog=catalog)
            self.assertIn(known, {row["id"] for row in result["directions"]})
            self.assertEqual(result["not_filtered"], [rule["key"]])
            self.assertTrue(result["requires_menu_check"])
            self.assertEqual(result["dietary_status"], "unverified")

    def test_exact_typed_ingredient_reference_is_explicit_not_an_alias(self):
        catalog = bundled_catalog()
        self.assertIsNone(exact_label("ingredient:ginger", "ingredient", "zh-TW", catalog=catalog))
        self.assertEqual(exact_label("ingredient:ginger", "ingredient", "zh-TW", catalog=catalog,
                                     allow_ref_id=True), "薑")
        # The text 곱창 is ambiguous; the explicit ingredient reference is
        # not, and can supply only its own names-only display label.
        self.assertEqual(exact_label("ingredient:offal", "ingredient", "zh-TW", catalog=catalog,
                                     allow_ref_id=True), "內臟")
        for term in ("ingredient:ginger:other", "ingredient:missing", "beverage:americano", "곱창"):
            self.assertIsNone(exact_label(term, "ingredient", "zh-TW", catalog=catalog, allow_ref_id=True), term)
        book = vocabulary_for(catalog, "KR")
        for term, expected in (("ingredient:ginger", "no_match"), ("ingredient:ginger:other", "ok")):
            result = suggestions(book, {"market": "KR"}, "en", rules=[constraint("allergy", term, source="test")],
                                 topic="sujeonggwa", catalog=catalog)
            self.assertEqual(result["status"], expected)
            self.assertEqual(result["not_filtered"], [term])
            self.assertTrue(result["requires_menu_check"])
            self.assertEqual(result["dietary_status"], "unverified")

    def test_no_positive_eligibility_or_unrelated_field_match_from_translation(self):
        catalog = bundled_catalog(); book = vocabulary_for(catalog, "KR")
        # A synthetic fixture intentionally uses another ingredient and
        # mentions ginger in the method/flavor only. This tests the boundary,
        # not a real modification of the bundled sujeonggwa recipe.
        row = {"market": "KR", "ingredients": ["薑黃"], "method": "薑", "flavor": "薑",
               "check": ["sugar"]}
        view = CatalogProfileView(SimpleNamespace(profile=lambda *args, **kwargs: row,
                                  trusted_dietary_policy=True), "KR")
        result = suggestions(book, {"market": "KR"}, "en",
                             rules=[constraint("allergy", "ginger", source="test")], topic="sujeonggwa",
                             catalog=catalog, profile_view=view)
        self.assertEqual([r["id"] for r in result["directions"]], ["sujeonggwa"])
        self.assertEqual(result["not_filtered"], ["ginger"])
        self.assertTrue(result["requires_menu_check"])
        self.assertEqual(result["dietary_status"], "unverified")
        self.assertEqual(result["directions"][0]["recipe"]["dietary_status"], "unverified")


if __name__ == "__main__":
    unittest.main()
