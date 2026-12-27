"""Every card names the platform of a rating and says when Tabelog has none."""

from argparse import Namespace
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase

from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.options import pick_options
from tabetai.presentation.muse.recommendation import _render_card

NAMES = {"ikyu": "一休.com", "hotpepper": "Hot Pepper"}
ARGS = Namespace(lang="en", date=None, time=None, people=None, budget=None)
MISSING = "Tabelog rating not found"

TABELOG = {"provider": "tabelog", "rating": 3.7, "reviews": 230}
BOTH = {**TABELOG, "also_on": [{"provider": "ikyu", "url": "https://i.example/", "rating": 4.5, "reviews": 30}]}
SELLER = {"provider": "ikyu", "unrated": True, "source_rating": 4.7, "source_reviews": 41}
LINKED = {"provider": "tabelog", "rating": None, "also_on": BOTH["also_on"]}
FOUND_LATER = {**SELLER, "also_on": [{"provider": "tabelog", "url": "https://t.example/", "rating": 3.6, "reviews": 120}]}
NONE = {"provider": "hotpepper", "unrated": True}


def words(html):
    html = re.sub(r"<style>.*?</style>|<svg.*?</svg>", "", html, flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


class CardRatingsTest(TestCase):
    def cards(self, row):
        row = {"rank": 1, "name": "Shop", "url": "https://shop.example/", **row}
        with TemporaryDirectory() as tmp:
            path, _ = _write_compare({"restaurants": [row]}, tmp, ARGS, provider_names=NAMES)
            compared = Path(path).read_text(encoding="utf-8")
        for photo in (None, "https://p.example/a.jpg"):
            info = {"photos": [photo]} if photo else {}
            yield words(_render_card(1, {**row, "hero_photo_url": photo}, info, None, ARGS, "", provider_names=NAMES))
        yield words(compared)

    def test_tabelog_leads_and_the_others_keep_their_own_name(self):
        for card in self.cards(BOTH):
            self.assertIn("Rating ★3.70 Reviews 200+", card)
            self.assertIn("一休.com ★ 4.5 (30)", card)
            self.assertNotIn(MISSING, card)

    def test_another_platform_fills_in_under_its_name(self):
        for row, score, count in ((SELLER, "4.70", "41"), (LINKED, "4.50", "30")):
            for card in self.cards(row):
                self.assertIn(f"一休.com ★{score} Reviews {count}", card)
                self.assertIn(MISSING, card)

    def test_a_tabelog_rating_found_later_leads(self):
        for card in self.cards(FOUND_LATER):
            self.assertIn("Rating ★3.60 Reviews 100+", card)
            self.assertIn("一休.com ★ 4.7 (41)", card)
            self.assertNotIn(MISSING, card)

    def test_no_rating_anywhere_is_said(self):
        for card in self.cards(NONE):
            self.assertIn(MISSING, card)
            self.assertNotIn("★", card)

    def test_the_options_use_the_same_rating(self):
        rows = [{"rank": i, "name": str(i), **row} for i, row in enumerate((BOTH, LINKED, FOUND_LATER, NONE), 1)]
        self.assertEqual(pick_options(ARGS, rows, 0, NAMES)[:4], ["1 ★3.7", "2 一休.com ★4.5", "3 ★3.6", "4"])
