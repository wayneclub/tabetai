"""Offline evidence boundaries, locale parity, and no additional provider calls."""
from argparse import Namespace
from copy import deepcopy
from datetime import date
from unittest import TestCase
from unittest.mock import patch

from tabetai.domain.review_aspects import AspectRights, native_aspects, visible_aspects
from tabetai.domain.review_comparison import review_signals
from tabetai.domain.spend import comparable_spend, comparable_price_positions
from tabetai.localization.i18n import _t
from tabetai.presentation.muse.compare import _compare_pill, _compare_marks, _comparison_tags
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.providers.adapters.opentable import OpenTableCatalog, _parse_review
from test_review_comparison import platforms, windows, DAY, ROW

LANGS = ("zh-TW", "zh-CN", "en", "ja", "ko", "es")


def quote(rank, lo, hi, **changes):
    row = dict(provider="tabelog", id=str(rank), rank=rank, market="JP",
               budget_lunch=f"¥{lo}–{hi}", price_currency="JPY", price_basis="person",
               price_meal="lunch", price_portion="meal", price_tax_basis="included",
               price_fee_basis="none", price_observed_on="2026-12-20")
    row.update(changes)
    row["comparable_spend"] = comparable_spend(row, "lunch", "JP")
    return row


class ComparablePrices(TestCase):
    def test_one_strict_low_range_without_rating(self):
        rows = [quote(1, 1000, 1500), quote(2, 2000, 3000), quote(3, 4000, 6000)]
        self.assertEqual(comparable_price_positions(rows)[1]["n"], 3)
        marks, price = _compare_marks(rows)
        self.assertEqual(marks, {1: ["cheapest"]})
        self.assertEqual(price(rows[1]), None)
        for lang in LANGS:
            args = Namespace(lang=lang, budget=None)
            text = _comparison_tags(rows[0], args, marks, price, _compare_pill)
            self.assertIn(_t(args, "comparable_price_lowest"), text)
            self.assertIn(_t(args, "comparable_price_details"), text)

    def test_unknown_ties_overlap_and_duplicate_venues_abstain(self):
        rows = [quote(1, 1000, 2000), quote(2, 2000, 3000), quote(3, 4000, 6000)]
        self.assertFalse(comparable_price_positions(rows))
        rows[0] = quote(1, 1000, 1500)
        self.assertFalse(comparable_price_positions(rows[:2]))
        self.assertFalse(comparable_price_positions([rows[0], rows[1], {**rows[1], "rank": 3}]))
        for change in (
            {"price_currency": None}, {"price_currency": "USD"}, {"currency":"USD"}, {"market": "US"},
            {"price_basis": "group"}, {"price_basis": "from"}, {"price_meal": "dinner"},
            {"price_tax_basis": None}, {"price_fee_basis": None}, {"price_portion": "menu_item"},
            {"price_observed_on": None}, {"budget_lunch": "¥1000+"}, {"budget_lunch": "$$"},
            {"budget_lunch": "0円"}, {"budget_lunch": "¥5000–2000"},
        ):
            self.assertIsNone(quote(3, 4000, 6000, **change)["comparable_spend"], change)
        for change in ({"price_tax_basis": "excluded"}, {"price_fee_basis": "included"},
                       {"price_portion": "course"}, {"price_observed_on": "2026-12-21"}):
            self.assertFalse(comparable_price_positions([rows[0], rows[1], quote(3, 4000, 6000, **change)]))
        self.assertFalse(comparable_price_positions([dict(rank=i, avg_price_jpy=p, rating=5)
                                                     for i,p in enumerate([1,2,3],1)]))


class NativeAspects(TestCase):
    def read(self):
        # Use the actual preexisting adapter parser, without network.
        return [_parse_review(dict(reviewId=str(i), text="example",
                                   rating=dict(overall=5, food=4, service=5,
                                               ambience=3, value=2, drinks=5)))
                for i in range(1, 7)]

    def test_rights_identity_partial_counts_and_conflicting_duplicates(self):
        votes = self.read()
        rights = AspectRights("opentable", "fixture permission", True)
        self.assertFalse(native_aspects("opentable", "opentable:42", votes))
        self.assertFalse(native_aspects("opentable", "opentable:42", votes,
                                       rights=AspectRights("opentable", "", True)))
        self.assertFalse(native_aspects("opentable", "opentable:42", votes,
                                       rights=AspectRights("yelp", "fixture permission", True)))
        votes.extend([{**votes[0], "food": 1}, votes[1]])
        votes[2]["ambience"] = None
        votes[3]["ambience"] = 9
        found = native_aspects("opentable", "opentable:42", votes, rights=rights)
        self.assertEqual([(x["aspect"], x["value"], x["n"], x["sample_n"]) for x in found],
                         [("food", 4, 5, 6), ("service", 5, 6, 6), ("value", 2, 6, 6)])
        self.assertFalse(any("id" in x or "text" in x or "reference" in x for x in found))
        self.assertFalse(visible_aspects({"provider": "opentable", "id": 43}, {"review_aspects": found}))

    def test_existing_adapter_fetch_only_and_both_native_cards(self):
        rights = AspectRights("opentable", "fixture permission", True)
        row = dict(provider="opentable", id="42", provider_id="opentable:42",
                   name="Shop", url="https://www.opentable.com/restaurant/profile/42",
                   market="US", rating=4, reviews=100, rank=1)
        for entitled in (None, rights):
            cat = OpenTableCatalog(review_aspect_rights=entitled)
            with patch.object(cat, "reviews", return_value={"reviews": self.read()}) as reviews, \
                 patch.object(cat, "_own_page", return_value={**row, "_source_profile_verified": True}) as page:
                info = cat._page_and_reviews(row,"en")
                reviews.assert_called_once_with(row["url"], page_size=10, locale="en")
                page.assert_called_once()
                self.assertEqual(len(info["reviews_recent"]), 5)
                self.assertEqual(len(info.get("review_aspects", [])), 4 if entitled else 0)
        for lang in LANGS:
            args = Namespace(lang=lang, market="US", date=None,time=None,budget=None,people=None)
            text = _t(args, "review_native_aspect", aspect=_t(args, "review_aspect_food"),
                       value="4.00", maximum=5, source="OpenTable", n=6, total=6)
            card = _render_card(1,row,info,None,args,"")
            compare = _comparison_tags({**row,"review_aspects":info["review_aspects"]},args,
                                       {}, lambda _:None,_compare_pill)
            self.assertIn(text, card)
            self.assertIn(text, compare)
        cat = OpenTableCatalog(review_aspect_rights=rights)
        with patch.object(cat,"reviews",return_value={"reviews":self.read()}), \
             patch.object(cat,"_own_page",return_value={**row,"_source_profile_verified":False}):
            self.assertNotIn("review_aspects",cat._page_and_reviews(row,"en"))


class ReviewEvidenceCards(TestCase):
    def test_histogram_without_verified_population_does_not_display(self):
        row = {**ROW, "rank": 1, "name": "Shop", "rating":3.5, "url":"https://example.org/store"}
        info = {"review_counts_by_rating":[50,0,0,0,50]}
        obs=review_signals(row,info,as_of=DAY)[0]
        self.assertEqual(obs["status"], "insufficient")
        self.assertEqual(obs["reason"], "not_full_population")
        args=Namespace(lang="en",market="JP",date=None,time=None,budget=None,people=None)
        self.assertNotIn("Ratings cluster at both ends", _render_card(1,row,info,None,args,""))

    def test_measured_signals_share_actual_domain_and_all_locales(self):
        row = {**ROW, "rank": 1,"name":"Shop", "rating":3.5,"reviews":100,
               "url":"https://example.org/store"}
        info = {"review_counts_by_rating":[50,0,0,0,50],
                "review_comparison":{"platforms":platforms(),"windows":windows()}}
        signals = review_signals(row,info,as_of=DAY)
        self.assertEqual({x["label"] for x in signals if x["status"]=="observed"},
                         {"distribution_split","platform_difference","recent_higher"})
        info["review_signals"] = signals
        for lang in LANGS:
            args=Namespace(lang=lang,market="JP",date=None,time=None,budget=None,people=None)
            card=_render_card(1,row,info,None,args,"")
            compare=_comparison_tags({**row,"review_signals":signals},args,{},lambda _:None,_compare_pill)
            for text in (card, compare):
                for signal in signals:
                    if signal["status"]=="observed":
                        self.assertIn(_t(args,"review_signal_"+signal["label"]),text)
                self.assertIn(_t(args,"review_signal_details"),text)
                self.assertIn(str(DAY),text)
                self.assertIn("200",text)
                self.assertIn("120",text)
            for ignored in ([],[{**x,"status":"neutral"} for x in signals],
                            [{"kind":"distribution","label":"distribution_split","status":"observed"}]):
                self.assertNotIn(_t(args,"review_signal_details"),
                                 _comparison_tags({**row,"review_signals":ignored},
                                                  args,{},lambda _:None,_compare_pill))
