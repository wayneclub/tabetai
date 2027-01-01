"""The kind of food on a card reads in the guest's language."""
from argparse import Namespace
from unittest import TestCase, mock

from tabetai.localization.kinds import _KINDS, kind_name, kinds_text, known_kinds
from tabetai.localization.translate import collect_pending
from tabetai.presentation.muse.compare import _compare_verdict
from tabetai.presentation.muse.recommendation import _sub_line, asked_first


class KindsTest(TestCase):
    def line(self, lang, kind="難波車站 70m / 大阪燒, 鐵板燒, 居酒屋 (酒館)"):
        return _sub_line({"name": "x", "area_genre": kind}, {}, Namespace(lang=lang))

    def test_turkish_and_gulf_listings(self):
        self.assertEqual([known_kinds(name, "zh-TW") for name in ("Meyhane", "Uzak Doğu Mutfağı", "North Indian", "Beverages")],
                         ["土耳其小酒館", "東亞料理", "北印度料理", "飲料"])
        self.assertEqual([known_kinds(name, "en") for name in ("Et", "Kahve", "Meyhane", "BBQ")], ["Meat", "Coffee", "Meyhane", "BBQ"])
        self.assertEqual([known_kinds(name, "es") for name in ("Et", "Kahve", "Meyhane", "BBQ")], ["Carne", "Café", "Meyhane", "Barbacoa"])

    def test_a_listing_in_chinese_reads_in_each_language(self):
        self.assertIn("お好み焼き、鉄板焼き、居酒屋", self.line("ja"))
        self.assertIn("Okonomiyaki, Teppanyaki, Izakaya", self.line("en"))
        self.assertIn("오코노미야키, 철판구이, 이자카야", self.line("ko"))
        self.assertIn("大阪燒、鐵板燒、居酒屋", self.line("zh-TW"))

    def test_an_unknown_kind_is_left_out_rather_than_shown_in_chinese(self):
        self.assertEqual(kinds_text("燒肉, 酒類專賣店", "ja"), "焼肉")
        self.assertEqual(kinds_text("酒類專賣店", "en"), "")
        self.assertEqual(kinds_text("Italian", "en"), "Italian")

    def test_english_listings_read_in_each_language(self):
        self.assertEqual([known_kinds("Tapas / Small Plates", lang) for lang in ("zh-TW", "ja", "ko", "en", "es")],
                         ["西班牙小菜", "タパス", "타파스", "Tapas", "Tapas"])
        self.assertEqual(known_kinds("Venues & Event Spaces, Seafood, Steakhouses", "ko"), "해산물, 스테이크")
        self.assertEqual(known_kinds("中餐馆, 餐馆", "zh-TW"), "中華料理")
        self.assertEqual(known_kinds("BURGER JOINT", "ja"), "ハンバーガー")
        self.assertEqual(known_kinds("Steakhouse", "en"), "Steakhouse")

    def test_the_asked_kind_comes_first(self):
        row = {"name": "x", "area_genre": "Amsterdam / Seafood, Asian, Indonesian"}
        self.assertEqual(_sub_line(row, {}, Namespace(lang="en", genre="indonesian")), "Indonesian, Seafood, Asian")
        self.assertEqual(_sub_line(row, {}, Namespace(lang="en", genre="sushi")), "Seafood, Asian, Indonesian")
        self.assertEqual(asked_first("Nordic, Indonesian", "indonesian", "北歐, 印尼料理"), "印尼料理, 北歐")

    def test_restaurant_names_no_kind(self):
        self.assertEqual(known_kinds("Restaurant", "ja"), "")
        self.assertEqual(self.line("ja", "Barcelona / Restaurant"), "")
        self.assertIsNone(known_kinds("Restaurant, Haute French", "zh-TW"))

    def test_a_list_keeps_a_kind_it_cannot_name(self):
        self.assertEqual(kind_name("拉麵", "en"), "Ramen")
        self.assertEqual(kind_name("酒類專賣店", "en"), "酒類專賣店")

    def test_korean_listings_name_their_kinds_in_each_language(self):
        self.assertEqual([known_kinds("料理酒店", lang) for lang in ("zh-TW", "zh-CN", "en", "ja", "ko", "es")],
                         ["韓式酒館", "韩式酒馆", "Korean pub", "韓国居酒屋", "요리주점", "Bar coreano"])
        self.assertEqual(known_kinds("육류,고기", "en"), "Meat")
        self.assertEqual(known_kinds("肉类,肉料理", "zh-TW"), "肉類料理, 肉料理")
        self.assertEqual(known_kinds("치킨", "ko"), "치킨")

    def test_thai_listings_and_dim_sum_read_in_each_language(self):
        self.assertEqual([known_kinds("ภัตตาคารอาหารไทย", lang) for lang in ("zh-TW", "en", "ja", "es")],
                         ["泰國料理", "Thai", "タイ料理", "Tailandesa"])
        self.assertEqual(known_kinds("泰式", "es"), "Tailandesa")
        self.assertEqual(kinds_text("ร้านขนม", "en"), "")
        self.assertEqual(known_kinds("點心", "ja"), "点心")

    def test_a_noodle_shop_keeps_every_kind_in_english(self):
        self.assertIn("Soba, Japanese, Tempura", self.line("en", "北野車站 / 蕎麥麵, 日本料理, 天婦羅"))

    def test_a_kind_the_table_names_is_not_sent_and_not_undone_by_the_assistant(self):
        pending, _ = collect_pending([("烏龍麵, 天婦羅", "venue_cuisine"), ("酒類專賣店", "venue_cuisine")], "en")
        self.assertEqual([item["source"] for item in pending], ["酒類專賣店"])
        with mock.patch("tabetai.presentation.muse.recommendation.lookup", side_effect=lambda text, lang, context: text if context=="venue_cuisine" else None) as translated:
            self.assertIn("Udon, Tempura", self.line("en", "藤森車站 / 烏龍麵, 天婦羅"))
            translated.assert_called_once_with("烏龍麵, 天婦羅","en","venue_cuisine")

    def test_hong_kong_listings_read_in_japanese_and_stay_for_chinese_readers(self):
        self.assertEqual([known_kinds(kind, "ja") for kind in ("港式", "點心輕食", "自助餐", "餅店")], ["香港料理", "点心", "ビュッフェ", "パン"])
        self.assertEqual(known_kinds("自助餐, 日本菜", "zh-TW"), "自助餐, 日本菜")
        self.assertEqual([known_kinds("越南河粉餐馆, 火锅店", lang) for lang in ("zh-TW", "ja", "en", "es")],
                         ["越南河粉, 火鍋", "フォー、鍋", "Pho, Hotpot", "Pho, Olla caliente"])
        pending, _ = collect_pending([("酒類專賣店", "venue_cuisine")], "ja")
        self.assertEqual(len(pending), 1)

    def test_an_untranslated_reply_does_not_hide_the_kinds_the_table_knows(self):
        with mock.patch("tabetai.presentation.muse.recommendation.lookup", side_effect=lambda text, lang, context: text if context=="venue_cuisine" else None) as translated:
            self.assertEqual(self.line("en", "曼谷 / ภัตตาคารอาหารไทย, ร้านอาหาร"), "Thai")
            translated.assert_called_once_with("ภัตตาคารอาหารไทย, ร้านอาหาร","en","venue_cuisine")

    def test_every_row_has_five_columns(self):
        self.assertEqual([row for row in _KINDS.values() if len(row) != 5 or not all(row)], [])


class VerdictTest(TestCase):
    def test_a_short_dish_name_does_not_break_an_escaped_character(self):
        shown = _compare_verdict(Namespace(lang="en", try_item="x"), {"rank": 1, "name": "A & B"}, "A & B: I'd pick it. Try the x.")
        self.assertIn("I&#x27;d", shown)
        self.assertIn("<b>A &amp; B</b>", shown)
        self.assertIn('<span class="hl">x</span>', shown)
