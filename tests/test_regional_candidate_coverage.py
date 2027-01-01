"""Scoped regional lexical projections and source-backed draft authoring."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from build_regional_candidate_corpus import MARKETS, build, merge
from food_authoring_registry import load_authoring
from tabetai.application.food import world
from tabetai.domain.market_food import BUNDLED
from tabetai.storage.food_catalog import lexical_matches
from tabetai.knowledge.catalog import bundled_catalog
from tabetai.storage.food_knowledge import load_corpus, validate_corpus

CLOCK = "2027-01-01T03:00:00Z"
PRIORITY = ("JP", "US", "KR", "TW")
SECONDARY = ("HK", "SG", "TH", "CN", "FR", "GB", "IT", "ES", "CA", "AU")
SECONDARY_COUNTS = {"HK": 3, "SG": 6, "TH": 8, "CN": 5,
                    "FR": 5, "GB": 8, "IT": 7, "ES": 8, "CA": 8, "AU": 8}
SECONDARY_LABELS = {"dish_variant:pissaladiere": ("fr", "pissaladière"),
                    "beverage:yuenyeung": ("zh-HK", "鴛鴦")}


@lru_cache(maxsize=1)
def authority():
    return load_authoring(ROOT)


def ledger(market):
    path = next(p for p in authority().regional_paths if p.stem.upper() == market)
    return json.loads(path.read_text(encoding="utf-8"))


def names_before_secondary():
    from sync_food_names import compile_names

    names = compile_names(ROOT, include_parallel=False)["entities"]
    ids = {market: {row["entity_id"] for row in ledger(market)["lexical"] if row["action"] == "new"}
           for market in SECONDARY}
    admitted = set().union(*ids.values())
    previous = {key: row for key, row in names.items() if key not in admitted}
    for key, (locale, label) in SECONDARY_LABELS.items():
        if previous[key]["labels"].pop(locale) != label:
            raise AssertionError("Missing exact source-backed additive label: " + key)
    # The depth tranche separately repairs the approved taco/burrito
    # distinction. Restore exactly those old rows before checking both
    # earlier-wave fingerprints; all other bytes remain constrained.
    tacos = previous["dish_family:tacos"]
    burrito = previous["dish_variant:burrito"]
    if (tacos["labels"]["zh-TW"] != "墨西哥塔可" or tacos["labels"]["zh-CN"] != "墨西哥塔可饼"
            or tacos["aliases"] != {"en": ["Taco"], "ja": [], "ko": [], "zh-CN": [], "zh-TW": ["塔可"]}
            or burrito["aliases"]["zh-TW"] != ["墨西哥捲餅"]
            or burrito["aliases"]["zh-CN"] != ["墨西哥卷饼"]):
        raise AssertionError("Depth lexical correction changed")
    tacos["labels"].update({"zh-TW": "墨西哥捲餅", "zh-CN": "墨西哥卷饼"})
    tacos["aliases"].update({"en": ["Mexican food", "Taco"], "ja": ["メキシコ料理"],
                             "ko": ["멕시코 요리"], "zh-TW": ["墨西哥料理", "塔可", "墨西哥塔可"]})
    burrito["aliases"].update({"zh-TW": [], "zh-CN": []})
    # The new clam-soup correction removed precisely the conflated Korean
    # name. Restore only that historical erroneous value to reproduce the
    # original pre-wave fingerprints, never the current projection.
    clam = previous["dish_variant:shijimi_jiru"]
    if "ko" in clam["labels"]:
        raise AssertionError("Incorrect Korean clam soup label must stay absent")
    clam["labels"]["ko"] = "재첩국"
    return previous, ids


class RegionalCandidateTest(unittest.TestCase):
    def test_secondary_wave_preserves_priority_and_existing_records(self):
        previous, ids = names_before_secondary()
        self.assertEqual(tuple(MARKETS), PRIORITY + SECONDARY)
        self.assertEqual({m: len(rows) for m, rows in ids.items()}, SECONDARY_COUNTS)
        self.assertEqual(sum(map(len, ids.values())), 66)
        self.assertEqual(len(set().union(*ids.values())), 66)
        self.assertEqual(len(previous), 3151)
        payload = json.dumps(previous, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        self.assertEqual(sha256(payload).hexdigest(),
                         "71acc745c8f8d1f2cef37750e35ae70105e5eacfdbe2c38c2b888f63536a8128")
        for market in SECONDARY:
            data = ledger(market)
            self.assertTrue(data["claims"])
            self.assertTrue(all(row["rights"]["status"] == "reference_only" and row["content_hash"] is None
                                for row in data["sources"]))

    def test_pre_wave_lexical_records_are_preserved(self):
        # Fingerprint the 3,108 untouched records at d30bdd44. The three
        # explicitly reviewed lexical corrections are tested separately.
        # Exclude only new IDs enumerated in source-backed regional ledgers.
        names, _ = names_before_secondary()
        admitted = {row["entity_id"] for market in PRIORITY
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
        for market in MARKETS:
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
                self.assertEqual(match["status"], "resolved")
                self.assertEqual(match["candidates"], [])
                candidate = match["entity"]
                self.assertEqual(candidate["id"], bundled_catalog().by_ref(id)["canonical_id"])
                self.assertEqual(candidate["evidence"], "names_only")
                self.assertNotIn("recipe", match["entity"])
                labels = bundled_catalog().by_ref(id)["payload"]["labels"]
                if language in labels:
                    self.assertEqual(candidate["name"], labels[language])
                    self.assertEqual(candidate["name_language"], language)
                    self.assertFalse(candidate["name_fallback"])
                else:
                    self.assertEqual(candidate["name"], name)
                    self.assertEqual(candidate["name_language"], source_locale)
                    self.assertTrue(candidate["name_fallback"])
                self.assertEqual(candidate["name_source"]["evidence"], "names_only")

    def test_secondary_native_labels_and_locale_fallback(self):
        names = bundled_catalog().lexical_records()
        for market in SECONDARY:
            term = next(row for row in ledger(market)["lexical"] if row["action"] == "new")
            id = term["entity_id"]
            for language in ("en", "ja", "ko", "zh-TW", "zh-CN"):
                match, = world.resolve(BUNDLED, market, [term["name"]], language)["matches"]
                self.assertEqual(match["status"], "resolved")
                self.assertEqual(match["candidates"], [])
                candidate = match["entity"]
                self.assertEqual(candidate["id"], bundled_catalog().by_ref(id)["canonical_id"])
                self.assertEqual(candidate["evidence"], "names_only")
                self.assertNotIn("recipe", match["entity"])
                label = names[id]["labels"].get(language)
                self.assertEqual(candidate["name"], label or term["name"])
                self.assertEqual(candidate["name_language"], language if label else term["locale"])
                self.assertEqual(candidate["name_fallback"], not bool(label))

    def test_secondary_specific_names_do_not_replace_broad_foods_or_certify(self):
        cases = {
            "蝦肉燒賣": "dish_variant:shrimp_shumai_hk", "燒賣": "dish_variant:shumai",
            "雞蛋仔": "dish_variant:hk_egg_waffle", "雞蛋糕": "dish_variant:egg_waffle_tw",
            "鴛鴦": "beverage:yuenyeung", "柳州螺蛳粉": "dish_variant:liuzhou_luosifen",
            "螺蛳粉": "dish_variant:luosifen", "沙湾大盘鸡": "dish_variant:shawan_dapanji",
            "大盘鸡": "dish_variant:dapanji", "แกงมัสมั่นไก่": "dish_variant:massaman_chicken",
            "Massaman curry": "dish_variant:massaman", "pissaladière": "dish_variant:pissaladiere",
            "Pissaladiere": "dish_variant:pissaladiere", "Hokkien Mee": "dish_family:hokkien_mee",
            "Rojak": "dish_family:rojak", "Moreton Bay bug": "ingredient:moreton_bay_bug",
            "Balmain bug": "ingredient:balmain_bug", "Donair": "dish_variant:donair"}
        self.assertEqual(lexical_matches(cases), {term: [id] for term, id in cases.items()})
        for term in ("鴛鴦鍋", "鸳鸯锅", "Mandarin duck"):
            self.assertNotIn("beverage:yuenyeung", lexical_matches([term])[term])
        for market in ("HK", "TW", "CN"):
            match, = world.resolve(BUNDLED, market, ["鴛鴦"], "zh-HK")["matches"]
            candidates = match["candidates"] or [match["entity"]]
            self.assertTrue(any(row and row["evidence"] == "names_only" for row in candidates))
            if match["entity"] and match["entity"]["evidence"] == "names_only":
                self.assertNotIn("recipe", match["entity"])
        for term in ("Welsh Laverbread", "Focaccia di Recco col formaggio", "Tarta de Santiago"):
            match, = world.resolve(BUNDLED, "GB", [term], "en")["matches"]
            candidates = match["candidates"] or [match["entity"]]
            self.assertTrue(any(row and row["evidence"] == "names_only" for row in candidates))
            if match["entity"] and match["entity"]["evidence"] == "names_only":
                self.assertNotIn("recipe", match["entity"])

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
            for market in MARKETS:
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
