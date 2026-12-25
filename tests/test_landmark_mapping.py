import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.providers.adapters.tabelog import area_path, landmark_info, LANDMARKS
from tabetai.domain.venue import distance_m
from tabetai.providers.geography.places import PLACES, SIGHTS, exact_point, locate

class LandmarkMappingTest(unittest.TestCase):
    def test_osaka_castle_maps_to_local_area(self):
        self.assertEqual(area_path("大阪城"), "osaka/A2701/A270104")
        self.assertEqual(area_path("Osaka Castle"), "osaka/A2701/A270104")
        info = landmark_info("大阪城")
        self.assertEqual(info["area_name"], "天満橋・谷町四丁目")
        self.assertIn("大阪城公園", info["nearest_station"])

    def test_common_landmarks_all_resolve(self):
        for name in ("東京鐵塔", "淺草寺", "清水寺", "伏見稻荷", "嵐山", "道頓堀",
                     "金閣寺", "奈良公園", "河口湖", "名古屋城", "姬路城", "嚴島神社"):
            self.assertIsNotNone(area_path(name), name)
            self.assertIsNotNone(landmark_info(name), name)

    def test_asakusa_area_aliases(self):
        for name in ("淺草", "浅草", "asakusa", "Asakusa"):
            self.assertEqual(area_path(name), "tokyo/A1311/A131102", name)

    def test_non_landmark_unchanged(self):
        self.assertEqual(area_path("銀座"), "tokyo/A1301/A130101")
        self.assertIsNone(landmark_info("銀座"))
        self.assertIsNone(area_path("不存在的地方"))
        self.assertIsNone(landmark_info(None))

    def test_landmark_paths_well_formed(self):
        for name, (path, area_name, station) in LANDMARKS.items():
            self.assertRegex(path, r"^[a-z]+/A\d{4}/A\d{6}$", name)
            self.assertTrue(area_name and station, name)

class SightPositionTest(unittest.TestCase):
    def test_a_sight_has_its_own_position_in_every_language(self):
        castle = exact_point("大阪城")
        self.assertEqual({str(exact_point(n)) for n in ("Osaka Castle", "오사카성", " 大阪城 ")}, {str(castle)})
        self.assertEqual(exact_point("淺草寺"), exact_point("senso-ji"))

    def test_a_search_for_a_sight_is_centred_on_it(self):
        # Platforms that search by position would otherwise look around a station 800 m away.
        for name in ("大阪城", "Osaka Castle"):
            place = locate(name)
            self.assertEqual((place.name, place.point, place.near), ("大阪城公園", SIGHTS["大阪城"], None))
        self.assertEqual(locate("道頓堀").point, PLACES[locate("道頓堀").name][1:])

    def test_a_wide_or_unlisted_sight_stays_neutral(self):
        for name in ("道頓堀", "嵐山", "奈良公園", "河口湖", "築地市場", "不存在的地方"):
            self.assertIsNone(exact_point(name), name)

    def test_every_position_is_a_known_sight_near_its_own_area(self):
        for name, point in SIGHTS.items():
            self.assertIn(name, LANDMARKS)
            here = dict(zip(("lat", "lng"), PLACES[locate(name).name][1:]))
            self.assertLess(distance_m(exact_point(name), here), 2000, name)
            self.assertEqual(exact_point(name), dict(zip(("lat", "lng"), point)))


if __name__ == "__main__":
    unittest.main()
