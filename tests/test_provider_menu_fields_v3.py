"""Structured provider menu evidence; no inferred prices or dietary guarantees."""
import unittest
from unittest.mock import patch
from tabetai.providers.adapters import tabelog, kakao, catchtable, naver, ifoodie


class ProviderMenuFieldsV3(unittest.TestCase):
    def test_tabelog_sections_amounts_and_full_notes_are_item_scoped(self):
        long_note = "Spicy option available. " + "Source description continues. " * 10
        html = f"""
        <div class="rstdtl-menu-lst">
          <h4 class="c-heading3__title rstdtl-menu-lst__title">Noodles</h4>
          <p class="rstdtl-menu-lst__ex">Tax included</p>
          <div class="rstdtl-menu-lst__info-inner">
            <p class="rstdtl-menu-lst__menu-title"><b>Spicy</b> ramen</p>
            <p class="rstdtl-menu-lst__price">JPY <em>1,200</em>–1,500</p>
            <p class="rstdtl-menu-lst__desc">{long_note}</p>
          </div>
          <h4 class="rstdtl-menu-lst__title">Drinks</h4>
          <div class="rstdtl-menu-lst__info-inner">
            <p class="rstdtl-menu-lst__menu-title">Tea</p>
          </div>
        </div>
        <p>Unrelated JPY 900</p>
        """
        rows = tabelog.parse_menu(html, source_url="https://example.org/menu")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "Spicy ramen")
        self.assertEqual(rows[0]["section"], "Noodles")
        self.assertEqual(rows[0]["section_note"], "Tax included")
        self.assertEqual(rows[0]["price_text"], "JPY 1,200 –1,500")
        self.assertEqual(rows[0]["currency"], "JPY")
        self.assertIsNone(rows[0]["price_jpy"])  # not a single amount
        self.assertGreater(len(rows[0]["desc"]), 200)
        self.assertEqual(rows[0]["source_url"], "https://example.org/menu")
        self.assertEqual(rows[1]["section"], "Drinks")
        self.assertIsNone(rows[1]["price_jpy"])
        self.assertNotIn("price_text", rows[1])
        self.assertNotIn("section_note", rows[1])

    def test_tabelog_first_party_requires_branch_and_never_pairs_ad_images(self):
        homepage = "Sample Kitchen 123 Main Street <a href='/menu'>Menu</a>"
        page = homepage + '<h4>Steak</h4><p>JPY 2000</p><img src="ad.jpg">'
        row = {"name": "Sample Kitchen", "address": "123 Main Street"}
        with patch.object(tabelog, "_fetch_external", side_effect=[homepage, page]):
            rows, link = tabelog.parse_official_menu("https://restaurant.example/", row=row)
        self.assertEqual(rows, [])
        self.assertEqual(link, "https://restaurant.example/menu")

    def test_kakao_discount_and_description_provenance(self):
        panel = {"menu": {"menus": {"items": [
            {"name": "Soup", "price": 12000, "discounted_price": 10000,
             "description": "Spicy; vegetarian option on request"},
            {"name": "Tea", "price": -1, "discounted_price": 2000, "ai_mate_desc": "Illustrative wording"},
            {"name": "Soup", "price": 12000, "discounted_price": 11000, "description": "Alternate offer"},
        ]}, "yogiyo_menus": {"items": [{"name": "Soup", "price": 13000, "tags": ["REPRESENTATIVE_MENU"], "sold_out_yn": "Y", "product_id": 42}]}}}
        rows = kakao.parse_menus(panel)["menu"]
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["price_text"], "12,000 KRW")
        self.assertEqual(rows[0]["discounted_price"], "10,000 KRW")
        self.assertEqual(rows[0]["description_source"], "description")
        self.assertEqual(rows[1]["price_text"], "2,000 KRW")
        self.assertEqual(rows[1]["description_source"], "ai_mate_desc")
        self.assertEqual(rows[-1]["source"], "delivery")
        self.assertEqual(rows[-1]["source_tags"], ["REPRESENTATIVE_MENU"])
        self.assertTrue(rows[-1]["sold_out"])
        self.assertEqual(rows[-1]["source_item_id"], "42")
        self.assertNotIn("vegetarian", rows[0])  # source wording is not a safety claim

    def test_catchtable_nested_sections_original_and_price_range(self):
        item = {"foodMenuSeq": 11, "parentFoodMenuSeq": "2", "menuName": "Noodles",
                "menuNameOrigin": "비빔면", "menuDesc": "Spicy",
                "menuDescOrigin": "매운맛", "minPrice": "12000", "maxPrice": "14000"}
        data = {"categoryMenuList": [
            {"foodMenuSeq": 1, "menuName": "Mains", "menuNameOrigin": "식사"},
            {"foodMenuSeq": 2, "parentFoodMenuSeq": 1, "menuName": "Noodles", "menuNameOrigin": "면"},
        ], "subMenuOfCategoryList": [item], "mainMenuList": [item, {**item, "maxPrice": "15000"}]}
        rows = catchtable.parse_menu(data)["menu"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["section"], "Mains / Noodles")
        self.assertEqual(rows[0]["section_original"], "식사 / 면")
        self.assertEqual(rows[0]["name_original"], "비빔면")
        self.assertEqual(rows[0]["description_original"], "매운맛")
        self.assertEqual(rows[0]["price_text"], "12,000–14,000 KRW")
        self.assertEqual((rows[0]["price_min"], rows[0]["price_max"]), (12000, 14000))
        self.assertEqual(rows[1]["price_max"], 15000)
        self.assertNotIn("spicy", rows[0])

    def test_naver_price_text_and_description_and_unknown_amount(self):
        page = {"base": {"id": "1", "name": "Cafe"}, "placeMenus": {"items": [
            {"name": "Stew", "price": {"displayText": "₩12,000 ~ ₩14,000"}, "description": "매운맛"},
            {"name": "Fish", "price": {"displayText": "시가"}},
        ]}}
        rows = naver._detail_row(page)["menu"]
        self.assertEqual(rows[0]["price_text"], "₩12,000 ~ ₩14,000")
        self.assertEqual(rows[0]["currency"], "KRW")
        self.assertEqual(rows[0]["desc"], "매운맛")
        self.assertEqual(rows[1]["price_text"], "시가")
        self.assertNotIn("currency", rows[1])

    def test_ifoodie_preserves_exact_amount_photo_and_source_serving_data(self):
        row = ifoodie._normalize_dish({"name": "🌟 紅燒麵", "price": 123.5, "serving": False,
                                      "photo_url": "https://lh3.googleusercontent.com/sample"})
        self.assertEqual(row["name"], "紅燒麵")
        self.assertEqual(row["name_original"], "🌟 紅燒麵")
        self.assertEqual(row["price"], 123.5)
        self.assertEqual(row["price_text"], "TWD 123.5")
        self.assertEqual(row["currency"], "TWD")
        self.assertFalse(row["serving"])
        self.assertIn("photo_url", row)
        self.assertNotIn("description", row)
