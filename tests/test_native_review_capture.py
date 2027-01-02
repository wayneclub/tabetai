"""Native producer observations are atomic and diagnostic, never review populations."""
from concurrent.futures import Future
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from tabetai.application.integration.google_facts import GoogleFacts
from tabetai.application.integration.records import card_data
from tabetai.application.recommendation.preparation import _band_observation
from tabetai.providers.adapters.tabelog import rating_bands
from tabetai.domain.review_capture import sample_capture
from tabetai.domain.review_diagnostics import group_coverage
from tabetai.domain.review_distribution import NATIVE_HISTOGRAM, native_histogram
from tabetai.providers.adapters import google_maps, opentable
from tabetai.providers.clients import google_places
from test_google_places import FEATURE, PLACE_ID, record, saved
from test_review_default_analysis import evaluated
from test_venue_data import ARGS, place as venue


def place(bins, total, **kw):
    return google_places._place(record(reviews=total, f175=[None, None, None, bins], **kw))


def profile(bins, total, rid=42):
    state = {"restaurantProfile":{"restaurant":{"name":"Fixture", "restaurantId":rid,
             "statistics":{"reviews":{"allTimeTextReviewCount":900,
             "ratings":{"count":total,"overallRatingsDistribution":bins}}}}}}
    return '<script id="primary-window-vars" type="application/json">'+json.dumps({"windowVariables":{"__INITIAL_STATE__":state}})+'</script>'


def pack(row, info):
    out = evaluated(row,info)
    return dict(review_analysis_coverage=out["coverage"], review_analysis_diagnostics=out["diagnostics"])


def labels(row, info):
    return evaluated(row,info)["diagnostics"]["distribution"]["labels"]


class AtomicNativeCapture(TestCase):
    def test_maps_listing_and_shortlist_use_independent_vote_total(self):
        first = place([0,0,40,0,0],40)
        detail = place([60,0,0,0,60],120)
        row = google_maps._row(first)
        row["market"] = "JP"
        self.assertEqual(row[NATIVE_HISTOGRAM]["native_vote_total"],40)
        calls=[]
        def own(*a, **k):
            calls.append("detail")
            return detail
        def reviews(*a, **k):
            calls.append("reviews")
            return {}
        cat = google_maps.GoogleMapsCatalog(read=own,reviews=reviews)
        info=cat.enrich_shortlist(row)
        self.assertCountEqual(calls,["detail","reviews"])
        self.assertEqual(info["reviews"],40)  # ranking/display unchanged
        self.assertEqual(info[NATIVE_HISTOGRAM]["native_vote_total"],120)
        # Distinct valid snapshots disagree on shape: no winner invented.
        self.assertEqual(evaluated(row,info)["diagnostics"]["distribution"]["reason"],
                         "conflicting_source_histograms")
        # A row with no histogram cannot invalidate a genuine later observation.
        bare=google_maps._row(place(None,40))
        bare["market"]="JP"
        self.assertEqual(labels(bare,info)["distribution_split"]["status"],"observed")

    def test_invalid_later_maps_snapshot_does_not_overwrite_complete(self):
        row = google_maps._row(place([60,0,0,0,60],120))
        row["market"]="JP"
        # This response has matching identity but an independently published
        # total inconsistent with its own vector.
        cat=google_maps.GoogleMapsCatalog(read=lambda *a,**k:place([0,0,0,0,200],201),
                                         reviews=lambda *a,**k:{})
        info=cat.enrich_shortlist(row)
        self.assertEqual(info[NATIVE_HISTOGRAM]["native_vote_total"],120)
        self.assertEqual(labels(row,info)["distribution_split"]["status"],"observed")

    def test_maps_fact_meta_verified_branch_and_not_mixed_with_listing(self):
        first=place(None,89)
        raw=record(reviews=120,f175=[None,None,None,[60,0,0,0,60]])
        with patch.object(google_places,"_read",return_value=[None]*6+[raw]):
            stars=google_places._read_meta(FEATURE,"ja",None,None)
        self.assertEqual(stars[NATIVE_HISTOGRAM]["native_vote_total"],120)
        self.assertEqual(stars[NATIVE_HISTOGRAM]["state"],"complete")
        raw[78]="wrong"
        with patch.object(google_places,"_read",return_value=[None]*6+[raw]):
            wrong=google_places._read_meta(FEATURE,"ja",None,None)
        self.assertEqual(wrong[NATIVE_HISTOGRAM]["reason"],"unverified_branch")
        self.assertNotIn("native_vote_total",wrong[NATIVE_HISTOGRAM])
        g=GoogleFacts(lambda *_:[first],lambda _:[],stars=lambda _:{
            NATIVE_HISTOGRAM:stars[NATIVE_HISTOGRAM],"histogram":stars["histogram"]})
        self.addCleanup(g.stop)
        row=dict(provider="opentable",id="42",provider_id="opentable:42",market="JP",reviews=89,
                 name=first["name"],url="https://example.invalid/fixture")
        g.start(row,saved(first)["place"])
        g.settle([row["url"]],1)
        found=g.of(row["url"])
        self.assertEqual(found["reviews"],89)
        self.assertEqual(labels(row,{"google":found})["distribution_split"]["status"],"observed")

    def test_opentable_same_rid_full_partial_mismatch_and_missing_total(self):
        full={"one":60,"two":0,"three":0,"four":0,"five":60}
        row=dict(provider="opentable",id="42",provider_id="opentable:42",market="US",
                 name="Fixture",url="https://www.opentable.com/restaurant/profile/42",reviews=900)
        for bins,total,rid,reason in (
            (full,120,42,"complete_source_histogram"),
            (full,119,42,"native_vote_total_mismatch"),
            ({"one":60,"five":60},120,42,"partial_or_invalid_histogram"),
            (full,None,42,"native_vote_total_missing"),
            (full,120,43,"unverified_branch"),
        ):
            with self.subTest(reason=reason):
                session=Mock()
                session.fetch_text.return_value=(200,profile(bins,total,rid))
                with patch.object(opentable.browser_http,"get_session",return_value=session):
                    info=opentable.OpenTableCatalog._own_page(row,"en")
                session.fetch_text.assert_called_once()
                result=evaluated(row,info)
                self.assertEqual(result["diagnostics"]["distribution"]["reason"],reason)
                self.assertEqual(bool(result["signals"]), reason=="complete_source_histogram")
                if reason!="complete_source_histogram":
                    self.assertNotIn("review_counts_by_rating",info)

    def test_only_accepted_same_branch_partner_contributes_native_evidence(self):
        row=venue("tabelog",branch="West",market="JP")
        other=venue("opentable",branch="West",proven=True,rating=4.5,reviews=900,
                    **{NATIVE_HISTOGRAM:native_histogram([60,0,0,0,60],120)})
        merged,info=card_data(row,{},[other],ARGS,"tabelog",[])
        self.assertEqual(labels(merged,info)["distribution_split"]["status"],"observed")
        self.assertNotIn(NATIVE_HISTOGRAM,json.dumps(merged["also_on"]))
        for rejected in (dict(other,branch="East"),dict(other,rating_source="google_maps")):
            merged,info=card_data(row,{},[rejected],ARGS,"tabelog",[])
            self.assertEqual(labels(merged,info)["distribution_split"]["status"],"insufficient")

    def test_existing_tabelog_band_capture_distinguishes_read_states(self):
        row = dict(provider="tabelog",id="fixture",provider_id="tabelog:fixture",market="JP",reviews=120)
        names = [f"{i/10:.1f} - {(i+4)/10:.1f}" for i in range(10,50,5)] + ["5.0"]
        graph = '<ul class="ratings-contents__graph">' + ''.join(
            '<li class="ratings-contents__item"><span class="ratings-contents__item-score">'+name+
            '</span><span class="ratings-contents__item-num-strong">'+str(n)+'</span></li>'
            for name,n in zip(names,[60,0,0,0,0,0,0,0,60]))+'</ul>'
        raw = rating_bands(graph)
        self.assertEqual(raw,[60,0,0,0,0,0,0,0,60])
        ready = Future()
        ready.set_result(raw)
        good = _band_observation(row,{"_has_rating_bands":True},ready)
        self.assertEqual(labels(row,good)["distribution_split"]["status"],"observed")
        pending = Future()
        cancelled = Future()
        cancelled.cancel()
        failed = Future()
        failed.set_exception(OSError("private diagnostic"))
        empty = Future()
        empty.set_result(None)
        for job,info,state in (
            (pending,{"_has_rating_bands":True},"pending"),
            (cancelled,{"_has_rating_bands":True},"cancelled"),
            (failed,{"_has_rating_bands":True},"failed"),
            (empty,{"_has_rating_bands":True},"parse_empty"),
            (None,{"_has_rating_bands":True,"_detail_deferred":True},"deferred"),
            (None,{},"not_offered"),
        ):
            capture = _band_observation(row,info,job)
            decision = evaluated(row,capture)
            self.assertEqual(decision["coverage"]["distribution"],"insufficient")
            self.assertEqual(decision["diagnostics"]["distribution"]["sources"][0]["capture"]["state"],state)
            self.assertNotIn("private diagnostic",json.dumps(decision))

    def test_privacy_safe_eight_search_groups_separate_shapes_and_sample_reasons(self):
        # Fictional offline fixture searches, not eight live provider searches.
        row=dict(provider="tabelog",provider_id="tabelog:fixture",id="fixture",market="JP")
        configurations=[
            native_histogram([20,0,0,0,20],40),
            native_histogram([50,0,0,0,50],100),
            native_histogram([0,0,0,0,200],200),
            native_histogram([0,0,100,0,0],100),
            native_histogram(None,None,state="pending"),
            native_histogram([50,0,0,0,50],101),
            native_histogram([0,0,20,0,0],20),
            native_histogram([50,0,0,0,50],100,state="unverified_branch"),
        ]
        capture=sample_capture("tabelog",[
            dict(review_id="private",text="private review",published_at="2026-11-01"),
            dict(review_id="private-2",published_at="2026-11-01")],
            basis="bounded_review_list",branch_verified=True)
        outputs=[]
        for obs in configurations:
            outputs.append(pack(row,{NATIVE_HISTOGRAM:obs,"_review_capture":[capture]}))
        group=group_coverage(outputs)
        split=group["distribution_labels"]["distribution_split"]
        concentrated=group["distribution_labels"]["distribution_concentrated"]
        self.assertEqual(group["cards"],8)
        self.assertEqual(split["coverage"],dict(observed=2,neutral=2,insufficient=4))
        self.assertEqual(concentrated["coverage"],dict(observed=1,neutral=2,insufficient=5))
        self.assertEqual(split["eligible"],4)
        self.assertEqual(concentrated["eligible"],3)
        self.assertEqual(group["rates"]["review_frequency"]["eligible"],0)
        self.assertEqual(group["rates"]["trend_90d"]["eligible"],0)
        self.assertEqual(group_coverage([])["distribution_labels"]["distribution_split"]["eligible_per_card"],None)
        diag=outputs[0]["review_analysis_diagnostics"]["trend_90d"]["sources"][0]["capture"]
        self.assertEqual((diag["received"],diag["exact_publication_days"],diag["distinct_publication_days"]),(2,2,1))
        self.assertNotIn("private",json.dumps(outputs))
        self.assertNotIn("2026-11-01",json.dumps(outputs))
        self.assertNotIn('"bins":',json.dumps(outputs))
