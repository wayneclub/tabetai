"""Real admitted bundle rows, with fictional meal queries and no provider calls."""
from datetime import datetime, timedelta, date
from pathlib import Path
from unittest import TestCase

from tabetai.domain.meal_context import ContextClaim, MealContext, infer_context
from tabetai.knowledge.catalog import bundled_catalog
from tabetai.knowledge.db_schema import parse_manifest
from tabetai.storage.food_repository import FoodRepository

ROOT = Path(__file__).resolve().parents[1]


class AuthoredProvisionalBundleTest(TestCase):
    def test_installed_four_market_cultural_and_seasonal_advice_is_unreviewed(self):
        cat = bundled_catalog()
        manifest = parse_manifest((ROOT / "src/tabetai/knowledge/food-manifest.json").read_bytes())
        as_of = (datetime.fromisoformat(manifest["built_at"].replace("Z","+00:00")) + timedelta(seconds=1)).isoformat()
        self.assertEqual(cat.schema_version, 2)
        self.assertFalse(cat.trusted_reviewed_claims)
        self.assertTrue(cat.trusted_provisional_claims)
        repo = FoodRepository(cat)
        scenarios = (
            ("JP","place:jp:_:tokyo","Asia/Tokyo",date(2027,1,5),("occasion:new_year",),{"dish_variant:ozoni"}),
            ("KR","place:kr","Asia/Seoul",date(2027,9,10),("occasion:kr_chuseok",),{"ingredient:apple"}),
            ("TW","place:tw:_:tainan","Asia/Taipei",date(2027,6,5),(),{"ingredient:mango"}),
            ("TW","place:tw:_:taipei","Asia/Taipei",date(2027,1,5),(),{"ingredient:strawberry"}),
            ("US","place:us","America/Los_Angeles",date(2027,11,10),("occasion:us_thanksgiving",),{"dish_variant:pumpkin_pie"}),
        )
        for market, region, zone, day, occasions, expected in scenarios:
            with self.subTest(market=market,region=region):
                args = {"month":day.month,"year":day.year,"region_ids":(region,)}
                rows = repo.provisional_context_claims(market,as_of,**args)
                self.assertEqual({r.canonical_subject for r in rows},expected)
                self.assertEqual(repo.context_claims(market,as_of,**args),())
                self.assertEqual(repo.provisional_context_claims(market,as_of,**{**args,"region_ids":()}),())
                for row in rows:
                    self.assertEqual(row.evidence_tier,"provisional")
                    self.assertEqual(row.claim["review_status"],"draft")
                    self.assertEqual(row.release_sha256,manifest["db"]["sha256"])
                    self.assertIsNone(row.claim["reviewer"])
                    self.assertTrue(all(s["kind"] == "official" for s in row.sources))
                    self.assertTrue(all(s["content_hash"] for s in row.sources))
                    self.assertEqual(set(row.admission["source_sha256"]),{s["id"] for s in row.sources})
                    self.assertFalse(hasattr(row,"receipt_reviewer"))
                inputs = {"market":market,"destination_id":region,"timezone":zone,"meal_period":"unknown",
                          "occasion_ids":occasions,"restriction_ids":[],"preferences":[]}
                context = MealContext.from_validated(inputs,as_of=as_of,local_date=day,region_ids=(region,))
                records = [ContextClaim(market, r.claim, {s["id"]:s for s in r.sources}, r.release_sha256,
                            subject_id=r.canonical_subject, object_id=r.canonical_object,
                            approved_identities={r.claim["subject"]:r.canonical_subject,
                                **({r.claim["value"]["entity_id"]:r.canonical_object} if r.canonical_object else {})},
                            evidence_tier=r.evidence_tier,admission=r.admission) for r in rows]
                out = infer_context(context,records)
                self.assertEqual(out.signals,())
                self.assertEqual({s.subject_id for s in out.provisional_signals},expected)
                for signal in out.provisional_signals:
                    self.assertEqual(signal.review_status,"draft")
                    self.assertEqual(signal.evidence_tier,"provisional")
                    self.assertTrue(signal.source_details)
                    self.assertEqual(signal.occasion_basis,"user_requested" if occasions else None)
                    self.assertIsNone(signal.occasion_date)  # No fabricated calendar date.
                no_context = MealContext.from_validated({**inputs,"occasion_ids":(),"restriction_ids":["restriction:fixture"]},
                    as_of=as_of,local_date=day,region_ids=(region,))
                self.assertEqual(infer_context(no_context,records).provisional_signals,())
