"""Card-only review hints use dated excerpts and never represent a menu."""
from datetime import date
from unittest import TestCase

from tabetai.domain.review_food import sushi_review_hint


class ReviewFoodTest(TestCase):
    def hint(self, *excerpts, **kwargs):
        info = dict(reviews_recent=[dict(excerpt=value, date="2026-11-30") for value in excerpts])
        info.update(kwargs)
        return sushi_review_hint("sushi", "US", info, date(2026, 12, 31))

    def test_deduplicated_counts_do_not_copy_text_or_identity(self):
        self.assertEqual(self.hint("Excellent sushi", "EXCELLENT  SUSHI", "握壽司很好吃"),
                         {"review_food_hint": {"food": "sushi", "basis": "review_mention",
                                               "mentions": 2, "latest": "2026-11-30"}})

    def test_negative_indirect_and_stale(self):
        for text in ("No sushi here", "Sushi rice", "Sushi next door", "Delivery sushi",
                     "沒有壽司", "초밥 없음", "Sashimi", "Onigiri", "Sushiro"):
            self.assertFalse(self.hint(text), text)
        for stamp in ("2027-03-01", "2024-02-21", "", None):
            self.assertFalse(self.hint(reviews_recent=[{"excerpt": "great sushi", "date": stamp}]))
        self.assertFalse(self.hint("great sushi", _enrich_failed=True))
        self.assertFalse(self.hint("great sushi", link_status="unverified"))

    def test_unrelated_request(self):
        info = {"reviews_recent": [{"created_at": "2026-10-10", "excerpt": "excellent nigiri"}]}
        self.assertFalse(sushi_review_hint("pizza", "IT", info, date(2026, 12, 31)))
        self.assertTrue(sushi_review_hint("壽司", "TW", info, date(2026, 12, 31)))
