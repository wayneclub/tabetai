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
LANGUAGES = ("en", "zh-TW", "ja", "ko")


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
    booking = json.loads((ROOT / "tabelog/examples/booking-example.json").read_text())
    booking["calendar"] = {k: f"https://example.invalid/{k}" for k in ("apple_ics", "google")}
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
    def test_all_representative_cards_match_pre_split_bytes(self):
        expected = json.loads(FIXTURE.read_text())
        actual = snapshots(_render_card, _write_compare, render_favorites, render_success_card)
        self.assertEqual(set(actual), set(expected))
        for key, digest in actual.items():
            with self.subTest(case=key):
                self.assertEqual(digest, expected[key])
