"""Synthetic V3 compiler-to-read-path contracts; no production claim promotion."""
from copy import deepcopy
from datetime import date
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from contextlib import redirect_stdout
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.food.paths import MAX_BYTES, MAX_FANOUT, MAX_PATHS, paths
from tabetai.commands.food_arguments import parse_read_args
from tabetai.commands.food_read import read_food
from tabetai.domain.meal_context import MealContext
from tabetai.knowledge import catalog as catalog_module
from tabetai.knowledge.catalog import KnowledgeCatalog, bundled_catalog
from tabetai.knowledge.db_schema import canonical_bytes
from tabetai.storage.food_repository import FoodRepository
from tests.test_food_claim_projection import AUTHORITY, DB_PATH, MANIFEST_PATH, compile_database, ledger, acceptance, BUILD, NOW, END
from tests.test_food_context_guidance import AS_OF

ROOT = Path(__file__).resolve().parents[1]
REGION = "place:jp:_:tokyo"
RAMEN = "dish_family:ramen"
OZONI = "dish_variant:ozoni"
NABE = "dish_family:nabe"
UDON = "dish_family:udon"
APPLE = "ingredient:apple"


def _claims():
    standard = ledger()["claims"][0]
    def row(name, subject, predicate, value, **changes):
        response = deepcopy(standard)
        response.update(id="claim:fixture:graph:" + name, subject=subject, predicate=predicate,
                        value=value, scope={"region_ids": [REGION], "months": [], "year": None,
                                            "conditions": []}, **changes)
        return response
    def edge(name, subject, predicate, object_id, **changes):
        return row(name, subject, predicate, {"kind": "entity_ref", "entity_id": object_id}, **changes)
    def sensory(name, subject, interval):
        return row(name, subject, "has_sensory_profile",
                   {"kind": "sensory", "dimensions": {"chili_heat": interval},
                    "aroma_ids": [], "texture_ids": [], "temperature": "unknown"})
    seasonal = row("season", APPLE, "seasonal_window", {
        "kind": "season", "months": [1], "regional_offset_days": None,
        "season_type": "harvest", "supply": "unknown"})
    return [
        edge("variant", OZONI, "variant_of", RAMEN),
        edge("ingredient", RAMEN, "uses_ingredient", APPLE),
        edge("wrong_type", OZONI, "uses_ingredient", UDON),
        edge("self", RAMEN, "uses_ingredient", RAMEN),
        edge("excluded", OZONI, "may_use_ingredient", "ingredient:sesame"),
        edge("exception", RAMEN, "uses_ingredient", "ingredient:sesame", exceptions=["Synthetic exception"]),
        edge("contrast", UDON, "contrasts_with", RAMEN),
        edge("alternative", UDON, "substitutable_for", RAMEN),
        edge("reverse_only", RAMEN, "substitutable_for", OZONI),
        edge("conflict", NABE, "substitutable_for", RAMEN),
        sensory("good", UDON, [0, 1]),
        sensory("mixed_a", NABE, [0, 1]),
        # Same current scope with a different value: a separate proposition.
        sensory("mixed_b", NABE, [3, 4]),
        seasonal,
        *[edge("hub_" + ingredient, "dish_family:sushi", "uses_ingredient", "ingredient:" + ingredient)
          for ingredient in ("apple", "beef", "chicken", "egg", "mango", "oyster", "pork", "salmon")],
        edge("cycle_a", "dish_variant:rice", "variant_of", "dish_variant:pumpkin_pie"),
        edge("cycle_b", "dish_variant:pumpkin_pie", "variant_of", "dish_variant:rice"),
    ]


def context(market="JP", region=REGION, day=date(2027, 1, 12), as_of=NOW, **changes):
    return MealContext.from_validated({"market": market, "timezone": "Asia/Tokyo",
        "destination_id": region, **changes}, as_of=as_of, region_ids=(region,) if region else (),
        local_date=day)


class ReviewedPathsTest(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        checkout = Path(tmp.name) / "checkout"
        copytree(ROOT / AUTHORITY, checkout / AUTHORITY)
        manifest_path = checkout / AUTHORITY / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest["release"].update(schema_version=3, sequence=3, built_at=BUILD)
        manifest["reviewed_claims"] = ["reviewed-claims/graph.json"]
        manifest_path.write_bytes(canonical_bytes(manifest))
        target = checkout / AUTHORITY / "reviewed-claims/graph.json"
        target.parent.mkdir()
        authored = ledger()
        authored.update(claims=_claims(), trends=[])
        target.write_bytes(canonical_bytes(acceptance(authored)))
        cls.planned = compile_database(checkout)
        for path, raw in cls.planned.items():
            target = checkout / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        cls.knowledge_root = (checkout / DB_PATH).parent

    def installed(self):
        with patch.object(catalog_module, "ROOT", self.knowledge_root):
            return KnowledgeCatalog(self.knowledge_root)

    def test_real_compiled_exact_two_hop_explanation_and_excluded_edges(self):
        with self.installed() as cat, patch("socket.socket.connect", side_effect=AssertionError("network")):
            self.assertTrue(cat.trusted_reviewed_claims)
            result = paths(FoodRepository(cat), context=context(), term=OZONI, intent="explain", language="en")
        self.assertEqual(result["status"], "reviewed_paths")
        self.assertEqual(result["rank_impact"], "none")
        kinds = {p["kind"] for p in result["paths"]}
        self.assertEqual(kinds, {"identity_description", "parent_description_not_inherited"})
        pair = next(path for path in result["paths"] if len(path["edges"]) == 2)
        self.assertEqual([e["predicate"] for e in pair["edges"]], ["variant_of", "uses_ingredient"])
        for edge in pair["edges"]:
            self.assertEqual(edge["evidence_tier"], "reviewed")
            self.assertEqual(edge["sources"][0]["rights_status"], "redistribution_approved")
            self.assertTrue(edge["sources"][0]["locators"])
            self.assertEqual(edge["release_sha256"], result["knowledge"]["db_sha256"])
        self.assertIn("graph_unsupported_edge_type", result["unknowns"])
        self.assertIn("graph_conditional_or_exception_withheld", result["unknowns"])
        self.assertLessEqual(len(result["paths"]), MAX_PATHS)

    def test_season_to_ingredient_to_dish_is_never_dish_season_or_supply(self):
        with self.installed() as cat:
            repo = FoodRepository(cat)
            args = {"term": APPLE, "intent": "seasonal", "language": "en"}
            result = paths(repo, context=context(), **args)
            self.assertEqual({p["kind"] for p in result["paths"]}, {"local_season", "seasonal_ingredient_search_lead"})
            chain = next(p for p in result["paths"] if len(p["edges"]) == 2)
            self.assertEqual([e["direction"] for e in chain["edges"]], ["attribute", "inverse"])
            self.assertEqual(chain["edges"][1]["object_id"], result["seed"]["id"])
            self.assertNotIn("supply", chain["edges"][0]["season"])
            for bad in (context(day=None), context(day=date(2027, 2, 1)), context(market="KR"),
                        context(region="place:jp:_:osaka"), context(as_of=END)):
                self.assertFalse(paths(repo, context=bad, **args)["paths"])

    def test_directional_soft_alternative_and_conflicting_sensory_evidence(self):
        with self.installed() as cat:
            repo = FoodRepository(cat)
            options = dict(intent="alternative", language="en", dimension="chili_heat", maximum=1)
            result = paths(repo, context=context(), term=RAMEN, **options)
            row, = result["paths"]
            self.assertEqual(row["kind"], "soft_preference_alternative")
            self.assertEqual(row["edges"][0]["subject_id"], "udon")
            self.assertEqual(row["edges"][0]["object_id"], "ramen")
            self.assertEqual(row["edges"][0]["direction"], "inverse")
            self.assertIn("graph_preference_conflict", result["unknowns"])
            self.assertFalse(paths(repo, context=context(), term=UDON, **options)["paths"])
            self.assertFalse(paths(repo, context=context(restriction_ids=["restriction:fixture"]),
                                   term=RAMEN, **options)["paths"])

    def test_actual_indexed_hub_caps_and_cycles_are_deterministic(self):
        with self.installed() as cat:
            repo = FoodRepository(cat)
            args = dict(context=context(), term="dish_family:sushi", intent="explain", language="en")
            first = paths(repo, **args)
            self.assertEqual(paths(repo, **args), first)
            self.assertEqual(len(first["paths"]), MAX_PATHS)
            self.assertTrue(first["budget"]["truncated"])
            self.assertLessEqual(first["budget"]["visited"], MAX_FANOUT + 1)
            self.assertLessEqual(first["budget"]["queries"], first["budget"]["max_query_batches"])
            cycle = paths(repo, **{**args, "term": "dish_variant:rice"})
            self.assertIn("graph_cycle_withheld", cycle["unknowns"])
            self.assertTrue(all(len({n["id"] for n in path["nodes"]}) == len(path["nodes"])
                                and len(path["edges"]) <= 2 for path in cycle["paths"]))

    def test_untrusted_preview_does_not_gain_reviewed_authority(self):
        with KnowledgeCatalog.from_bytes(self.planned[MANIFEST_PATH], self.planned[DB_PATH],
                                         expected_channel="bundled") as cat:
            answer = paths(FoodRepository(cat), context=context(), term=OZONI, intent="explain", language="en")
        self.assertEqual(answer["status"], "insufficient_evidence")
        self.assertFalse(answer["paths"])

    def test_real_cli_parser_and_catalog_reader_positive_fixture(self):
        argv = ["food", "paths", "--market", "JP", "--area", "Tokyo", "--term", OZONI,
                "--date", "2099-01-12", "--as-of", NOW]
        with self.installed() as cat, patch("tabetai.knowledge.catalog.bundled_catalog", return_value=cat), \
             patch("socket.getaddrinfo", side_effect=AssertionError("network")):
            reader = read_food(parse_read_args(argv))
            from tabetai.entry import main
            with patch.object(sys, "argv", ["tabetai", *argv]), redirect_stdout(io.StringIO()) as out:
                main()
        self.assertEqual(reader["status"], "reviewed_paths")
        self.assertEqual(json.loads(out.getvalue()), reader)


class BundledPathsTest(TestCase):
    def cli(self, *args):
        response = subprocess.run([sys.executable, "-m", "tabetai", "food", "paths",
                                   "--as-of", AS_OF, *args], cwd=ROOT,
                                  env={**os.environ, "PYTHONPATH": str(ROOT / "src"),
                                       "PYTHONDONTWRITEBYTECODE": "1"},
                                  text=True, capture_output=True, check=True, timeout=15)
        return json.loads(response.stdout)

    def test_real_v2_cli_all_five_provisional_advisories_separate(self):
        for market, area, term, day, occasion in (
            ("JP", "Tokyo", "雑煮", "2099-01-05", "occasion:new_year"),
            ("KR", "Seoul", "사과", "2099-09-10", "occasion:kr_chuseok"),
            ("TW", "Tainan", "芒果", "2099-06-05", None),
            ("TW", "Taipei", "草莓", "2099-01-05", None),
            ("US", "Los Angeles", "Pumpkin pie", "2099-11-10", "occasion:us_thanksgiving"),
        ):
            with self.subTest(market=market, term=term):
                options = ["--market", market, "--term", term, "--intent", "seasonal", "--area", area,
                           "--date", day]
                if occasion:
                    options += ["--occasion-id", occasion]
                result = self.cli(*options)
                self.assertEqual(result["status"], "provisional_only")
                self.assertFalse(result["paths"])
                row, = result["provisional_directions"]
                self.assertEqual((row["evidence_tier"], row["review_status"]), ("provisional", "draft"))
                self.assertEqual(row["rank_impact"], "none")
                self.assertTrue(row["requires_menu_check"])
                self.assertLessEqual(len(json.dumps(result, ensure_ascii=False, separators=(",",":")).encode()), MAX_BYTES)

    def test_missing_unverified_and_unsupported_identity(self):
        for market, term, expected in (("KR", "떡국", "unknown_seed"), ("US", "Pumpkin pie", "insufficient_evidence"),
                                       ("JP", "コーヒー", "unsupported_seed")):
            with self.subTest(term=term):
                ans = self.cli("--market", market, "--term", term)
                self.assertEqual(ans["status"], expected)
                self.assertFalse(ans["paths"])

    def test_installed_bundle_read_only_graph_entry_and_artifact(self):
        with TemporaryDirectory() as tmp:
            installed = Path(tmp) / "skill"
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
            env.pop("PYTHONPATH", None)
            subprocess.run([sys.executable, str(ROOT / "tools/build_skill_bundle.py"), "--host", "muse",
                            str(installed)], cwd=ROOT, env=env, check=True, capture_output=True, timeout=60)
            manifest = json.loads((installed / "MANIFEST.json").read_text())
            self.assertIn("lib/tabetai/application/food/paths.py", manifest["files"])
            self.assertNotIn("content/graph/atlas.js", manifest["files"])
            self.assertNotIn("tools/food_graph_audit.py", manifest["files"])
            for market, term, expected in (("KR", "떡국", "unknown_seed"),
                                           ("US", "Pumpkin pie", "insufficient_evidence")):
                row = subprocess.run([sys.executable, str(installed / "bin/tabelog.py"), "food", "paths",
                                      "--market", market, "--term", term, "--as-of", AS_OF],
                                     cwd=tmp, env=env, capture_output=True, text=True, check=True, timeout=15)
                self.assertEqual(json.loads(row.stdout)["status"], expected)
            row = subprocess.run([sys.executable, str(installed / "bin/tabelog.py"), "food", "paths",
                                  "--market", "TW", "--term", "芒果", "--intent", "seasonal",
                                  "--area", "Tainan", "--date", "2099-06-05", "--as-of", AS_OF],
                                 cwd=tmp, env=env, capture_output=True, text=True, check=True, timeout=15)
            result = json.loads(row.stdout)
            self.assertEqual(result["status"], "provisional_only")
            self.assertEqual(result["paths"], [])
            self.assertEqual(len(result["provisional_directions"]), 1)
            self.assertEqual(result["knowledge"]["db_sha256"], bundled_catalog().db_sha256)

    def test_ambiguous_exact_term_never_enters_traversal_and_budget(self):
        repo = FoodRepository(bundled_catalog())
        with patch.object(repo, "resolve_identity", return_value=[{"id":str(i)} for i in range(8)]), \
             patch.object(repo, "claims", side_effect=AssertionError("ambiguous seed queried")):
            result = paths(repo, context=context(), term="ambiguous fixture", intent="explain", language="en")
        self.assertEqual(result["status"], "ambiguous_seed")
        self.assertEqual(len(result["ambiguity"]["ids"]), MAX_FANOUT)
        self.assertTrue(result["budget"]["truncated"])
