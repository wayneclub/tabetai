"""The host reads one region and month of the food file, never all of it."""
import io
import json
import os
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tabetai import entry
from tabetai.providers import food_trend_feed
from tabetai.providers.geography.tabelog_areas import PREFECTURES

ROOT = Path(__file__).resolve().parents[1]
from tabetai.knowledge.catalog import bundled_catalog


class GuideClock(datetime):
    """Keep the seasonal guide fixtures ahead of the local date validator."""
    @classmethod
    def now(cls, tz=None):
        instant = cls(2026, 12, 1, 12, tzinfo=timezone.utc)
        return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)


def guide(*words):
    out = io.StringIO()
    with redirect_stdout(out), patch.object(sys, "argv", ["tabelog.py", "food", "guide", *words]), \
            patch.object(food_trend_feed, "urlopen", side_effect=OSError), \
            patch.dict(os.environ, {"TABETAI_NO_CACHE": "1"}):
        try:
            entry.main()
        except SystemExit:
            pass
    return json.loads(out.getvalue())


@patch("datetime.datetime", GuideClock)
class FoodGuideTest(TestCase):
    def test_every_prefecture_has_a_region(self):
        for slug, names in PREFECTURES.items():
            self.assertIn(slug.title(), guide("--area", names[0], "--date", "2099-01-05")["region"], slug)

    def test_a_city_or_a_region_works_in_any_spelling(self):
        for area, region in {"博多": "Kyushu", "札幌": "Hokkaido", "金澤": "Chubu", "伊勢": "Kansai", "九州": "Kyushu",
                             "關西": "Kansai", "関西": "Kansai", "Tohoku": "Tohoku", "沖繩": "Okinawa"}.items():
            self.assertTrue(guide("--area", area)["region"].startswith(region), area)

    def test_only_the_month_of_the_meal_is_told(self):
        def titles(area, day):
            return " ".join(b.split("**")[1] for b in guide("--area", area, "--date", day)["local"])

        self.assertIn("Strawberry", titles("福岡", "2099-01-05"))
        self.assertNotIn("Strawberry", titles("福岡", "2099-08-05"))
        self.assertIn("Hanasaki", titles("札幌", "2099-07-20"))
        self.assertNotIn("Hanasaki", titles("札幌", "2099-01-20"))

    def test_every_month_has_its_season_and_new_year_spans_two_years(self):
        for month in range(1, 13):
            self.assertTrue(guide("--date", f"2099-{month:02}-10")["in_season"], month)
        for day in ("2099-12-31", "2099-01-02"):
            self.assertTrue(any("New Year" in b[:20] for b in guide("--date", day)["festivals"]), day)

    def test_an_answer_is_a_fraction_of_the_file(self):
        whole = len(bundled_catalog().japan_knowledge().encode("utf-8"))
        for area in ("東京", "京都", "札幌", "福岡"):
            for month in range(1, 13):
                size = len(json.dumps(guide("--area", area, "--date", f"2099-{month:02}-10"), ensure_ascii=False).encode())
                self.assertLess(size, whole / 5, (area, month))

    def test_a_topic_is_one_section_and_every_topic_can_be_asked(self):
        self.assertIn("Offer from the light list first", guide("--topic", "light")["text"])
        for title in guide()["topics"]:
            self.assertEqual(guide("--topic", title)["topic"], title)
        named = re.search(r"in the topics (.+)\.", bundled_catalog().context("japan_topology_md"))
        for word in re.findall(r"`([^`]+)`", named[1]):
            self.assertIn("text", guide("--topic", word), word)

    def test_an_unknown_word_says_what_to_do_next(self):
        self.assertIn("prefecture", guide("--area", "見本溫泉")["next_step"])
        self.assertEqual(guide("--area", "京橋")["choices"], ["東京京橋", "大阪京橋"])
        self.assertIn("topics", guide("--topic", "見本"))

    def test_the_installed_skill_finds_the_file(self):
        with TemporaryDirectory() as temp:
            out = Path(temp) / "skill"
            subprocess.run([sys.executable, str(ROOT / "tools/build_skill_bundle.py"), "--host", "muse", str(out)], check=True)
            answer = subprocess.run([sys.executable, str(out / "bin/tabelog.py"), "food", "guide", "--area", "福岡"],
                                    capture_output=True, text=True, check=True, cwd=temp)
            self.assertIn("Fukuoka", json.loads(answer.stdout)["region"])
