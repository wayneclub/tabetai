"""The picker follows the restaurant's country, and a default rating floor never hides a whole area."""
import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tabetai.cli import main
from tabetai.domain.food_situations import identify
from tabetai.providers.adapters import tabelog


class PickerTest(unittest.TestCase):
    def page(self, *options):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as out:
            main(["picker", "--lang", "zh-TW", "--out", folder + "/p.html", *options])
            return json.loads(out.getvalue()), Path(folder, "p.html").read_text()

    def test_time_is_named_by_country(self):
        self.assertIn("日本時間", self.page()[1])
        self.assertIn("日本時間", self.page("--url", "https://tabelog.com/tokyo/A1301/A130101/13000001/")[1])
        for options in (("--url", "https://www.opentable.com/r/example"), ("--area", "台北")):
            html = self.page(*options)[1]
            self.assertIn("當地時間", html)
            self.assertNotIn("日本時間", html)


class FloorTest(unittest.TestCase):
    def search(self, ratings, **options):
        args = argparse.Namespace(**{"area": None, "keyword": "寿司", "genre": None, "locale": "tw", "pages": 1, "limit": 5,
                                     "min_rating": 3.6, "default_rating": True, **options})
        rows = [{"url": f"u{n}", "name": str(n), "rating": rating} for n, rating in enumerate(ratings)]
        with patch.object(tabelog, "fetch", return_value=""), patch.object(tabelog, "parse_list", return_value=rows):
            return tabelog.search(args)

    def test_the_best_places_stay_when_none_reaches_the_default(self):
        found = self.search([3.54, 3.47, 3.2, None])
        self.assertEqual(([r["rating"] for r in found["results"]], found["min_rating_used"]), ([3.54, 3.47], 3.4))
        self.assertNotIn("min_rating_used", self.search([3.7, 3.5]))

    def test_a_floor_the_user_named_holds(self):
        self.assertEqual(self.search([3.54], default_rating=False)["results"], [])


class WishWordTest(unittest.TestCase):
    def test_everyday_words_name_a_wish(self):
        for words, wish in (("下雨 rainy 雨の日", "warming"), ("誕生日 生日 생일 接待", "special"), ("モーニング", "breakfast"),
                            ("kids 아이", "with_children")):
            for word in words.split():
                self.assertEqual(identify(word), wish, word)


if __name__ == "__main__":
    unittest.main()
