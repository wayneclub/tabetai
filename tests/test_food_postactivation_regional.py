"""Known regional guide context and exact qualified locality routing."""
from contextlib import ExitStack, redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from food_db_compiler import compile_database
from tests.food_release_fixtures import preview_release_args
from tabetai import cli
from tabetai.application.food.memory import Preferences
from tabetai.providers import food_trend_feed
from tabetai.providers.markets import resolve_destination


def guide(*args):
    out, err = io.StringIO(), io.StringIO()
    with ExitStack() as stack:
        stack.enter_context(redirect_stdout(out)); stack.enter_context(redirect_stderr(err))
        stack.enter_context(patch.dict(os.environ, {"TABETAI_NO_CACHE": "1"}))
        stack.enter_context(patch("socket.socket.connect", side_effect=AssertionError("network forbidden")))
        stack.enter_context(patch("socket.getaddrinfo", side_effect=AssertionError("network forbidden")))
        stack.enter_context(patch.object(food_trend_feed, "read", side_effect=AssertionError("knowledge feed forbidden")))
        try:
            cli.main(["food", "guide", *map(str, args)])
        except SystemExit as error:
            if error.code not in (0, None):
                raise AssertionError(err.getvalue()) from error
    return json.loads(out.getvalue())


class FoodPostactivationRegionalTest(unittest.TestCase):
    def test_explicit_japan_uses_same_original_region_month_as_legacy(self):
        args = ("--area", "福岡", "--date", "2099-01-05", "--no-memory")
        legacy = guide(*args)
        expected_names = ["sushi", "ramen", "soba", "yakitori"]
        for locale in ("zh-TW", "en", "ja", "ko", "zh-CN"):
            with self.subTest(locale=locale):
                found = guide("--market", "JP", "--language", locale, *args)
                regional = found["regional_context"]
                self.assertEqual({k: regional[k] for k in legacy}, legacy)
                self.assertEqual({k: regional[k] for k in ("source", "scope", "evidence", "language",
                                  "translation_status", "dietary_status", "confirm_with_venue")}, {
                    "source": "bundled_japan_knowledge", "scope": "legacy_regional_context",
                    "evidence": "legacy_unreviewed", "language": "en", "translation_status": "original",
                    "dietary_status": "unverified", "confirm_with_venue": True})
                self.assertEqual([row["id"] for row in found["directions"]], expected_names)
                self.assertTrue(all(row.get("recipe", {}).get("dietary_status") == "unverified"
                                    for row in found["directions"]))
        self.assertIn("Fukuoka", guide("--market", "JP", "--language", "ko", "--area", "福岡, 日本",
                                       "--date", "2099-01-05", "--no-memory")["regional_context"]["region"])

    def test_known_unique_topic_only_no_ambiguous_or_unknown_reference(self):
        legacy = guide("--topic", "ramen")
        result = guide("--market", "JP", "--language", "zh-TW", "--topic", "ramen", "--no-memory")
        self.assertEqual({k: result["regional_context"][k] for k in ("topic", "text")}, legacy)
        # Two existing headings mention 宵夜. Preserve the actual late-night
        # directions, not a guessed single reference heading.
        ambiguous = guide("--market", "JP", "--area", "福岡", "--topic", "宵夜", "--no-memory")
        self.assertTrue(ambiguous["directions"])
        self.assertNotIn("regional_context", ambiguous)
        self.assertNotIn("regional_context", guide("--market", "JP", "--area", "見本温泉", "--no-memory"))
        self.assertNotIn("regional_context", guide("--market", "JP", "--topic", "見本の料理", "--no-memory"))
        self.assertNotIn("regional_context", guide("--market", "JP", "--no-memory"))

    def test_context_never_injected_into_restrictions_or_untrusted_preview(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            preferences = root / "prefs.json"
            Preferences(preferences).record({"type": "allergy", "ingredient": "fish"})
            args = ("--market", "JP", "--area", "福岡", "--language", "en", "--personalize",
                    "--preferences", preferences, "--feedback-file", root / "feedback.json",
                    "--profile-file", root / "profile.json", "--consent-file", root / "consent.json")
            restricted = guide(*args)
            self.assertNotIn("regional_context", restricted)
            self.assertTrue(restricted["requires_menu_check"])
            self.assertEqual(restricted["dietary_status"], "unverified")
            preview = root / "preview"; preview.mkdir()
            planned = compile_database(ROOT, **preview_release_args(ROOT))
            for name in ("food.db", "food-manifest.json"):
                (preview / name).write_bytes(planned["src/tabetai/knowledge/" + name])
            ordinary = guide("--market", "JP", "--area", "福岡", "--language", "en", "--no-memory",
                             "--knowledge-db", preview / "food.db")
            self.assertEqual(ordinary["source"], "local_preview")
            self.assertNotIn("regional_context", ordinary)
            limited = guide(*args, "--knowledge-db", preview / "food.db")
            self.assertEqual(limited["restriction_status"], "unreviewed_preview")
            self.assertFalse(limited["directions"])
            self.assertNotIn("regional_context", limited)

    def test_exact_qualified_and_native_localities_reach_existing_picks(self):
        cases = (("JP", "Nagoya, Japan", "Nagoya", "unagi"), ("JP", "名古屋, 日本", "Nagoya", "unagi"),
                 ("JP", "名古屋駅", "Nagoya", "unagi"), ("JP", "Takamatsu, Japan", "Takamatsu", "udon"),
                 ("JP", "高松市", "Takamatsu", "udon"), ("KR", "춘천시", "Chuncheon", "dakgalbi"),
                 ("TW", "桃園市", "Taoyuan", "goose_tw"), ("TW", "桃园市", "Taoyuan", "goose_tw"),
                 ("TW", "Taoyuan City", "Taoyuan", "goose_tw"), ("US", "New Orleans, LA", "New Orleans", "gumbo"),
                 ("US", "New Orleans, LA, USA", "New Orleans", "gumbo"),
                 ("US", "French Quarter, New Orleans, LA", "New Orleans", "gumbo"))
        for market, area, city, key in cases:
            with self.subTest(area=area):
                destination = resolve_destination(area, market)
                self.assertEqual((destination["market"], destination["city"], destination["area"]), (market, city, area))
                result = guide("--market", market, "--area", area, "--language", "en", "--no-memory")
                self.assertEqual((result["directions"][0]["id"], result["directions"][0]["scope"]), (key, "city"))
                self.assertEqual(result["dietary_status"], "unverified")
                if market != "JP": self.assertNotIn("regional_context", result)
        for area in ("愛知", "豊橋", "香川"):
            self.assertNotIn(resolve_destination(area, "JP")["city"], {"Nagoya", "Takamatsu"})
        for area in ("博多, 福岡", "銀座, 東京", "Nagoya, Aichi"):
            self.assertEqual(resolve_destination(area, "JP")["market"], "JP")
        self.assertEqual(resolve_destination("L.A.")["city"], "Los Angeles")
        self.assertEqual(resolve_destination("LA, CA", "US")["city"], "Los Angeles")
        self.assertEqual(resolve_destination("Perth, WA")["market"], "AU")

    def test_qualified_conflicts_and_namesakes_do_not_route(self):
        for area, market, reason in (("New Orleans, TN", "US", "destination_conflict"),
                ("French Quarter, New Orleans, TN", "US", "destination_conflict"),
                ("New Orleans, CA", "US", "destination_conflict"), ("New Orleans, Los Angeles", "US", "destination_conflict"),
                ("Los Angeles, LA", "US", "destination_conflict"), ("LA", None, "ambiguous_area"),
                ("LA", "US", "ambiguous_area"), ("Tokyo, Osaka", "JP", "destination_conflict"),
                ("東京, 大阪", "JP", "destination_conflict"), ("Taipei, Tokyo", None, "destination_conflict"),
                ("東京, 台北", None, "destination_conflict"), ("Seoul, Osaka", "KR", "destination_conflict"),
                ("Dounan", None, "ambiguous_area"), ("Xinwu", None, "ambiguous_area")):
            with self.subTest(area=area):
                with self.assertRaises(ValueError) as caught:
                    resolve_destination(area, market)
                self.assertEqual(caught.exception.payload["reason"], reason)
        self.assertEqual(resolve_destination("台東, Taiwan", "TW")["market"], "TW")


if __name__ == "__main__":
    unittest.main()
