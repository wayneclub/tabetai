"""Common area names reach the exact Tabelog area the traveller means."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.providers.tabelog import AREA_PATHS, area_path
from tabetai.providers.tabelog_areas import AREA_NAMES, PREFECTURES


class AreaNameTest(unittest.TestCase):
    def test_names_in_each_language_reach_the_same_area(self):
        for path, names in {
            "tokyo/A1314/A131403": ["品川", "Shinagawa", "시나가와"],
            "tokyo/A1303/A130302": ["惠比壽", "恵比寿", "惠比寿", "ebisu"],
            "tokyo/A1310/A131001": ["秋葉原", "秋叶原", "Akihabara"],
            "tokyo/A1302/A130202": ["日本橋", "日本桥", "nihonbashi"],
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
        # Two well-known places share this name, so nobody may guess.
        self.assertIsNone(area_path("京橋"))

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
