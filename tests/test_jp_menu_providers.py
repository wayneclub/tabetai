"""JP source menus, branch links, category and exact price evidence."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
from tabetai.domain.values import full_menu_items
from tabetai.providers.adapters import hotpepper, ikyu, omakase, tabelog, tablecheck


class JapanMenuEvidenceTest(unittest.TestCase):
    def test_hotpepper_nested_icons_and_exact_categories(self):
        html = '''<h3 class="sectionSubHeading">Appetizers</h3><ul class="menuList">
        <li><div class="body"><ul class="storeIconList"><li><img alt="Recommended"></li></ul>
        <h4 class="title">Chili soup</h4><p class="text">Spicy. Vegetarian option only on request.</p><p class="price">1,200円（税込）</p></div></li>
        <li><h4 class="title">Fish</h4><p class="price">1,500円～2,000円</p></li></ul>
        <h3 class="sectionSubHeading">Desserts</h3><ul><li><h4 class="title">Fruit</h4><p class="price">時価</p></li></ul>'''
        url = "https://www.hotpepper.jp/strJ000000001/food/"
        rows = full_menu_items({"provider":"hotpepper", "menu":hotpepper.parse_menus(html,source_url=url)})
        self.assertEqual([r["name"] for r in rows], ["Chili soup", "Fish", "Fruit"])
        self.assertEqual([r["section"] for r in rows], ["Appetizers", "Appetizers", "Desserts"])
        self.assertEqual([r["price_text"] for r in rows], ["1,200円（税込）", "1,500円～2,000円", "時価"])
        self.assertEqual([r.get("price_jpy") for r in rows], [1200,None,None])
        self.assertEqual((rows[1]["price_min"],rows[1]["price_max"]),(1500,2000))
        self.assertEqual(rows[0]["desc"], "Spicy. Vegetarian option only on request.")
        self.assertTrue(all(r["source_url"] == url for r in rows))

    def test_hotpepper_advertised_drinks_lunch_and_partial_failure(self):
        canon = "https://www.hotpepper.jp/strJ000000001/"
        def page(url,locale):
            if url.endswith("/food/"):
                return '<a href="/strJ000000001/drink/">Drinks</a><a href="/strJ000000001/lunch/">Lunch</a><h4 class="title">Rice</h4><p class="price">500円</p></li>'
            if url.endswith("/drink/"):
                return '<li><h4 class="title">Tea</h4><p class="price">300円</p></li>'
            if url.endswith("/lunch/"):
                raise OSError("fixture unavailable")
            raise AssertionError(url)
        catalog = hotpepper.HotPepperCatalog(web_fetch_fn=page)
        result = catalog.menus({"id":"J000000001","url":canon})
        self.assertEqual(result["menu_status"], "partial")
        self.assertEqual(result["drink_menu"][0]["name"], "Tea")
        self.assertEqual(result["menu_links"], [canon+"food/",canon+"drink/",canon+"lunch/"])
        with patch.object(catalog,"menus", side_effect=AssertionError("must reuse fresh detail")):
            self.assertEqual(catalog.selected_menu({"id":"J000000001","url":canon},info=result),result)
        rows = full_menu_items({"provider":"hotpepper",**result})
        self.assertEqual([(r["name"],r["menu_group"]) for r in rows], [("Rice","menu"),("Tea","drink_menu")])

    def test_ikyu_source_menu_not_reservation_courses(self):
        row = {"name":"Tea","price":400,"description":"Hot"}
        menus = {"aLaCarte":{"sections":[{"title":"Drinks","items":[row,row,{**row,"description":"Iced"}]},
                                            {"title":"Set drinks","items":[row,{"name":"Fish","price":"時価"}]}]}}
        url = "https://restaurant.ikyu.com/123456/"
        dishes = ikyu._parse_route_menu(menus,source_url=url)
        self.assertEqual(len(dishes), 4)
        self.assertEqual([r["section"] for r in dishes], ["Drinks","Drinks","Set drinks","Set drinks"])
        self.assertEqual(dishes[-1]["price_text"], "時価")
        self.assertIsNone(dishes[-1]["price_jpy"])
        cat = ikyu.IkyuCatalog()
        with patch.object(cat,"_fetch_plans",return_value={"courses":[{"name":"Dinner reservation"}],"seat_only_plans":[]}):
            material=cat.menus({"id":"123456","url":url},info={"menu":dishes,"menu_status":"loaded"})
        self.assertEqual([r["name"] for r in full_menu_items({"provider":"ikyu",**material})], ["Tea","Tea","Tea","Fish"])
        self.assertEqual(material["courses"][0]["name"], "Dinner reservation")
        with patch.object(cat,"_fetch_plans",side_effect=AssertionError("must reuse fresh detail")):
            fresh = cat.selected_menu({"id":"123456","url":url},info=material)
        self.assertEqual(fresh["menu"],dishes)

    def test_tabelog_advertised_missing_rows_and_photo_link(self):
        base = "https://tabelog.com/tokyo/A1301/A130101/13193356/dtlmenu/"
        counts = {"food":2,"lunch":0,"photos":12}
        result = tabelog._menu_material({"menu_url":base,"menu_counts":counts},"","",allow_external=False)
        self.assertEqual(result["menu_status"], "partial")
        self.assertEqual(result["menu_scope"], "menu_photo_links")
        self.assertEqual(result["menu_links"], [base,base+"photo/"])
        self.assertNotIn("menu_photos",result)
        self.assertEqual(full_menu_items(result),[])

    def test_tablecheck_course_price_range_not_misreported_as_exact(self):
        page = '<div class="menu-item-data" data-id="m1" data-name="Dinner"></div>' + '<div class="padding">' + 'x'*5000 + '</div>' + '<div class="menu-item-price">¥ 3,000–4,000</div><div class="menu-item-description">Starter and main</div>'
        course = tablecheck.parse_reserve_menus(page,"sample")[0]
        self.assertEqual(course["price_text"], "¥ 3,000–4,000")
        self.assertIsNone(course["price_jpy"])
        self.assertEqual(course["summary"],"Starter and main")
        self.assertEqual(full_menu_items({"provider":"tablecheck","courses":[course]}),[])
        raw = {"id":"a", "name_translations":[{"locale":"ja","translation":"Dinner"}], "price":"72.50", "currency":"USD"}
        exact = tablecheck._page_course(raw,"sample","en")
        self.assertEqual((exact["price_text"],exact["currency"],exact["price_jpy"]),("72.50 USD","USD",None))

    def test_omakase_nested_singleton_multi_offer_and_currency(self):
        data = {"hasMenu":{"hasMenuSection":{"name":"Dinner","hasMenuSection":{"name":"Seasonal","hasMenuItem":{
            "name":"Chef menu", "description":"Spicy option noted", "offers":[{"name":"Regular","price":22000,"priceCurrency":"JPY"},
                {"name":"Special","price":"200","priceCurrency":"USD"},{"name":"Unstated","price":9000},
                {"lowPrice":26000,"highPrice":30000,"priceCurrency":"JPY"}]} }}}}
        rows=omakase._parse_courses(data)
        self.assertEqual(len(rows),4)
        self.assertEqual([r["price_jpy"] for r in rows],[22000,None,None,None])
        self.assertEqual([r["section"] for r in rows],["Seasonal"]*4)
        self.assertEqual(rows[1]["currency"],"USD")
        self.assertEqual(rows[3]["price_text"],"26000–30000 JPY")
        self.assertEqual(full_menu_items({"provider":"omakase","courses":rows}),[])


if __name__ == "__main__":
    unittest.main()
