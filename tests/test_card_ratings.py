"""Every card names the platform of a rating and says when Tabelog has none."""

from argparse import Namespace
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase

from tabetai.domain.values import no_rating_yet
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
GOOGLE = {"rating": 4.4, "reviews": 812, "url": "https://maps.example/"}
NOT_YET = "No Tabelog rating yet"


def words(html):
    html = re.sub(r"<style>.*?</style>|<svg.*?</svg>", "", html, flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


class CardRatingsTest(TestCase):
    def cards(self, row, **page):
        row = {"rank": 1, "name": "Shop", "url": "https://shop.example/", **row}
        with TemporaryDirectory() as tmp:
            path, _ = _write_compare({"restaurants": [row]}, tmp, ARGS, provider_names=NAMES)
            compared = Path(path).read_text(encoding="utf-8")
        for photo in (None, "https://p.example/a.jpg"):
            info = {**({"photos": [photo]} if photo else {}), **({"google": row["google"]} if "google" in row else {}), **page}
            yield words(_render_card(1, {**row, "hero_photo_url": photo}, info, None, ARGS, "", provider_names=NAMES))
        yield words(compared)

    def test_tabelog_leads_and_the_others_keep_their_own_name(self):
        for card in self.cards(BOTH):
            self.assertIn("Tabelog ★3.70 Reviews 200+", card)
            self.assertIn("一休.com ★ 4.5 (30)", card)
            self.assertNotIn(MISSING, card)

    def test_another_platform_fills_in_under_its_name(self):
        for row, score, count in ((SELLER, "4.70", "41"), (LINKED, "4.50", "30")):
            for card in self.cards(row):
                self.assertIn(f"一休.com ★{score} Reviews {count}", card)
                self.assertIn(MISSING, card)

    def test_a_tabelog_rating_found_later_leads(self):
        for card in self.cards(FOUND_LATER):
            self.assertIn("Tabelog ★3.60 Reviews 100+", card)
            self.assertIn("一休.com ★ 4.7 (41)", card)
            self.assertNotIn(MISSING, card)

    def test_no_rating_anywhere_is_said(self):
        for card in self.cards(NONE):
            self.assertIn(MISSING, card)
            self.assertNotIn("★", card)

    def test_one_other_rating_is_shown_and_more_fold(self):
        for row in ({**TABELOG, "google": GOOGLE}, BOTH):
            for card in self.cards(row):
                self.assertNotIn("Other ratings", card)
        for card in self.cards({**BOTH, "google": GOOGLE}):
            self.assertIn("Tabelog ★3.70", card)
            self.assertIn("Other ratings (2) 一休.com ★ 4.5 (30) Google ★ 4.4 (812)", card)

    def test_a_missing_tabelog_rating_stays_outside_the_fold(self):
        row = {**SELLER, "also_on": [{"provider": "hotpepper", "url": "https://h.example/", "rating": 4.1, "reviews": 9}],
               "google": GOOGLE}
        for card in self.cards(row):
            self.assertLess(card.index(MISSING), card.index("Other ratings (2)"))

    def test_google_leads_only_when_no_platform_has_a_rating(self):
        for card in self.cards({**NONE, "google": GOOGLE}):
            self.assertIn("Google ★4.40 Reviews 800+", card)
            self.assertIn(MISSING, card)
        for card in self.cards({**SELLER, "google": GOOGLE}):
            self.assertIn("一休.com ★4.70", card)

    def test_no_rating_yet_is_said_only_when_the_tabelog_page_was_read(self):
        read, plain = {"name": "Shop"}, {"provider": "tabelog", "rating": None}
        self.assertTrue(no_rating_yet(plain, read))
        for row, info in ((plain, {}), (plain, {"_enrich_failed": True}), (plain, {**read, "rating": 3.2}), (NONE, read)):
            self.assertFalse(no_rating_yet(row, info))
        for card in self.cards({**plain, "no_rating_yet": True}, **read):
            self.assertIn(NOT_YET, card)
            self.assertNotIn(MISSING, card)

    def test_the_options_use_the_same_rating(self):
        rows = [{"rank": i, "name": str(i), **row} for i, row in enumerate((BOTH, LINKED, FOUND_LATER, NONE), 1)]
        self.assertEqual(pick_options(ARGS, rows, 0, NAMES)[:4], ["1 ★3.7", "2 一休.com ★4.5", "3 ★3.6", "4"])
