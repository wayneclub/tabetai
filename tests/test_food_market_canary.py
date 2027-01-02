"""Public developer build-db and actual local SQLite preview acceptance."""
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.test_food_market_runtime import run
from tests.food_release_fixtures import preview_release_args
from tabetai.application.food.memory import Preferences

ROOT = Path(__file__).resolve().parents[1]


class FoodDatabasePreviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory(); cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.first = cls.root / "first"; cls.second = cls.root / "second"
        preview = preview_release_args(ROOT, sequence_offset=2)
        cls.sequence = preview["sequence"]
        for directory in (cls.first, cls.second):
            subprocess.run([sys.executable, str(ROOT / "tools/food_knowledge.py"), "build-db", "--out", str(directory),
                            "--sequence", str(cls.sequence), "--as-of", preview["built_at"]], cwd=ROOT, check=True, capture_output=True)
        cls.db = cls.first / "food.db"

    def ask(self, operation, market, *args, directory=None):
        return run(operation, "--market", market, *args, "--knowledge-db", (directory or self.first) / "food.db")

    def test_two_developer_builds_are_byte_identical_one_db_and_manifest(self):
        self.assertEqual(sorted(p.name for p in self.first.iterdir()), ["food-manifest.json", "food.db"])
        for name in ("food.db", "food-manifest.json"):
            self.assertEqual((self.first / name).read_bytes(), (self.second / name).read_bytes())
        manifest = json.loads((self.first / "food-manifest.json").read_bytes())
        self.assertEqual((manifest["schema_version"], manifest["channel"], manifest["sequence"]), (2, "local_preview", self.sequence))
        self.assertEqual(manifest["db"]["sha256"], sha256(self.db.read_bytes()).hexdigest())
        self.assertEqual(manifest["db"]["size"], self.db.stat().st_size)
        self.assertEqual(len(manifest["db"]["semantic_sha256"]), 64)

    def test_native_core_and_cross_origin_example_explicitly_unverified(self):
        for market, ident, origin in (("JP", "american_bbq", "US"), ("KR", "sushi", "JP"),
                                      ("US", "korean_bbq", "KR"), ("TW", "nabe", "JP")):
            row = self.ask("resolve", market, "--language", "zh-TW", "--term", ident)["matches"][0]["entity"]
            self.assertEqual(row["id"], ident)
            recipe = row["recipe"]
            self.assertEqual((recipe["market"], recipe["profile_source"], recipe["scope"], recipe["dietary_status"]),
                             (origin, "same_release_cross_market", "typical_example", "unverified"))
            self.assertTrue(recipe["confirm_with_venue"])
            self.assertFalse(set(recipe) & {"restaurant_id", "availability", "price", "claims", "allergen_free"})

    def test_all_supported_markets_in_preview_and_dietary_fail_closed(self):
        result = self.ask("guide", "FR", "--language", "en", "--no-memory")
        self.assertEqual((result["source"], result["knowledge"]["status"]), ("local_preview", "activated"))
        for market, topic, rule in (("JP", "寿司", "fish"), ("US", "American BBQ", "beef"),
                                    ("KR", "醬油蟹", "crab"), ("TW", "牛肉麵", "beef")):
            with self.subTest(market=market), TemporaryDirectory(dir=self.root) as temp:
                directory = Path(temp); preferences = directory / "prefs.json"
                Preferences(preferences).record({"type": "allergy", "ingredient": rule})
                result = self.ask("guide", market, "--language", "en", "--topic", topic, "--personalize",
                                  "--preferences", preferences, "--feedback-file", directory / "feedback.json",
                                  "--profile-file", directory / "profile.json", "--consent-file", directory / "consent.json")
                self.assertEqual((result["status"], result["restriction_status"], result["directions"]),
                                 ("no_match", "unreviewed_preview", []))
                self.assertTrue(result["requires_menu_check"])
                self.assertNotIn("member:user", json.dumps(result))

    def test_malformed_manifest_wrong_db_and_withdrawal_fail_closed(self):
        for failure in ("manifest", "db", "withdrawal"):
            with self.subTest(failure=failure), TemporaryDirectory(dir=self.root) as temp:
                directory = Path(temp) / "preview"; copytree(self.first, directory)
                path = directory / "food-manifest.json"
                if failure == "db": (directory / "food.db").write_bytes(b"corrupt")
                else:
                    manifest = json.loads(path.read_bytes())
                    if failure == "manifest": manifest["schema_version"] = 999
                    else: manifest["withdrawals"] = [manifest["db"]["sha256"]]
                    path.write_text(json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n")
                result = self.ask("guide", "JP", "--language", "en", "--no-memory", directory=directory)
                self.assertEqual((result["source"], result["knowledge"]["status"]), ("bundled", "unavailable"))
                self.assertEqual(result["directions"][0]["id"], "sushi")

    def test_only_explicit_cache_persists_and_no_cache_stays_ephemeral(self):
        with TemporaryDirectory(dir=self.root) as temp, patch.dict("os.environ", {"TABETAI_NO_CACHE": "0"}):
            directory = Path(temp)
            self.assertEqual(self.ask("resolve", "TW", "--term", "nabe")["knowledge"]["status"], "activated")
            self.assertEqual(list(directory.iterdir()), [])
            disabled = directory / "disabled"
            with patch.dict("os.environ", {"TABETAI_NO_CACHE": "1"}):
                result = self.ask("resolve", "TW", "--term", "nabe", "--knowledge-cache", disabled)
            self.assertEqual(result["knowledge"]["status"], "activated")
            self.assertFalse(disabled.exists())
            cache = directory / "enabled"
            self.assertEqual(self.ask("resolve", "TW", "--term", "nabe", "--knowledge-cache", cache)["knowledge"]["status"], "activated")
            self.assertTrue(cache.is_dir())
            hit = self.ask("resolve", "TW", "--term", "nabe", "--knowledge-cache", cache)
            self.assertEqual(hit["knowledge"]["status"], "not_modified")
            self.assertEqual(hit["knowledge"]["db_sha256"], sha256(self.db.read_bytes()).hexdigest())
