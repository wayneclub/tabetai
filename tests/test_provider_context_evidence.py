"""Sanitized native adapter shapes; no network and no fabricated query locality."""
import argparse
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tabetai.domain.context_evidence import branch_locality, branch_regions, menu_matches, source_menu_title
from tabetai.knowledge.db_schema import normalize
from tabetai.providers.adapters import google_maps, ifoodie, naver, opentable, tabelog, tablecheck, yelp
from tabetai.providers.clients import google_places
from tabetai.providers.markets import verified_context_scope
from tabetai.storage.food_repository import FoodRepository

FIXTURES = Path(__file__).parent / "fixtures"
RID = "53258"
OT_URL = f"https://www.opentable.com/restaurant/profile/{RID}"
JP_ID = "13012345"
JP_URL = f"https://tabelog.com/en/tokyo/A1301/A130101/{JP_ID}/"


def regions(row, info, market):
    return branch_regions(row, info, verified_context_scope, market)


def reason(row, info, market):
    return branch_locality(row, info, verified_context_scope, market).reason


def ot_listing(city, state=None, country=None, rid=RID):
    address = {"line1": "1 Sample Street", "city": city}
    address.update({k: v for k, v in (("state", state), ("country", country)) if v is not None})
    payload = {"data": {"restaurantSearchV2": {"searchResults": {"restaurants": [{
        "restaurantId": rid, "name": "Sample Kitchen", "neighborhood": {"name": "Query location not proof"},
        "address": address, "coordinates": {"latitude": 34.05, "longitude": -118.25},
    }]}}}}
    return opentable._parse_multi_search_restaurants(payload, site="www.opentable.com")[0]


def ot_html(city, state=None, country=None, rid=RID, title="Pumpkin Pie Slice"):
    address = {"line1": "1 Sample Street", "city": city}
    address.update({k: v for k, v in (("state", state), ("country", country)) if v is not None})
    profile = {"restaurant": {"restaurantId": int(rid), "name": "Sample Kitchen", "address": address},
               "menus": {"menuData": [{"title": "Dinner", "sections": [{"title": "Dessert",
                          "items": [{"title": title, "price": "14.00"}]}]}]}}
    raw = {"windowVariables": {"__INITIAL_STATE__": {"restaurantProfile": profile}}}
    return '<script id="primary-window-vars" type="application/json">' + json.dumps(raw, ensure_ascii=False) + '</script>'


def jp_detail(source_url=JP_URL, locality="中央区", region="東京都", country="JP"):
    node = {"@type": "Restaurant", "name": "Sample Kitchen", "url": source_url,
            "address": {"@type": "PostalAddress", "streetAddress": "Sample 1-2-3",
                        "addressLocality": locality, "addressRegion": region, "addressCountry": country}}
    html = '<script type="application/ld+json">' + json.dumps(node, ensure_ascii=False) + '</script>'
    with patch.object(tabelog, "fetch", return_value=html):
        detail = tabelog.detail(argparse.Namespace(url=JP_URL, locale="en"))
    return {"provider": "tabelog", **detail}


class ProviderContextEvidenceTest(unittest.TestCase):
    def test_ifoodie_native_city_not_query_address_or_recommended_dishes(self):
        raw = json.loads((FIXTURES / "ifoodie" / "detail.json").read_text())["response"]
        row = ifoodie._normalize_row(raw)
        self.assertEqual(regions(row, {}, "TW"), {"place:tw:_:taipei"})
        for value, expected in (("台南市", {"place:tw:_:tainan"}), ("Tokyo", set()), ("台北市/台南市", set()), (None, set())):
            other = ifoodie._normalize_row({**raw, "city": value, "address": "台北市 Sample Street"})
            self.assertEqual(regions(other, {}, "TW"), expected)
        self.assertEqual(regions(row, ifoodie._normalize_row({**raw, "city": "台南市"}), "TW"), set())
        self.assertEqual(reason(row, ifoodie._normalize_row({**raw, "id": "b" * 24}), "TW"), "source_identity_conflict")
        self.assertIsNone(source_menu_title(row, {**row, "menu_scope": "recommended_items"}, {"name": "草莓蛋糕"}))

    def test_google_and_naver_abstain_on_address_and_query_only(self):
        record = [None] * 180
        record[9] = [None, None, 25.03, 121.56]
        record[10], record[11], record[39] = "0x60188bef15f63c2f:0x8256cf183245f561", "Sample", "臺北市樣本路 1 號"
        row = google_maps._row(google_places._place(record), "Taipei")
        self.assertNotIn("_branch_locality", row)
        self.assertEqual(reason({**row, "city": "Taipei", "market": "TW"}, {}, "TW"), "source_locality_missing")
        raw = json.loads((FIXTURES / "naver" / "detail.json").read_text())[0]["data"]["business"]
        row = naver._detail_row(raw)
        self.assertNotIn("_branch_locality", row)
        self.assertEqual(reason({**row, "area": "Seoul", "address": "서울 Sample Road"}, {}, "KR"), "source_locality_missing")
        # The provider's own structured menu item may be known even where city is not.
        self.assertTrue(row["menu"])
        self.assertEqual(source_menu_title(row, row, row["menu"][0]), row["menu"][0]["name"])
        self.assertIsNone(source_menu_title(row, row, {**row["menu"][0], "source": "review"}))

    def test_tabelog_structured_branch_jsonld_and_same_branch_menu(self):
        info = jp_detail()
        row = {"provider": "tabelog", "id": JP_ID, "url": JP_URL, "name": "Sample Kitchen"}
        self.assertEqual(regions(row, info, "JP"), {"place:jp:_:tokyo"})
        self.assertEqual(regions(row, jp_detail(JP_URL.replace(JP_ID, "13012346")), "JP"), set())
        self.assertEqual(regions(row, jp_detail(country="US"), "JP"), set())
        self.assertEqual(regions(row, jp_detail(locality="中央区", region="大阪市"), "JP"), {"place:jp:_:osaka"})
        html = '<div class="rstdtl-menu-lst__info-inner"><h3 class="rstdtl-menu-lst__menu-title">お雑煮</h3>JPY 600</div>'
        item = tabelog.parse_menu(html, source_url=JP_URL+"dtlmenu/")[0]
        self.assertEqual(source_menu_title(row, info, item), "お雑煮")
        self.assertIsNone(source_menu_title(row, info, {**item, "source_url": JP_URL.replace(JP_ID, "13012346")+"dtlmenu/"}))
        self.assertIsNone(source_menu_title(row, info, {**item, "source_url": "https://example.org/"+JP_ID+"/dtlmenu/"}))
        self.assertIsNone(source_menu_title(row, info, {**item, "source": "dish_hint"}))

    def test_opentable_list_detail_and_native_title_bound_to_branch(self):
        row = ot_listing("Los Angeles", "CA", "US")
        html = ot_html("Los Angeles", "CA", "US")
        facts = opentable.parse_profile_html(html)
        info = {"provider": "opentable", "id": facts["id"], "url": OT_URL, **facts, **opentable.parse_menus(html)}
        self.assertEqual(regions(row, info, "US"), {"place:us:ca:los-angeles"})
        self.assertEqual(regions(row, {**info, "_branch_locality": ot_listing("New York", "NY", "US")["_branch_locality"]}, "US"), set())
        for city, state, country in (("Los Angeles", "NY", "US"), ("Los Angeles", "CA", "KR"), ("Los Angeles", "WXYZ", "US"), ("Unexpected", None, "US")):
            self.assertEqual(regions(ot_listing(city, state, country), {}, "US"), set())
        self.assertEqual(regions(ot_listing("Paris", "TX", "US"), {}, "US"), {"place:us:tx:paris"})
        self.assertEqual(regions(ot_listing("Paris", "New York", "US"), {}, "US"), set())
        item = info["menu"][0]
        self.assertEqual(source_menu_title(row, info, item), "Pumpkin Pie Slice")
        self.assertIsNone(source_menu_title(row, {**info, "id": "123"}, item))
        self.assertIsNone(source_menu_title(row, info, {**item, "name_original": "Apple Pie"}))
        self.assertIsNone(source_menu_title(row, info, {"name": "Pumpkin Pie Slice"}))
        self.assertIsNone(source_menu_title(row, {**info, "menu_hints_only": True}, item))
        for scope in ("recommended_items", "dish_hints", "menu_link", "courses_only"):
            self.assertIsNone(source_menu_title(row, {**info, "menu_scope": scope}, item))
        for source in ("review", "delivery", "option", "section", "dish_hint"):
            self.assertIsNone(source_menu_title(row, info, {**item, "source": source}))
        self.assertIsNone(source_menu_title(row, info, {**item, "sold_out": True}))
        self.assertIsNone(source_menu_title(row, info, {**item, "variant": "without pumpkin"}))
        self.assertEqual(source_menu_title(row, info, {**item, "name": "南瓜派"}), "Pumpkin Pie Slice")

    def test_actual_opentable_shortlist_preserves_detail_locality_and_conflicts(self):
        from types import SimpleNamespace
        for listing_city,detail_city,ident,expected in (
                (None,"Los Angeles",RID,{"place:us:ca:los-angeles"}),
                ("Los Angeles","San Diego",RID,set()),
                ("Los Angeles","Los Angeles","53259",set())):
            with self.subTest(listing=listing_city,detail=detail_city,ident=ident):
                row=ot_listing(listing_city,"CA","US")
                page=ot_html(detail_city,"CA","US",rid=ident)
                session=SimpleNamespace(fetch_text=lambda *a:(row["url"],page))
                catalog=opentable.OpenTableCatalog()
                with patch.object(opentable.browser_http,"get_session",return_value=session),                      patch.object(catalog,"reviews",return_value={"reviews":[]}) as written:
                    info=catalog.enrich_shortlist(row,"en")
                self.assertEqual(regions(row,info,"US"),expected)
                self.assertEqual(written.call_count,1)
                if ident!=RID:
                    self.assertTrue(info["_identity_conflict"])
                    self.assertIsNone(source_menu_title(row,info,info["menu"][0]))
                else:
                    self.assertEqual(source_menu_title(row,info,info["menu"][0]),"Pumpkin Pie Slice")

    def test_tabelog_linked_same_branch_course_title_not_summary_or_wrong_branch(self):
        row={"provider":"tabelog","id":JP_ID,"url":JP_URL}
        info=jp_detail()
        def course(link,title="お雑煮"):
            html='<div class="rstdtl-course-list"><a href="'+link+'"><p class="rstdtl-course-list__course-title-text">'+title+'</p></a><p class="rstdtl-course-list__desc">お雑煮</p></div>'
            return tabelog.parse_courses(html,source_url=JP_URL+"party/")[0]
        item=course(JP_URL+"party/123/")
        self.assertEqual(source_menu_title(row,info,item),"お雑煮")
        self.assertIsNone(source_menu_title(row,info,course(JP_URL.replace(JP_ID,"13012346")+"party/123/")))
        self.assertIsNone(source_menu_title(row,info,course("https://example.invalid/"+JP_ID+"/party/123/")))
        self.assertIsNone(source_menu_title(row,info,{**item,"name":"Without お雑煮"}))
        self.assertEqual(source_menu_title(row,info,course(JP_URL+"party/123/","Sushi")),"Sushi")

    def test_tablecheck_native_ward_and_alternate_localized_address(self):
        native = {"slug": "sample", "name_translations": [{"locale": "en", "translation": "Sample"}],
                  "address": {"region": "東京都", "city": "港区", "country": "JP"},
                  "alt_address": {"region": "Tokyo", "city": "Minato-ku", "country": "JP"}}
        row = tablecheck._normalize_detail_v2(native, slug="sample", locale="en", checked_at="2027-01-02T00:00:00Z")
        self.assertEqual(regions(row, {}, "JP"), {"place:jp:_:tokyo"})
        for shop in ({**native, "slug": "different"}, {**native, "alt_address": {"region": "Osaka", "city": "Osaka", "country": "JP"}},
                     {**native, "address": {"region": "Tokyo", "city": "Unknown"}, "alt_address": {"region": "Tokyo", "city": "Unknown"}}):
            wrong = tablecheck._normalize_detail_v2(shop, slug="sample", locale="en", checked_at="2027-01-02T00:00:00Z")
            self.assertEqual(regions(wrong, {}, "JP"), set())

    def test_yelp_native_city_and_state_no_autocomplete(self):
        raw = {"encid": "AbCdEfGhIjKlMnOpQrStUv", "alias": "sample", "name": "Sample", "location": {
            "address": {"addressLine1": "1 Sample St", "city": "Los Angeles", "regionCode": "CA"},
            "geoCoordinate": {"latitude": 34.05, "longitude": -118.25}}}
        row = yelp._normalize_business(raw)
        self.assertEqual(regions(row, {}, "US"), {"place:us:ca:los-angeles"})
        self.assertEqual(regions(row, {}, "JP"), set())
        missing = yelp._normalize_business({**raw, "location": {"address": {"addressLine1": "Los Angeles, CA"}}})
        self.assertEqual(reason({**missing, "area": "Los Angeles"}, {}, "US"), "source_locality_missing")

    def test_actual_unique_native_aliases_and_title_boundaries(self):
        repo = FoodRepository()
        names = ("Pumpkin Pie", "Apples", "芒果", "草莓", "사과")
        labels = {}
        for label in names:
            resolved = repo.resolve_identity(label, folded=False)
            self.assertEqual(len(resolved), 1, label)
            labels[normalize(label)] = resolved[0]["id"]
        for title, ident in (("Pumpkin Pie Slice", "dish_variant:pumpkin_pie"), ("芒果冰", "ingredient:mango"),
                             ("草莓蛋糕", "ingredient:strawberry"), ("사과 주스", "ingredient:apple")):
            self.assertEqual(menu_matches(title, labels), (ident,))
        for title in ("pineapples", "not pumpkin pie", "Apples-free pie", "without apples", "非草莓蛋糕",
                      "新鮮草莓蛋糕", "芒果ABC", "草莓風味", "<b>apple</b>", "a" * 181):
            self.assertEqual(menu_matches(title, labels), (), title)
        self.assertEqual(menu_matches("apple", labels), ())  # only the stored English plural is admitted
        self.assertEqual(menu_matches("apple", {"apple": ["ingredient:apple", "dish_variant:other"]}), ())
        self.assertEqual(menu_matches("pumpkin pie", {**labels, "pie": "dish_variant:pie"}), ("dish_variant:pumpkin_pie",))


if __name__ == "__main__":
    unittest.main()
