"""The audit distinguishes direct item titles from weaker evidence."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from food_market_audit import EXPANSION, measure


class AuditTest(unittest.TestCase):
    def test_only_named_steak_dishes_count(self):
        rows = [{"food_match": {"basis": basis, "item": item}} for basis, item in (
            ("option", "Steak"), ("menu", "Steak Tartare"), ("base_item", "Steak"),
            ("menu", "Cheesesteak"), ("item", "Prime Steak Frites"))]
        result = measure("US", {"restaurants": rows})
        self.assertEqual((result["menu_titles"], result["options"], result["base"]), (1, 1, 1))

    def test_tea_latte_needs_pearls(self):
        rows = [{"food_match": {"basis": "delivery_item", "item": item}}
                for item in ("錫蘭珍珠茶拿鐵", "錫蘭茶拿鐵")]
        area, keyword, pattern = EXPANSION["TW"][0]
        result = measure("TW", {"results": rows}, (area, keyword, "Taipei", pattern))
        self.assertEqual((result["menu_titles"], result["delivery"]), (1, 1))
