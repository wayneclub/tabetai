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
from tabetai.providers.adapters.tabelog import AREA_PATHS, area_path
from tabetai.providers.geography.places import locate
from tabetai.providers.geography.tabelog_areas import AREA_NAMES, PREFECTURES, same_name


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

    def test_cities_and_stations_travellers_ask_for(self):
        for path, names in {
            "iwate/A0301/A030101": ["盛岡", "盛冈", "盛岡站", "Morioka"],
            "okayama/A3302/A330201": ["倉敷", "仓敷", "倉敷駅", "Kurashiki"],
            "kanagawa/A1401/A140206": ["新橫濱", "新横浜", "新橫濱站", "Shin-Yokohama"],
            "kanagawa/A1404/A140403": ["江之島", "江の島", "江ノ島", "江之岛", "Enoshima"],
            "fukuoka/A4004/A400401": ["小倉", "小仓", "小倉站", "Kokura"],
            "niigata/A1501/A150101": ["新潟站", "新潟駅", "新潟市", "Niigata Station"],
            "okayama/A3301/A330101": ["岡山站", "岡山駅", "岡山市", "Okayama Station"],
            "tokushima/A3601/A360101": ["德島站", "徳島駅", "德島市"],
            "oita/A4402/A440201": ["由布院", "湯布院", "Yufuin"],
            "kagoshima/A4601/A460101": ["天文館", "天文馆", "Tenmonkan"],
            "mie/A2403/A240302": ["鳥羽", "鸟羽", "Toba"],
        }.items():
            for name in names:
                self.assertEqual(area_path(name), path, name)
        # Without 站 or 市 these still mean the whole prefecture.
        for name, path in {"新潟": "niigata", "岡山": "okayama", "德島": "tokushima"}.items():
            self.assertEqual(area_path(name), path, name)

    def test_new_places_have_their_own_position(self):
        for typed, name in {"新潟站": "新潟", "岡山駅": "岡山", "德島站": "徳島", "倉敷": "倉敷", "新橫濱": "新横浜",
                            "江之島": "江の島", "三軒茶屋": "三軒茶屋", "Yufuin": "湯布院"}.items():
            place = locate(typed)
            self.assertEqual((place.name, place.near), (name, None), typed)
            self.assertIsNotNone(place.point, typed)

    def test_a_station_name_used_in_several_prefectures_is_not_guessed(self):
        for name in ("山田駅", "香川駅", "長浜駅", "青葉駅"):
            self.assertIsNone(area_path(name), name)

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
        with patch("tabetai.application.search.regional.prewarm_lists", side_effect=lambda _, query: asked.append(query.genre)), \
                patch.object(sys, "argv", ["tabelog.py", "prewarm", "--area", "上野", "--genre", "居酒屋"]), \
                redirect_stdout(io.StringIO()):
            entry.main()
        self.assertEqual(asked, ["izakaya"])
        out = io.StringIO()
        with patch.object(sys, "argv", ["tabelog.py", "prewarm", "--area", "京橋"]), redirect_stdout(out):
            with self.assertRaises(SystemExit):
                entry.main()
        self.assertEqual(json.loads(out.getvalue())["choices"], ["東京京橋", "大阪京橋"])

    def test_a_town_has_its_own_position(self):
        for text, name in {"高圓寺": "高円寺", "ochanomizu": "御茶ノ水", "清澄白河": "清澄白河", "美瑛": "美瑛",
                           "草津溫泉": "草津", "草津駅": "草津市", "耶馬溪": None, "高野山": "高野山", "恩納村": "恩納"}.items():
            place = locate(text)
            self.assertEqual(place and place.name, name, text)
            self.assertIsNone(place and place.near, text)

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
