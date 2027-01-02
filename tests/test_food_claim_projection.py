"""Synthetic reviewed-ledger compiler/reader tests; no production claim promotion."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copytree, ignore_patterns
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from food_authoring_registry import AUTHORITY
from food_db_compiler import DB_PATH, MANIFEST_PATH, WORKER_PATH, compile_database, check_database
from tabetai.knowledge import catalog as catalog_module
from tabetai.knowledge.catalog import KnowledgeCatalog, bundled_catalog
from tabetai.knowledge.claims import REVIEW_CHECKS, project_ledgers, review_inventory
from tabetai.knowledge.db_schema import CatalogError, canonical_bytes, parse_manifest, semantic_hash
from tabetai.storage.food_repository import FoodRepository

BUILD = "2027-01-03T00:00:00Z"
NOW = "2027-01-04T00:00:00Z"
END = "2027-12-01T00:00:00Z"
SUBJECT = "dish_family:ramen"
OBJECT = "context_concept:family_restaurant"
SOURCE = "source:fixture:reviewed"
SCOPE = "place:fixture_region"


def ledger():
    """A test-only claim about real lexical IDs; the assertion itself is fictional."""
    source = {
        "schema_version": 2, "id": SOURCE, "kind": "publication", "publisher": "Fictional test publisher",
        "title": "Synthetic fixture", "url": "https://example.invalid/fixture", "language": "en",
        "retrieved_at": "2027-01-01T00:00:00Z", "published_at": None,
        "content_hash": sha256(b"fictional fixture").hexdigest(),
        "rights": {"status": "redistribution_approved", "terms_url": None,
                   "checked_at": "2027-01-01T00:00:00Z", "attribution": "Synthetic test only"},
        "evidence_group": SOURCE,
    }
    common = {
        "source_ids": [SOURCE], "verified_at": "2027-01-02T00:00:00Z",
        "reviewed_at": "2027-01-02T01:00:00Z", "reviewer": "reviewer:fictional_test",
        "review_status": "reviewed", "evidence": [{"source_id": SOURCE, "locator": "synthetic section 1"}],
    }
    claim = {
        **common, "schema_version": 2, "id": "claim:fixture:season", "subject": SUBJECT,
        "predicate": "seasonal_window", "value": {"kind": "season", "season_type": "cultural",
            "months": [1, 2], "regional_offset_days": None, "supply": "unknown"},
        "scope": {"region_ids": [SCOPE, "place:fixture_neighbor"], "months": [1, 3], "year": 2027,
                  "conditions": []},
        "exceptions": [], "freshness": {"layer": "static", "expires_at": END, "next_review_at": None},
        "confidence": "supported", "assertion": "typical", "basis": "source_statement",
        "evidence_group": SOURCE, "supersedes": [], "legacy": None,
    }
    contextual = {
        **deepcopy(claim), "id": "claim:fixture:context", "predicate": "contextual_affinity",
        "value": {"kind": "entity_ref", "entity_id": OBJECT},
        "scope": {"region_ids": [], "months": [], "year": None,
                  "conditions": [{"intent_path": "/weather/temperature_c", "operator": "lte", "value": 8}]},
    }
    trend = {
        **common, "id": "trend:fixture:search", "entity_id": SUBJECT, "region_id": SCOPE,
        "metric": "search_interest_index", "basis": "search_interest", "unit": "index", "value": 37,
        "coverage": "Fictional index; not actual sales or customers",
        "window_start": "2026-12-01T00:00:00Z", "window_end": "2026-12-31T00:00:00Z",
        "observed_at": "2027-01-01T00:00:00Z", "expires_at": END,
    }
    return acceptance({"schema_version": 1, "status": "reviewed", "market": "JP", "sources": [source],
            "claims": [claim, contextual], "trends": [trend]})


def acceptance(row):
    # Test-only, never a developer production receipt generator.
    row["review_receipt"] = {"schema_version": 1, "reviewer": "reviewer:fictional_test",
                             "reviewed_at": "2027-01-02T03:00:00Z", "checks": list(REVIEW_CHECKS),
                             **review_inventory(row)}
    return row


def enable_fixture(checkout):
    authority = checkout / AUTHORITY
    manifest_path = authority / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["release"].update(schema_version=3, sequence=3, built_at=BUILD)
    manifest["reviewed_claims"] = ["reviewed-claims/fixture-au.json", "reviewed-claims/fixture.json"]
    manifest_path.write_bytes(canonical_bytes(manifest))
    target = authority / "reviewed-claims/fixture.json"
    target.parent.mkdir()
    target.write_bytes(canonical_bytes(ledger()))
    au = ledger()
    row = au["claims"][1]
    row["id"] = "claim:fixture:au-context"
    row["scope"]["region_ids"] = ["place:au:nsw:sydney"]
    row["scope"]["conditions"][0].update(operator="gte", value=30)
    au.update(market="AU", claims=[row], trends=[])
    (target.parent / "fixture-au.json").write_bytes(canonical_bytes(acceptance(au)))


class ReviewedClaimTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.checkout = Path(cls.folder.name) / "checkout"
        copytree(ROOT / AUTHORITY, cls.checkout / AUTHORITY)
        enable_fixture(cls.checkout)
        cls.planned = compile_database(cls.checkout)
        for path, raw in cls.planned.items():
            target = cls.checkout / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        cls.manifest = parse_manifest(cls.planned[MANIFEST_PATH])
        with sqlite3.connect(cls.checkout / DB_PATH) as db:
            cls.refs = dict(db.execute("SELECT id,canonical_pk FROM ref"))
            cls.subject = db.execute("SELECT id FROM entity WHERE pk=?", (cls.refs[SUBJECT],)).fetchone()[0]
            cls.object = db.execute("SELECT id FROM entity WHERE pk=?", (cls.refs[OBJECT],)).fetchone()[0]

    def _installed(self):
        # Test-only installed-root substitution, after the actual compiler
        # validated input and bytes. Never expose a preview as reviewed.
        path = self.checkout / DB_PATH
        with patch.object(catalog_module, "ROOT", path.parent):
            return KnowledgeCatalog(path.parent)

    def test_v2_fallback_and_existing_artifact_parity(self):
        cat = bundled_catalog()
        self.assertEqual(cat.schema_version, 2)
        self.assertFalse(cat.trusted_reviewed_claims)
        repo = FoodRepository(cat)
        self.assertEqual(repo.claims(subject="ramen", market="JP", as_of=NOW), ())
        self.assertEqual(repo.context_claims("JP", NOW), ())
        self.assertEqual(repo.trends("JP", NOW), ())
        self.assertEqual(check_database(ROOT), [])

    def test_compiler_output_and_canonical_scope_projection(self):
        self.assertEqual(self.manifest["schema_version"], 3)
        self.assertEqual(self.manifest["db"]["sha256"], sha256(self.planned[DB_PATH]).hexdigest())
        self.assertEqual(check_database(self.checkout, planned=self.planned), [])
        self.assertEqual(check_database(self.checkout), [])
        with sqlite3.connect(self.checkout / DB_PATH) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (3,))
            self.assertEqual(db.execute("SELECT count(*) FROM source").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT count(*) FROM claim").fetchone(), (3,))
            self.assertEqual(db.execute("SELECT month,region_id FROM context_link WHERE claim_id='claim:fixture:season' ORDER BY region_id").fetchall(),
                             [(1, "place:fixture_neighbor"), (1, SCOPE)])
            self.assertEqual(semantic_hash(db), self.manifest["db"]["semantic_sha256"])
            self.assertTrue(any("claim_subject" in row[-1] for row in db.execute(
                "EXPLAIN QUERY PLAN SELECT id FROM claim WHERE subject_pk=? AND market=? AND predicate=?",
                (self.refs[SUBJECT], "JP", "seasonal_window"))))
            self.assertTrue(any("PRIMARY KEY" in row[-1] for row in db.execute(
                "EXPLAIN QUERY PLAN SELECT claim_id FROM context_link WHERE market=? AND predicate=? AND month=? AND region_id=?",
                ("JP", "seasonal_window", 1, SCOPE))))

    def test_preview_never_promotes_and_withdrawal_checked_on_empty(self):
        withdrawn = set()
        def authorize(digest):
            if digest in withdrawn:
                raise CatalogError("database withdrawn")
        with KnowledgeCatalog.from_bytes(self.planned[MANIFEST_PATH], self.planned[DB_PATH],
                                         expected_channel="bundled", authorize=authorize) as cat:
            repo = FoodRepository(cat)
            self.assertFalse(cat.trusted_reviewed_claims)
            self.assertEqual(repo.claims(subject=self.subject, market="JP", as_of=NOW), ())
            self.assertEqual(repo.context_claims("JP", NOW, month=1, region_ids=(SCOPE,), year=2027), ())
            self.assertEqual(repo.trends("JP", NOW, region_id=SCOPE), ())
            self.assertTrue(cat.by_ref(SUBJECT))
            withdrawn.add(cat.db_sha256)
            with self.assertRaisesRegex(CatalogError, "withdrawn"):
                repo.context_claims("JP", NOW)

    def test_reviewed_query_provenance_scope_freshness_and_limits(self):
        with self._installed() as cat:
            repo = FoodRepository(cat)
            self.assertTrue(cat.trusted_reviewed_claims)
            hits = repo.claims(subject=self.subject, predicate="seasonal_window", market="JP", as_of=NOW)
            self.assertEqual(len(hits), 1)
            result = hits[0]
            self.assertEqual(result.claim["subject"], SUBJECT)
            self.assertEqual(result.canonical_subject, self.subject)
            self.assertIsNone(result.canonical_object)
            self.assertEqual(result.sources[0]["id"], SOURCE)
            self.assertEqual(result.release_sha256, cat.db_sha256)
            self.assertEqual(result.receipt_reviewer, "reviewer:fictional_test")
            self.assertEqual(result.receipt_reviewed_at, "2027-01-02T03:00:00.000000+00:00")
            self.assertEqual(len(result.receipt_sha256), 64)
            self.assertEqual(result.scope["region_ids"], [SCOPE, "place:fixture_neighbor"])
            self.assertEqual(len(repo.claims(object_id=self.object, market="JP", as_of=NOW)), 1)
            self.assertEqual(repo.claims(subject=self.subject, market="KR", as_of=NOW), ())
            self.assertEqual(repo.claims(subject=self.subject, market="JP", as_of=END), ())
            self.assertEqual(repo.claims(subject=self.subject, market="JP", as_of="2027-01-01T12:00:00Z"), ())
            self.assertEqual(repo.claims(subject=self.subject, market="JP", as_of="2027-01-02T02:00:00Z"), ())
            self.assertEqual(len(repo.claims(subject=self.subject, market="JP", as_of=NOW, limit=1)), 1)
            for keyword in ({"month": 2, "year": 2027, "region_ids": (SCOPE,)},
                            {"month": 1, "year": 2026, "region_ids": (SCOPE,)},
                            {"month": 1, "year": 2027, "region_ids": ()},
                            {"month": 1, "year": 2027, "region_ids": ("place:other",)},
                            {"month": 1, "region_ids": (SCOPE,)}, {"year": 2027, "region_ids": (SCOPE,)}):
                self.assertEqual(repo.context_claims("JP", NOW, predicates=("seasonal_window",), **keyword), ())
            self.assertEqual(len(repo.context_claims("JP", NOW, predicates=("seasonal_window",),
                month=1, year=2027, region_ids=(SCOPE, "place:fixture_neighbor"))), 1)
            self.assertEqual(len(repo.context_claims("JP", NOW)), 1)
            self.assertEqual(repo.trends("JP", NOW), ())
            trend, = repo.trends("JP", NOW, region_id=SCOPE)
            self.assertEqual(trend.trend["basis"], "search_interest")
            self.assertEqual(trend.trend["value"], 37)
            self.assertEqual(repo.trends("JP", END, region_id=SCOPE), ())
            self.assertEqual(repo.trends("KR", NOW, region_id=SCOPE), ())
            au, = repo.context_claims("AU", NOW, month=1, year=2027, region_ids=("place:au:nsw:sydney",))
            self.assertEqual(au.canonical_subject, "ramen")
            for kwargs in ({"limit": 0}, {"limit": 65}, {"limit": True}, {"limit": 1.5}):
                with self.assertRaises(CatalogError):
                    repo.claims(subject=self.subject, market="JP", as_of=NOW, **kwargs)
            with self.assertRaises(CatalogError):
                repo.claims(market="JP", as_of=NOW)
            with self.assertRaises(CatalogError):
                repo.context_claims("JP", NOW, region_ids=("Tokyo",))
            with self.assertRaises(CatalogError):
                repo.context_claims("JP", NOW, predicates=("select",))

    def test_draft_rights_metadata_scope_and_sources_rejected(self):
        edits = (
            lambda r: r.update(status="draft"),
            lambda r: r["claims"][0].update(review_status="draft"),
            lambda r: r["claims"][0].update(reviewer=None),
            lambda r: r["claims"][0].update(reviewed_at="2027-01-04T00:00:00Z"),
            lambda r: r["sources"][0]["rights"].update(status="reference_only"),
            lambda r: r["sources"][0].update(content_hash=None),
            lambda r: r["claims"][0].update(basis="recipe_inference"),
            lambda r: r["claims"][0].update(confidence="tentative"),
            lambda r: r["claims"][0].update(subject="dish_family:unknown"),
            lambda r: r["claims"][0]["scope"].update(region_ids=["Tokyo"]),
            lambda r: r["claims"][0]["scope"].update(months=[3]),
            lambda r: r["claims"][0]["evidence"][0].update(locator=""),
            lambda r: r["claims"][0].update(supersedes=["claim:fixture:missing"]),
            lambda r: r["trends"][0].update(basis="observed_orders"),
            lambda r: r["trends"][0].update(value=101),
            lambda r: r["trends"][0].update(window_end="2027-02-01T00:00:00Z"),
        )
        for edit in edits:
            with self.subTest(edit=edit):
                row = ledger()
                edit(row)
                with self.assertRaises(CatalogError):
                    project_ledgers([acceptance(row)], self.refs, BUILD)

    def test_review_receipt_is_explicit_exact_and_chronological(self):
        for change in (lambda row: row.pop("review_receipt"),
                       lambda row: row["sources"][0].update(title="Unapproved changed source"),
                       lambda row: row["claims"][0].update(exceptions=["Unapproved changed claim"]),
                       lambda row: row["review_receipt"].update(reviewer="not-a-reviewer"),
                       lambda row: row["review_receipt"].update(reviewed_at="2027-01-02T00:00:00Z"),
                       lambda row: row["review_receipt"]["checks"].pop()):
            with self.subTest(change=change):
                row = ledger()
                change(row)
                with self.assertRaises(CatalogError):
                    project_ledgers([row], self.refs, BUILD)

    def test_inventory_is_nonapproval_and_empty_v3_is_not_a_release(self):
        command = [sys.executable, str(ROOT / "tools/food_knowledge.py"), "--checkout", str(self.checkout),
                   "review-inventory", "--ledger", "reviewed-claims/fixture.json"]
        source = self.checkout / AUTHORITY / "reviewed-claims/fixture.json"
        before = source.read_bytes()
        p = subprocess.run(command, check=True, capture_output=True, text=True)
        data = json.loads(p.stdout)
        self.assertEqual(data["status"], "inventory_only")
        self.assertEqual(data["row_sha256"], review_inventory(ledger()))
        self.assertNotIn("review_receipt", data)
        self.assertEqual(source.read_bytes(), before)
        with self.assertRaisesRegex(CatalogError, "accepted evidence"):
            project_ledgers([], self.refs, BUILD)
        empty = ledger()
        empty.update(sources=[], claims=[], trends=[])
        with self.assertRaisesRegex(CatalogError, "accepted evidence"):
            project_ledgers([acceptance(empty)], self.refs, BUILD)

    def test_actual_preview_builder_and_shared_withdrawal_state(self):
        from tabetai.knowledge.preview import load_local_preview
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            out, cache = root / "preview", root / "cache"
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(root)}
            proc = subprocess.run([sys.executable, str(ROOT / "tools/food_knowledge.py"),
                "--checkout", str(self.checkout), "build-db", "--out", str(out),
                "--sequence", "4", "--as-of", NOW], env=env, check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(proc.stdout)["status"], "local_preview")
            with patch.dict(os.environ, {"TABETAI_NO_CACHE": "0"}):
                loaded = load_local_preview(out / "food.db", cache_dir=cache)
                self.assertEqual(loaded.status, "activated")
                try:
                    self.assertEqual(loaded.catalog.schema_version, 3)
                    self.assertEqual(loaded.catalog.context_claims("JP", NOW), ())
                    manifest_path = out / "food-manifest.json"
                    manifest = parse_manifest(manifest_path.read_bytes())
                    manifest["sequence"] = 5
                    manifest["withdrawals"] = [manifest["db"]["sha256"]]
                    manifest_path.write_bytes(canonical_bytes(manifest))
                    denied = load_local_preview(out / "food.db", cache_dir=cache)
                    self.assertEqual(denied.status, "unavailable")
                    with self.assertRaises(CatalogError):
                        loaded.catalog.context_claims("JP", NOW)
                finally:
                    loaded.catalog.close()

    def test_supersession_is_related_and_chronological(self):
        row = ledger()
        old = row["claims"][0]
        revised = deepcopy(old)
        revised.update(id="claim:fixture:revision", reviewed_at="2027-01-02T02:00:00Z",
                       supersedes=[old["id"]])
        row["claims"].append(revised)
        projection = project_ledgers([acceptance(row)], self.refs, BUILD)
        by_id = {claim[0]: claim for claim in projection["claim"]}
        self.assertEqual(by_id[old["id"]][7], "2027-01-02T03:00:00.000000+00:00")
        revised["subject"] = OBJECT
        with self.assertRaises(CatalogError):
            project_ledgers([acceptance(row)], self.refs, BUILD)

    def test_rehashed_malicious_projection_not_accepted(self):
        with sqlite3.connect(":memory:") as db:
            db.deserialize(self.planned[DB_PATH])
            db.execute("UPDATE context_link SET seed_pk=? WHERE claim_id='claim:fixture:season'", (self.refs[OBJECT],))
            digest = semantic_hash(db)
            db.execute("UPDATE meta SET value=? WHERE key='semantic_sha256'", (json.dumps(digest),))
            db.commit()
            raw = db.serialize()
        manifest = deepcopy(self.manifest)
        manifest["db"].update(sha256=sha256(raw).hexdigest(), size=len(raw), semantic_sha256=digest)
        with self.assertRaisesRegex(CatalogError, "reviewed projection mismatch"):
            KnowledgeCatalog.from_bytes(canonical_bytes(manifest), raw, expected_channel="bundled")

    def test_revoked_or_wrong_version_never_accepted(self):
        manifest = deepcopy(self.manifest)
        manifest["withdrawals"] = [manifest["db"]["sha256"]]
        with self.assertRaisesRegex(CatalogError, "withdrawn"):
            KnowledgeCatalog.from_bytes(canonical_bytes(manifest), self.planned[DB_PATH], expected_channel="bundled")
        manifest["withdrawals"] = []
        manifest["schema_version"] = 2
        with self.assertRaisesRegex(CatalogError, "database schema identity"):
            KnowledgeCatalog.from_bytes(canonical_bytes(manifest), self.planned[DB_PATH], expected_channel="bundled")

    def test_installed_muse_fixture_uses_package_identity_not_checkout(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            checkout = folder / "checkout"
            copytree(ROOT, checkout, ignore=ignore_patterns(".git", "__pycache__", "*.pyc", ".venv"))
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(folder), "PYTHONPATH": "",
                   "TABETAI_NO_CACHE": "1", "TABETAI_CACHE_DIR": str(folder / "cache")}
            subprocess.run(["git", "init", "-q", str(checkout)], check=True, env=env, capture_output=True)
            subprocess.run(["git", "-C", str(checkout), "add", "."], check=True, env=env, capture_output=True)
            v2_bundle = folder / "skill-v2"
            subprocess.run([sys.executable, str(checkout / "tools/build_skill_bundle.py"), "--host", "muse", str(v2_bundle)],
                           check=True, env=env, capture_output=True, text=True)
            enable_fixture(checkout)
            for path, raw in self.planned.items():
                (checkout / path).write_bytes(raw)
            subprocess.run(["git", "-C", str(checkout), "add", "."], check=True, env=env, capture_output=True)
            bundle = folder / "skill"
            subprocess.run([sys.executable, str(checkout / "tools/build_skill_bundle.py"), "--host", "muse", str(bundle)],
                           check=True, env=env, capture_output=True, text=True)
            self.assertEqual(sha256((bundle / "lib/tabetai/knowledge/food.db").read_bytes()).hexdigest(),
                             self.manifest["db"]["sha256"])
            result = subprocess.run([sys.executable, "-c", f"""
import json
from tabetai.storage.food_repository import FoodRepository
repo=FoodRepository()
records=repo.context_claims("JP",{NOW!r},month=1,year=2027,region_ids=({SCOPE!r},))
print(json.dumps([repo.catalog.schema_version,repo.catalog.trusted_reviewed_claims,
                  [x.claim["id"] for x in records],repo.catalog.db_sha256]))
"""], cwd=folder, env={**env, "PYTHONPATH": str(bundle / "lib")}, check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout),
                             [3, True, ["claim:fixture:context", "claim:fixture:season"], self.manifest["db"]["sha256"]])
            cli = subprocess.run([sys.executable, str(bundle / "bin/tabelog.py"), "food", "guide",
                                  "--market", "JP", "--area", "Tokyo", "--no-memory"],
                                 cwd=folder, env=env, check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(cli.stdout)["operation"], "guide")
            # Real installed CLI across both schemas. Only provider observations
            # and the evaluation clock are mocked; use the actual installed
            # repository, exact scoped identity, P3 inference and ordinary ranker.
            program = r"""
import json, pathlib, sys
from contextlib import redirect_stdout
from collections import Counter
from io import StringIO
from unittest.mock import patch
from tools.run_tests import _block_network
attempts=_block_network()
# Pin the installed package before importing any checkout test helpers.
from tabetai.cli import main
from tabetai.knowledge.catalog import bundled_catalog
from tabetai.application.recommendation.context import prepare_context
from tabetai.providers.adapters.opentable import _parse_multi_search_restaurants
from tests.food_fixtures import context
root=pathlib.Path(sys.argv[1]); version=int(sys.argv[2])
installed=root/("skill-v2" if version==2 else "skill")/"lib"/"tabetai"
assert pathlib.Path(sys.modules["tabetai.knowledge.catalog"].__file__).resolve().is_relative_to(installed.resolve())
catalog=bundled_catalog()
assert catalog.schema_version==version

class VenueFixture:
    def __init__(self):
        self.calls=[]
    def search(self,query):
        self.calls.append(("search",query))
        # Source-native structured locality, not a query-derived "city".
        raw=[{"restaurantId":880000+i,"name":f"Fixture {i}",
              "address":{"line1":"Fixture street","city":"Sydney","state":"NSW","country":"AU"},
              "neighborhood":{"name":"Sydney"},
              "primaryCuisine":{"name":"Ramen" if i==4 else "Other category"},
              "statistics":{"reviews":{"allTimeTextReviewCount":500,
                                        "ratings":{"overall":{"rating":3.8}}}}} for i in range(5)]
        rows=_parse_multi_search_restaurants({"data":{"restaurantSearchV2":{
            "searchResults":{"restaurants":raw}}}},"www.opentable.com")
        return [{**row,"market":"AU","area_genre":row["area"]+" / "+row["cuisine"],
                 "budget_lunch_low":1500,"available_times":["13:00"]} for row in rows]
    def search_page(self,query):
        return self.search(query),False
    def enrich_shortlist(self,row,locale,**kwargs):
        self.calls.append(("detail",row["id"]))
        label=row["cuisine"]
        return {"id":row["id"],"market":"AU","provider":"opentable",
                "courses":[{"name":label,"meal":"lunch","price_jpy":1500}],
                "menu":[{"name":label}],"reviews_recent":[{"excerpt":"Sample review","rating":4.0}],
                "hero_photo_urls":[f"https://example.invalid/{i}.jpg" for i in range(5)],
                "hours":"11:00 - 23:00","available_times":["13:00"]}
    def enrich_for_ranking(self,row,locale):
        return self.enrich_shortlist(row,locale)
    def enrich(self,row,locale,**kwargs):
        return self.enrich_shortlist(row,locale,**kwargs)
    def menus(self,*args):
        self.calls.append(("menu",None))
        return {}
    def gallery(self,*args):
        raise AssertionError("already loaded photos")

scope="place:au:nsw:sydney"
raw=context(schema_version=2,market="AU",timezone="Australia/Sydney",language="en",
            destination_id=scope,meal_at="2027-01-15T02:00:00Z",meal_period="lunch",
            party_size=2,weather={"basis":"forecast","target_at":"2027-01-15T02:00:00Z",
                "observed_at":"2027-01-15T00:00:00Z","source_id":"source:fictional_weather",
                "temperature_c":31,"humidity_percent":80})
p=root/"context.json";p.write_text(json.dumps(raw))
results={}
for mode in ("baseline","shadow","apply"):
    venue=VenueFixture()
    argv=["recommend","--area","Sydney","--market","AU","--date","2027-01-15","--time","13:00",
          "--people","2","--out-dir",str(root/(mode+str(version))),"--limit","5","--with-compare"]
    if mode!="baseline":
        argv+=["--meal-context",str(p),"--context-weather-area",scope,"--context-mode",mode]
    out=StringIO()
    with (patch("tabetai.application.recommendation.context.prepare_context",
                side_effect=lambda args, **kwargs:prepare_context(args,as_of="2027-01-15T00:00:00Z",**kwargs)),
          patch("tabetai.commands.recommendation._sources",return_value=(venue,None)),
          patch("tabetai.commands.recommendation._google_facts",return_value=None),
          patch("tabetai.providers.learned_menu.read",return_value={}),redirect_stdout(out)):
        main(argv)
    result=json.loads(out.getvalue())
    assert "source:fictional_weather" not in json.dumps(result)
    results[mode]={"scores":{row["name"]:row["score"] for row in result["restaurants"]},
                   "order":[row["name"] for row in result["restaurants"]],
                   "calls":dict(Counter(stage for stage,_ in venue.calls)),
                   "context":result.get("context_recommendation"),
                   "evidence":[r.get("context_fit") for r in result["restaurants"] if r.get("context_fit")]}
print(json.dumps({"schema":catalog.schema_version,"digest":catalog.db_sha256,
                  "network_attempts":attempts,"results":results}))
"""
            observed = {}
            for version, skill in ((2, v2_bundle), (3, bundle)):
                response = subprocess.run([sys.executable, "-c", program, str(folder), str(version)],
                    cwd=folder, env={**env, "PYTHONPATH": os.pathsep.join((str(skill / "lib"), str(checkout)))},
                    check=False, capture_output=True, text=True)
                self.assertEqual(response.returncode, 0, response.stderr)
                observed[version] = json.loads(response.stdout)
                self.assertEqual(observed[version]["network_attempts"], [])
                results = observed[version]["results"]
                self.assertEqual(len(results["baseline"]["order"]), 5)
                self.assertEqual(results["shadow"]["scores"], results["baseline"]["scores"])
                self.assertEqual(results["shadow"]["order"], results["baseline"]["order"])
                self.assertEqual(results["shadow"]["calls"], results["baseline"]["calls"])
                self.assertEqual(results["apply"]["calls"], results["baseline"]["calls"])
            v2, v3 = (observed[version]["results"] for version in (2, 3))
            self.assertEqual(v2["apply"]["context"]["status"], "fallback")
            self.assertEqual(v2["apply"]["context"]["reviewed_signals"], 0)
            self.assertEqual(v2["apply"]["scores"], v2["baseline"]["scores"])
            self.assertEqual(v3["apply"]["context"]["status"], "applied")
            self.assertEqual(v3["apply"]["context"]["reviewed_signals"], 1)
            self.assertEqual(v3["apply"]["order"][0], "Fixture 4")
            for name, score in v3["baseline"]["scores"].items():
                # The existing January warming fallback already grants 1.5
                # points, and reviewed context replaces it with 2.0.
                self.assertAlmostEqual(v3["apply"]["scores"][name] - score, 0.5 if name == "Fixture 4" else 0)
            matches = v3["apply"]["evidence"][0]["matches"]
            self.assertEqual(matches[0]["subject_id"], "ramen")
            self.assertEqual(matches[0]["claim_id"], "claim:fixture:au-context")
            self.assertEqual(matches[0]["release_sha256"], observed[3]["digest"])
            self.assertEqual(v2["baseline"]["calls"], v3["baseline"]["calls"])
            self.assertEqual(v2["baseline"]["calls"], {"search": 7, "detail": 5})



if __name__ == "__main__":
    import unittest
    unittest.main()
