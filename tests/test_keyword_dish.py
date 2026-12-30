"""A keyword that names a dish or a cuisine is searched as one. A text search alone matches shop names."""
import sys
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.commands.arguments import parse_args
from tabetai.domain.discovery_rank import diversify
from tabetai.presentation.muse.receipt import render_success_card
from tabetai.providers.adapters import tabelog


def asked(*words, command="recommend", area="札幌"):
    args = parse_args([command, "--area", area, *words])
    return args.genre, (args.dish or ("",))[0], args.keyword


class KeywordDishTest(unittest.TestCase):
    def test_a_dish_or_cuisine_is_not_only_looked_for_in_shop_names(self):
        self.assertEqual(asked("--keyword", "味噌ラーメン"), ("ramen", "味噌ラーメン", None))
        self.assertEqual(asked("--keyword", "讚岐烏龍麵"), ("udon", "讃岐うどん", None))
        self.assertEqual(asked("--keyword", "燒肉"), ("yakiniku", "", None))
        self.assertEqual(asked("--keyword", "味噌ラーメン", command="prewarm"), ("ramen", "味噌ラーメン", None))

    def test_other_words_stay_a_text_search(self):
        for word in ("テラス", "一蘭", "一蘭ラーメン", "ワイン", "日本酒"):
            self.assertEqual(asked("--keyword", word), (None, "", word))

    def test_a_named_cuisine_keeps_the_word_beside_it(self):
        self.assertEqual(asked("--genre", "izakaya", "--keyword", "ラーメン"), ("izakaya", "", "ラーメン"))
        self.assertEqual(asked("--genre", "izakaya", "--keyword", "拉麵", area="台北")[2], "拉麵")


class ChainTest(unittest.TestCase):
    def order(self, *names):
        rows = [{"name": name, "url": name, "area_genre": "札幌 / ラーメン", "reputation": {"source": "a"}, "s": 60 - i}
                for i, name in enumerate(names)]
        return [r["name"] for r in diversify(rows, lambda r: r, lambda r: r["s"], lambda r: 0, len(rows))]

    def test_a_second_branch_waits_for_other_restaurants(self):
        self.assertEqual(self.order("山岡家 すすきの店", "山岡家 狸小路店", "茂ラーメン", "百々吉"),
                         ["山岡家 すすきの店", "茂ラーメン", "百々吉", "山岡家 狸小路店"])

    def test_branches_alone_keep_their_order(self):
        names = ["一蘭 札幌店", "一蘭 大通店", "一蘭 駅前店"]
        self.assertEqual(self.order(*names), names)


class PageNameTest(unittest.TestCase):
    def test_marks_in_the_page_data_are_written_out(self):
        page = """<script type="application/ld+json">{"@type": "Restaurant", "name": "CAT &amp; Vegan neu.",
            "servesCuisine": "Caf\u00e9 &amp; Bar"}</script>"""
        with patch.object(tabelog, "fetch", lambda *_: page):
            info = tabelog.detail(Namespace(url="https://tabelog.com/tw/osaka/A2701/A270204/27111767/", locale="tw"))
        self.assertEqual((info["name"], info["cuisine"]), ("CAT & Vegan neu.", "Caf\u00e9 & Bar"))


class ReceiptMapTest(unittest.TestCase):
    def test_the_map_looks_for_the_booked_branch(self):
        html = render_success_card(Namespace(lang="en"), {"name": "Ichifuji", "address": "Hakata 1-2-3", "datetime": "2027-01-14 19:00"})
        self.assertIn("https://maps.google.com/?q=Ichifuji+Hakata+1-2-3", html)


if __name__ == "__main__":
    unittest.main()
