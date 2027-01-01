"""Protect fixed Muse card HTML in all supported UI languages."""
from argparse import Namespace
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.favorites import render_favorites
from tabetai.presentation.muse.receipt import render_success_card
from tabetai.presentation.muse.recommendation import _render_card

FIXTURE = ROOT / "tests/fixtures/muse-render-sha256.json"
LANGUAGES = ("en", "zh-TW", "zh-CN", "ja", "ko")


def snapshots(recommend_card, compare_card, favorites_card, receipt_card):
    restaurant = {
        "id": "12345678", "rank": 1, "name": "Sample Sushi & Grill",
        "rating": 3.9, "reviews": 615, "price_jpy": 4500, "score": 88,
        "station": "Ginza", "distance_m": 240, "area_genre": "Ginza 240m / Sushi",
        "url": "https://tabelog.com/en/tokyo/A1301/A130101/12345678/",
        "available_times": ["12:00"], "online_booking": True,
    }
    course = {"name": "Sample Lunch", "meal": "lunch", "price_jpy": 4500}
    info = {
        "address": "Tokyo", "telephone": "03-0000-0000", "courses": [course],
        "reviews_recent": [{"rating": 4.0, "excerpt": "Example review excerpt"}],
        "hero_photo_url": "https://tblg.k-img.com/sample.jpg",
        "lunch_menu": [{"name": "Sample Lunch", "price_jpy": 4500}],
    }
    booking = json.loads((ROOT / "examples/booking-example.json").read_text())
    date = "2027-01-05"
    out = {}
    for lang in LANGUAGES:
        args = Namespace(lang=lang, date=date, time="12:00", people=2,
                         budget=5000, meal="lunch", genre="sushi")
        slots = [{"date": date, "times": ["12:00"], "status": "available"}]
        summary = {"query": {"area": "Ginza", "date": date, "time": "12:00", "people": 2},
                   "restaurants": [restaurant]}
        with tempfile.TemporaryDirectory() as tmp:
            path, _ = compare_card(summary, tmp, args)
            cards = {
                "recommendation": recommend_card(1, restaurant, info, course, args,
                                                  "time match", "**Fresh** !!Busy!!", slots),
                "compare": Path(path).read_text(),
                "favorites": favorites_card(args, [restaurant]),
                "receipt": receipt_card(args, booking),
            }
        for name, html in cards.items():
            out[f"{lang}/{name}"] = hashlib.sha256(html.encode()).hexdigest()
    return out


class RenderSnapshotTest(unittest.TestCase):
    def receipt(self):
        booking = json.loads((ROOT / "examples/booking-example.json").read_text(encoding="utf-8"))
        return render_success_card(Namespace(lang="zh-TW"), booking)

    def test_the_booking_example_is_what_the_card_prints_now(self):
        shown = (ROOT / "examples/booking-success-example.html").read_text(encoding="utf-8")
        self.assertTrue(shown == self.receipt(), "The example is out of date. Run: python3 tools/tabetai_cli.py "
                        "success-card --booking-json examples/booking-example.json "
                        "--out examples/booking-success-example.html --lang zh-TW")

    def test_a_narrow_receipt_never_splits_the_time_zone(self):
        value = self.receipt().split(" 日本時間</b>")[0].rsplit("<b ", 1)[1]
        self.assertIn("word-break:keep-all", value)

    def test_all_representative_cards_match_pre_split_bytes(self):
        # Scoped card text updates only introduce two neutral
        # data-translation-id spans in these recommendation fixtures.
        # Independent renders of the upstream no-booking-card revision and
        # this scoped implementation were
        # byte-identical after removing just those spans in all five locales;
        # all other 15 card hashes remained unchanged.
        expected = json.loads(FIXTURE.read_text())
        actual = snapshots(_render_card, _write_compare, render_favorites, render_success_card)
        self.assertEqual(set(actual), set(expected))
        for key, digest in actual.items():
            with self.subTest(case=key):
                self.assertEqual(digest, expected[key])
