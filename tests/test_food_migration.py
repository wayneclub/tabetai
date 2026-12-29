"""V1 files cross the boundary once. All emitted records and plans use V2."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import food_fixtures as fx
from tabetai.application.food.memory import Preferences
from tabetai.application.food.planning import plan, verify_plan
from tabetai.application.food.request import FoodError, Request
from tabetai.application.food.evaluation import evaluate
from tabetai.commands.food import _route
from tabetai.domain.market_food import listing_matcher
from tabetai.storage.food_index import FoodIndex
from tabetai.storage.food_knowledge import load_corpus, validate_record


class MigrationTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_existing_release_verified_before_upgrade(self):
        directory = fx.corpus(self.root)
        manifest = json.loads((directory / "manifest.json").read_text())
        self.assertEqual(manifest["schema_version"], 2)
        manifest["schema_version"] = 1
        for entry in manifest["files"]:
            path = directory / entry["path"]
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertTrue(all(row["schema_version"] == 2 for row in rows))
            path.write_text("".join(json.dumps(dict(row, schema_version=1)) + "\n" for row in rows))
            entry["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        (directory / "manifest.json").write_text(json.dumps(manifest))
        loaded = FoodIndex.open(directory, as_of=fx.NOW)
        self.assertEqual(loaded.manifest["schema_version"], 2)
        for row in fx.records()["claim"]:
            self.assertEqual(loaded.claims[row["id"]], dict(row, schema_version=2))
        path = directory / "claims.jsonl"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "Checksum"):
            load_corpus(directory)

    def test_private_file_upgrades_on_write_only(self):
        path = self.root / "memory"
        raw = json.dumps(dict(schema_version=1, preferences=[fx.wish("body")], dietary=[]))
        path.write_text(raw)
        prefs = Preferences(path, now=fx.NOW)
        self.assertEqual(prefs.show()["preferences"][0]["schema_version"], 2)
        self.assertEqual(path.read_text(), raw)
        prefs.record({"type": "allergy", "ingredient": "shrimp"})
        data = json.loads(path.read_text())
        self.assertTrue(all(x["schema_version"] == 2 for x in [data, *data["preferences"], *data["dietary"]]))

    def test_singapore_plan_and_evaluation(self):
        index = fx.index(self.root)
        ctx = fx.context(schema_version=2, market="SG", timezone="Asia/Singapore", language="ms",
                         party_size=2, meal_at="2027-01-15T15:30:00Z")
        self.assertEqual(Request(index, ctx, as_of=fx.NOW).meal.hour, 23)
        direction = fx.direction()
        direction.pop("search_terms_ja")
        direction.update(schema_version=2, search_terms=["satay"])
        provider, known = _route(ctx, None)
        made = plan(index, ctx, [direction], as_of=fx.NOW, area="Singapore", area_known=known, provider=provider)
        self.assertEqual(made["provider"], "google_maps")
        self.assertEqual(len(made["queries"]), 1)
        catalog = fx.Catalog([fx.venue(1)])
        result, *_ = evaluate(index, made, catalog=catalog, as_of=fx.NOW, area_known=known)
        self.assertEqual(result["schema_version"], 2)
        self.assertEqual((catalog.searches[0].market, catalog.searches[0].keyword), ("SG", "satay"))
        self.assertFalse(catalog.probed)
        with self.assertRaises(FoodError):
            verify_plan(index, dict(made, policy_version="food-rank-v1"))

    def test_sparse_labels_and_bad_locales(self):
        row = dict(fx.records()["entity"][0], schema_version=2, labels={"fr": "Exemple"}, aliases={})
        self.assertEqual(validate_record("entity", row), [])
        self.assertTrue(validate_record("entity", dict(row, labels={"wrong!": "x"})))
        self.assertTrue(validate_record("context", fx.context(schema_version=2, market="TW", timezone="BAD")))
        self.assertTrue(validate_record("context", fx.context(schema_version=2, market="JP", timezone="UTC")))

    def test_listing_evidence_is_specific(self):
        matches = listing_matcher("牛肉麵", "TW")
        self.assertTrue(matches({"name": "Example Beef Noodles"}))
        self.assertFalse(matches({"name": "牛排館", "keyword": "牛肉麵", "description": "牛肉麵"}))
        self.assertFalse(listing_matcher("steak", "US")({"name": "MistEak"}))
        self.assertIsNone(listing_matcher("unknown dish", "FR"))
        self.assertIsNone(listing_matcher("寿司", "JP"))
