"""The platform table of the card guide follows the code, so a new platform cannot be added without its row."""
from pathlib import Path
import re
from unittest import TestCase

from tabetai.application.host.card_assist import visible_items
from tabetai.domain.platforms import facts
from tabetai.providers.profiles import PROFILES

GUIDE = Path(__file__).resolve().parents[1] / "docs/architecture/card-integration.md"


class CardGuideTest(TestCase):
    def setUp(self):
        self.text = GUIDE.read_text(encoding="utf-8")

    def test_every_platform_has_its_countries_price_and_address(self):
        table = self.text.split("### Platforms")[1].split("\n## ")[0]
        rows = {cells[0]: cells[1:] for line in table.splitlines() if line.startswith("| ")
                and re.fullmatch("[a-z_]+", (cells := [c.strip() for c in line.strip("|").split("|")])[0])}
        self.assertEqual(set(rows), {p.name for p in PROFILES})
        for profile in PROFILES:
            with self.subTest(platform=profile.name):
                countries, price, address = rows[profile.name]
                self.assertEqual(price, facts(profile.name).price_model or "text")
                markets = profile.markets
                self.assertEqual(countries, "any" if markets is None else "directory" if len(markets) > 20 else ", ".join(markets))
                self.assertTrue(address)

    def test_every_text_sent_to_the_assistant_is_listed(self):
        row = {"name": "Shop", "url": "u", "provider": "naver", "area_genre": "Area / Food", "address": "1 Road"}
        course = {"name": "Course", "summary": "Text"}
        info = {"description": "Text", "menu": [{"name": "Dish"}], "reviews_recent": [{"title": "Good"}]}
        table = self.text.split("### Who prepares each text")[1].split("### ")[0]
        for context in {kind for _, kind in visible_items([(row, info, course)])}:
            self.assertIn(f"`{context}`", table)
