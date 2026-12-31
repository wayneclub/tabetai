"""Phones, addresses and links that platforms outside Japan write in their own way."""
from unittest import TestCase

from tabetai.domain.google_place import match_place
from tabetai.domain.values import forwards
from tabetai.domain.venue import same_phone
from tabetai.localization.i18n import in_traditional_script
from tabetai.presentation.muse.recommendation import _BOOKING_PAGE
from tabetai.providers.clients.tripadvisor import _HIGHLIGHT


class PhoneTest(TestCase):
    def test_a_number_with_its_country_code_is_the_number_without(self):
        for full, home in (("+886 7 241 8888", "07 241 8888"), ("+84 0901 234 567", "+84 901 234 567"), ("+44 20 7592 1600", "020 7592 1600"), ("+81 6-1234-5667", "06-1234-5667")):
            self.assertTrue(same_phone(full, home), full)
        for one, other in (("+886 7 241 8888", "04 241 8888"), ("07 241 8888", "07 241 8889"), (None, "07 241 8888"), ("12345", "12345"), ("", "")):
            self.assertFalse(same_phone(one, other), (one, other))

    def test_one_phone_and_the_start_of_a_chinese_name_find_the_shop(self):
        row = {"name": "茹絲葵牛排館 高雄店", "address": "高雄市中正四路211號25樓之3", "telephone": "07 241 8888",
               "geo": {"lat": 22.62839, "lng": 120.29325}}
        there = {"name": "茹絲葵經典牛排館 高雄前金店", "address": "801台灣高雄市前金區中正四路211號25樓", "telephone": "+886 7 241 8888",
                 "lat": 22.62822, "lng": 120.29304}
        self.assertEqual(match_place(row, [there])[0], "found")
        self.assertNotEqual(match_place(row, [{**there, "telephone": "+886 7 241 9999"}])[0], "found")

    def test_a_japanese_shop_that_a_page_names_in_english_is_found_by_its_phone(self):
        row = {"name": "Kitashinchi Harami Hozenji", "address": "542-0071 大阪府 大阪ChuoDotombori 1-7-8 1F", "telephone": "+81 6-1234-5667",
               "geo": {"lat": 34.668232, "lng": 135.5028}}
        there = {"name": "北新地はらみ 法善寺店(Kitashinchi Harami Hozenji)", "address": "〒542-0071 大阪府大阪市中央区道頓堀１丁目７−８ 1",
                 "telephone": "06-1234-5667", "lat": 34.66824, "lng": 135.50282}
        self.assertEqual(match_place(row, [there])[0], "found")
        self.assertEqual(match_place(row, [{**there, "name": "肉匠なか田 本店"}])[0], "found")
        self.assertNotEqual(match_place(row, [{**there, "address": there["address"] + " 5F"}])[0], "found")
        self.assertNotEqual(match_place(row, [{**there, "name": "肉匠なか田 本店", "telephone": "06-1234-9999"}])[0], "found")


class AddressTest(TestCase):
    def test_a_taiwanese_address_written_backwards_is_turned_round(self):
        self.assertEqual(forwards("42號, No. 42號中山一路東坡里新興區高雄市台灣 800"), "800高雄市新興區東坡里中山一路42號")
        for address in ("800高雄市新興區榮治里大同一路187號", "52 Haymarket, London SW1Y 4RP", "東京都中央区銀座1-2-3", None):
            self.assertEqual(forwards(address), address)


class TextTest(TestCase):
    def test_the_marks_around_a_searched_word_are_removed(self):
        self.assertEqual(_HIGHLIGHT.sub("", "\ufff9Steak\ufffa house\ufffb"), "Steak house")

    def test_a_character_with_two_traditional_forms_follows_its_word(self):
        for simple, traditional in (("云吞面", "雲吞麵"), ("后里", "后里"), ("三天后", "三天後"), ("天后宫", "天后宮"), ("苏州", "蘇州")):
            self.assertEqual(in_traditional_script(simple), traditional)


class MenuLinkTest(TestCase):
    def test_a_booking_page_is_not_a_menu(self):
        for url in ("https://booking.ebica.jp/webrsv/search/e01/30624?language=en", "https://shop.example/reserve", "https://shop.example/reservations/"):
            self.assertTrue(_BOOKING_PAGE.search(url), url)
        for url in ("https://shop.example/menu", "https://shop.example/reserve-wines.pdf", "https://thepreserve.example/menu"):
            self.assertFalse(_BOOKING_PAGE.search(url), url)
