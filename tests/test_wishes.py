"""The page for undecided users offers only what the program can search."""
from pathlib import Path
import re
from unittest import TestCase

from tabetai.domain.cuisines import CUISINES
from tabetai.domain.signals.preferences import _PREF_DEFS

PAGE = (Path(__file__).resolve().parents[1] / "integrations/muse/FOOD-TOPOLOGY.md").read_text(encoding="utf-8")


def section(title):
    return PAGE.split(f"\n## {title}\n", 1)[1].split("\n## ", 1)[0]


class WishTest(TestCase):
    def test_every_direction_can_be_searched(self):
        rows = [line for line in section("Wishes").splitlines() if line.startswith("| ")][1:]
        self.assertGreater(len(rows), 10)
        for row in rows[:-1]:  # the last one is the local specialties, from the command
            wish, directions = row.strip("| ").split(" | ")
            cuisines, _, preferences = directions.partition("--prefer")
            found = [word for word in re.findall(r"`([a-z_]+)`", cuisines)]
            self.assertGreaterEqual(len(found), 3, wish)
            self.assertEqual(set(found) - set(CUISINES), set(), wish)
            self.assertEqual(set(re.findall(r"[a-z_]+(?=`)", preferences)) - set(_PREF_DEFS), set(), wish)

    def test_what_is_dropped_and_the_parks_use_known_cuisines(self):
        for title in ("Drop first", "Theme parks"):
            self.assertEqual(set(re.findall(r"`([a-z_]+)`", section(title))) - set(CUISINES), set(), title)

    def test_no_row_offers_what_the_page_says_to_drop(self):
        rows = {row.split(" | ")[0]: row for row in section("Wishes").splitlines()}
        light = next(row for wish, row in rows.items() if "Light" in wish)
        late = next(row for wish, row in rows.items() if "Late at night" in wish)
        for rich in ("yakiniku", "sukiyaki", "tonkatsu", "ramen"):
            self.assertNotIn(f"`{rich}`", light)
        self.assertNotIn("`kaiseki`", late)

    def test_the_page_stays_short(self):
        self.assertLess(len(PAGE.encode()), 7_000)

    def test_the_weather_is_one_quick_lookup(self):
        weather = " ".join(section("Weather").split())
        for limit in ("Look it up once", "no cuisine yet", "within a week", "Do not try again", "Skip it when the cuisine is known"):
            self.assertIn(limit, weather)
