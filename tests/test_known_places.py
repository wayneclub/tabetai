"""Places people name without their country."""
from unittest import TestCase

from tabetai.domain.destination import destination, resolve, time_zone
from tabetai.domain.known_places import PLACES
from tabetai.providers.geography.tabelog_areas import AREA_PATHS, area_path


class KnownPlacesTest(TestCase):
    def test_districts_and_suburbs_need_no_country(self):
        for area, country, zone in (("강남", "KR", "Asia/Seoul"), ("信義區", "TW", "Asia/Taipei"),
                                    ("Santa Monica", "US", "America/Los_Angeles"), ("Calgary", "CA", "America/Edmonton"),
                                    ("Richmond, BC", "CA", "America/Vancouver")):
            self.assertEqual(destination(area), country, area)
            self.assertEqual(time_zone(area, country), zone, area)

    def test_a_state_decides_for_a_name_of_two_countries(self):
        self.assertEqual(destination("Athens, GA"), "US")
        self.assertEqual(time_zone("Athens, GA", "US"), "America/New_York")
        for area in ("Naples, Florida", "Vancouver, WA", "Melbourne, FL", "Vienna, VA", "Athens, Georgia"):
            self.assertEqual(resolve(area)["market"], "US", area)
        self.assertEqual(resolve("Manchester, NH")["timezone"], "America/New_York")

    def test_a_country_code_that_looks_like_a_state_stays_a_country(self):
        for area, country in (("Berlin, DE", "DE"), ("Perth, WA", "AU"), ("Toronto, CA", "CA"), ("Jakarta, ID", "ID"),
                              ("Tbilisi, Georgia", "GE")):
            self.assertEqual(resolve(area)["market"], country, area)

    def test_a_name_inside_another_name_does_not_count(self):
        self.assertEqual(destination("Venice Beach"), "US")

    def test_no_place_abroad_takes_a_japanese_name(self):
        self.assertEqual([name for name in PLACES if area_path(name) or name in AREA_PATHS], [])


class JapaneseSpellingsTest(TestCase):
    def test_simplified_chinese_and_korean_reach_the_same_area(self):
        for written, area in (("涩谷", "渋谷"), ("难波", "難波"), ("广岛", "広島"), ("아사쿠사", "浅草"), ("하코네", "箱根"),
                              ("富士河口湖", "河口湖"), ("涩谷站", "渋谷")):
            self.assertIsNotNone(area_path(area), area)
            self.assertEqual(area_path(written), area_path(area), written)

    def test_an_airport_is_searched_in_the_area_it_stands_in(self):
        for name in ("關西機場", "関西空港", "Kansai Airport", "간사이공항"):
            self.assertEqual(area_path(name), "osaka/A2705/A270503", name)
        self.assertEqual(area_path("成田機場"), area_path("成田"))
