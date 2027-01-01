"""One money style on every card, and a title in the reader's language over the sign's own."""
import os
import tempfile
from argparse import Namespace
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.host.card_assist import visible_items
from tabetai.localization import translate
from tabetai.presentation.muse.common import money_label, venue_title
from tabetai.presentation.muse.recommendation import _render_card

ARGS = Namespace(lang="zh-TW", date=None, time=None, people=2, budget=None, meal=None, market="SG")


class MoneyTest(TestCase):
    def test_every_currency_takes_the_same_shape(self):
        cases = [
            ("≤S$40", "SGD", "≤S$40"), ("SGD 50–60", "SGD", "S$50–60"),
            ("SGD 10-20", "SGD", "S$10–20"), ("50-60 SGD", "SGD", "S$50–60"),
            ("TWD 800-1400", "TWD", "NT$800–1,400"), ("NT$1,000+", "TWD", "NT$1,000+"),
            ("HKD 200", "HKD", "HK$200"), ("HK$100-200", "HKD", "HK$100–200"),
            ("THB 100-200", "THB", "฿100–200"), ("100-200 baht", "THB", "฿100–200"),
            ("มากกว่า 500 บาท", "THB", "฿500+"), ("ต่ำกว่า 500 บาท", "THB", "≤฿500"),
            ("$31 to $50", "USD", "US$31–50"), ("US$20", "USD", "US$20"),
            ("₩10,000-20,000", "KRW", "₩10k–20k"), ("KRW 10000", "KRW", "₩10,000"),
            ("¥8,000～¥9,999", "JPY", "¥8k–10k"), ("≤JPY 1,499", "JPY", "≤¥1.5k"),
            ("S$12.90", "SGD", "S$12.90"), ("$$", "USD", "$$"),
            ("CAN$51+", "CAD", "C$51+"), ("¥150–200", "CNY", "CN¥150–200"), ("₫1–100,000", "VND", "≤₫100,000"),
            ("€1–10", "EUR", "≤€10"), ("kr 200–300", "SEK", "SEK 200–300"), ("40–60 zł", "PLN", "PLN 40–60"), ("Fr. 70–80", "CHF", "CHF 70–80"), ("GBP 30–40", "GBP", "£30–40"), ("THB 2000+", "THB", "฿2,000+"), ("超過 ฿2,000", "THB", "฿2,000+"), ("฿2,000 이상", "THB", "฿2,000+"), ("₺800–1,000", "TRY", "₺800–1,000"), ("800 TL", "TRY", "₺800"), ("TRY 50+", "TRY", "₺50+"), ("CAN$31 to CAN$50", "CAD", "C$31–50"),
            ("$$$ (Rp 250.000 - 400.000)", "IDR", "Rp250,000–400,000"), ("Rp 75.000", "IDR", "Rp75,000"), ("Rp 125–150K", "IDR", "Rp125,000–150,000"),
            ("< 500", "SGD", "≤S$500"), ("> 500", "SGD", "S$500+"),
        ]
        for text, code, shown in cases:
            self.assertEqual(money_label(text, code), shown, text)

    def test_a_text_that_is_not_one_price_is_left_alone(self):
        for text in ("ランチ1500円 ディナー4980円", "-", "", None, "SGD 60-50"):
            self.assertIsNone(money_label(text, "SGD"), text)

    def test_the_card_shows_the_unified_price(self):
        card = _render_card(1, {"name": "Sample", "url": "https://shop.example/",
                                "provider": "tripadvisor", "price_text": "SGD 50–60"},
                            {}, None, ARGS, "", None, [])
        self.assertIn("S$50–60", card)
        self.assertNotIn("SGD 50", card)


class RatingTest(TestCase):
    def strip(self, reviews):
        row = {"name": "Sample", "url": "https://shop.example/", "provider": "eatigo", "rating": 4.7, "reviews": reviews}
        card = _render_card(1, row, {"google": {"rating": 4.5, "reviews": 500, "url": "https://g.example/"}}, None, ARGS, "", None, [])
        return card[card.index('class="stat-strip'):].split("</div></div>")[0]

    def test_a_score_without_a_count_gives_way_to_one_that_has_it(self):
        self.assertIn("4.50", self.strip(None))
        self.assertIn("500+", self.strip(None))
        self.assertIn("4.70", self.strip(900))  # a platform that counts its own reviews keeps the lead


class AddressTest(TestCase):
    def test_source_address_is_visible_and_copied_before_optional_gloss(self):
        for provider in ("tabelog", "tripadvisor", "naver"):
            row = {"name": "Shop", "url": "https://shop.example/", "provider": provider, "address": "Listing"}
            info = {"address": "서울 2-3 & 4F"}
            card = _render_card(1, row, info, None, ARGS, "", None, [])
            self.assertIn('data-copy="서울 2-3 &amp; 4F"', card)
            self.assertIn(">서울 2-3 &amp; 4F</a>", card)
            self.assertIn((info["address"], "venue_address"), visible_items([(row, info, None)]))


class TitleTest(TestCase):
    def test_the_venue_name_is_asked_for_translation(self):
        items = visible_items([({"name": "Sample House"}, {}, None)])
        self.assertIn(("Sample House", "venue_name"), items)
        pending, _ = translate.collect_pending(items, "zh-TW")
        self.assertEqual([p["source"] for p in pending], ["Sample House"])
        pending, _ = translate.collect_pending([("架空亭", "venue_name")], "zh-TW")
        self.assertEqual(pending, [])

    def test_a_simplified_chinese_name_is_translated_for_a_japanese_guest(self):
        pending, _ = translate.collect_pending([("示范火炉总店", "venue_name"), ("鮨 髙見本", "venue_name")], "ja")
        self.assertEqual([p["source"] for p in pending], ["示范火炉总店"])

    def test_translated_name_over_the_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = os.path.join(tmp, "translations.json")
            with patch.dict(os.environ, {"TABETAI_TRANSLATION_CACHE": cache}):
                translate.reload_local()
                from tabetai.localization.card_text import ref, card_scope
                row={"name":"Sample House","url":"https://shop.example/","provider":"tripadvisor"}
                translate.save_translations({ref("Sample House","venue_name",row=row): "樣本屋"}, "zh-TW")
                with card_scope(row):
                    self.assertEqual(venue_title(ARGS, "Sample House"), ("樣本屋", "Sample House"))
                card = _render_card(1, {"name": "Sample House", "url": "https://shop.example/",
                                        "provider": "tripadvisor", "price_text": "≤S$40"},
                                    {}, None, ARGS, "", None, [])
                translate.reload_local()
        self.assertIn("<h2>樣本屋</h2>", card)
        self.assertIn("Sample House", card)
        self.assertIn("≤S$40", card)

    def test_the_same_name_shows_once(self):
        self.assertEqual(venue_title(ARGS, "架空亭", "架空亭"), ("架空亭", None))
        self.assertEqual(venue_title(ARGS, "架空亭", "Kakuu-tei"), ("架空亭", "Kakuu-tei"))
