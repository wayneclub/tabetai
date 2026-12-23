"""Common area names reach the exact Tabelog area the traveller means."""
from pathlib import Path
import sys
import io
import json
import os
import subprocess
from tempfile import TemporaryDirectory
from contextlib import redirect_stdout
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai import cli, entry
from tabetai.providers.tabelog import AREA_PATHS, area_path
from tabetai.providers.tabelog_areas import AREA_NAMES, PREFECTURES, same_name


class AreaNameTest(unittest.TestCase):
    def test_names_in_each_language_reach_the_same_area(self):
        for path, names in {
            "tokyo/A1314/A131403": ["品川", "Shinagawa", "시나가와"],
            "tokyo/A1303/A130302": ["惠比壽", "恵比寿", "惠比寿", "ebisu"],
            "tokyo/A1310/A131001": ["秋葉原", "秋叶原", "Akihabara"],
            "tokyo/A1302/A130202": ["東京日本橋", "nihonbashi"],
            "tokyo/A1318/A131802": ["下北澤", "下北沢", "shimokitazawa"],
            "osaka/A2701/A270201": ["心齋橋", "心斎橋", "心斋桥", "shinsaibashi"],
            "hokkaido/A0101/A010103": ["薄野", "すすきの", "susukino"],
            "fukuoka/A4001/A400101": ["博多", "hakata", "하카타"],
            "miyagi/A0401": ["仙台", "sendai"],
            "okinawa/A4701": ["那霸", "那覇", "naha"],
        }.items():
            for name in names:
                self.assertEqual(area_path(name), path, name)

    def test_station_names_use_the_area_around_them(self):
        for name in ("品川站", "品川駅", "品川车站", "品川車站", "Shinagawa Station", "시나가와역"):
            self.assertEqual(area_path(name), "tokyo/A1314/A131403", name)
        self.assertEqual(area_path("名古屋站"), "aichi/A2301/A230101")
        # A prefecture is far too wide for a station, so the caller must handle it.
        self.assertIsNone(area_path("東京 station"))
        self.assertIsNone(area_path("站"))
        self.assertTrue(area_path("河口湖站").endswith("/R2844"))

    def test_big_cities_mean_the_city_not_the_prefecture(self):
        for path, names in {
            "kanagawa/A1401": ["橫濱", "横浜", "横滨", "Yokohama"],
            "aichi/A2301": ["名古屋", "Nagoya"],
            "hokkaido/A0101": ["札幌", "Sapporo"],
            "fukuoka/A4001": ["福岡", "福冈", "Fukuoka"],
            "hyogo/A2801": ["神戶", "神戸", "神户", "Kobe"],
        }.items():
            for name in names:
                self.assertEqual(area_path(name), path, name)
        self.assertEqual(area_path("大阪駅"), area_path("大阪站"))

    def test_every_prefecture_is_known(self):
        self.assertEqual(len(PREFECTURES), 47)
        for path, names in PREFECTURES.items():
            for suffix in ("縣", "県", "县", " prefecture"):
                self.assertEqual(area_path(names[0] + suffix), path)
        for name, path in {"北海道": "hokkaido", "靜岡": "shizuoka", "長野": "nagano", "沖繩": "okinawa",
                           "Kagoshima": "kagoshima", "福岡": "fukuoka/A4001", "福岡縣": "fukuoka"}.items():
            self.assertEqual(area_path(name), path, name)

    def test_smaller_cities_and_districts(self):
        for name, path in {"濱松": "shizuoka/A2202/A220201", "旭川站": "hokkaido/A0104",
                           "松本": "nagano/A2002/A200201", "神保町": "tokyo/A1310/A131003",
                           "嵐山": "kyoto/A2601/A260403", "靜岡站": "shizuoka/A2201",
                           "濱松町": "tokyo/A1314/A131401", "Kawasaki": "kanagawa/A1405"}.items():
            self.assertEqual(area_path(name), path, name)

    def test_a_name_shared_by_two_cities_is_never_guessed(self):
        for name in ("京橋", "京桥", "Kyobashi", "京橋站", "京橋駅", "日本橋", "日本橋站", "元町", "伏見"):
            self.assertIsNone(area_path(name), name)
            choices = same_name(name)
            self.assertGreater(len({area_path(choice) for choice in choices} - {None}), 1, name)
        self.assertEqual(area_path("東京京橋"), "tokyo/A1302/A130202")
        self.assertEqual(area_path("大阪日本橋"), "osaka/A2701/A270202")
        self.assertEqual(area_path("橫濱元町"), "kanagawa/A1401/A140105")
        for name in ("上野", "東京京橋", "伏見稻荷", None):
            self.assertEqual(same_name(name), (), name)

    def test_commands_ask_which_place_before_sending_anything(self):
        for command in (["recommend", "--genre", "izakaya"], ["search"], ["prewarm"], ["search", "--provider", "hotpepper"]):
            out = io.StringIO()
            with patch("urllib.request.urlopen", side_effect=AssertionError("sent a request")), \
                    patch.object(sys, "argv", ["tabelog.py", *command, "--area", "京橋"]), redirect_stdout(out):
                with self.assertRaises(SystemExit):
                    cli.main()
            answer = json.loads(out.getvalue())
            self.assertEqual(answer["choices"], ["東京京橋", "大阪京橋"], command)
            self.assertIn("Ask", answer["next_step"])

    def test_the_background_run_reports_the_choices_too(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as tmp:
            done = subprocess.run(
                [sys.executable, str(root / "tools/tabetai_cli.py"), "recommend", "--area", "京橋", "--genre", "居酒屋",
                 "--regional-alternatives", "--detach", "--muse-assist", tmp + "/x", "--out-dir", tmp + "/o"],
                capture_output=True, text=True, timeout=20, env=dict(os.environ, TABETAI_CACHE_DIR=tmp + "/c"))
        self.assertEqual(json.loads(done.stdout)["choices"], ["東京京橋", "大阪京橋"])

    def test_prewarm_and_search_ask_for_the_same_cuisine(self):
        asked = []
        with patch("tabetai.application.regional.prewarm_lists", side_effect=lambda _, query: asked.append(query.genre)), \
                patch.object(sys, "argv", ["tabelog.py", "prewarm", "--area", "上野", "--genre", "居酒屋"]), \
                redirect_stdout(io.StringIO()):
            entry.main()
        self.assertEqual(asked, ["izakaya"])
        out = io.StringIO()
        with patch.object(sys, "argv", ["tabelog.py", "prewarm", "--area", "京橋"]), redirect_stdout(out):
            with self.assertRaises(SystemExit):
                entry.main()
        self.assertEqual(json.loads(out.getvalue())["choices"], ["東京京橋", "大阪京橋"])

    def test_table_has_no_conflicts(self):
        names = [name for group in AREA_NAMES.values() for name in group]
        self.assertEqual(len(names), len(set(names)))
        for path, group in AREA_NAMES.items():
            self.assertEqual(area_path(path), path)
            for name in group:
                self.assertEqual(name, name.strip().lower())
                self.assertEqual(AREA_PATHS[name], path, name)


if __name__ == "__main__":
    unittest.main()
