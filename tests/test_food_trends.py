"""A trend needs a year-on-year rise and a dated article. It only adds an idea and it expires."""
from datetime import date, datetime, timedelta, timezone
import importlib.util
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.search.dish import find_dish
from tabetai.domain import food_trends
from tabetai.domain.cuisines import CUISINES
from tabetai.domain.food_situations import in_japan
from tests.test_food_guide import guide

TODAY = date(2026, 12, 29)
REPORT = {"searches": 3.0, "month": "2026-10", "url": "https://report.example/202610"}


def views(last_year, this_year):
    return {**{f"2025{m}": n for m, n in zip(("09", "10", "11"), last_year)},
            **{f"2026{m}": n for m, n in zip(("09", "10", "11"), this_year)}}


UP, DOWN = views((2000,) * 3, (4000,) * 3), views((2800, 4000, 6200), (1950, 2500, 3200))


def rising(dish="見本湯", genre="sichuan", **more):
    return {"dish": dish, "genre": genre, **REPORT, "readers": 2.0, **more}


def heard(dish="見本湯", seen=UP, searches=3.0):
    return {"dish": dish, "genre": "sichuan", "reports": [{**REPORT, "searches": searches}], "views": seen}


class ReadersTest(TestCase):
    def test_a_year_is_compared_with_the_same_months(self):
        self.assertEqual(food_trends.readers(UP, TODAY), 2.0)
        self.assertLess(food_trends.readers(DOWN, TODAY), 1)

    def test_few_readers_or_no_article_say_nothing(self):
        self.assertIsNone(food_trends.readers(views((40,) * 3, (200,) * 3), TODAY))
        self.assertIsNone(food_trends.readers({}, TODAY))

    def test_the_whole_site_losing_readers_is_not_held_against_a_dish(self):
        site = views((1_000_000,) * 3, (800_000,) * 3)
        self.assertEqual(food_trends.readers(UP, TODAY, site), 2.5)

    def test_january_compares_across_the_year(self):
        found = {"202610": 4000, "202611": 4000, "202612": 4000, "202510": 2000, "202511": 2000, "202512": 2000}
        self.assertEqual(food_trends.readers(found, date(2027, 1, 5)), 2.0)


class AdoptTest(TestCase):
    def test_both_sources_must_rise(self):
        result = food_trends.adopt([heard(), heard("冬鍋", DOWN), heard("無記事", {}), heard("微増", UP, 1.2)], TODAY)
        self.assertEqual([row["dish"] for row in result["trends"]], ["見本湯"])
        self.assertEqual({row["dish"] for row in result["waiting"]}, {"冬鍋", "無記事"})

    def test_an_old_or_damaged_file_gives_no_trend(self):
        data = food_trends.adopt([heard()], TODAY)
        self.assertEqual(len(food_trends.current(data, TODAY)), 1)
        self.assertEqual(food_trends.current(data, date(2027, 3, 1)), [])
        for broken in ({}, None, {**data, "trends": [{}]}, {**data, "schema_version": 9}):
            self.assertEqual(food_trends.current(broken, TODAY), [])


class DirectionTest(TestCase):
    def test_a_trend_follows_the_local_dish_and_drops_nothing(self):
        usual = in_japan("宵夜", "fukuoka")[1]
        found = food_trends.join("late_night", usual, [rising("見本麺", "ramen")])
        self.assertEqual([row["scope"] for row in found[:3]], ["local", "trend", "japan"])
        self.assertEqual([row for row in found if row["scope"] != "trend"], usual)

    def test_a_trend_that_does_not_suit_the_wish_stays_out(self):
        for wish in ("light", "with_children", "date"):
            usual = in_japan(wish, "kyoto")[1]
            self.assertEqual(food_trends.join(wish, usual, [rising()]), usual)

    def test_the_command_tells_why_and_works_without_trends(self):
        now = datetime.now(timezone(timedelta(hours=9))).date()
        today = {**food_trends.adopt([], now), "trends": [rising()]}
        with patch.object(food_trends, "bundled", return_value=today):
            row = next(row for row in guide("--topic", "想吃辣")["directions"] if row["scope"] == "trend")
            self.assertEqual(row["why"], {**REPORT, "readers": 2.0})
            self.assertEqual(guide("--topic", "流行")["directions"][0]["keyword"], "見本湯")
        with patch.object(food_trends, "bundled", return_value={}):
            self.assertEqual(guide("--topic", "想吃辣")["directions"], in_japan("想吃辣")[1])
            self.assertEqual(guide("--topic", "流行")["directions"], [])


class PackagedTest(TestCase):
    def test_the_packaged_file_is_sound(self):
        data = food_trends.bundled()
        for row in data["trends"]:
            self.assertIn(row["genre"], CUISINES)
            # The first name is the one that Japanese sites are asked for.
            self.assertEqual(find_dish(row["dish"])[1][0], row["dish"])
            self.assertEqual(set(row), {"dish", "genre", "searches", "month", "url", "readers", "months"})
        learned = date.fromisoformat(data["learned"])
        self.assertEqual(food_trends.current(data, learned), data["trends"])


class ReportTest(TestCase):
    def test_the_yearly_growth_is_read_and_the_monthly_one_is_not(self):
        path = Path(__file__).resolve().parents[1] / "tools/learn_food_trends.py"
        spec = importlib.util.spec_from_file_location("learn_food_trends", path)
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        page = ("<p>「甲鍋」が前月比2.73倍、また、前年比も1.95倍。「乙丼」が前月比3.62倍、"
                "「丙麺」：検索数前年比2.83倍</p><script>「丁」が前年比9.99倍</script>")
        self.assertEqual(tool.rises(page), {"甲鍋": 1.95, "丙麺": 2.83})
