"""The kind of food on a card reads in the guest's language."""
from argparse import Namespace
from unittest import TestCase

from tabetai.localization.kinds import _KINDS, kind_name, kinds_text
from tabetai.presentation.muse.compare import _compare_verdict
from tabetai.presentation.muse.recommendation import _sub_line


class KindsTest(TestCase):
    def line(self, lang, kind="難波車站 70m / 大阪燒, 鐵板燒, 居酒屋 (酒館)"):
        return _sub_line({"name": "x", "area_genre": kind}, {}, Namespace(lang=lang))

    def test_a_listing_in_chinese_reads_in_each_language(self):
        self.assertIn("お好み焼き、鉄板焼き、居酒屋", self.line("ja"))
        self.assertIn("Okonomiyaki, Teppanyaki, Izakaya", self.line("en"))
        self.assertIn("오코노미야키, 철판구이, 이자카야", self.line("ko"))
        self.assertIn("大阪燒, 鐵板燒, 居酒屋", self.line("zh-TW"))

    def test_an_unknown_kind_is_left_out_rather_than_shown_in_chinese(self):
        self.assertEqual(kinds_text("燒肉, 酒類專賣店", "ja"), "焼肉")
        self.assertEqual(kinds_text("酒類專賣店", "en"), "")
        self.assertEqual(kinds_text("Italian", "en"), "Italian")

    def test_a_list_keeps_a_kind_it_cannot_name(self):
        self.assertEqual(kind_name("拉麵", "en"), "Ramen")
        self.assertEqual(kind_name("酒類專賣店", "en"), "酒類專賣店")

    def test_every_row_has_four_columns(self):
        self.assertEqual([row for row in _KINDS.values() if len(row) != 4 or not all(row)], [])


class VerdictTest(TestCase):
    def test_a_short_dish_name_does_not_break_an_escaped_character(self):
        shown = _compare_verdict(Namespace(lang="en", try_item="x"), {"rank": 1, "name": "A & B"}, "A & B: I'd pick it. Try the x.")
        self.assertIn("I&#x27;d", shown)
        self.assertIn("<b>A &amp; B</b>", shown)
        self.assertIn('<span class="hl">x</span>', shown)
