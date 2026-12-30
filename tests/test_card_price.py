"""A price range fits its cell on both cards, whichever way the platform writes it."""
from argparse import Namespace
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tabetai.presentation.muse.common import price_label
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.recommendation import _render_card

ARGS = Namespace(lang="en", date=None, time=None, people=None, budget=None)


class CardPriceTest(TestCase):
    def cards(self, budget, avg=None):
        row = {"rank": 1, "name": "Shop", "url": "https://shop.example/", "budget_range": budget, "avg_price_jpy": avg}
        with TemporaryDirectory() as tmp:
            path, _ = _write_compare({"restaurants": [row]}, tmp, ARGS)
            # The compare card has a yen icon in place of the sign.
            yield re.sub(r"</svg>(?=\d)", "</svg><i>¥</i>", Path(path).read_text(encoding="utf-8")).replace("<i>¥</i>", ">¥")
        yield _render_card(1, row, {}, None, ARGS, "")

    def test_every_platform_gets_the_same_short_range(self):
        for text, shown in (("JPY 10,000 - JPY 14,999", "¥10k–15k"), ("JPY 3,001～JPY 4,000", "¥3k–4k"),
                            ("6,000円〜7,999円", "¥6k–8k"), ("¥8,000～¥9,999", "¥8k–10k"), ("JPY 1,001～JPY 1,500", "¥1k–1.5k"),
                            ("JPY 501～JPY 1,000", "¥500–1k"), ("920円～1530円", "¥920–1,530"), ("JPY 1,500", "¥1,500"),
                            ("0円〜1,999円", "≤¥2k"), ("- JPY 999", "≤¥1k"), ("JPY 100,000 -", "¥100k+")):
            self.assertEqual(price_label(text), shown)
            for card in self.cards(text):
                self.assertIn(f">{shown}<", card)
                self.assertNotIn(f">{text}<", card)

    def test_a_text_that_is_not_one_price_gives_way_to_the_average(self):
        for text in ("-", "【博多駅2分】もつ鍋・水炊きの個室居酒屋", "ランチ1500円 ディナー4980円", "", None):
            self.assertIsNone(price_label(text))
            for card in self.cards(text, 3200):
                self.assertIn(">¥3,200<", card)
                if text:
                    self.assertNotIn(f">{text}<", card)
