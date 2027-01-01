"""Scoped regional lexical projections and source-backed draft authoring."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from build_regional_candidate_corpus import build, merge
from tabetai.application.food import world
from tabetai.domain.market_food import BUNDLED
from tabetai.storage.food_catalog import lexical_matches
from tabetai.storage.food_knowledge import load_corpus, validate_corpus

CLOCK = "2027-01-01T03:00:00Z"


def ledger(market):
    return json.loads((ROOT / "editorial/regional-candidates" / (market.lower() + ".json")).read_text())


class RegionalCandidateTest(unittest.TestCase):
    def test_pre_wave_lexical_records_are_preserved(self):
        # Fingerprint the 3,108 untouched records at d30bdd44. The three
        # explicitly reviewed lexical corrections are tested separately.
        # Exclude only new IDs enumerated in source-backed regional ledgers.
        names = json.loads((ROOT / "src/tabetai/knowledge/food_names.json").read_text())["entities"]
        admitted = {row["entity_id"] for market in ("JP", "US", "KR", "TW")
                    for row in ledger(market)["lexical"] if row["action"] == "new"}
        corrected = {"dish_family:karaage", "dish_family:miso_soup", "dish_variant:chan_chan_yaki"}
        untouched = {key: row for key, row in names.items() if key not in admitted | corrected}
        self.assertEqual(len(admitted), 40)
        self.assertEqual(len(untouched), 3108)
        payload = json.dumps(untouched, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":")).encode()
        self.assertEqual(sha256(payload).hexdigest(),
                         "d46d0eccf21d895c59da8f24f25025e1315e7b6b02286816d0b94f5c0b8548f3")
        for key in admitted:
            self.assertTrue(names[key]["labels"])
            self.assertTrue(set(names[key]) == {"labels", "aliases"})

    def test_every_admitted_name_has_one_identity_and_a_source(self):
        for market in ("JP", "US", "KR", "TW"):
            data = ledger(market)
            source_ids = {r["id"] for r in data["sources"]}
            for row in data["lexical"]:
                self.assertIn(row["source_id"], source_ids)
                self.assertEqual(lexical_matches([row["name"]])[row["name"]], [row["entity_id"]], row)
        self.assertEqual(lexical_matches(["鬼頭刀", "Dolphinfish", "Mahi mahi"]),
                         {key: ["ingredient:dolphinfish"] for key in ("鬼頭刀", "Dolphinfish", "Mahi mahi")})

    def test_missing_locale_uses_named_fallback_not_a_translation(self):
        for market, term, id, source_locale, name in (
                ("JP", "ソーミンタシヤー", "dish_variant:somin_tashiya", "ja", "ソーミンタシヤー"),
                ("KR", "고기국수", "dish_variant:gogiguksu", "ko", "고기국수"),
                ("TW", "粄條", "dish_variant:hakka_ban_tiao", "zh-TW", "粄條"),
                ("US", "poi", "dish_variant:poi", "en", "poi")):
            for language in ("en", "ja", "ko", "zh-TW", "zh-CN"):
                match, = world.resolve(BUNDLED, market, [term], language)["matches"]
                self.assertIsNone(match["entity"])
                self.assertEqual(match["legacy_ids"], [id])
                candidate, = match["lexical_candidates"]
                self.assertEqual(candidate["evidence"], "names_only")
                if language == source_locale:
                    self.assertEqual(candidate["name"], name)
                    self.assertEqual(candidate["language"], source_locale)
                    self.assertNotIn("fallback_name", candidate)
                else:
                    self.assertIsNone(candidate["name"])
                    self.assertIsNone(candidate["language"])
                    self.assertEqual(candidate["fallback_name"], name)
                    self.assertEqual(candidate["fallback_language"], source_locale)

    def test_scoped_alias_repairs_do_not_reclassify_broad_concepts(self):
        names = lexical_matches(["fried chicken", "唐揚げ", "豚汁", "Tonjiru", "味噌汁"])
        self.assertNotIn("dish_family:karaage", names["fried chicken"])
        self.assertEqual(names["唐揚げ"], ["dish_family:karaage"])
        self.assertEqual(names["豚汁"], ["dish_variant:tonjiru"])
        self.assertEqual(names["Tonjiru"], ["dish_variant:tonjiru"])
        self.assertEqual(names["味噌汁"], ["dish_family:miso_soup"])
        self.assertEqual(BUNDLED.identify("fried chicken", "US"), "fried_chicken")
        # The prior approved search pack itself is untouched.

    def test_draft_round_trip_and_publish_gate(self):
        with TemporaryDirectory() as folder:
            out = Path(folder) / "regional"
            result = build(out, as_of=CLOCK)
            self.assertTrue(result["valid"], result["errors"])
            manifest, records = load_corpus(out)
            self.assertEqual(manifest["status"], "quarantine")
            claims = {c["id"]: c for c in records["claim"]}
            entities = {e["id"]: e for e in records["entity"]}
            for market in ("JP", "US", "KR", "TW"):
                data = ledger(market)
                for row in data["claims"]:
                    self.assertEqual(claims[row["id"]], row)
                    self.assertEqual(row["review_status"], "draft")
                    self.assertIsNone(row["verified_at"])
                    self.assertIsNone(row["reviewer"])
                for row in data["lexical"]:
                    self.assertIn(row["source_id"], entities[row["entity_id"]]["source_ids"])
            published = validate_corpus(out, as_of=CLOCK, publish=True)
            self.assertFalse(published["valid"])
            sample = ledger("JP")["claims"][0]["id"]
            self.assertTrue(any(e.get("id") == sample and e.get("code") == "not_publishable" for e in published["errors"]))

    def test_missing_name_or_metadata_only_source_is_rejected(self):
        data = ledger("US")
        # Only explicitly licensed catalogue metadata has redistribution
        # scope; it cannot support a record until its content is acquired.
        metadata = next(s for s in data["sources"] if s["id"] == "source:regional:us:fdc")
        source = next(s for s in data["sources"] if s["id"] == "source:regional:us:hawaii-tradition")
        row = {"entity_id": "dish_variant:poi", "locale": "en", "name": "poi",
               "action": "new", "source_id": metadata["id"], "locator": "not a food record"}
        compact = {"schema_version": 1, "market": "US", "status": "draft", "sources": [metadata],
                   "entities": [], "claims": [], "lexical": [row]}
        with self.assertRaisesRegex(ValueError, "catalogue metadata"):
            merge({"entity": []}, [compact])
        compact["sources"] = [source]
        compact["lexical"][0]["source_id"] = source["id"]
        with self.assertRaisesRegex(ValueError, "Candidate name missing"):
            merge({"entity": [{"id": "dish_variant:poi", "labels": {"en": "different"},
                               "aliases": {}, "source_ids": []}]}, [compact])
        changed = deepcopy(data)
        changed["claims"][0]["reviewer"] = "invalid-attestation"
        with self.assertRaisesRegex(ValueError, "review"):
            merge({"entity": []}, [changed])
