"""Installed release context guidance; synthetic requests/branch facts only."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime, timedelta
import io
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.food.context_guidance import (
    context_scope, exact_subject, read_context_guidance)
from tabetai.commands.food_arguments import parse_read_args
from tabetai.commands.food_read import read_food
from tabetai.domain.meal_context import MealContext
from tabetai.knowledge.catalog import CatalogError, KnowledgeCatalog, bundled_catalog
from tabetai.knowledge.db_schema import parse_manifest
from tabetai.providers.markets import resolve_destination, verified_context_scope
from tabetai.storage.food_repository import FoodRepository
from tests.test_recommendation_context_bridge import FixtureRepository, sample_claim

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = parse_manifest((ROOT / "src/tabetai/knowledge/food-manifest.json").read_bytes())
AS_OF = (datetime.fromisoformat(MANIFEST["built_at"].replace("Z", "+00:00")) + timedelta(seconds=1)).isoformat()


def context(market, area, day=None, occasions=(), *, as_of=AS_OF, **inputs):
    resolved = resolve_destination(area, market)
    scope, regions = context_scope(area, resolved, scope_resolver=verified_context_scope)
    explicit = inputs.pop("explicit_food", False)
    return MealContext.from_validated({
        "market": market, "timezone": resolved["timezone"], "destination_id": scope,
        "occasion_ids": occasions, **inputs,
    }, as_of=as_of, local_date=day, region_ids=regions, explicit_food=explicit)


def guide(*args):
    """The normal read CLI, with a fixed installed-release test clock."""
    with patch("tabetai.application.food.context_guidance.now_utc", return_value=AS_OF),          patch("socket.socket.connect", side_effect=AssertionError("network forbidden")),          patch("socket.getaddrinfo", side_effect=AssertionError("network forbidden")):
        return read_food(parse_read_args(["food", "guide", *args]))


class SharedContextGuidanceTest(TestCase):
    def setUp(self):
        self.repo = FoodRepository()

    def test_actual_bundle_all_five_directions_via_normal_guide(self):
        # Future synthetic meal dates; source archive evaluated at pinned release clock.
        scenarios = (
            ("JP", "Tokyo", "2099-01-05", "occasion:new_year", "dish_variant:ozoni", "雑煮"),
            ("KR", "Seoul", "2099-09-10", "occasion:kr_chuseok", "ingredient:apple", "사과"),
            ("TW", "Tainan", "2099-06-05", None, "ingredient:mango", "芒果"),
            ("TW", "Taipei", "2099-01-05", None, "ingredient:strawberry", "草莓"),
            ("US", "Los Angeles", "2099-11-10", "occasion:us_thanksgiving", "dish_variant:pumpkin_pie", "Pumpkin pie"),
        )
        for market, area, day, occasion, subject, search in scenarios:
            with self.subTest(market=market, area=area):
                args = ["--market", market, "--area", area, "--date", day, "--language", "zh-TW"]
                if occasion:
                    args += ["--occasion-id", occasion]
                result = guide(*args)
                self.assertEqual(result["context_guidance"]["status"], "contextual")
                self.assertEqual(result["context_guidance"]["provisional_directions"], 1)
                self.assertEqual(result["context_guidance"]["release_sha256"], MANIFEST["db"]["sha256"])
                direction, = result["context_directions"]
                self.assertEqual(direction["subject_id"], subject)
                self.assertEqual(direction["search"], search)
                self.assertEqual(direction["subject_kind"], subject.partition(":")[0])
                self.assertEqual(direction["name_language"], "zh-TW")
                self.assertEqual(direction["search_role"], "explicit_choice_only")
                self.assertEqual(direction["review_status"], "draft")
                self.assertEqual(direction["evidence_tier"], "provisional")
                self.assertEqual(direction["rank_impact"], "none")
                self.assertEqual(direction["dietary_status"], "unverified")
                self.assertTrue(direction["requires_menu_check"])
                self.assertTrue(direction["source_details"][0]["locators"])
                self.assertTrue(direction["exceptions"])
                self.assertEqual(direction.get("occasion_basis"), "user_requested" if occasion else None)
                self.assertNotIn("occasion_date", direction)
                self.assertNotIn("admission", direction)
                self.assertNotIn("price", direction)
                self.assertNotIn("bookable", direction)
                json.dumps(result)

    def test_scope_unspecified_date_and_explicit_theme_are_distinct(self):
        selected = guide("--market", "JP", "--area", "Ginza", "--occasion-id", "occasion:new_year")
        self.assertEqual(selected["context_directions"][0]["occasion_basis"], "user_requested")
        self.assertIn("local_date_unknown", selected["context_guidance"]["unknowns"])
        tests = (
            ("--market", "JP", "--area", "Tokyo", "--date", "2099-01-05"),
            ("--market", "JP", "--area", "Osaka", "--occasion-id", "occasion:new_year"),
            ("--market", "KR", "--area", "Seoul", "--occasion-id", "occasion:kr_boknal"),
            ("--market", "US", "--area", "Los Angeles", "--occasion-id", "occasion:unknown"),
            ("--market", "TW", "--area", "Tainan"),
            ("--market", "TW", "--area", "Tainan", "--date", "2099-08-05"),
            ("--market", "TW", "--area", "Kaohsiung", "--date", "2099-06-05"),
        )
        for args in tests:
            with self.subTest(args=args):
                result = guide(*args)
                self.assertEqual(result["context_directions"], [])
                self.assertEqual(result["context_guidance"]["status"], "fallback")

    def test_opposite_food_topic_and_constraints_not_replaced(self):
        args = ["--market", "JP", "--area", "Tokyo", "--topic", "sushi", "--language", "en"]
        result = guide(*args, "--occasion-id", "occasion:new_year")
        ordinary = guide(*args, "--context-mode", "off")
        self.assertEqual(result["directions"], ordinary["directions"])
        self.assertEqual(result["context_directions"], [])
        self.assertIn("context_evidence_missing", result["context_guidance"]["unknowns"])
        chosen = guide("--market", "JP", "--area", "Tokyo", "--topic", "Ozoni",
                       "--occasion-id", "occasion:new_year")
        self.assertEqual(chosen["context_directions"][0]["subject_id"], "dish_variant:ozoni")
        for changes in ({"restriction_ids": ["restriction:fixture"]},
                        {"preferences": [{"target": "ingredient:fixture", "direction": "avoid"}]}):
            c = context("JP", "Tokyo", occasions=("occasion:new_year",), **changes)
            result = read_context_guidance(self.repo, context=c, language="en")
            self.assertEqual(result.directions, ())
            self.assertIn("explicit_constraints_preserved", result.unknowns)

    def test_exact_filter_and_reviewed_rank_are_separate(self):
        c = context("TW", "Tainan", date(2099, 6, 5), explicit_food=True)
        direction = exact_subject(self.repo, "芒果")
        self.assertEqual(direction, "ingredient:mango")
        result = read_context_guidance(self.repo, context=c, language="en", subject_filter=(direction,))
        self.assertEqual(len(result.directions), 1)
        self.assertEqual(result.inference.signals, ())
        self.assertEqual(len(result.inference.provisional_signals), 1)
        for wanted in ((), ("ingredient:strawberry",)):
            self.assertFalse(read_context_guidance(self.repo, context=c, language="en",
                                                   subject_filter=wanted).directions)
        fictional = FixtureRepository([sample_claim()])
        request = context("AU", "Sydney", date(2099, 1, 5), explicit_food=True,
                          craving_entity_ids=["ramen"], party_size=2)
        output = read_context_guidance(fictional, context=request, language="en", subject_filter=("ramen",))
        self.assertEqual(len(output.directions), 1)
        self.assertEqual(output.inference.signals, ())
        self.assertEqual(len(output.advisory_signals), 1)
        self.assertEqual(output.directions[0]["evidence_tier"], "reviewed")

    def test_expired_unadmitted_preview_and_database_failure(self):
        request = context("JP", "Tokyo", occasions=("occasion:new_year",))
        row, = self.repo.provisional_context_claims("JP", AS_OF, region_ids=("place:jp:_:tokyo",))
        before = (datetime.fromisoformat(row.admission["checked_at"].replace("Z", "+00:00")) -
                  timedelta(seconds=1)).isoformat()
        for clock in (before, row.admission["valid_until"]):
            expired = context("JP", "Tokyo", occasions=("occasion:new_year",), as_of=clock)
            self.assertEqual(read_context_guidance(self.repo, context=expired, language="en").directions, ())
        manifest_path = ROOT / "src/tabetai/knowledge/food-manifest.json"
        preview = KnowledgeCatalog.from_bytes(manifest_path.read_bytes(),
                    manifest_path.with_name("food.db").read_bytes(), expected_channel="bundled")
        try:
            self.assertFalse(preview.trusted_provisional_claims)
            self.assertFalse(read_context_guidance(FoodRepository(preview), context=request,
                                                   language="en").directions)
        finally:
            preview.close()
        with patch.object(self.repo, "context_claims", side_effect=CatalogError("fixture DB error")):
            result = read_context_guidance(self.repo, context=request, language="en")
        self.assertEqual(result.directions, ())
        self.assertFalse(result.enabled)
        self.assertIn("context_catalog_unavailable", result.unknowns)

    def test_rollback_keeps_ordinary_guide_and_typed_parser(self):
        args = ("--market", "TW", "--area", "Tainan", "--date", "2099-06-05", "--language", "en")
        with_context, without = guide(*args), guide(*args, "--context-mode", "off")
        self.assertEqual({k: v for k, v in with_context.items() if k not in ("context_guidance", "context_directions")},
                         without)
        for flags in (("--occasion-id", "New Year"), ("--context-mode", "off", "--occasion-id", "occasion:new_year")):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse_read_args(["food", "guide", *flags])

    def test_shared_service_queries_each_tier_once(self):
        request = context("JP", "Tokyo", occasions=("occasion:new_year",))
        with patch.object(self.repo, "context_claims", wraps=self.repo.context_claims) as reviewed, \
             patch.object(self.repo, "provisional_context_claims", wraps=self.repo.provisional_context_claims) as draft:
            result = read_context_guidance(self.repo, context=request, language="en")
        self.assertTrue(result.directions)
        reviewed.assert_called_once()
        draft.assert_called_once()
