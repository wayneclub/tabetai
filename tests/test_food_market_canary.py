"""Independent pilot acceptance through public compiler and food CLI entry points.

The legacy digests pin the unmodified 6cbf9e1a baseline, all 14 markets and
all five supported display locales. The public revision field advances when
vocabulary changes; separately validate it and normalize only that field to
compare unchanged default outputs against the original digests. Local pack
fixtures are generated from existing sources, never installed or published.
"""
from contextlib import ExitStack, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai import cli
from tabetai.application.food.memory import Preferences
from tabetai.commands.arguments import parse_args
from tabetai.providers import food_release, food_trend_feed

LOCALES = ("en", "ja", "ko", "zh-TW", "zh-CN")
LEGACY = {
    "AU": ("brunch", "ace13d32868ca9d52a8e5d06b82ce050f950fc2c97d86aae430af3a342033aa5"),
    "CA": ("poutine", "db168b504001c8cb1641fa0e1e93290d685a54dd15465a48079037ff2a62c9f9"),
    "CN": ("火锅", "c3666c4cb9c813e43f747eb58d8128eec9e41668474d03e9e53c2172b3310b4c"),
    "ES": ("tapas", "0667700ee009a043990397a5e9671d5a243a514467903a5055a4e5a9e31432d6"),
    "FR": ("steak frites", "b9d2b8ea815ed93b4843a77288135d600c7219ee72b74b19db2b62fd9920166a"),
    "GB": ("fish and chips", "070cecd6adbdc7184b3861f4d2281b2b5807ca88c0b9142a929deae37cde9f3b"),
    "HK": ("點心", "9f56b099bc4b08fd8ee3ad0f27c8111fd9d21fe496e46f2a972bfd756674dd9f"),
    "IT": ("pizza", "4e152584d4caf28797c5ee65c237e59850892fc7acf52aca17875719fa9ef062"),
    "JP": ("寿司", "6b8a4765df72f9e5dd40fc93f6d33dc5cfee529a7115dc38f818cac6c6ec9f06"),
    "KR": ("고기구이", "77078ac71aac231afec4c4e546dddc888ed633b997d7d470b36fb92359635577"),
    "SG": ("Hainanese chicken rice", "ac0205e40c11f73df5475adf4262dfc1e7aa1f24949128cee0fd8725e53ac028"),
    "TH": ("ผัดไทย", "458cffe8307281447c25bc9e378a1d17cccb704bc424a42966cd6d563cd978f9"),
    "TW": ("牛肉麵", "28b4eac0f194ceb414322c6be58e67dd6fb949f3254dc6faf3fa7661bd563cc4"),
    "US": ("American BBQ", "6ec11c3e531718cbdbe1a5da2c4d8d0c1af9c784c554100a0e24ac5b8789139e"),
}
PILOTS = {
    "JP": ("sushi", "寿司", ("sushi", "寿司", "초밥", "壽司", "寿司")),
    "US": ("american_bbq", "American BBQ", ("American BBQ", "アメリカンバーベキュー", "미국식 바비큐", "美式燒烤", "美式烧烤")),
    "KR": ("korean_bbq", "고기구이", ("Korean BBQ", "韓国焼肉", "고기구이", "韓式烤肉", "韩式烤肉")),
    "TW": ("beef_noodle_soup", "牛肉麵", ("beef noodle soup", "牛肉麺", "우육면", "牛肉麵", "牛肉面")),
}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def run_food(*args):
    out = io.StringIO()
    # Neither the legacy default nor the local canary may initiate a new
    # public feed read. Local opt-in topics stay bundled-only as well.
    with ExitStack() as stack:
        stack.enter_context(patch.object(food_release, "read", side_effect=AssertionError("unexpected vocabulary feed")))
        stack.enter_context(patch.object(food_trend_feed, "read", side_effect=AssertionError("unexpected trend feed")))
        stack.enter_context(patch("socket.socket.connect", side_effect=AssertionError("unexpected network connection")))
        stack.enter_context(redirect_stdout(out))
        cli.main(["food", *args])
    return json.loads(out.getvalue())


class LegacyFoodParityTest(unittest.TestCase):
    def test_every_existing_market_and_locale_has_byte_equivalent_json_except_revision(self):
        from tabetai.domain.market_food import BUNDLED
        self.assertEqual(set(LEGACY), set(BUNDLED.markets))
        for market, (term, digest) in LEGACY.items():
            with self.subTest(market=market), patch("tabetai.application.food.market_release_reader.load_market_release", side_effect=AssertionError("unexpected local pack read")):
                outputs = [(language,
                            run_food("guide", "--market", market, "--language", language, "--no-memory"),
                            run_food("resolve", "--market", market, "--language", language,
                                     "--term", term, "--term", "火鍋", "--term", "日式火鍋",
                                     "--term", "麻辣牛肉火鍋", "--term", "柚子")) for language in LOCALES]
                for _, guide, resolve in outputs:
                    for result in (guide, resolve):
                        self.assertEqual(result["revision"], BUNDLED.revision)
                        result["revision"] = 7  # Original pinned vocabulary revision.
                self.assertEqual(hashlib.sha256(canonical(outputs)).hexdigest(), digest)


class FoodMarketCanaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.release = cls.root / "compiled"
        cls.second = cls.root / "compiled-again"
        for destination in (cls.release, cls.second):
            subprocess.run([sys.executable, str(ROOT / "tools/build_food_market_release.py"),
                            "--out", str(destination), "--sequence", "1", "--as-of", "2026-12-31T00:00:00Z"],
                           cwd=ROOT, check=True, capture_output=True)

    def ask(self, operation, market, *args, directory=None):
        return run_food(operation, "--market", market, "--market-pack-dir", str(directory or self.release), *args)

    def assert_template(self, row, market):
        recipe = row["recipe"]
        self.assertEqual(recipe["market"], market)
        self.assertEqual(recipe["scope"], "typical_example")
        self.assertEqual(recipe["dietary_status"], "unverified")
        self.assertTrue(recipe["confirm_with_venue"])
        self.assertTrue(recipe["ingredients"] and recipe["method"] and recipe["flavor"] and recipe["check"])
        for value in (row, recipe):
            self.assertFalse(set(value) & {"restaurant_id", "availability", "price", "claims", "verified_ingredients", "allergen_free"})

    def test_two_independent_builds_are_byte_identical_and_content_addressed(self):
        def tree(directory):
            return {p.relative_to(directory).as_posix(): p.read_bytes() for p in directory.rglob("*") if p.is_file()}
        first, second = tree(self.release), tree(self.second)
        self.assertEqual(first, second)
        manifest = json.loads(first["manifest.json"])
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["channel"], "local_canary")
        self.assertEqual(manifest["sequence"], 1)
        self.assertEqual(set(manifest["markets"]), set(PILOTS))
        self.assertEqual(len(first), 6)
        for path, raw in first.items():
            if path != "manifest.json":
                self.assertEqual(path, f"objects/{hashlib.sha256(raw).hexdigest()}.json")
        for reference in (manifest["global"], *manifest["markets"].values()):
            raw = first[reference["key"]]
            self.assertEqual(reference["size"], len(raw))
            self.assertEqual(reference["sha256"], hashlib.sha256(raw).hexdigest())
        baseline = ROOT / "src/tabetai/knowledge"
        vocabulary = json.loads((baseline / "food-v2.json").read_bytes())
        profiles = json.loads((baseline / "regional-profiles.json").read_bytes())
        core = json.loads(first[manifest["global"]["key"]])
        self.assertEqual(set(core), {"schema_version", "status", "vocabulary_revision", "entities", "crosswalk"})
        self.assertEqual(core["status"], "search_only")
        self.assertEqual(core["entities"], vocabulary["entities"])
        self.assertEqual(core["crosswalk"], json.loads((ROOT / "docs/development/food-id-map.json").read_bytes()))
        self.assertEqual(core["crosswalk"]["foods"]["hot_pot"]["relation"], "narrower")
        self.assertEqual(core["crosswalk"]["foods"]["beef_noodle_soup"]["relation"], "broader")
        for market, reference in manifest["markets"].items():
            self.assertIn(manifest["global"]["sha256"], reference["compatible_core_sha256"])
            overlay = json.loads(first[reference["key"]])
            self.assertEqual(overlay["recipes_scope"], "typical_example")
            self.assertEqual(overlay["dietary_status"], "unverified")
            self.assertEqual(overlay["profiles"], {key: value for key, value in profiles.items() if value["market"] == market})
            self.assertNotIn("claims", overlay)

    def test_pilot_market_identity_display_language_and_local_recipe(self):
        for market, (ident, term, labels) in PILOTS.items():
            selected_pair = set()
            for language, expected in zip(LOCALES, labels):
                with self.subTest(market=market, language=language):
                    result = self.ask("guide", market, "--language", language, "--no-memory")
                    self.assertEqual(result["source"], "local_market_pack")
                    self.assertEqual(result["evidence"], "search_only")
                    self.assertEqual(result["market_pack"]["market"], market)
                    selected_pair.add((result["market_pack"]["core_sha256"], result["market_pack"]["market_sha256"]))
                    item = result["directions"][0]
                    self.assertEqual((item["id"], item["search"], item["name"]), (ident, term, expected))
                    self.assert_template(item, market)
                    self.assertEqual(item["recipe"]["profile_source"], "market_pack")
                    matched = self.ask("resolve", market, "--language", language, "--term", expected)["matches"][0]
                    self.assertEqual((matched["entity"]["id"], matched["entity"]["name"]), (ident, expected))
            self.assertEqual(len(selected_pair), 1, "changing locale must not select a different pack")

    def test_family_variant_and_names_only_are_not_promoted(self):
        names = ("火鍋", "日式火鍋", "麻辣牛肉火鍋", "柚子", "雞排", "鹽酥雞")
        for market in PILOTS:
            with self.subTest(market=market):
                flags = [arg for term in names for arg in ("--term", term)]
                result = self.ask("resolve", market, "--language", "en", *flags)
                broad, japanese, modified, yuzu, cutlet, popcorn = result["matches"]
                self.assertEqual(broad["entity"]["id"], "hot_pot")
                self.assertEqual(japanese["entity"]["id"], "nabe")
                self.assertEqual(broad["legacy_ids"], ["dish_family:hot_pot_chinese"])
                self.assertIsNone(modified["entity"])
                self.assertEqual(modified["term"], "麻辣牛肉火鍋")
                self.assertIsNone(yuzu["entity"])
                self.assertEqual(yuzu["lexical_candidates"], [{"id": "ingredient:yuzu", "kind": "ingredient", "name": "Yuzu", "language": "en", "evidence": "names_only"}])
                self.assertEqual((cutlet["entity"]["id"], popcorn["entity"]["id"]), ("ji_pai", "popcorn_chicken"))
                self.assertNotEqual(cutlet["legacy_ids"], popcorn["legacy_ids"])
                self.assertEqual(result["evidence"], "search_only")

    def test_missing_locale_label_reports_actual_fallback_language(self):
        result = self.ask("resolve", "TW", "--language", "ko", "--term", "滷肉飯")
        row = result["matches"][0]["entity"]
        self.assertEqual((row["id"], row["name"]), ("braised_pork_rice", "braised pork rice"))
        self.assertEqual(row["name_language"], "en")

    def test_cross_market_recipe_origin_is_not_rewritten_by_destination(self):
        for market, term, origin, ident in (("JP", "牛肉麵", "TW", "beef_noodle_soup"),
                                           ("KR", "寿司", "JP", "sushi"),
                                           ("US", "고기구이", "KR", "korean_bbq"),
                                           ("TW", "American BBQ", "US", "american_bbq")):
            row = self.ask("resolve", market, "--language", "zh-TW", "--term", term)["matches"][0]["entity"]
            self.assertEqual(row["id"], ident)
            self.assert_template(row, origin)
            self.assertEqual(row["recipe"].get("profile_source", row.get("profile_source")), "bundled_cross_market")

    def test_strict_dietary_constraints_exclude_possible_concerns_not_certify_safe(self):
        for market, topic, ident, rule in (("JP", "寿司", "sushi", "fish"),
                                           ("US", "American BBQ", "american_bbq", "beef"),
                                           ("KR", "醬油蟹", "ganjang_gejang", "crab"),
                                           ("TW", "牛肉麵", "beef_noodle_soup", "beef")):
            with self.subTest(market=market):
                baseline = self.ask("guide", market, "--language", "en", "--topic", topic, "--no-memory")
                self.assertIn(ident, [row["id"] for row in baseline["directions"]])
                with TemporaryDirectory(dir=self.root) as temp:
                    directory = Path(temp)
                    preferences = directory / "prefs.json"
                    Preferences(preferences).record({"type": "allergy", "ingredient": rule})
                    restricted = self.ask("guide", market, "--language", "en", "--topic", topic, "--personalize",
                                          "--preferences", str(preferences), "--feedback-file", str(directory / "feedback.json"),
                                          "--profile-file", str(directory / "profile.json"), "--consent-file", str(directory / "consent.json"))
                self.assertTrue(restricted["requires_menu_check"])
                self.assertEqual(restricted["dietary_status"], "unverified")
                self.assertNotIn(ident, [row["id"] for row in restricted["directions"]])
                self.assertTrue(all(row["recipe"]["dietary_status"] == "unverified" for row in restricted["directions"]))
                self.assertNotIn("member:user", json.dumps(restricted))

    def test_unsupported_market_uses_explicit_bundled_fallback(self):
        result = self.ask("guide", "FR", "--language", "en", "--no-memory")
        self.assertEqual(result["source"], "bundled")
        self.assertEqual(result["market_pack"]["status"], "unsupported")
        baseline = run_food("guide", "--market", "FR", "--language", "en", "--no-memory")
        self.assertEqual({key:value for key,value in result.items() if key != "market_pack"}, baseline)

    def test_malformed_manifest_and_wrong_object_bytes_fail_closed(self):
        for failure in ("manifest", "artifact"):
            with self.subTest(failure=failure), TemporaryDirectory(dir=self.root) as temp:
                corrupt = Path(temp) / "release"
                shutil.copytree(self.release, corrupt)
                if failure == "manifest":
                    path = corrupt / "manifest.json"
                    manifest = json.loads(path.read_bytes()); manifest["schema_version"] = 999
                    path.write_bytes(canonical(manifest) + b"\n")
                else:
                    for path in (corrupt / "objects").glob("*.json"):
                        path.write_bytes(path.read_bytes()+b" ")
                result = self.ask("guide", "JP", "--language", "en", "--no-memory", directory=corrupt)
                self.assertEqual(result["source"], "bundled")
                self.assertEqual(result["market_pack"]["status"], "unavailable")
                self.assertEqual(result["directions"][0]["id"], "sushi")
                self.assertNotEqual(result["market_pack"].get("sequence"), 1)

    def test_hash_consistent_invented_profile_is_not_activated(self):
        with TemporaryDirectory(dir=self.root) as temp:
            staged = Path(temp) / "release"
            shutil.copytree(self.release, staged)
            manifest_path = staged / "manifest.json"
            manifest = json.loads(manifest_path.read_bytes())
            reference = manifest["markets"]["JP"]
            overlay = json.loads((staged / reference["key"]).read_bytes())
            overlay["profiles"]["sushi"]["ingredients"].append("UNVERIFIED FIXTURE INGREDIENT")
            raw = canonical(overlay) + b"\n"
            digest = hashlib.sha256(raw).hexdigest()
            reference.update(sha256=digest, version="sha256:"+digest, key=f"objects/{digest}.json", size=len(raw))
            (staged / reference["key"]).write_bytes(raw)
            manifest_path.write_bytes(canonical(manifest)+b"\n")
            result = self.ask("guide", "JP", "--language", "en", "--no-memory", directory=staged)
            self.assertEqual(result["source"], "bundled")
            self.assertEqual(result["market_pack"]["status"], "unavailable")
            self.assertNotIn("UNVERIFIED FIXTURE INGREDIENT", json.dumps(result))

    def test_explicit_local_flag_is_exclusive_with_legacy_refresh(self):
        with redirect_stdout(io.StringIO()), patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit):
                parse_args(["food", "guide", "--market", "JP", "--market-pack-dir", str(self.release), "--refresh"])
