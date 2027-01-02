"""Synthetic admission and context cases; no real calendar/food/source assertion."""
from dataclasses import replace
from datetime import date
from unittest import TestCase

from tabetai.domain.meal_context import CalendarOccasion, ContextClaim, MealContext, infer_context
from tests.food_fixtures import claim, context
from tests.test_meal_context import AS_OF, DIGEST, FOOD, PLACE, REGION, WEATHER, condition, meal, rule

SOURCE = {
    "id": "source:demo", "kind": "official", "publisher": "Synthetic",
    "url": "https://example.invalid/primary", "retrieved_at": "2027-01-01T00:00:00Z",
    "published_at": None, "rights": {"status": "reference_only"},
}
OCCASION = "occasion:fixture-festival"


def draft(number=11, *, subject=FOOD, predicate="contextual_affinity",
          target="context_concept:rain", months=(), regions=(REGION,),
          conditions=(), changes=None, proof_changes=None, source_changes=None,
          digest=DIGEST, **canonical):
    row = claim(number, subject, predicate, target, schema_version=2,
                scope={"region_ids": list(regions), "months": list(months), "year": None,
                       "conditions": list(conditions)}, confidence="tentative",
                review_status="draft", reviewer=None, reviewed_at=None, verified_at=None,
                exceptions=["Local practice varies"],
                freshness={"layer": "static", "expires_at": None, "next_review_at": None})
    row.update(changes or {})
    proof = {
        "claim_id": row["id"], "claim_sha256": "b" * 64,
        "source_sha256": {"source:demo": "c" * 64},
        "checked_at": "2027-01-02T00:00:00Z", "valid_until": "2027-02-01T00:00:00Z",
        "rights": [{"source_id": "source:demo", "basis": "fixture-purpose",
                    "terms_url": "https://example.invalid/terms", "evidence": "Synthetic license"}],
    }
    proof.update(proof_changes or {})
    source = {**SOURCE, **(source_changes or {})}
    return ContextClaim("AU", row, {"source:demo": source}, digest,
                        evidence_tier="provisional", admission=proof, **canonical)


def no_weather_day(day=date(2027, 1, 15), **kwargs):
    return MealContext.from_validated(
        context(schema_version=2, market="AU", destination_id=PLACE, **kwargs),
        as_of=AS_OF, local_date=day, region_ids=[REGION])


def event(**changes):
    return CalendarOccasion(**{"occasion_id": OCCASION, "market": "AU",
                              "region_id": REGION, "local_date": date(2027, 1, 15),
                              "source_id": "source:fixture-local-calendar",
                              "retrieved_at": AS_OF,
                              "source_url": "https://example.invalid/calendar", **changes})


class ProvisionalCases(TestCase):
    def assert_advisory(self, ctx, record):
        result = infer_context(ctx, [record])
        self.assertEqual(result.signals, ())
        self.assertEqual(len(result.provisional_signals), 1)
        return result.provisional_signals[0]

    def assert_neutral(self, ctx, record):
        result = infer_context(ctx, [record])
        self.assertEqual(result.signals, ())
        self.assertEqual(result.provisional_signals, ())
        return result

    def test_provenance_and_caveat(self):
        r = draft(subject="dish_family:ramen", subject_id="ramen",
                  approved_identities={"dish_family:ramen": "ramen"})
        sig = self.assert_advisory(meal(), r)
        self.assertEqual((sig.subject_id, sig.evidence_tier, sig.review_status, sig.confidence),
                         ("ramen", "provisional", "draft", "tentative"))
        self.assertEqual(sig.exceptions, ("Local practice varies",))
        self.assertEqual(sig.predicate, "contextual_affinity")
        self.assertEqual(sig.admission["claim_id"], r.claim["id"])
        self.assertEqual(sig.source_details[0]["url"], SOURCE["url"])
        self.assertEqual(sig.source_details[0]["rights_status"], "reference_only")
        self.assertEqual(sig.weather_source_id, WEATHER["source_id"])
        self.assertIn("/weather/precipitation_mm", sig.intent_paths)
        with self.assertRaises(TypeError):
            sig.admission["claim_id"] = "tampered"

    def test_mixed_evidence_is_distinct(self):
        a, b = rule(), draft()
        result = infer_context(meal(), [a, b, b])
        self.assertEqual(len(result.signals), 1)
        self.assertEqual(result.signals[0].evidence_tier, "reviewed")
        self.assertEqual(len(result.provisional_signals), 1)
        self.assertEqual(result.provisional_signals[0].evidence_tier, "provisional")
        self.assertEqual(result, infer_context(meal(), [b, a, a]))
        result = infer_context(meal(), [a, draft(digest="d" * 64)])
        self.assertEqual((result.signals, result.provisional_signals), ((), ()))

    def test_unadmitted_rejected(self):
        d = draft()
        r = self.assert_neutral(meal(), replace(d, admission={}))
        self.assertIn("context_provisional_not_admitted", r.unknowns)
        self.assert_neutral(meal(), replace(d, evidence_tier="reviewed"))

    def test_proof_window_and_hash_shape(self):
        for changes in (
            {"valid_until": AS_OF}, {"checked_at": "2027-01-16T00:00:00Z"},
            {"claim_sha256": "false"}, {"claim_id": "other"},
            {"source_sha256": {"source:other": "c" * 64}}, {"source_sha256": {"source:demo": "x" * 64}},
            {"rights": []}, {"unexpected": "unbound"},
        ):
            with self.subTest(changes=changes):
                self.assert_neutral(meal(), draft(proof_changes=changes))

    def test_rights_terms_and_source_provenance(self):
        for rights in (
            [{"source_id": "source:demo", "basis": "fixture", "terms_url": None, "evidence": "Synthetic"}],
            [{"source_id": "source:demo", "basis": "fixture", "terms_url": "http://example.invalid", "evidence": "synthetic"}],
            [{"source_id": "source:demo", "basis": "", "terms_url": "https://example.invalid", "evidence": ""}],
        ):
            self.assert_neutral(meal(), draft(proof_changes={"rights": rights}))
        for source in ({"kind": "inference"}, {"kind": "publication"},
                       {"retrieved_at": "2027-01-03T00:00:00Z"},
                       {"published_at": "2027-02-02T00:00:00Z"},
                       {"url": "file:///tmp/fake"}, {"id": "source:wrong"}):
            self.assert_neutral(meal(), draft(source_changes=source))

    def test_draft_never_reviewed_or_disputed(self):
        for changes in ({"review_status": "reviewed"}, {"reviewer": "fixture"},
                        {"reviewed_at": AS_OF}, {"basis": "inference"}, {"assertion": "disputed"},
                        {"assertion": "possible"}, {"confidence": "unknown"}, {"evidence": []},
                        {"freshness": {"layer": "static", "expires_at": AS_OF, "next_review_at": None}}):
            self.assert_neutral(meal(), draft(changes=changes))

    def test_no_safety_or_recipe_predicates(self):
        for p in ("may_use_ingredient", "uses_ingredient", "has_dietary_status",
                  "has_allergen_status", "historically_associated_with"):
            self.assert_neutral(meal(), draft(predicate=p, target="ingredient:fixture"))
        self.assert_neutral(meal(), draft(subject="beverage:fixture-wine"))

    def test_preferences_and_restrictions_are_authoritative(self):
        for ctx in (meal(craving_entity_ids=["dish_family:other"]),
                    meal(restriction_ids=["restriction:no-alcohol"]),
                    meal(preferences=[{"target": "ingredient:fixture", "direction": "avoid"}]),
                    meal(rejected_entity_ids=[FOOD]), replace(meal(), explicit_food=True)):
            self.assert_neutral(ctx, draft())

    def test_identity_market_scope(self):
        self.assert_neutral(meal(), draft(subject_id="fixture"))
        self.assert_neutral(meal(), draft(subject_id="beverage:other", approved_identities={FOOD: "beverage:other"}))
        self.assert_neutral(meal(market="JP"), draft())
        self.assert_neutral(meal(regions=("place:wrong",)), draft())
        self.assert_neutral(meal(), draft(regions=()))
        self.assert_neutral(meal(place=None, regions=()), draft())

    def test_no_rain_from_humidity_or_missing_measurement(self):
        for ctx in (meal(amount=0), meal(amount=None), meal(weather=None),
                    meal(weather={**WEATHER, "observed_at": "2027-01-01T00:00:00Z"}),
                    meal(scope=("place:other",))):
            self.assert_neutral(ctx, draft())
        self.assert_advisory(meal(amount=.1), draft())
        self.assert_neutral(meal(amount=.1), draft(conditions=[condition("/weather/precipitation_mm", 1)]))

    def test_season_and_weather_scope_never_guessed(self):
        # Fictional southern-market local month data, not hemisphere default.
        self.assert_advisory(no_weather_day(), draft(target="context_concept:summer", months=(1, 2)))
        self.assert_neutral(no_weather_day(date(2027, 7, 15)), draft(target="context_concept:summer", months=(1, 2)))
        self.assert_neutral(no_weather_day(None), draft(target="context_concept:summer", months=(1, 2)))
        self.assert_neutral(no_weather_day(), draft(target="context_concept:summer",
                                                  conditions=[condition("/meal_period", "unknown", "eq")]))
        self.assert_neutral(meal(), draft(target="context_concept:hot", months=(1,)))
        self.assert_advisory(meal(), draft(target="context_concept:hot",
                                         conditions=[condition("/weather/temperature_c", 30)]))
        self.assert_neutral(meal(weather=None), draft(target="context_concept:hot",
                                                      conditions=[condition("/weather/temperature_c", 30)]))

    def test_authored_harvest_not_venue_supply(self):
        value = {"kind": "season", "season_type": "harvest", "months": [1, 3],
                 "regional_offset_days": None, "supply": "local_fresh"}
        r = draft(subject="ingredient:fictional-crop", predicate="seasonal_window", target=value)
        sig = self.assert_advisory(no_weather_day(), r)
        self.assertEqual((sig.season_type, sig.season_supply), ("harvest", "local_fresh"))
        self.assertEqual(sig.months, (1, 3))
        self.assert_neutral(no_weather_day(date(2027, 2, 1)), r)
        self.assert_neutral(no_weather_day(None), r)
        self.assert_neutral(no_weather_day(), draft(predicate="seasonal_window",
                            target={**value, "regional_offset_days": 20}))

    def test_place_advisory_not_nearby_or_historical(self):
        self.assert_advisory(meal(), draft(predicate="associated_with_place", target=REGION))
        self.assert_neutral(meal(), draft(predicate="associated_with_place", target="place:other"))
        self.assert_neutral(meal(), draft(predicate="associated_with_place", target="context_concept:rain"))

    def test_explicit_occasion_is_theme_not_calendar_claim(self):
        r = draft(target=OCCASION)
        self.assert_neutral(meal(), r)
        s = self.assert_advisory(no_weather_day(None, occasion_ids=[OCCASION]), r)
        self.assertEqual(s.occasion_basis, "user_requested")
        self.assertIsNone(s.occasion_date)
        self.assertIsNone(s.occasion_source_id)
        self.assert_neutral(meal(occasion_ids=["fixture-festival"]), r)
        self.assert_neutral(meal(occasion_ids=["occasion:other"]), r)

    def test_explicit_occasion_cannot_bypass_month_scope(self):
        r = draft(target=OCCASION, months=(1,))
        self.assert_advisory(no_weather_day(occasion_ids=[OCCASION]), r)
        self.assert_neutral(no_weather_day(None, occasion_ids=[OCCASION]), r)
        self.assert_neutral(no_weather_day(date(2027, 2, 1), occasion_ids=[OCCASION]), r)

    def test_dated_local_occasion(self):
        raw = context(schema_version=2, market="AU", destination_id=PLACE)
        def ctx(*events):
            return MealContext.from_validated(raw, as_of=AS_OF, region_ids=[REGION],
                                              local_date=date(2027, 1, 15), calendar_occasions=events)
        r = draft(target=OCCASION)
        s = self.assert_advisory(ctx(event()), r)
        self.assertEqual((s.occasion_basis, s.occasion_date, s.occasion_source_id, s.occasion_source_url),
                         ("dated_local_calendar", "2027-01-15", "source:fixture-local-calendar",
                          "https://example.invalid/calendar"))
        for bad in (event(local_date=date(2027, 1, 16)), event(market="JP"), event(region_id="place:wrong"),
                    event(retrieved_at="2027-01-16T00:00:00Z"), event(source_id="fake"),
                    event(source_url="http://example.invalid/calendar"), event(occasion_id="occasion:other")):
            self.assert_neutral(ctx(bad), r)

    def test_raw_unsupported_occasion_not_general_scope(self):
        r = draft(target="context_concept:hot",
                  conditions=[condition("/weather/temperature_c", 30),
                              condition("/occasion_ids", OCCASION, "eq")])
        self.assert_neutral(meal(occasion_ids=[OCCASION]), r)
        self.assert_advisory(replace(meal(occasion_ids=[OCCASION]), validated_occasion_ids=(OCCASION,)), r)

    def test_reviewed_occasion_remains_reviewed(self):
        base = rule(conditions=())
        row = {**base.claim, "value": {"kind": "entity_ref", "entity_id": OCCASION}}
        r = ContextClaim(base.market, row, base.sources, base.release_sha256)
        self.assertEqual(infer_context(meal(), [r]).signals, ())
        result = infer_context(meal(occasion_ids=[OCCASION]), [r])
        self.assertEqual(len(result.signals), 1)
        self.assertEqual(result.signals[0].occasion_basis, "user_requested")
        self.assertEqual(result.provisional_signals, ())
