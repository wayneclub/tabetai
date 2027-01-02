"""All-five default review analysis, observed-only display and safety boundaries."""
from argparse import Namespace
from copy import deepcopy
from datetime import timedelta
import json
from unittest import TestCase
from unittest.mock import patch

from tabetai.domain.platforms import DEFAULT, MAP_SOURCE
from tabetai.domain.review_comparison import review_analysis, review_signals, observed_signals
from tabetai.domain.review_rank_shadow import propose_shadow_order
from tabetai.localization.i18n import _t
from tabetai.presentation.muse.review_evidence import review_rows, provisional_context_row
from tabetai.presentation.muse.compare import _compare_pill, _comparison_tags
from tabetai.presentation.muse.recommendation import _render_card
from test_review_comparison import DAY, MARKET, ROW, ANCHOR, platforms, windows
from test_review_rank_shadow import aspect_item, compare, study

LANGS = ("zh-TW","zh-CN","en","ja","ko","es")
KEYS = {"platform_difference","distribution","aspects","review_frequency","trend_90d"}


def frequency(prior=50,recent=30):
    dates = ([DAY-timedelta(days=8+i%28) for i in range(prior)] +
             [DAY-timedelta(days=1+i%7) for i in range(recent)])
    return dict(branch=ANCHOR, market=MARKET, source=DEFAULT, origin="native",
                start=str(DAY-timedelta(days=35)), end=str(DAY-timedelta(days=1)),
                method="all_published_ratings", date_basis="published", complete=True,
                verified_branch=True, comparable=True, known_seasonal_or_method_break=False,
                population_n=len(dates), votes=[dict(review_id=f"private-{i}",published_at=str(d))
                                              for i,d in enumerate(dates)])


def signal(spec):
    return next(x for x in review_signals(ROW,{"review_comparison":spec},as_of=DAY)
                if x["kind"]=="review_frequency")


def args(lang="en"):
    return Namespace(lang=lang,market="JP",date=None,time=None,budget=None,people=None)


def evaluated(row, info):
    with patch("tabetai.domain.review_comparison.today_at_destination", return_value=DAY):
        return review_analysis(args(),row,info)


class Frequency(TestCase):
    def test_normal_increase_decrease_and_small_population(self):
        up, down = signal({"frequency":frequency()}), signal({"frequency":frequency(40,1)})
        self.assertEqual((up["label"],down["label"]),("frequency_higher","frequency_lower"))
        self.assertEqual((up["n"],down["n"]),([50,30],[40,1]))
        self.assertGreater(up["recent_share_interval"][0],.2)
        self.assertLess(down["recent_share_interval"][1],.2)
        self.assertEqual(signal({"frequency":frequency(40,10)})["status"],"neutral")
        self.assertEqual(signal({"frequency":frequency(7,30)})["status"],"insufficient")
        self.assertEqual(signal({"frequency":frequency(15,9)})["status"],"insufficient")
        self.assertNotIn("private-",json.dumps(up))

    def test_incomplete_or_mismatched_data_stays_insufficient(self):
        for edit in (
            lambda x:x.update(complete=False),lambda x:x.update(comparable=False),
            lambda x:x.update(known_seasonal_or_method_break=True),
            lambda x:x.update(verified_branch=False),lambda x:x.update(source=MAP_SOURCE),
            lambda x:x.update(branch="other"),lambda x:x.update(market="US"),
            lambda x:x.update(date_basis="visited"),lambda x:x.update(method="language_prioritized"),
            lambda x:x.update(start=str(DAY-timedelta(days=34))),
            lambda x:x.update(end=str(DAY)),lambda x:x.update(population_n=100),
            lambda x:x["votes"][0].update(published_at=str(DAY)),
            lambda x:x["votes"][0].update(published_at="2026-11"),
            lambda x:x["votes"][0].update(published_at_relative=True),
            lambda x:x["votes"][0].update(review_id=x["votes"][1]["review_id"]),
            lambda x:x["votes"][0].update(branch="other"),
        ):
            spec=frequency()
            edit(spec)
            self.assertEqual(signal({"frequency":spec})["status"],"insufficient")
        self.assertEqual(signal({})["status"],"insufficient")

    def test_reuses_complete_90_day_votes_without_new_population(self):
        w=windows()
        # Known completed 90-day population: put the first 80 posts in the
        # two shorter intervals and the rest before them.
        for vote,d in zip(w["recent"]["votes"],[v["published_at"] for v in frequency()["votes"]]+
                          [str(DAY-timedelta(days=50))]*40):
            vote["published_at"]=d
        out=signal({"windows":w})
        self.assertEqual((out["label"],out["n"]),("frequency_higher",[50,30]))
        w["recent"]["complete"]=False
        self.assertEqual(signal({"windows":w})["status"],"insufficient")


class DefaultAnalysis(TestCase):
    def fixture(self):
        row=dict(ROW,rank=1,name="Shop",rating=3.5,reviews=100,url="https://example.org/store")
        info=dict(review_counts_by_rating=[50,0,0,0,50],
                  review_topics=[dict(source=DEFAULT,basis="deduplicated_text_sample",sample_size=40,
                                      topics={"service":dict(positive=35,negative=0,mixed=0)})],
                  review_comparison=dict(platforms=platforms(),windows=windows(),frequency=frequency()))
        return row,info

    def test_default_all_five_and_missing_neutral_rank(self):
        row,info=self.fixture()
        before=deepcopy(info)
        result=evaluated(row,info)
        self.assertEqual(result["coverage"],dict.fromkeys(KEYS,"observed"))
        self.assertEqual({s["kind"] for s in result["signals"]},KEYS-{"aspects"})
        self.assertNotIn("private-",json.dumps(result))
        self.assertEqual(info,before)
        self.assertEqual(evaluated(ROW,{})["coverage"],dict.fromkeys(KEYS,"insufficient"))
        self.assertEqual(propose_shadow_order([],as_of=DAY,feature="trend_90d",enabled=True)["offsets"],[])

    def test_unsupported_and_conflicting_aspects_abstain(self):
        row,info=self.fixture()
        info["review_topics"][0]["source"]=MAP_SOURCE
        self.assertEqual(evaluated(row,info)["coverage"]["aspects"],"insufficient")
        row, info=self.fixture()
        info["provider_id"]="other"
        self.assertEqual(evaluated(row,info)["coverage"],dict.fromkeys(KEYS,"insufficient"))

    def test_no_weak_or_corrupted_serialized_signals(self):
        row,info=self.fixture()
        sigs=evaluated(row,info)["signals"]
        by_kind={s["kind"]:s for s in sigs}
        for kind,edits in (
            ("platform_difference",dict(matched_n=199)),
            ("platform_difference",dict(tail_p_upper=.1)),
            ("platform_difference",dict(conservative_gap=.1)),
            ("distribution",dict(low_share=.01)),
            ("trend_90d",dict(interval=[-.1,.1])),
            ("review_frequency",dict(rate_ratio=4.0)),
            ("review_frequency",dict(end=str(DAY))),
            ("review_frequency",dict(recent_share_interval=[.1,.5])),
        ):
            self.assertEqual(observed_signals(args(),row,{"review_signals":[{**by_kind[kind],**edits}]}),[])

    def test_six_locales_actual_card_compare_and_provisional_label(self):
        row,info=self.fixture()
        info["review_signals"]=evaluated(row,info)["signals"]
        info["provisional_context"]=dict(basis="provisional_context_direction_not_menu_or_seat_confirmation",
                                          matches=[dict(evidence_tier="provisional",claim_id="private-draft")])
        for lang in LANGS:
            a=args(lang)
            full=_render_card(1,row,info,None,a,"")
            cmp=_comparison_tags({**row,**info},a,{},lambda _:None,_compare_pill)
            chip=_t(a,"review_signal_frequency_higher")
            label=_t(a,"provisional_context_label")
            for card in (full,cmp):
                self.assertIn(chip,card)
                self.assertIn(label,card)
                self.assertNotIn("private-draft",card)
            self.assertFalse(provisional_context_row(a,{"provisional_context":{"basis":"wrong","matches":[{}]}},_compare_pill))
            neutral=review_rows(a,ROW,{},_compare_pill)
            self.assertNotIn(chip,neutral)

    def test_named_shadow_policy_uses_actual_canonical_aspect_ids(self):
        for topic in ("wait","portion"):
            slate=[aspect_item("a",90,0,40,topic),aspect_item("b",89,40,0,topic)]
            self.assertEqual(compare(slate,receipt=study("aspect:"+topic),requested_topic=topic)["offsets"],[0,2])
            self.assertEqual(propose_shadow_order(slate,as_of=DAY,feature="aspect:"+topic,
                                                 requested_topic=topic,enabled=True)["offsets"],[0,0])
