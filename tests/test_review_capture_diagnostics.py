"""Existing source captures, exact populations, reason splits, and no fabricated evidence."""
from argparse import Namespace
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch

from tabetai.domain.review_capture import sample_capture
from tabetai.domain.review_comparison import review_analysis
from tabetai.domain.review_diagnostics import group_coverage
from tabetai.domain.review_topics import strong_topics
from tabetai.domain.signals.diet import dietary_confirmation
from tabetai.localization.i18n import _t
from tabetai.presentation.muse.compare import _compare_pill,_comparison_tags
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.providers.adapters.opentable import OpenTableCatalog,_parse_review
from tabetai.providers.adapters.ifoodie import IFoodieCatalog
from test_ifoodie import _fake_opener,SAMPLE_URL
import test_review_default_analysis as default_analysis
from test_review_default_analysis import args,DAY,KEYS,LANGS


def evaluated(row,info):
    with patch("tabetai.domain.review_comparison.today_at_destination",return_value=DAY):
        return review_analysis(args(),row,info)


class ReviewCapture(TestCase):
    def test_opentable_native_text_capture_precedes_display_truncation(self):
        row=dict(provider="opentable",id="42",provider_id="opentable:42",
                 market="US",rating=4.5,reviews=100,name="Fixture",
                 url="https://www.opentable.com/restaurant/profile/42")
        records=[_parse_review(dict(reviewId=f"fixture-private-{i}",text=f"The staff were friendly. Sample {i}.",
                                     rating=dict(overall=4,food=4,service=5),submittedDateTime="2026-12-12T12:00:00Z"))
                 for i in range(10)]
        cat=OpenTableCatalog()
        with patch.object(cat,"reviews",return_value={"reviews":records}) as read, \
             patch.object(cat,"_own_page",return_value={**row,"_source_profile_verified":True}) as page:
            info=cat._page_and_reviews(row,"en")
        read.assert_called_once_with(row["url"],page_size=10,locale="en")
        page.assert_called_once()
        self.assertEqual(len(info["reviews_recent"]),5)
        self.assertEqual(info["review_topics"][0]["sample_size"],10)
        self.assertTrue(strong_topics(info["review_topics"]))
        self.assertNotIn("review_aspects",info)  # Native numeric aspects still need separate rights.
        result=evaluated(row,info)
        self.assertEqual(result["coverage"]["aspects"],"observed")
        self.assertEqual(result["diagnostics"]["aspects"]["reason"],"source_local_text_opinions")
        self.assertEqual(result["diagnostics"]["platform_difference"]["reason"],"missing_reference_cohort")
        self.assertEqual(result["diagnostics"]["review_frequency"]["reason"],"nonpopulation_date_coverage")
        self.assertEqual(result["coverage"]["trend_90d"],"insufficient")
        rendered=json.dumps(result)
        for secret in ("fixture-private-","The staff were friendly","2026-12-12T12"):
            self.assertNotIn(secret,rendered)
        with patch.object(cat,"reviews",return_value={"reviews":records}), \
             patch.object(cat,"_own_page",return_value={**row,"_source_profile_verified":False}):
            wrong=cat._page_and_reviews(row,"en")
        self.assertNotIn("review_topics",wrong)
        self.assertEqual(wrong["_review_capture"][0]["reason"],"unverified_branch")

    def test_existing_ifoodie_fixture_does_not_use_visit_count_as_vote_total(self):
        calls=[]
        with patch("socket.getaddrinfo",side_effect=AssertionError("network prohibited")), \
             patch("socket.socket.connect",side_effect=AssertionError("network prohibited")):
            info=IFoodieCatalog(opener=_fake_opener(calls)).detail(SAMPLE_URL,"tw")
        self.assertEqual(info["reviews"],88)
        self.assertEqual(sum(info["review_counts_by_rating"].values()),8)
        self.assertEqual(sum("/api/checkin/" in r.full_url for r,_ in calls),1)
        row={**info,"market":"TW"}
        result=evaluated(row,info)
        self.assertEqual(result["diagnostics"]["distribution"]["reason"],"native_vote_total_missing")
        self.assertNotIn("review_comparison",info)

    def test_tripadvisor_uses_only_native_original_sample_on_returned_branch(self):
        from pathlib import Path
        from tabetai.providers.adapters.tripadvisor import _normalize_detail
        from test_tripadvisor import SAMPLE_URL
        root=Path(__file__).parent/"fixtures/tripadvisor"
        detail=json.loads((root/"detail.json").read_text())["RestaurantPresentation_searchRestaurantsById"]["restaurants"][0]
        content=json.loads((root/"content.json").read_text())["Content__location"]
        original=json.loads((root/"reviews.json").read_text())["ReviewsProxy_getPublishedReviewsForLocation"][0]["result"]["reviews"][0]
        records=[{**original,"id":f"private-review-{i}","text":f"Friendly staff. Sample {i}.",
                  "translationInfo":{"translationType":"NONE"},"publishedDate":"2026-12-10"} for i in range(10)]
        records += [{**records[0],"id":"translation","text":"Rude staff.","translationInfo":{"translationType":"TRANSLATED"}}]
        info=_normalize_detail(detail,content=content,reviews=records,url=SAMPLE_URL)
        self.assertEqual(info["review_topics"][0]["sample_size"],10)
        self.assertEqual(info["_review_capture"][0]["reason"],"nonpopulation_date_coverage")
        self.assertEqual(info["_review_capture"][0]["exact_publication_days"],10)
        wrong=deepcopy(content)
        wrong["detail"]["info"]["locationId"]=99999
        mismatch=_normalize_detail(detail,content=wrong,reviews=records,url=SAMPLE_URL)
        self.assertNotIn("review_topics",mismatch)

    def test_native_total_required_and_all_shapes_when_verified(self):
        for source in ("opentable","ifoodie"):
            row=dict(provider=source,provider_id="fixture",market="US",reviews=100)
            for native,reason in ((None,"native_vote_total_missing"),(99,"native_vote_total_mismatch")):
                info=dict(review_counts_by_rating=[50,0,0,0,50])
                if native is not None: info["rating_vote_count"]=native
                out=evaluated(row,info)
                self.assertEqual(out["coverage"]["distribution"],"insufficient")
                self.assertEqual(out["diagnostics"]["distribution"]["reason"],reason)
            out=evaluated(row,dict(review_counts_by_rating=[50,0,0,0,50],rating_vote_count=100))
            self.assertEqual(out["coverage"]["distribution"],"observed")
            self.assertEqual(out["signals"][0]["label"],"distribution_split")

    def test_reasons_and_denominators_not_inflated_by_sample_or_unknown_source(self):
        row, info=default_analysis.DefaultAnalysis().fixture()
        positive=evaluated(row,info)
        absent=evaluated(row,{})
        neutral=evaluated(row,{"review_counts_by_rating":[0,0,100,0,0]})
        pack=lambda evidence: dict(review_analysis_coverage=evidence["coverage"],
                                   review_analysis_diagnostics=evidence["diagnostics"])
        main=group_coverage([pack(positive),pack(absent)])
        backups=group_coverage([pack(neutral)])
        self.assertEqual(main["cards"],2)
        for kind in KEYS:
            self.assertEqual(main["coverage"][kind],dict(observed=1,neutral=0,insufficient=1))
            self.assertEqual(main["rates"][kind],dict(eligible=1,eligible_per_card=.5,observed_per_eligible=1))
            self.assertEqual(backups["rates"][kind]["observed_per_eligible"],0 if kind=="distribution" else None)
        self.assertEqual(main["reason_counts"]["platform_difference"]["missing_reference_cohort"],1)
        self.assertEqual(main["source_counts"]["distribution"]["tabelog"]["observed"],1)
        detail=sample_capture("yelp",[dict(review_id="private",published_at="2026-12-12")],
                              basis="native_review_sample",branch_verified=True)
        self.assertEqual(detail["reason"],"source_derivation_not_allowed")
        self.assertNotIn("received",detail)
        self.assertNotIn("private",json.dumps(detail))
        self.assertEqual(group_coverage([])["rates"]["distribution"]["eligible_per_card"],None)


class DietaryCues(TestCase):
    def test_confirm_even_without_hits_both_cards_all_languages(self):
        row=dict(provider="opentable",id="fixture",name="Fixture",rank=1,market="US",
                 rating=4.5,reviews=100,url="https://example.invalid/fixture")
        for lang in LANGS:
            for field,value,key in (("allergy","peanut","allergy_confirmation_required"),
                                    ("avoid","pork","dietary_confirmation_required")):
                opts=Namespace(lang=lang,market="US",date=None,time=None,budget=None,people=None,**{field:value})
                info=dict(menu=[dict(name="Unknown Rice")])
                before=deepcopy(info)
                required=dietary_confirmation(opts)
                self.assertEqual(required["dietary_status"],"unverified")
                self.assertTrue(required["requires_restaurant_confirmation"])
                cue=_t(opts,key)
                full=_render_card(1,row,info,None,opts,"")
                no_args=Namespace(lang=lang,market="US",date=None,time=None,budget=None,people=None)
                compare=_comparison_tags({**row,"dietary_confirmation":required},no_args,{},lambda _:None,_compare_pill)
                self.assertIn(cue,full)
                self.assertIn(cue,compare)
                self.assertEqual(info,before)
                self.assertNotIn(cue,_render_card(1,row,info,None,no_args,""))
