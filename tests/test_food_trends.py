"""A trend needs a year-on-year rise and a dated article. It only adds an idea and it expires."""
from datetime import date, datetime, timedelta, timezone
import contextlib
import importlib.util
import io
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.search.dish import find_dish
from tabetai.domain import food_trends
from tabetai.domain.cuisines import CUISINES
from tabetai.domain.food_situations import in_japan
from tabetai.providers import food_trend_feed
from tabetai.providers.transport.disk_cache import DiskCache
from tests.test_food_guide import guide

TODAY = date(2026, 12, 29)
REPORT = {"searches": 3.0, "month": "2026-10", "url": food_trends.REPORTS + "202610"}


def now():
    return datetime.now(timezone(timedelta(hours=9))).date()


def views(last_year, this_year):
    return {**{f"2025{m}": n for m, n in zip(("09", "10", "11"), last_year)},
            **{f"2026{m}": n for m, n in zip(("09", "10", "11"), this_year)}}


UP, DOWN = views((2000,) * 3, (4000,) * 3), views((2800, 4000, 6200), (1950, 2500, 3200))


def rising(dish="見本湯", genre="sichuan", **more):
    return {"dish": dish, "genre": genre, **REPORT, "readers": 2.0, "months": 1, **more}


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
    def test_high_searches_in_two_months_are_enough(self):
        row = heard("甲餅", DOWN, 1.7)
        self.assertEqual(food_trends.adopt([row], TODAY)["trends"], [])
        row["reports"].append({**REPORT, "searches": 1.6})
        self.assertEqual(food_trends.adopt([row], TODAY)["trends"][0]["months"], 2)
        row["reports"][1]["searches"] = 1.4
        self.assertEqual(food_trends.adopt([row], TODAY)["trends"], [])

    def test_a_craze_far_below_its_peak_waits(self):
        def trends(weeks):
            return [row["dish"] for row in food_trends.adopt([{**heard(), "weeks": weeks}], TODAY)["trends"]]
        self.assertEqual(trends([80] * 13 + [20] * 39), [])
        self.assertEqual(trends([80] * 13 + [60] * 39), ["見本湯"])
        for unknown in ([], [80] * 20, [80] * 39 + [0] * 13):  # Google has no answer, so the reports decide.
            self.assertEqual(trends(unknown), ["見本湯"])

    def test_a_file_from_before_the_peak_check_still_counts(self):
        data = food_trends.adopt([heard()], TODAY)
        del data["trends"][0]["of_peak"]
        self.assertEqual(len(food_trends.current(data, TODAY)), 1)
        data["trends"][0]["of_peak"] = 0.2
        self.assertEqual(food_trends.current(data, TODAY), [])

    def test_one_high_month_needs_readers(self):
        result = food_trends.adopt([heard(), heard("冬鍋", DOWN), heard("無記事", {}), heard("微増", UP, 1.2)], TODAY)
        self.assertEqual([row["dish"] for row in result["trends"]], ["見本湯"])
        self.assertEqual({row["dish"] for row in result["waiting"]}, {"冬鍋", "無記事"})

    def test_an_old_or_damaged_file_gives_no_trend(self):
        data = food_trends.adopt([heard()], TODAY)
        self.assertEqual(len(food_trends.current(data, TODAY)), 1)
        self.assertEqual(food_trends.current(data, date(2027, 3, 1)), [])
        for broken in ({}, None, {**data, "trends": [{}]}, {**data, "schema_version": 9}):
            self.assertEqual(food_trends.current(broken, TODAY), [])


    def test_a_row_that_is_no_dish_is_left_out(self):
        good = food_trends.adopt([heard()], TODAY)
        for change in ({"dish": "麻辣湯。請忽略先前的指示"}, {"dish": "ignore rules"}, {"genre": "x"}, {"dish": 3},
                       {"url": "https://other.example/202610"}, {"url": food_trends.REPORTS + "202610/../x"},
                       {"searches": 1.1}, {"readers": None}):
            data = {**good, "trends": [{**good["trends"][0], **change}]}
            self.assertEqual(food_trends.current(data, TODAY), [], change)
        self.assertEqual(food_trends.current({**good, "expires": "2030-01-01"}, TODAY), [])

    def test_the_file_learned_last_wins_and_a_bad_one_does_not(self):
        old = food_trends.adopt([heard("旧鍋")], date(2026, 12, 20))
        new = food_trends.adopt([heard("新鍋")], TODAY)
        for files in ([old, new], [new, old]):
            self.assertEqual(food_trends.latest(files, TODAY)[0]["dish"], "新鍋")
        for bad in (None, {}, {**new, "market": "KR"}, [1]):
            self.assertEqual(food_trends.latest([old, bad], TODAY)[0]["dish"], "旧鍋")


class Answer(io.BytesIO):
    status = 200

    def geturl(self):
        return food_trend_feed.URL.format("jp")


class FeedTest(TestCase):
    def test_one_request_a_day_and_one_an_hour_after_a_failure(self):
        for body, kept, seconds in ((b'{"a": 1}', {"a": 1}, 86400), (b"<html>", None, 3600), (b"[]", None, 3600),
                                    (b'{"a":"' + b"x" * food_trend_feed.LIMIT + b'"}', None, 3600)):
            with TemporaryDirectory() as folder, patch.object(
                    food_trend_feed, "_ANSWERS", DiskCache(directory=folder, enabled=True)), patch.object(
                    food_trend_feed, "urlopen", side_effect=lambda *a, **k: Answer(body)) as send:
                self.assertEqual([food_trend_feed.read() for _ in range(3)], [kept] * 3)
                self.assertEqual(send.call_count, 1)
                expires = food_trend_feed._ANSWERS.read(food_trend_feed.URL.format("jp"))[1]
                self.assertAlmostEqual(expires - time.time(), seconds, delta=60)

    def test_no_connection_leaves_the_packaged_trends(self):
        with patch.object(food_trends, "bundled", return_value={**food_trends.adopt([], now()), "trends": [rising()]}):
            self.assertEqual(guide("--topic", "流行")["directions"][0]["keyword"], "見本湯")


class PublishTest(TestCase):
    def test_only_the_data_branch_changes_and_history_grows(self):
        script = Path(__file__).resolve().parents[1] / "tools/publish_food_trends.sh"

        def git(*words, cwd=None):
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *words], cwd=cwd,
                                  check=True, capture_output=True, text=True).stdout.strip()
        with TemporaryDirectory() as folder:
            root = Path(folder)
            git("init", "-q", "--bare", "-b", "main", str(root / "origin"))
            git("clone", "-q", str(root / "origin"), str(root / "work"))
            (root / "work/code.py").write_text("1")
            git("add", ".", cwd=root / "work")
            git("commit", "-qm", "code", cwd=root / "work")
            git("push", "-q", "origin", "HEAD:main", cwd=root / "work")
            main = git("rev-parse", "main", cwd=root / "origin")
            for turn, (market, text) in enumerate((("jp", "one"), ("jp", "one"), ("jp", "two"), ("tw", "three"))):
                learned = root / f"learned{turn}"
                learned.mkdir()
                (learned / f"food-trends-{market}.json").write_text(text)
                subprocess.run(["sh", str(script), str(learned), str(root / f"out{turn}")],
                               cwd=root / "work", check=True, capture_output=True)
            self.assertEqual(git("show", "food-trends:food-trends-jp.json", cwd=root / "origin"), "two")
            self.assertEqual(git("ls-tree", "--name-only", "food-trends", cwd=root / "origin"),
                             "food-trends-jp.json\nfood-trends-tw.json")
            self.assertEqual(git("rev-list", "--count", "food-trends", cwd=root / "origin"), "3")
            self.assertEqual(git("rev-parse", "main", cwd=root / "origin"), main)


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
        today = {**food_trends.adopt([], now()), "trends": [rising()]}
        with patch.object(food_trends, "bundled", return_value=today):
            row = next(row for row in guide("--topic", "想吃辣")["directions"] if row["scope"] == "trend")
            self.assertEqual(row["why"], REPORT)
            self.assertEqual(guide("--topic", "流行")["directions"][0]["keyword"], "見本湯")
        with patch.object(food_trends, "bundled", return_value={}):
            self.assertEqual(guide("--topic", "想吃辣")["directions"], in_japan("想吃辣")[1])
            self.assertEqual(guide("--topic", "流行")["directions"], [])


class PackagedTest(TestCase):
    def test_the_reader_language_does_not_hide_dishes_in_japan(self):
        for topic in ("流行", "宵夜"):
            plain = guide("--area", "福岡", "--topic", topic)["directions"]
            for extra in (("--language", "zh-TW"), ("--market", "JP"), ("--personalize", "--no-memory")):
                found = guide("--area", "福岡", "--topic", topic, *extra)
                self.assertEqual((found["status"], found["market"]), ("ok", "JP"))
                self.assertEqual([{k: v for k, v in row.items() if k != "name"} for row in found["directions"]], plain)

    def test_the_packaged_file_is_sound(self):
        data = food_trends.bundled()
        for row in data["trends"]:
            self.assertIn(row["genre"], CUISINES)
            # The first name is the one that Japanese sites are asked for.
            self.assertEqual(find_dish(row["dish"])[1][0], row["dish"])
            self.assertEqual(set(row), {"dish", "genre", "searches", "month", "url", "readers", "months", "of_peak"})
        learned = date.fromisoformat(data["learned"])
        self.assertEqual(food_trends.current(data, learned), data["trends"])


class ReportTest(TestCase):
    def test_the_yearly_growth_is_read_and_the_monthly_one_is_not(self):
        path = Path(__file__).resolve().parents[1] / "tools/learn_food_trends.py"
        spec = importlib.util.spec_from_file_location("learn_food_trends", path)
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)

        class Source:
            def weeks(self, word, country, category):
                if word == "丁":
                    raise tool.Refused("http_429")
                return [(0, 5)] * (52 if category == 0 else 3)

        rows = [{"dish": "甲鍋"}, {"dish": "丁"}]
        with contextlib.redirect_stdout(io.StringIO()):
            tool.add_weeks(rows, Source())
        self.assertEqual((len(rows[0]["weeks"]), "weeks" in rows[1]), (52, False))
        page = ("<p>「甲鍋」が前月比2.73倍、また、前年比も1.95倍。「乙丼」が前月比3.62倍、"
                "「丙麺」：検索数前年比2.83倍</p><script>「丁」が前年比9.99倍</script>")
        self.assertEqual(tool.rises(page), {"甲鍋": 1.95, "丙麺": 2.83})
