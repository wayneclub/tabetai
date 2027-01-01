"""Exact regional guide locality routing; no provider or network calls."""
import unittest
from unittest.mock import patch

from tabetai.domain.destination import _GUIDE_NAMES, resolve
from tabetai.providers.geography.places import PLACES
from tabetai.providers.geography.tabelog_areas import area_path
from tabetai.providers.markets import choose, resolve_destination


class GuideDestinationTest(unittest.TestCase):
    def assert_route(self, area, market, city, zone, given=None):
        found=resolve_destination(area,given)
        self.assertEqual((found["market"],found["city"],found["timezone"]),(market,city,zone),area)
        self.assertEqual(found["area"],area)
        self.assertEqual(found["currency"],{"KR":"KRW","TW":"TWD","US":"USD","CN":"CNY"}[market])
        return found

    def test_exact_seoul_neighborhoods_keep_parent_and_requested_area(self):
        for area in ("Jangchung-dong","Jangchung Dong","장충동","獎忠洞","奖忠洞",
                     "Dongdaemun","동대문","東大門","东大门",
                     "Jangchung-dong, Seoul","장충동, 서울","東大門, 首爾",
                     "Dongdaemun, Seoul, South Korea"):
            with self.subTest(area=area):
                self.assert_route(area,"KR","Seoul","Asia/Seoul")
                self.assertEqual(choose(area)[0],"KR")

    def test_approved_taiwan_localities_and_exact_admin_forms(self):
        for city,areas in {
            "Changhua":("Changhua","彰化","Changhua County","彰化縣","彰化县","彰化市"),
            "Chiayi":("Chiayi","嘉義","嘉义","嘉义县","Minxiong","Minsyong Township",
                      "民雄","民雄鄉","民雄乡","Minxiong, Chiayi County","民雄, 嘉義縣"),
            "Yunlin":("Yunlin","Dounan Township","斗南鎮","Dounan, Yunlin","斗南, 雲林縣"),
            "Taoyuan":("Taoyuan","桃园市","新屋區","新屋区","Xinwu, Taoyuan","新屋, 桃園市"),
        }.items():
            for area in areas:
                with self.subTest(area=area):
                    self.assert_route(area,"TW",city,"Asia/Taipei")
        for area,city in (("Dounan","Yunlin"),("斗南","Yunlin"),
                          ("Xinwu","Taoyuan"),("Xinwu District","Taoyuan"),("新屋","Taoyuan")):
            with self.subTest(area=area):
                self.assert_route(area,"TW",city,"Asia/Taipei","TW")
                self.assert_route(area+", Taiwan","TW",city,"Asia/Taipei")

    def test_only_validated_sublocalities_expose_exact_guide_key(self):
        for area,given,locality in (
            ("장충동, 서울",None,"Jangchung-dong"),("獎忠洞",None,"Jangchung-dong"),
            ("Dongdaemun, Seoul",None,"Dongdaemun"),("東大門",None,"Dongdaemun"),
            ("民雄, 嘉義縣",None,"Minxiong"),("Dounan, Yunlin",None,"Dounan"),
            ("斗南","TW","Dounan"),("Xinwu, Taoyuan",None,"Xinwu"),("新屋","TW","Xinwu"),
        ):
            with self.subTest(area=area):
                found=resolve_destination(area,given)
                self.assertEqual(found["locality"],locality)
                self.assertEqual(found["area"],area)
        for area,given in (("서울",None),("Chiayi",None),("彰化縣",None),("Yunlin",None),
                           ("桃園",None),("Boston",None),("Dounan, Kunming",None),
                           ("Xinwu District","CN"),("Jangchung-dong restaurant, Seoul",None)):
            with self.subTest(area=area):
                self.assertNotIn("locality",resolve_destination(area,given))

    def test_namesakes_never_force_taiwan(self):
        for area in ("Dounan","斗南","斗南镇","Xinwu","Xinwu District","新屋"):
            with self.subTest(area=area),self.assertRaises(ValueError) as caught:
                resolve_destination(area)
            self.assertEqual(caught.exception.payload["reason"],"ambiguous_area")
        self.assert_route("Dounan, Kunming","CN","Kunming","Asia/Shanghai")
        self.assertEqual(resolve_destination("斗南, 昆明","CN")["market"],"CN")
        self.assertEqual(resolve_destination("Xinwu, Wuxi","CN")["market"],"CN")
        self.assertEqual(resolve_destination("新屋, 日本")["market"],"JP")
        # Exact locality hints do not extend to arbitrary phrases or near-matches.
        for area in ("Dounan Flower Market","Xinwu apartment","Jangchungdong other"):
            self.assertNotEqual(resolve(area,"CN")["market"],"TW")

    def test_explicit_foreign_country_and_wrong_parent_conflicts_before_dispatch(self):
        cases=(
            ("Jangchung-dong, California",None),("동대문, Japan",None),("Dongdaemun, Busan",None),
            ("Jangchung-dong, Hongdae",None),("장충동, 동대문",None),
            ("Jangchung-dong","TW"),("Minxiong, Chiayi City",None),("民雄, 嘉義市",None),
            ("Minxiong, Taipei",None),("Minxiong, Dounan",None),("Minxiong, Japan",None),
            ("Dounan, Kunming","TW"),("Dounan, Yunlin","CN"),("斗南, 桃園","TW"),
            ("Xinwu, Wuxi","TW"),("Xinwu, Taoyuan","CN"),("新屋, 嘉義","TW"),
            ("新屋區, Japan",None),("民雄","US"),("彰化縣, California",None),
        )
        with patch("tabetai.providers.markets.select_provider",side_effect=AssertionError("invalid route reached provider selection")) as blocked:
            for area,given in cases:
                with self.subTest(area=area,given=given),self.assertRaises(ValueError) as caught:
                    choose(area,given)
                self.assertEqual(caught.exception.payload["reason"],"destination_conflict")
            blocked.assert_not_called()

    def test_existing_us_korea_taiwan_destinations_unchanged(self):
        for area,city,subdivision,zone in (
            ("New York","New York","NY","America/New_York"),("紐約","New York","NY","America/New_York"),
            ("Boston","Boston",None,"America/New_York"),("波士頓","波士頓",None,"America/New_York"),
            ("San Francisco","San Francisco",None,"America/Los_Angeles"),("San Diego","San Diego",None,"America/Los_Angeles"),
            ("Los Angeles","Los Angeles","CA","America/Los_Angeles"),
        ):
            self.assertEqual(self.assert_route(area,"US",city,zone)["subdivision"],subdivision)
        for area,city in (("Yunlin","Yunlin"),("雲林","雲林"),("桃園","桃園"),("嘉義","Chiayi"),("彰化","Changhua")):
            self.assert_route(area,"TW",city,"Asia/Taipei")
        for area,city in (("Seoul","Seoul"),("부산","부산"),("濟州","濟州"),("춘천","Chuncheon"),("전주","Jeonju")):
            self.assert_route(area,"KR",city,"Asia/Seoul")
        for name in _GUIDE_NAMES:
            self.assertFalse(area_path(name),name)
            self.assertNotIn(name,PLACES,name)


if __name__=="__main__":
    unittest.main()
