import unittest
from datetime import date, timedelta

from tabetai.domain.review_integrity import audit
from tabetai.providers.adapters.hotpepper import rating_counts


class ReviewIntegrityTests(unittest.TestCase):
    def test_windows(self):
        day = date(2026, 12, 20)
        items = [dict(review_id=str(i), published_at=str(day-timedelta(days=i//2 if i < 8 else i*4)),
                      text="A long sentence about the noodle shop near the station!", author_reviews=2)
                 for i in range(10)]
        def check(rows):
            return audit(rows, newest=True, today=day)
        self.assertEqual(check(items*2)["signals"], ["repeated_text", "limited_history", "burst"])
        self.assertNotIn("week", check(items[:-1]))
        self.assertNotIn("week", check(items[::-1]))
        self.assertNotIn("week", audit(items, today=day))
        self.assertNotIn("week", check([dict(i, published_at_relative=True) for i in items]))
        self.assertEqual(check(items[:1]*12)["signals"], [])
        self.assertEqual(check([dict(id=i, dined_at=str(day), text="Delicious!") for i in range(20)])["signals"], [])

    def test_native_counts(self):
        parts = ['<li><span class="ratingScore">%s</span><span class="ratingCount">%s件</span></li>' % (i,i)
                 for i in range(5,0,-1)]
        def parse(rows):
            return rating_counts('<ul class="ratingDistribution">'+''.join(rows)+'</ul>')
        self.assertEqual(parse(parts)["5"], 5)
        self.assertIsNone(parse(parts[:-1]))
        self.assertIsNone(parse(parts+parts))

    def test_normal_activity_and_missing_history(self):
        day = date(2026, 12, 20)
        rows = [dict(review_id=str(i), published_at=str(day-timedelta(days=i//2)),
                     translated=True, text="This sentence is shared only in machine translation.")
                for i in range(80)]
        result = audit(rows, newest=True, today=day)
        self.assertEqual((result["week"], result["prior_28"]), (14, 56))
        self.assertEqual(result["known_history"], 0)
        self.assertEqual(result["signals"], [])
        self.assertNotIn("week", audit(rows+[{}], newest=True, today=day))

    def test_catchtable_native(self):
        from tabetai.providers.adapters.catchtable import _detail_row
        meta = {f"score{i}Count": i for i in range(1, 6)}
        row = _detail_row({"alias": "sample", "shopReviewMetaData": dict(meta, reviewCount=15)})
        self.assertEqual(row["review_counts_by_rating"], [1, 2, 3, 4, 5])
        del meta["score3Count"]
        self.assertIsNone(_detail_row({"alias": "sample", "shopReviewMetaData": meta})["review_counts_by_rating"])

    def test_history_does_not_promote_zero_placeholders_to_new_reviewers(self):
        from tabetai.providers.adapters.zomato import review_records
        reviews = {str(i): dict(reviewId=i, reviewUserId=i, userReviewsCount=0) for i in range(1, 12)}
        data = dict(entities=dict(REVIEWS=reviews))
        self.assertEqual(audit(review_records(data))["known_history"], 0)
        for r in reviews.values():
            r["userReviewsCount"] = 2
        self.assertEqual(audit(review_records(data))["signals"], ["limited_history"])

    def test_reactions_are_not_stars(self):
        from tabetai.providers.adapters.openrice import _normalize_row
        row = _normalize_row(dict(poiId=123, scoreSmile=105, scoreCry=5))
        self.assertEqual(row["reaction_counts"], dict(smile=105, cry=5))
        self.assertNotIn("review_counts_by_rating", row)
        self.assertNotIn("reaction_counts", _normalize_row(dict(poiId=123, scoreSmile=105)))
