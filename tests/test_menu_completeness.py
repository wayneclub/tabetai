"""Menu ingestion must retain late items, channels and evidence scope."""
from datetime import date
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / part) for part in ("src", "tools")]
from tabetai.providers.adapters import tabelog, kakao, ifoodie as foodie_adapter, opentable
from tabetai.providers.clients import yelp, ifoodie
from learn_menu_gaps import study


class CompletenessTest(unittest.TestCase):
    def test_tabelog_all_rows_and_partial_count(self):
        html = "".join(f'<div class="rstdtl-menu-lst__info-inner"><h3 class="rstdtl-menu-lst__menu-title">Dish {i}</h3>JPY 600</div>'
                       for i in range(21))
        actual = tabelog.parse_menu(html)
        self.assertEqual(len(actual), 21)
        self.assertEqual(actual[-1]["name"], "Dish 20")
        self.assertEqual(actual[-1]["price_jpy"], 600)
        self.assertEqual(len(tabelog.parse_menu(html, limit=12)), 12)
        self.assertEqual(tabelog._menu_material({"menu_counts": {"food": 40}}, "", html)["menu_status"], "partial")
        self.assertEqual(tabelog._menu_material({"menu_counts": {"food": 21}}, "", html)["menu_status"], "loaded")

    def test_kakao_identical_price_and_name_keep_each_channel(self):
        item = {"name": "삼계탕", "price": 15000}
        panel = {"menu": {key: {"items": [item, item]} for key in ("menus", "yogiyo_menus", "yogiyo_pickup_menus")}}
        outcome = kakao.parse_menus(panel)
        self.assertEqual([x["source"] for x in outcome["menu"]], ["official_menu", "delivery", "pickup"])
        self.assertEqual([x["title"] for x in outcome["menus"]], ["Menu", "Delivery", "Pickup"])

    def test_yelp_singleton_multiple_books_and_duplicate_scripts(self):
        item = {"@type": "MenuItem", "name": "Burger", "offers": {"price": 12, "priceCurrency": "USD"}}
        dinner = {"@type": "Menu", "name": "Dinner", "hasMenuSection": {"name": "Main", "hasMenuItem": item}}
        lunch = {"@type": "Menu", "name": "Lunch", "hasMenuItem": item}
        html = "".join(f'<script type="application/ld+json">{json.dumps(x)}</script>' for x in (dinner, {"@graph": [lunch, dinner]}))
        rows = yelp.parse_menu_html(html)
        self.assertEqual([(x["name"], x["menu"], x["price"]) for x in rows],
                         [("Burger", "Dinner", "$12"), ("Burger", "Lunch", "$12")])
        self.assertEqual(rows[0]["section"], "Main")

    def test_learning_does_not_promote_popular_hints_or_drop_on_partial(self):
        data = {"day": "2026-12-31", "providers": {"naver": "ok"}, "quality": {
            "KR/삼계탕/search": {"menu_titles": 0, "branches": [{"branch": "KR/naver/3", "rank": 1}]}}}
        active = {"KR/naver/3/삼계탕": {"day": "2026-12-30", "title": "삼계탕"}}
        with patch("learn_menu_gaps.priorities", return_value=(Counter(), set(), {})):
            for material in ({"menu": [{"name": "삼계탕"}], "menu_source": "popular_dishes"},
                             {"menu": [{"name": "삼계탕"}], "menu_hints_only": True},
                             {"menu": [{"name": "삼계탕", "source": "delivery"}]},
                             {"menu": [{"name": "삼계탕", "source": "section"}]},
                             {"menu": [{"name": "김치"}], "menu_status": "partial"}):
                result = study(data, active, date(2026, 12, 31), lambda _: [("KR/naver/3", material)])
                self.assertEqual(result["missing"], [])
                self.assertEqual(result["verified"], {})
                self.assertEqual(result["paired"]["KR/삼계탕/search"], [1, 1])
            result = study(data, {}, date(2026, 12, 31), lambda _: [("KR/naver/3",
                {"lunch_menu": [{"name": "Chicken soup", "name_original": "삼계탕"}], "menu_status": "partial"})])
            self.assertEqual(result["verified"], {"KR/naver/3/삼계탕": "삼계탕"})

    def test_taiwan_partial_later_pages_keep_first_page_and_stop(self):
        row = {"id": "first", "name": "牛肉麵", "price": 190}
        with patch.object(ifoodie, "api_get", side_effect=[{"response": [row]}, OSError("read interrupted")]):
            rows = ifoodie.dishes("a" * 24)
        self.assertEqual(rows, [row])
        self.assertTrue(rows.partial)
        with patch.object(ifoodie, "dishes", return_value=rows):
            info = foodie_adapter.IFoodieCatalog()._menu_fields("a" * 24, {}, images=False)
        self.assertEqual(info["menu"][0]["name"], "牛肉麵")
        self.assertEqual(info["menu_status"], "partial")
        self.assertEqual(info["menu_scope"], "recommended_items")
        with patch.object(ifoodie, "api_get", side_effect=[{"response": [row]}, {"response": [row]}]):
            self.assertTrue(ifoodie.dishes("a" * 24).partial)

    def test_explicit_tabelog_menus_read_advertised_drinks(self):
        venue = {"url": "https://tabelog.com/en/tokyo/A1301/A130101/12345678/"}
        page = '<div class="rstdtl-menu-lst__info-inner"><h3 class="rstdtl-menu-lst__menu-title">Tea</h3>JPY 600</div>'
        with patch.object(tabelog, "fetch", return_value=page) as fetch:
            info = tabelog.create_catalog().menus(venue, "en", {"menu_counts": {"drink": 1, "food": 0, "lunch": 0}})
        self.assertEqual(info["drink_menu"][0]["name"], "Tea")
        self.assertEqual(fetch.call_count, 1)
        self.assertIn("dtlmenu/drink/", fetch.call_args.args[0])

    def test_muse_cards_show_standalone_files_photos_and_preview_label(self):
        from argparse import Namespace
        from tabetai.presentation.muse.recommendation import _unified_plan_menu
        from tabetai.domain.values import card_menu_items
        args = Namespace(lang="en", date=None, time=None, budget=None, people=None, market="TW")
        row = {"provider": "inline"}
        image, pdf = "https://example.org/menu.jpg", "https://example.org/menu.pdf"
        page = {"menu_photos": [image], "menu_files": [pdf], "menu_scope": "menu_photos"}
        html = _unified_plan_menu(None, page, args, [], "", row, {})
        self.assertIn(image, html)
        self.assertIn(pdf, html)
        self.assertIn("Menu photo 1", html)
        rows = [{"name": f"Dish {i}"} for i in range(13)]
        page.update(menu=rows, lunch_menu=rows[:2])
        self.assertEqual(len(card_menu_items(page, limit=None)), 13)
        html = _unified_plan_menu(None, page, args, [], "", row, {})
        self.assertIn("Menu preview", html)
        self.assertIn("All retrieved menu items", html)
        self.assertIn("Dish 12", html)

    def test_verified_partner_menu_fills_photo_only_without_erasing_images(self):
        from tabetai.application.integration.combined import completed
        photo = "https://example.org/menu.jpg"
        info = {"menus": [{"photos": [photo]}], "menu_photos": [photo], "menu_scope": "menu_photos"}
        source = {"proven": True, "provider": "catchtable", "menu": [{"name": "Soup"}], "menu_status": "partial"}
        result = completed(info, [source])
        self.assertEqual(result["menu"], source["menu"])
        self.assertEqual(result["menu_photos"], [photo])
        self.assertEqual(result["menu_status"], "partial")
        self.assertEqual(result["menu_provider"], "catchtable")
        self.assertNotIn("menu", completed(info, [dict(source, menu_hints_only=True)]))

    def test_opentable_link_only_is_not_a_complete_menu(self):
        import unittest.mock
        state = {"restaurantProfile": {"menus": {"menuInfo": {"url": "https://example.org/menu.pdf"}}}}
        with unittest.mock.patch.object(opentable, "parse_initial_state", return_value=state):
            page = opentable.parse_menus("")
        self.assertEqual(page["menu_scope"], "menu_link")
        self.assertEqual(page["menu_status"], "partial")
        self.assertEqual(page["official_menu_url"], "https://example.org/menu.pdf")
        self.assertEqual(page["menu"], [])

    def test_full_menu_contract_and_card_notes_keep_source_fields(self):
        from argparse import Namespace
        from tabetai.domain.values import full_menu_items, menu_description
        from tabetai.presentation.muse.recommendation import _unified_plan_menu
        row = {"name": "Original dish", "name_original": "原菜名", "section": "Noodles",
               "price_text": "200", "price_currency_status": "not_stated",
               "notes": ["Spicy", "Vegetarian option only"], "description": "Published description",
               "variations": [{"name": "Large", "price_text": "250"}], "source_url": "https://example.org/menu"}
        info = {"menu": [row], "lunch_menu": [row],
                "drink_menu": [{"name": "Tea", "price_text": "50 TWD", "currency": "TWD"}]}
        items = full_menu_items(info)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["notes"], row["notes"])
        self.assertEqual(items[0]["source_url"], row["source_url"])
        self.assertEqual(items[0]["section"], "Noodles")
        self.assertNotIn("currency", items[0])
        self.assertEqual(items[1]["menu_group"], "drink_menu")
        self.assertIn("Spicy", menu_description(row))
        args = Namespace(lang="en", date=None, time=None, budget=None, people=None, market="TW")
        html = _unified_plan_menu(None, info, args, [], "", {"provider": "inline"}, {})
        self.assertIn("Noodles", html)
        self.assertIn("Vegetarian option only", html)
        self.assertIn("Large 250", html)
        self.assertNotIn("NT$200", html)

    def test_sold_out_and_nonserving_rows_are_not_positive_evidence(self):
        from tabetai.domain.market_food import listing_matcher, menu_evidence
        from tabetai.domain.values import full_menu_items, menu_description
        from tabetai.application.recommendation.branch_menus import titles
        rows = [{"name": "삼계탕", "sold_out": True}, {"name": "삼계탕", "serving": False}]
        info = {"menu": rows}
        self.assertIsNone(menu_evidence(listing_matcher("삼계탕", "KR"), info))
        self.assertEqual(titles(info), [])
        self.assertEqual(len(full_menu_items(info)), 2)
        self.assertIn("Sold out (source)", menu_description(rows[0]))

    def test_source_markers_preserve_negation_and_do_not_infer_safety(self):
        from tabetai.domain.values import menu_record
        row = menu_record({"name": "麻婆豆腐（微辣）", "description": "Vegetarian option only; not vegetarian by default"})
        text = [v["text"] for v in row["source_annotations"]]
        self.assertEqual(text, ["麻婆豆腐（微辣）", "Vegetarian option only", "not vegetarian by default"])
        self.assertNotIn("vegetarian", row)
        ai = menu_record({"name": "Soup", "description": "vegan", "description_source": "ai_mate_desc"})
        self.assertNotIn("source_annotations", ai)

    def test_marketplace_variants_do_not_reuse_an_unstated_amount(self):
        from tabetai.providers.adapters.opentable import _flatten_menu_item
        nested, rows = _flatten_menu_item({"title": "Spicy Curry", "price": "12",
            "notes": ["Vegetarian option only"], "variationGroups": [{"title":"Size","items":[
                {"title":"Large"}, {"title":"Small","price":"9"}]}]},
            book="Dinner", currency="USD", section="Mains", section_note="Ask about nuts")
        self.assertEqual([r["price_text"] for r in rows], ["12 USD", None, "9 USD"])
        self.assertEqual(rows[1]["variant_group"], "Size")
        self.assertEqual(rows[1]["section_note"], "Ask about nuts")
        self.assertEqual(rows[1]["notes"], ["Vegetarian option only"])
        offers = [{"@type":"Offer","name":"Small","price":"4","priceCurrency":"USD"},
                  {"@type":"Offer","name":"Large","price":"7","priceCurrency":"USD"}]
        book = {"@type":"Menu","hasMenuItem":{"@type":"MenuItem","name":"Tea",
                "description":"Contains milk","offers":offers,"suitableForDiet":"https://schema.org/VegetarianDiet"}}
        [item] = yelp.parse_menu_html('<script type="application/ld+json">'+json.dumps(book)+'</script>')
        self.assertEqual([v["price_text"] for v in item["variations"]], ["4 USD","7 USD"])
        self.assertEqual(item["notes"], ["VegetarianDiet"])
        self.assertNotIn("price", item)

    def test_bare_menu_price_does_not_acquire_destination_currency(self):
        from argparse import Namespace
        from tabetai.presentation.muse.recommendation import _price_words
        from tabetai.domain.values import menu_record
        self.assertEqual(_price_words({"price":"200"}, Namespace(market="TW"), source_menu=True), "200")
        self.assertEqual(menu_record({"name":"Soup","price":"200"})["price_currency_status"], "not_stated")
