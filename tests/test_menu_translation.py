"""Fixture-only acceptance for exact menu localization and reusable text keys."""
from dataclasses import replace
import json
from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.menu_muse_cache import MenuAsset, MenuMuseCache, MenuMuseRequest
from tabetai.application.menu_muse_workflow import prepare, finish_translations
from tabetai.domain.values import full_menu_items
from tabetai.localization.menu_translation import exact_food_label


class MenuTranslationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cache = MenuMuseCache(self.root / "cache", enabled=True)
        self.summary = self.root / "summary.json"

    def run_menu(self, items, target="en", *, cache=None, market="JP"):
        row = {"rank": 1, "name": "Fixture Restaurant", "url": "https://menu.example/shop/1",
               "provider": "fixture", "market": market, "menu_status": "complete", "menu_checked_at": time.time(), "menu_items": items,
               "menu_photos": ["https://menu.example/shop/1/a.png"]}
        self.summary.write_text(json.dumps({"restaurants": [row]}, ensure_ascii=False))
        return prepare(self.summary, 1, target, fetch=lambda *_: self.fail("native menu read an image"),
                       cache=cache or self.cache)

    def translate(self, result, *, cache=None):
        return finish_translations(result["run"], {key: "Translated " + entry["text"]
                                   for key, entry in result["translation_pending"].items()}, cache=cache or self.cache)

    def test_whole_labeled_food_not_search_alias_or_inferred_language(self):
        self.assertEqual(exact_food_label("ラーメン", "ja", "en"), "ramen")
        self.assertIsNone(exact_food_label("牛肉麵", "zh-TW", "en"))
        for text, source in [("麻辣火鍋", "zh-TW"), ("牛肉麵 大份", "zh-TW"), ("ラーメン", "und")]:
            self.assertIsNone(exact_food_label(text, source, "en"))
        # No target-label substitution from a different Chinese locale.
        self.assertEqual(exact_food_label("ラーメン", "ja", "zh-CN"), "拉面")
        self.assertEqual(exact_food_label("ラーメン", "ja", "zh-TW"), "拉麵")

    def test_distinct_lexical_identity_blocks_exact_core_label_but_not_official_translation(self):
        for text, locale in (("牛肉麵", "zh-TW"), ("냉면", "ko"), ("燒肉", "zh-TW"),
                             ("サバヒー", "ja"), ("カルビ", "ja")):
            with self.subTest(text=text):
                self.assertIsNone(exact_food_label(text, locale, "en"))
                result = self.run_menu([{"name": text, "source_locale": locale}])
                self.assertEqual(result["status"], "translation_required")
                self.assertEqual(next(iter(result["translation_pending"].values()))["text"], text)
                official = self.run_menu([{"name": "Official label", "name_original": text,
                                           "source_locale": locale, "translation_locale": "en"}])
                self.assertEqual(official["status"], "native")
                self.assertEqual(official["items"][0]["name_translation"], "Official label")
        # Names-only is not approval for automatic menu translation even if
        # the exact source label is present in the lexical registry.
        self.assertIsNone(exact_food_label("粄條", "zh-TW", "en"))

    def test_native_official_translation_precedes_food_and_preserves_original(self):
        item = full_menu_items({"menu": [{"name": "Restaurant's House Ramen", "name_original": "ラーメン",
                                "source_locale": "ja", "translation_locale": "en", "price": 100}]})[0]
        result = self.run_menu([item])
        self.assertEqual(result["status"], "native")
        self.assertEqual(result["items"][0]["name_original"], "ラーメン")
        self.assertEqual(result["items"][0]["name_translation"], "Restaurant's House Ramen")
        result = self.run_menu([item], "zh-TW")
        self.assertEqual(result["items"][0]["name_translation"], "拉麵")
        self.assertEqual(result["items"][0]["price"], 100)

    def test_official_notes_require_field_attestation_and_do_not_trust_echo(self):
        item={"name":"Official name","name_original":"原文料理","source_locale":"ja","translation_locale":"en",
              "translation_fields":["name_translation"],"notes_original":["原文注意","別の注意"],
              "notes_translation":["Native note","別の注意"],"section_note":"税込",
              "section_note_translation":"Native section note"}
        result=self.run_menu([item])
        self.assertEqual(result["status"],"translation_required")
        self.assertEqual({entry["text"] for entry in result["translation_pending"].values()},
                         {"原文注意","別の注意","税込"})
        item["translation_fields"] += ["notes_translation","section_note_translation"]
        result=self.run_menu([item])
        self.assertEqual([entry["text"] for entry in result["translation_pending"].values()],["別の注意"])
        done=self.translate(result)
        row=done["items"][0]
        self.assertEqual(row["name_translation"],"Official name")
        self.assertEqual(row["notes_translation"],["Native note","Translated 別の注意"])
        self.assertEqual(row["section_note_translation"],"Native section note")

    def test_official_locale_without_original_pair_or_valid_field_scope_is_not_trusted(self):
        for item in ({"name":"架空料理","name_translation":"Invented label","translation_locale":"en",
                      "translation_fields":["name_translation"]},
                     {"name":"Invented label","name_original":"架空料理","translation_locale":"en",
                      "translation_fields":"name_translation"}):
            result=self.run_menu([item])
            self.assertEqual(result["status"],"translation_required")
            self.assertEqual([entry["text"] for entry in result["translation_pending"].values()],["架空料理"])

    def test_unknown_source_locale_is_not_market_or_target(self):
        result = self.run_menu([{"name": "ラーメン"}], "ja")
        self.assertEqual(result["status"], "translation_required")
        self.assertEqual(next(iter(result["translation_pending"].values()))["source_locale"], "und")
        result = self.run_menu([{"name": "ラーメン", "source_locale": "ja"}], "ja")
        self.assertEqual(result["status"], "native")
        self.assertEqual(result["items"][0]["name_translation"], "ラーメン")

    def test_price_only_reuses_text_variant_change_translates_only_changed_field(self):
        item = {"name": "特製料理", "source_locale": "ja", "section": "主菜", "variant": "2人分",
                "description": "限定の味", "notes": ["辛口", "牛肉なし"], "price_text": "100"}
        result = self.run_menu([item, dict(item)])
        self.assertEqual(len(result["translation_pending"]), 6)
        done = self.translate(result)
        self.assertEqual(done["status"], "native")
        self.assertEqual(done["items"][0]["notes_translation"], ["Translated 辛口", "Translated 牛肉なし"])
        item["price_text"] = "150"
        result = self.run_menu([item])
        self.assertEqual(result["status"], "native")
        self.assertEqual(result["items"][0]["price_text"], "150")
        item["variant"] = "4人分"
        result = self.run_menu([item])
        self.assertEqual([value["text"] for value in result["translation_pending"].values()], ["4人分"])

    def test_identical_label_lookup_is_once_per_pass_even_with_different_context(self):
        with patch("tabetai.application.menu_muse_workflow.exact_food_label", wraps=exact_food_label) as lookup:
            result = self.run_menu([{"name": "ラーメン", "section": "主菜", "source_locale": "ja"},
                                    {"name": "ラーメン", "section": "昼食", "source_locale": "ja"}])
        self.assertEqual(lookup.call_count, 1)
        self.assertEqual({entry["field"] for entry in result["translation_pending"].values()}, {"category_original"})
        with patch("tabetai.application.menu_muse_workflow.exact_food_label", wraps=exact_food_label) as lookup:
            result = self.run_menu([{"name": "牛肉麵", "section": "主餐", "source_locale": "zh-TW"},
                                    {"name": "牛肉麵", "section": "午間", "source_locale": "zh-TW"}])
        self.assertEqual(lookup.call_count, 1)
        self.assertEqual(len([entry for entry in result["translation_pending"].values()
                              if entry["field"] == "name_original"]), 2)

    def test_same_text_different_sense_and_field_do_not_collide(self):
        one = {"name": "特選", "source_locale": "ja", "section": "肉", "notes": ["特選"]}
        two = {"name": "特選", "source_locale": "ja", "section": "魚"}
        result = self.run_menu([one, two])
        special = [entry for entry in result["translation_pending"].values() if entry["text"] == "特選"]
        self.assertEqual(len(special), 3)
        self.assertEqual({(entry["field"], entry["context"]["section"]) for entry in special},
                         {("name_original", "肉"), ("notes_original", "肉"), ("name_original", "魚")})

    def test_context_provider_locale_and_version_are_exact_cache_keys(self):
        request = MenuMuseRequest("branch", "fixture", "zh-TW", "v1",
                                  (MenuAsset("a", "https://menu.example/a.png", "a"*64, 1),))
        original = {"name_original": "Café"}
        translated = {"name_original": "咖啡"}
        context = {"section": "Drinks"}
        self.cache.put_translation(request, original, "en", "zh-TW", "v2", translated, context=context)
        self.assertEqual(self.cache.get_translation(request, {"name_original": "Cafe\u0301"}, "en", "ZH-tw", "v2", context=context), translated)
        self.assertIsNone(self.cache.get_translation(request, original, "en", "zh-CN", "v2", context=context))
        self.assertIsNone(self.cache.get_translation(request, original, "en", "zh-TW", "v1", context=context))
        self.assertIsNone(self.cache.get_translation(request, original, "en", "zh-TW", "v2", context={"section": "Desserts"}))
        self.assertIsNone(self.cache.get_translation(replace(request, source_provider="other"), original, "en", "zh-TW", "v2", context=context))

    def test_no_cache_batches_are_bounded_and_preserve_resolved_fields(self):
        disabled = MenuMuseCache(self.root / "disabled", enabled=False)
        rows = [{"name": "Fixture item " + str(i), "source_locale": "und"} for i in range(103)]
        result = self.run_menu(rows, cache=disabled)
        self.assertEqual(len(result["translation_pending"]), 100)
        first = self.translate(result, cache=disabled)
        self.assertEqual(len(first["translation_pending"]), 3)
        done = self.translate(first, cache=disabled)
        self.assertEqual(done["status"], "native")
        self.assertEqual(len(done["items"]), 103)
        self.assertFalse(disabled.directory.exists())
        self.assertEqual(len(self.run_menu(rows, cache=disabled)["translation_pending"]), 100)

    def test_declared_official_page_language_reaches_native_food_lookup(self):
        from tabetai.providers.official_menu import parse_items
        page = '<html lang="ja"><div class="menu-item-title">ラーメン</div></html>'
        rows = full_menu_items({"menu": parse_items(page, "titles")})
        self.assertEqual(rows[0]["source_locale"], "ja")
        self.assertEqual(self.run_menu(rows)["items"][0]["name_translation"], "ramen")
        mixed = page.replace("ラーメン", '<span lang="en">Ramen</span>')
        row = parse_items(mixed, "titles")[0]
        self.assertNotIn("source_locale", row)
        self.assertEqual(self.run_menu([row])["status"], "translation_required")
        data = {"@type": "Menu", "hasMenuItem": {"name": "ラーメン", "inLanguage": "ja"}}
        structured = '<script type="application/ld+json">' + json.dumps(data) + '</script>'
        self.assertEqual(parse_items(structured)[0]["source_locale"], "ja")

    def test_nested_native_variant_text_and_price_have_independent_lifetimes(self):
        item = {"name": "ラーメン", "source_locale": "ja", "variations": [
                {"name": "並盛り", "description": "3切", "price_text": "100"}, "追加"]}
        pending = self.run_menu([item]); self.assertEqual(len(pending["translation_pending"]), 3)
        result = self.translate(pending)
        originals = result["items"][0]["variations"]
        self.assertEqual(originals, item["variations"])
        self.assertEqual(result["items"][0]["variations_translation"][0]["name"], "Translated 並盛り")
        item["variations"][0]["price_text"] = "150"
        result = self.run_menu([item])
        self.assertEqual(result["status"], "native")
        self.assertEqual(result["items"][0]["variations"][0]["price_text"], "150")
        item["variations"][0]["description"] = "4切"
        result = self.run_menu([item])
        # A changed description alters the option name's sense context too;
        # price-only changes above reuse both exact localized fields.
        self.assertEqual([entry["text"] for entry in result["translation_pending"].values()], ["並盛り", "4切"])

    def test_shared_section_notes_and_serialized_context_are_bounded(self):
        rows = [{"name": "Name " + str(i), "source_locale": "und", "section": "Mains",
                 "section_note": "Tax included", "description": "Description " + str(i) + "x"*800}
                for i in range(80)]
        first = self.run_menu(rows)
        pending = first["translation_pending"]
        self.assertLessEqual(len(json.dumps(pending, ensure_ascii=False, separators=(",", ":")).encode()), 64_000)
        self.assertLessEqual(sum(len(entry["text"]) for entry in pending.values()), 12_000)
        self.assertEqual(sum(entry["text"]=="Tax included" for entry in pending.values()), 1)

    def test_catchtable_localized_response_fields_preserve_origins_and_fallbacks(self):
        from unittest.mock import patch
        from tabetai.providers.adapters.catchtable import CatchtableCatalog
        payload = {"mainMenuList": [{"foodMenuSeq": 1, "menuName": "House Ramen", "menuNameOrigin": "라멘",
                   "menuDesc": "辛口", "menuDescOrigin": "辛口"}]}
        with patch("tabetai.providers.clients.catchtable.shop_menu", return_value=payload):
            menu = CatchtableCatalog()._menu("fixture", "en")
        row = full_menu_items(menu)[0]
        self.assertEqual(row["translation_locale"], "en-US")
        self.assertEqual(row["translation_fields"], ["name_translation"])
        self.assertNotIn("source_locale", row)
        result = self.run_menu([row])
        self.assertEqual([entry["field"] for entry in result["translation_pending"].values()], ["description_original"])
        done = self.translate(result)
        self.assertEqual(done["items"][0]["name_original"], "라멘")
        self.assertEqual(done["items"][0]["name_translation"], "House Ramen")
