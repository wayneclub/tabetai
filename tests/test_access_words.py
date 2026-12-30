"""Station directions and review sentences in the guest's language."""
from unittest import TestCase

from tabetai.localization.access import _count, render_access
from tabetai.localization.i18n import _translate_text


class DirectionsTest(TestCase):
    def test_a_connecting_word_is_not_part_of_the_station(self):
        text = "從地下鐵御堂筋線的難波站（14號出口）步行5分鐘"
        self.assertEqual(render_access(text, "ja"), "地下鉄御堂筋線難波駅（14号出口）から徒歩5分")
        self.assertIn("難波 Station (Exit 14)", render_access(text, "en"))

    def test_an_exit_number_is_counted_once(self):
        text = "阪急京都本線 河原町駅 10番出口 徒歩5分"
        self.assertIn("(10번 출구)", render_access(text, "ko"))
        self.assertIn("(Exit 10)", render_access(text, "en"))

    def test_minutes_in_chinese_numerals_are_read(self):
        self.assertEqual(render_access("從烏丸站步行約五、六分鐘", "ja"), "烏丸駅から徒歩6分")
        self.assertEqual([_count(n) for n in ("七", "十", "十五", "二十")], [7, 10, 15, 20])


class SentenceTest(TestCase):
    def test_a_chinese_sentence_is_not_half_translated(self):
        text = "爆湯蟹粉小籠包：肉汁很鮮甜，好吃！"
        self.assertEqual(_translate_text(text, "ko"), text)
        self.assertEqual(_translate_text(text, "en"), text)
