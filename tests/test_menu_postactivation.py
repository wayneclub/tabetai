"""Exact menu rows, source channels and explicit price bounds survive activation."""
import io
import json
import re
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image

from tabetai.application.menu_muse_scope import source_scope
from tabetai.cli import main
from tabetai.domain.values import full_menu_items, menu_price_range
from tabetai.providers.adapters import kakao, tabelog, yelp as yelp_adapter
from tabetai.providers.clients import yelp
from tabetai.providers.official_menu import parse_items, read_site

ROOT = Path(__file__).resolve().parent / "fixtures"


def ld(value):
    return f'<script type="application/ld+json">{json.dumps(value, ensure_ascii=False)}</script>'


def yelp_menu():
    html = (ROOT / "yelp/menu.html").read_text(encoding="utf-8")
    return json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)[1])


class _Provider:
    def __init__(self, catalog): self.catalog_reader = catalog
    def supports(self, command): return command == "detail"
    def limits(self): return nullcontext()
    def catalog(self): return self.catalog_reader


class PostActivationMenuTest(TestCase):
    def test_exact_same_price_different_preparation_and_notes_are_not_duplicates(self):
        base={"@type":"MenuItem","name":"Tea","offers":{"@type":"Offer","price":"4","priceCurrency":"USD"}}
        hot={**base,"description":"Served hot"}
        cold={**base,"description":"Served cold","disclaimer":"Contains milk"}
        page=ld({"@type":"Menu","name":"Drinks","hasMenuSection":{"@type":"MenuSection","name":"Tea","hasMenuItem":[hot,cold,hot]}})
        rows=parse_items(page)
        self.assertEqual([row["description"] for row in rows],["Served hot","Served cold"])
        self.assertEqual(rows[1]["notes"],["Contains milk"])
        branch={"provider":"google_maps","id":"sample","name":"Sample Kitchen","address":"123 Main Street","official_url":"https://sample.example/"}
        result=read_site(branch, lambda *_args,**_kw:"Sample Kitchen 123 Main Street "+page)
        delivered=full_menu_items({**result,"provider":"official"})
        self.assertEqual([row["description"] for row in delivered],["Served hot","Served cold"])
        self.assertEqual(delivered[1]["notes"],["Contains milk"])

    def test_visible_and_structured_exact_row_share_only_observed_language(self):
        visible='<html lang="en"><h6 class="lte-header lte-title">Tea</h6><h6 class="lte-header lte-price">4 USD</h6>'
        structured={"@type":"Menu","hasMenuItem":{"@type":"MenuItem","name":"Tea","offers":{"price":"4 USD"}}}
        [row]=parse_items(visible+ld(structured),"products")
        self.assertEqual(row["source_locale"],"en")
        structured["hasMenuItem"]["inLanguage"]="ja"
        rows=parse_items(visible+ld(structured),"products")
        self.assertEqual([r["source_locale"] for r in rows],["en","ja"])

    def test_tabelog_official_distinct_books_and_variant_prices(self):
        books=[{"@type":"Menu","name":name,"hasMenuSection":{"@type":"MenuSection","name":"Drinks",
                "hasMenuItem":{"@type":"MenuItem","name":"Tea","offers":[
                {"@type":"Offer","name":"Small","price":str(price),"priceCurrency":"USD"},
                {"@type":"Offer","name":"Large","price":str(price+1),"priceCurrency":"USD"}]}}}
               for name,price in (("Lunch",4),("Dinner",6))]
        page="Sample Kitchen 123 Main Street "+ld([*books,books[0]])
        with patch.object(tabelog,"_fetch_external",return_value=page) as fetch:
            rows,source=tabelog.parse_official_menu("https://sample.example/menu",row={"name":"Sample Kitchen","address":"123 Main Street"})
        self.assertEqual([row["menu"] for row in rows],["Lunch","Dinner"])
        self.assertEqual([[v["price_text"] for v in row["variations"]] for row in rows],[["4 USD","5 USD"],["6 USD","7 USD"]])
        self.assertTrue(all(row["source_url"]==source for row in rows))
        fetch.assert_called_once()

    def test_tabelog_explicit_inline_starting_prices_are_not_missing_or_exact(self):
        values=["JPY 1,200〜","1,500円から","From ¥2,000","JPY 700","JPY 800 –1,100","Limited to 5 guests"]
        html="".join(f'<div class="rstdtl-menu-lst__info-inner"><h3 class="rstdtl-menu-lst__menu-title">Tea {i}</h3>{p}</div>' for i,p in enumerate(values))
        rows=tabelog.parse_menu(html)
        self.assertEqual([r.get("price_text") for r in rows],values[:5]+[None])
        self.assertEqual([r["price_min"] for r in rows[:3]],[1200,1500,2000])
        self.assertEqual([r["price_qualifier_original"] for r in rows[:3]],["〜","から","From"])
        self.assertEqual([r["price_jpy"] for r in rows],[None,None,None,700,None,None])
        native=full_menu_items({"provider":"tabelog","menu":rows})
        self.assertEqual(native[0]["price_text"],"JPY 1,200〜")
        self.assertEqual(native[0]["price_min"],1200)
        self.assertEqual(native[0]["price_qualifier_original"],"〜")
        self.assertNotIn("price_jpy",native[0])

    def test_yelp_aggregate_offer_and_unpriced_named_options_from_menu_fixture(self):
        menu=yelp_menu(); item=menu["hasMenuSection"][0]["hasMenuItem"][0]
        item["offers"]={"@type":"AggregateOffer","lowPrice":"12","highPrice":"18","priceCurrency":"USD"}
        [row,*_]=yelp.parse_menu_html(ld(menu))
        self.assertEqual(row["price_text"],"12–18 USD")
        self.assertEqual((row["price_min"],row["price_max"]),("12","18"))
        self.assertEqual(full_menu_items({"provider":"yelp","menu":[row]})[0]["price_text"],"12–18 USD")
        self.assertIsNone(menu_price_range({"menu":[row]*4}))
        item["offers"]=[{"@type":"Offer","name":"Small","price":"9","priceCurrency":"USD"},{"@type":"Offer","name":"Large"},
                        {"@type":"AggregateOffer","name":"Shared","lowPrice":"20","highPrice":"30","priceCurrency":"USD"}]
        [row,*_]=yelp.parse_menu_html(ld(menu))
        self.assertNotIn("price_text",row)
        self.assertEqual([v["name"] for v in row["variations"]],["Small","Large","Shared"])
        self.assertNotIn("price_text",row["variations"][1])
        [native]=full_menu_items({"provider":"yelp","menu":[row]})
        self.assertEqual(native["variations"][2]["price_text"],"20–30 USD")
        self.assertEqual((native["variations"][2]["price_min"],native["variations"][2]["price_max"]),("20","30"))
        # A single bound is not an exact amount either.
        item["offers"]={"@type":"AggregateOffer","lowPrice":"12","priceCurrency":"USD"}
        self.assertEqual(yelp.parse_menu_html(ld(menu))[0]["price_text"],"From 12 USD")

    def test_yelp_selected_cli_keeps_range_without_review_fetch(self):
        menu=yelp_menu();menu["hasMenuSection"][0]["hasMenuItem"][0]["offers"]={"@type":"AggregateOffer","lowPrice":"12","highPrice":"18","priceCurrency":"USD"}
        rows=yelp.parse_menu_html(ld(menu),base_url="https://www.yelp.com/menu/sample-ramen-shibuya")
        ident="AbCdEfGhIjKlMnOpQrStUv";alias="sample-ramen-shibuya"
        details={"encBizId":ident,"jsonld":{"encid":ident,"alias":alias,"name":"Sample Ramen"}}
        provider=_Provider(yelp_adapter.YelpCatalog())
        row={"rank":1,"provider":"yelp","market":"US","name":"Sample Ramen","url":f"https://www.yelp.com/biz/{alias}","place":{"id":ident},"menu_status":"partial"}
        with TemporaryDirectory() as temp, patch.object(yelp,"business_details",return_value=details), \
             patch.object(yelp,"restaurant_menu",return_value={"menu":rows,"menu_status":"loaded"}), \
             patch.object(yelp,"all_reviews",side_effect=AssertionError("menu-only path must not read reviews")), \
             patch("tabetai.cli.registry.resolve",return_value=provider), redirect_stdout(io.StringIO()) as out:
            summary=Path(temp)/"summary.json";summary.write_text(json.dumps({"restaurants":[row]}))
            main(["menu-prepare","--summary",str(summary),"--index","1","--lang","en"])
            task=json.loads(out.getvalue())
            state=json.loads((Path(task["run"])/"result.json").read_text())
            self.assertEqual(state["items"][0]["price_text"],"12–18 USD")
            self.assertEqual((state["items"][0]["price_min"],state["items"][0]["price_max"]),("12","18"))
            self.assertFalse(task["complete"])

    def test_kakao_actual_panel_and_cli_preserve_visual_channel_and_branch_scope(self):
        panel=json.loads((ROOT/"kakao/panel.json").read_text(encoding="utf-8"))
        original=panel["menu"]["menus"]["photos"][0]["url"]
        shared="https://t1.kakaocdn.net/local/kakaomapPhoto/review/delivery-board.jpg"
        pickup="https://t1.kakaocdn.net/local/kakaomapPhoto/review/pickup-board.jpg"
        panel["menu"]["menus"]["photos"].append({"url":shared})
        panel["menu"]["yogiyo_menus"]["photos"]=[{"url":shared}]
        panel["menu"]["yogiyo_pickup_menus"]["photos"]=[{"url":pickup}]
        detail=kakao._detail_row(panel)
        url=detail["url"]
        attrs=detail["menu_asset_sources"]
        self.assertEqual(detail["menu_photos"],[original,shared,pickup])
        self.assertEqual([attrs[asset]["channel"] for asset in detail["menu_photos"]],["official_menu","official_menu / delivery","pickup"])
        self.assertEqual({a["branch_url"] for a in attrs.values()},{url})
        self.assertEqual(len({source_scope(asset,attrs[asset]) for asset in attrs}),3)
        self.assertEqual(len([item for item in detail["menu"] if item["source"] in ("delivery","pickup")]),3)
        content=io.BytesIO();Image.new("RGB",(96,64),"white").save(content,format="PNG")
        response={"status":200,"data":content.getvalue(),"etag":'"same"',"last_modified":None,"exact_url":True}
        row={"rank":1,"provider":"kakao","market":"KR","name":detail["name"],"url":url,"place":{"id":detail["id"]},"menu_status":"partial"}
        with TemporaryDirectory() as temp, patch.object(kakao.client,"panel",return_value=panel) as read, \
             patch.object(kakao.client,"reviews",side_effect=AssertionError("menu-only must not read reviews")), \
             patch("tabetai.cli.registry.resolve",return_value=_Provider(kakao.KakaoCatalog())), \
             patch("tabetai.providers.transport.plain.fetch_menu_asset_response",return_value=response) as fetch, \
             redirect_stdout(io.StringIO()) as out:
            summary=Path(temp)/"summary.json";summary.write_text(json.dumps({"restaurants":[row]}))
            main(["menu-prepare","--summary",str(summary),"--index","1","--lang","en"])
            task=json.loads(out.getvalue())
        self.assertEqual(task["status"],"review_required")
        self.assertEqual(len(task["assets"]),1)  # identical bytes rendered once
        self.assertEqual(len(task["request"]["assets"]),3)  # distinct channel scopes remain
        self.assertEqual(len({a["scope_sha256"] for a in task["request"]["assets"]}),3)
        self.assertEqual([task["source_attribution"][asset]["channel"] for asset in detail["menu_photos"]],
                         ["official_menu","official_menu / delivery","pickup"])
        self.assertEqual(fetch.call_count,3)
        read.assert_called_once()
        panel["summary"]["confirm_id"]="2000000002"
        with patch.object(kakao.client,"panel",return_value=panel):
            with self.assertRaisesRegex(ValueError,"branch identity mismatch"):
                kakao.KakaoCatalog().menu_detail(url,"en")
