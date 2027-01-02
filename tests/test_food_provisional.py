"""Separate installed-only provisional partition; no production review promotion."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from food_authoring_registry import AUTHORITY
from food_db_compiler import DB_PATH, MANIFEST_PATH, compile_database, check_database
from test_food_claim_projection import ledger, enable_fixture
from tabetai.knowledge import catalog as catalog_module
from tabetai.knowledge.catalog import KnowledgeCatalog
from tabetai.knowledge.db_schema import CatalogError, canonical_bytes, parse_manifest, semantic_hash
from tabetai.knowledge.provisional import project_ledgers, validate_payload
from tabetai.storage.food_repository import FoodRepository

BUILD = "2027-01-03T00:00:00Z"
NOW = "2027-01-04T00:00:00Z"
END = "2027-06-01T00:00:00Z"
SCOPE = "place:jp:_:tokyo"
SUBJECT = "dish_family:ramen"
REFS = {SUBJECT: "ramen"}


def fixture():
    """Independent fictional rights declarations exclusively for tests."""
    sample = ledger()
    source = deepcopy(sample["sources"][0])
    source["id"] = source["evidence_group"] = "source:fixture:provisional"
    source.update(kind="official", content_hash=None)
    source["rights"].update(status="reference_only", terms_url="https://example.invalid/terms")
    claim = deepcopy(sample["claims"][0])
    claim.update(id="claim:fixture:provisional", source_ids=[source["id"]],
                 evidence_group=source["id"], evidence=[{"source_id":source["id"],"locator":"Fictional section"}],
                 review_status="draft", reviewed_at=None, reviewer=None, verified_at=None, confidence="tentative")
    claim["scope"].update(region_ids=[SCOPE], months=[1, 3])
    admission = admit(claim, source)
    return claim, source, admission


def admit(claim, source):
    return {"claim_id": claim["id"], "claim_sha256": sha256(canonical_bytes(claim)).hexdigest(),
            "source_sha256": {source["id"]:sha256(canonical_bytes(source)).hexdigest()},
            "checked_at":"2027-01-02T04:00:00Z", "valid_until":END,
            "rights":[{"source_id":source["id"],"basis":"open_license",
                       "terms_url":source["rights"]["terms_url"],"evidence":"Fictional open license test"}]}


def project(claim, source, admission):
    return project_ledgers([{"schema_version":1,"status":"provisional","market":"JP","claims":[admission]}],
                           {"JP":{"claims":[claim],"sources":[source]}}, REFS, BUILD)


def enable_provisional(checkout):
    authority = checkout / AUTHORITY
    manifest_path = authority / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["release"].update(sequence=3, built_at=BUILD)
    # Replace the test fixture's production draft admissions, not any real rows.
    for name in manifest.get("provisional_claims", ()):
        (authority / name).unlink()
    manifest["provisional_claims"] = ["provisional-claims/fixture.json"]
    manifest_path.write_bytes(canonical_bytes(manifest))
    claim, source, admission = fixture()
    path = authority / "regional-candidates/jp.json"
    regional = json.loads(path.read_bytes())
    regional["claims"].append(claim); regional["sources"].append(source)
    path.write_bytes(canonical_bytes(regional))
    path = authority / "provisional-claims/fixture.json"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(canonical_bytes({"schema_version":1,"status":"provisional","market":"JP","claims":[admission]}))


class ProvisionalTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.checkout = Path(cls.folder.name) / "checkout"
        copytree(ROOT / AUTHORITY, cls.checkout / AUTHORITY)
        enable_provisional(cls.checkout)
        cls.v2 = compile_database(cls.checkout)
        enable_fixture(cls.checkout)
        cls.v3 = compile_database(cls.checkout)

    def _installed(self, assets):
        path = self.checkout / DB_PATH
        for key, raw in assets.items():
            target = self.checkout / key
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        with patch.object(catalog_module, "ROOT", path.parent):
            return KnowledgeCatalog(path.parent)

    def test_exact_projection_draft_and_source_rights_unchanged(self):
        claim, source, admission = fixture()
        payload = project(claim, source, admission)["provisional_context:JP"]
        row, = payload["records"]
        self.assertEqual(row["claim"], claim)
        self.assertEqual(row["sources"], [source])
        self.assertEqual(row["canonical_subject"], "ramen")
        self.assertEqual(row["admission"], admission)
        validate_payload(payload, REFS, "JP", BUILD)

    def test_fail_closed_on_digest_review_rights_scope_and_unsafe_predicate(self):
        for mutate in (
            lambda c,s,a: a.update(claim_sha256="0"*64),
            lambda c,s,a: c.update(review_status="reviewed"),
            lambda c,s,a: c.update(assertion="disputed"),
            lambda c,s,a: c.update(predicate="has_sensory_profile"),
            lambda c,s,a: c.update(subject="dish_variant:unknown"),
            lambda c,s,a: c.update(subject="beverage:fixture"),
            lambda c,s,a: c["freshness"].update(layer="trend"),
            lambda c,s,a: c["scope"].update(region_ids=["place:kr:_:seoul"]),
            lambda c,s,a: c["scope"].update(months=[3]),
            lambda c,s,a: s.update(kind="venue"),
            lambda c,s,a: s["rights"].update(status="quarantined"),
            lambda c,s,a: s["rights"].update(checked_at=None),
            lambda c,s,a: a["rights"][0].update(terms_url="https://example.invalid/unrelated"),
            lambda c,s,a: a.update(valid_until="2027-01-01T00:00:00Z"),
        ):
            claim, source, admission = fixture()
            mutate(claim, source, admission)
            # Re-sign changed rows for semantic checks, not just the hash test.
            if admission["claim_sha256"] != "0"*64:
                admission["claim_sha256"] = sha256(canonical_bytes(claim)).hexdigest()
            admission["source_sha256"] = {source["id"]:sha256(canonical_bytes(source)).hexdigest()}
            with self.subTest(mutate=mutate), self.assertRaises((CatalogError, ValueError)):
                project(claim, source, admission)

    def test_installed_v2_and_v3_separate_authority_queries_and_scopes(self):
        for version, assets in ((2,self.v2),(3,self.v3)):
            with self.subTest(version=version), self._installed(assets) as cat:
                repo = FoodRepository(cat)
                self.assertEqual(cat.schema_version,version)
                self.assertEqual(cat.trusted_reviewed_claims,version == 3)
                args = {"month":1,"region_ids":(SCOPE,),"year":2027}
                observation, = repo.provisional_context_claims("JP",NOW,**args)
                self.assertEqual(observation.evidence_tier,"provisional")
                self.assertEqual(observation.claim["review_status"],"draft")
                self.assertEqual(observation.release_sha256,cat.db_sha256)
                self.assertFalse(hasattr(observation,"receipt_reviewer"))
                self.assertNotIn(observation.claim["id"],{r.claim["id"] for r in repo.claims(subject="ramen",market="JP",as_of=NOW)})
                self.assertNotIn("provisional_context:JP",cat.context())
                for bad in ({"month":2},{"region_ids":()},{"region_ids":("place:jp:_:osaka",)},{"year":2026},{"year":None}):
                    self.assertEqual(repo.provisional_context_claims("JP",NOW,**{**args,**bad}),())
                self.assertEqual(repo.provisional_context_claims("JP",END,**args),())
                self.assertEqual(repo.provisional_context_claims("JP","2027-01-01T00:00:00Z",**args),())
                self.assertEqual(repo.provisional_context_claims("KR",NOW,**args),())
                with self.assertRaises(CatalogError):
                    repo.provisional_context_claims("JP",NOW,**args,limit=65)

    def test_preview_and_withdrawal_fail_closed_even_with_valid_partition(self):
        for assets in (self.v2,self.v3):
            withdrawn = set()
            def authorize(digest):
                if digest in withdrawn:
                    raise CatalogError("withdrawn")
            with KnowledgeCatalog.from_bytes(assets[MANIFEST_PATH],assets[DB_PATH],
                    expected_channel="bundled",authorize=authorize) as cat:
                self.assertFalse(cat.trusted_provisional_claims)
                self.assertEqual(cat.provisional_context_claims("JP",NOW,month=1,region_ids=(SCOPE,),year=2027),())
                withdrawn.add(cat.db_sha256)
                with self.assertRaisesRegex(CatalogError,"withdrawn"):
                    cat.provisional_context_claims("JP",NOW)

    def test_preview_recomputed_blob_and_semantic_hash_cannot_forge_projection(self):
        # Neither an internally consistent manifest nor external bytes can
        # make a changed draft or forged canonical binding trustworthy.
        with sqlite3.connect(":memory:") as db:
            db.deserialize(self.v2[DB_PATH])
            key = "provisional_context:JP"
            payload = json.loads(db.execute("SELECT payload FROM context WHERE name=?", (key,)).fetchone()[0])
            payload["records"][0]["canonical_subject"] = "sushi"
            db.execute("UPDATE context SET payload=? WHERE name=?", (json.dumps(payload),key))
            semantic = semantic_hash(db)
            db.execute("UPDATE meta SET value=? WHERE key='semantic_sha256'", (json.dumps(semantic),))
            db.commit()
            raw = db.serialize()
        manifest = parse_manifest(self.v2[MANIFEST_PATH])
        manifest["db"].update(size=len(raw),sha256=sha256(raw).hexdigest(),semantic_sha256=semantic)
        with self.assertRaisesRegex(CatalogError,"provisional projection"):
            KnowledgeCatalog.from_bytes(canonical_bytes(manifest),raw,expected_channel="bundled")
