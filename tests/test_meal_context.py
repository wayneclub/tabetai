"""Recovered fictional P3 acceptance cases. No provider or actual venue facts."""
from datetime import date
from unittest import TestCase
from tabetai.domain.meal_context import ContextClaim, MealContext, infer_context
from tests.food_fixtures import claim, context

AS_OF="2027-01-15T00:00:00Z"
PLACE="place:fixture-city"
REGION="place:fixture-region"
DIGEST="a"*64
FOOD="dish_family:fixture-food"
ACCESS="venue_format:fixture-indoor"
SOURCES={"source:demo":{"kind":"publication"}}
WEATHER=dict(basis="forecast", target_at="2027-01-15T02:00:00Z",
             observed_at=AS_OF, source_id="source:fixture-weather", temperature_c=31, humidity_percent=80)

def meal(*,market="AU",place=PLACE,weather=WEATHER,scope=(PLACE,),regions=(REGION,),as_of=AS_OF,amount=3.,**changes):
    raw=context(schema_version=2,market=market,timezone="Australia/Sydney",destination_id=place,
                meal_at="2027-01-15T02:00:00Z",weather=weather,**changes)
    return MealContext.from_validated(raw,as_of=as_of,region_ids=regions,weather_scope_ids=scope,precipitation_mm=amount)

def condition(path,value,op="gte"):
    return dict(intent_path=path,operator=op,value=value)

def rule(number=1,*,market="AU",subject=FOOD,concept="hot",conditions=None,regions=(),months=(),year=None,digest=DIGEST,**changes):
    if conditions is None:
        conditions=(condition("/weather/temperature_c",30),)
    row=claim(number,subject,"contextual_affinity",f"context_concept:{concept}",schema_version=2,
              scope=dict(region_ids=list(regions),months=list(months),year=year,conditions=list(conditions)),**changes)
    return ContextClaim(market,row,SOURCES,digest)

def season(number=3,*,market="AU",months=(1,2),regions=(REGION,),offset=None):
    row=claim(number,FOOD,"seasonal_window",
              dict(kind="season",season_type="harvest",months=list(months),regional_offset_days=offset,supply="local_fresh"),
              schema_version=2,scope=dict(region_ids=list(regions),months=[],year=None,conditions=[]))
    return ContextClaim(market,row,SOURCES,DIGEST)

def rain():
    return rule(2,subject=ACCESS,concept="rain",conditions=(condition("/weather/precipitation_mm",1),))

class ContextCases(TestCase):
    def test_hot_and_rain(self):
        result=infer_context(meal(),[rain(),rule()])
        self.assertEqual({(s.channel,s.subject_id) for s in result.signals},{("taste",FOOD),("access",ACCESS)})
        for s in result.signals:
            self.assertEqual(s.weather_source_id,WEATHER["source_id"])
            self.assertEqual(s.source_ids,("source:demo",))
            self.assertEqual(s.release_sha256,DIGEST)

    def test_conditions_and(self):
        r=rule(conditions=(condition("/weather/temperature_c",30),condition("/weather/humidity_percent",90)))
        self.assertFalse(infer_context(meal(),[r]).signals)
    def test_southern_season(self):
        self.assertEqual(len(infer_context(meal(),[season()]).signals),1)
        self.assertFalse(infer_context(meal(),[season(market="JP")]).signals)
        self.assertFalse(infer_context(meal(),[season(months=(6,7,8))]).signals)
    def test_region_mismatch(self):
        self.assertFalse(infer_context(meal(regions=("place:other",)),[season()]).signals)
    def test_unknown_region(self):
        r=infer_context(meal(place=None,regions=()),[season()])
        self.assertFalse(r.signals); self.assertIn("context_condition_unknown",r.unknowns)
    def test_weather_missing(self):
        r=infer_context(meal(weather=None),[rule(),season(),rain()])
        self.assertEqual([s.claim_id for s in r.signals],["claim:demo:3"]); self.assertIn("weather_unknown",r.unknowns)
    def _weather_neutral(self,weather,reason):
        r=infer_context(meal(weather=weather),[rule(),rain()])
        self.assertFalse(r.signals); self.assertIn(reason,r.unknowns)
    def test_stale(self):
        self._weather_neutral({**WEATHER,"observed_at":"2027-01-13T00:00:00Z"},"weather_stale")
    def test_weather_no_source(self):
        self._weather_neutral({**WEATHER,"source_id":""},"weather_provenance_unknown")
    def test_wrong_location(self):
        for scope in ((),(REGION,),("place:other",)):
            r=infer_context(meal(scope=scope),[rule(),rain()])
            self.assertFalse(r.signals);self.assertIn("weather_location_unknown_or_mismatch",r.unknowns)
    def test_wrong_time_same_day(self):
        self._weather_neutral({**WEATHER,"target_at":"2027-01-15T08:00:00Z"},"weather_not_for_meal_time")
    def test_climate(self):
        self._weather_neutral({**WEATHER,"basis":"climate_average"},"weather_is_climate_average")
    def test_future_issue(self):
        self._weather_neutral({**WEATHER,"observed_at":"2027-01-15T01:00:00Z"},"weather_from_future")
    def test_future_observation(self):
        self._weather_neutral({**WEATHER,"basis":"observation"},"weather_observation_from_future")
    def test_current_observation(self):
        self.assertEqual(len(infer_context(meal(weather={**WEATHER,"basis":"observation","target_at":AS_OF}),[rule()]).signals),1)
    def test_invalid_temperature(self):
        for temp in (True,float("nan"),500):
            self.assertEqual([s.channel for s in infer_context(meal(weather={**WEATHER,"temperature_c":temp}),[rule(),rain()]).signals],["access"])
    def test_humidity_not_precipitation(self):
        self.assertEqual([s.channel for s in infer_context(meal(amount=None),[rule(),rain()]).signals],["taste"])
    def test_zero_rain(self):
        self.assertEqual([s.channel for s in infer_context(meal(amount=0),[rule(),rain()]).signals],["taste"])
    def test_craving(self):
        self.assertEqual([s.channel for s in infer_context(meal(craving_entity_ids=["dish_family:explicit"]),[rule(),rain(),season()]).signals],["access"])
    def test_unresolved_explicit(self):
        q=MealContext.from_validated(context(schema_version=2,market="AU",destination_id=PLACE),as_of=AS_OF,explicit_food=True,region_ids=[REGION],local_date=date(2027,1,15))
        self.assertFalse(infer_context(q,[season()]).signals)
    def test_rejection(self):
        self.assertEqual([s.channel for s in infer_context(meal(rejected_entity_ids=[FOOD]),[rule(),rain()]).signals],["access"])
    def test_no_alcohol_policy_handoff(self):
        event=dict(target="ingredient:alcohol",direction="avoid",hard=True)
        q=meal(restriction_ids=["restriction:no_alcohol"],preferences=[event])
        event["target"]="changed"
        self.assertEqual(q.preferences[0]["target"],"ingredient:alcohol")
        self.assertEqual(q.restriction_ids,("restriction:no_alcohol",))
        self.assertFalse(infer_context(q,[rule(subject="beverage:fixture-wine")]).signals)
    def test_draft(self):
        r=infer_context(meal(),[rule(review_status="draft"),rain()])
        self.assertEqual([s.channel for s in r.signals],["access"]);self.assertIn("context_claim_unverified_or_conditional",r.unknowns)
    def test_expiry(self):
        self.assertFalse(infer_context(meal(),[rule(freshness=dict(layer="static",expires_at="2027-01-01T00:00:00Z",next_review_at=None))]).signals)
    def test_disputed_possible_exceptions(self):
        for changes in (dict(assertion="disputed"),dict(assertion="possible"),dict(exceptions=["Season can vary"])):
            self.assertFalse(infer_context(meal(),[rule(**changes)]).signals)
    def test_missing_source(self):
        r=rule();self.assertFalse(infer_context(meal(),[ContextClaim(r.market,r.claim,{},DIGEST)]).signals)
    def test_source_inference(self):
        r=rule();self.assertFalse(infer_context(meal(),[ContextClaim(r.market,r.claim,{"source:demo":{"kind":"inference"}},DIGEST)]).signals)
    def test_mixed_release(self):
        r=infer_context(meal(),[rule(),rule(2,digest="b"*64)])
        self.assertFalse(r.signals);self.assertIn("context_release_mismatch",r.unknowns)
    def test_ungrounded(self):
        r=infer_context(meal(),[rule(conditions=(),regions=[REGION])])
        self.assertFalse(r.signals);self.assertIn("context_rule_not_grounded",r.unknowns)
    def test_unsupported_path(self):
        r=infer_context(meal(),[rule(conditions=(condition("/weather/wind_knots",10),))])
        self.assertFalse(r.signals);self.assertIn("context_condition_unsupported",r.unknowns)
    def test_local_rollover(self):
        q=MealContext.from_validated(context(schema_version=2,market="AU",timezone="Australia/Sydney",destination_id=PLACE,meal_at="2026-12-31T16:00:00Z"),as_of=AS_OF,region_ids=[REGION])
        self.assertEqual(q.local_date,date(2027,1,1));self.assertEqual(len(infer_context(q,[season()]).signals),1)
    def test_local_date_without_time(self):
        q=MealContext.from_validated(context(schema_version=2,market="AU",destination_id=PLACE,weather=WEATHER),as_of=AS_OF,local_date=date(2027,1,15),region_ids=[REGION],weather_scope_ids=[PLACE])
        r=infer_context(q,[rule(),season()])
        self.assertEqual([s.claim_id for s in r.signals],["claim:demo:3"]);self.assertIn("weather_meal_time_unknown",r.unknowns)
    def test_no_date(self):
        q=MealContext.from_validated(context(schema_version=2,market="AU",destination_id=PLACE),as_of=AS_OF,region_ids=[REGION])
        self.assertFalse(infer_context(q,[season()]).signals)
    def test_offset(self):
        r=infer_context(meal(),[season(offset=20)])
        self.assertFalse(r.signals);self.assertIn("context_season_offset_unresolved",r.unknowns)
    def test_dedup(self):
        a,b=rule(),rain();self.assertEqual(infer_context(meal(),[a,b]),infer_context(meal(),[b,a,a]))
    def test_crosswalk_core(self):
        o=rule(subject="dish_family:ramen");mapping={"dish_family:ramen":"ramen"}
        r=ContextClaim(o.market,o.claim,o.sources,DIGEST,subject_id="ramen",approved_identities=mapping)
        mapping["dish_family:ramen"]="other"
        s=infer_context(meal(),[r]).signals[0];self.assertEqual((s.subject_id,s.channel),("ramen","taste"))
    def test_crosswalk_rejections(self):
        o=rule(subject="dish_family:ramen");r=ContextClaim(o.market,o.claim,o.sources,DIGEST,subject_id="ramen",approved_identities={"dish_family:ramen":"ramen"})
        for rej in ("dish_family:ramen","ramen"):
            self.assertFalse(infer_context(meal(rejected_entity_ids=[rej]),[r]).signals)
        self.assertFalse(infer_context(meal(craving_entity_ids=["ramen"]),[r]).signals)
    def test_crosswalk_unapproved(self):
        o=rule(subject="dish_family:ramen")
        for mapping in ({},{"dish_family:ramen":"other"}):
            r=infer_context(meal(),[ContextClaim(o.market,o.claim,o.sources,DIGEST,subject_id="ramen",approved_identities=mapping)])
            self.assertFalse(r.signals);self.assertIn("context_identity_unverified",r.unknowns)
    def test_crosswalk_type_conflict(self):
        o=rule(subject="dish_family:ramen")
        for bad in ("dish_variant:ramen","beverage:ramen","venue_format:ramen"):
            self.assertFalse(infer_context(meal(),[ContextClaim(o.market,o.claim,o.sources,DIGEST,subject_id=bad,approved_identities={"dish_family:ramen":bad})]).signals)
    def test_crosswalk_beverage(self):
        o=rule(subject="beverage:fixture-wine")
        self.assertFalse(infer_context(meal(restriction_ids=["restriction:no_alcohol"]),[ContextClaim(o.market,o.claim,o.sources,DIGEST,subject_id="ramen",approved_identities={"beverage:fixture-wine":"ramen"})]).signals)
    def test_context_canonical_object(self):
        o=rule();r=ContextClaim(o.market,o.claim,o.sources,DIGEST,object_id="warm-weather",approved_identities={"context_concept:hot":"warm-weather"})
        self.assertEqual(infer_context(meal(),[r]).signals[0].concept_id,"warm-weather")
    def test_object_unapproved_or_conflict(self):
        o=rule()
        for target,bindings in (("hot",{}),("dish_family:hot",{"context_concept:hot":"dish_family:hot"})):
            self.assertFalse(infer_context(meal(),[ContextClaim(o.market,o.claim,o.sources,DIGEST,object_id=target,approved_identities=bindings)]).signals)
    def test_noncontext_object(self):
        o=rule();r=dict(o.claim,value={"kind":"entity_ref","entity_id":"beverage:other"})
        self.assertFalse(infer_context(meal(),[ContextClaim(o.market,r,o.sources,DIGEST,object_id="context_concept:hot",approved_identities={"beverage:other":"context_concept:hot"})]).signals)
    def test_time_party(self):
        r=rule(conditions=(condition("/meal_period","lunch","eq"),condition("/party_size",2)))
        self.assertFalse(infer_context(meal(meal_period="lunch"),[r]).signals)
        self.assertEqual(len(infer_context(meal(meal_period="lunch",party_size=2),[r]).signals),1)
    def test_no_data(self):
        r=infer_context(meal(),[]);self.assertFalse(r.signals);self.assertIn("context_evidence_missing",r.unknowns)
