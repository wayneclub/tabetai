"""Stable source and sense boundaries without repeating provenance work."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tabetai.application import menu_muse_workflow as flow
from tabetai.application.menu_muse_cache import MenuAsset, MenuMuseCache, MenuMuseRequest


class TranslationContextTest(unittest.TestCase):
    def setUp(self):
        self.asset = MenuAsset("s1", "https://fixture.invalid/a.png", "a"*64, 1, scope_sha256="1"*64)
        self.request = MenuMuseRequest("fixture-shop", "fixture", "en", "v1", (self.asset,))
        self.attribution = {self.asset.source_url: {"provider": "fixture", "branch_url": "https://fixture.invalid/shop",
                                                  "channel": "dine-in", "label": "Dinner",
                                                  "schedule_groups": [{"day": "Mon", "name": "Dinner"}]}}
        self.visual = {"name_original": "試験限定品", "source_locale": "ja",
                       "sources": [{"asset_id": "s1", "page": 1}], "price_display": "100"}
        self.native = {"name_original": "試験限定品", "source_locale": "ja",
                       "source_provider": "fixture", "source_url": "https://fixture.invalid/native-a",
                       "price_display": "100"}

    def slots(self, row, request=None, attribution=None, source="ja"):
        return [(field, index, entry) for _, field, index, entry in flow._translation_slots(
            [deepcopy(row)], request or self.request, source, self.attribution if attribution is None else attribution)]

    def entry(self,row,**kwargs):
        return self.slots(row,**kwargs)[0][2]

    def identity(self,row,**kwargs):
        return flow._text_id(self.entry(row,**kwargs),"en")

    def test_unknown_explicit_locale_never_inherits_whole_menu(self):
        absent={k:v for k,v in self.native.items() if k!="source_locale"}
        self.assertEqual(self.entry(absent,source="ja")["source_locale"],"ja")
        for unknown in (None,"","und"):
            with self.subTest(unknown=unknown):
                self.assertEqual(self.entry({**absent,"source_locale":unknown},source="ja")["source_locale"],"und")
        with TemporaryDirectory() as folder:
            same_target=replace(self.request,locale="ja")
            cache=MenuMuseCache(folder,enabled=False)
            item={**absent,"source_locale":None}
            pending=flow._translate_items([item],same_target,"ja",cache,attribution={})
            self.assertEqual(len(pending),1)
            self.assertEqual(next(iter(pending.values()))["source_locale"],"und")
            self.assertIsNone(item["name_translation"])
            item=deepcopy(absent)
            self.assertFalse(flow._translate_items([item],same_target,"ja",cache,attribution={}))
            self.assertEqual(item["name_translation"],item["name_original"])

    def test_native_exact_source_boundary_without_exposing_raw_url(self):
        source_a=self.native["source_url"]
        source_b="https://fixture.invalid/native-b"
        other={**self.native,"source_url":source_b}
        # Even equal independently verified branch metadata cannot collapse
        # native text from different URLs/books.
        for attribution in ({},{url:{"provider":"fixture","branch_url":"https://fixture.invalid/shop"}
                               for url in (source_a,source_b)}):
            self.assertNotEqual(self.identity(self.native,attribution=attribution),self.identity(other,attribution=attribution))
            self.assertEqual(self.identity(self.native,attribution=attribution),
                             self.identity({**self.native,"price_display":"200"},attribution=attribution))
            context=self.entry(self.native,attribution=attribution)["context"]
            self.assertRegex(context["source_scope"],r"^[0-9a-f]{64}$")
            self.assertNotIn(source_a,str(context))
        # Real L1 identity, not only the run-local id, respects the boundary.
        with TemporaryDirectory() as folder:
            cache=MenuMuseCache(folder)
            entry_a=self.entry(self.native,attribution={})
            entry_b=self.entry(other,attribution={})
            flow._cache_text(cache,self.request,entry_a,"Fixture translation")
            self.assertEqual(flow._cache_text(cache,self.request,entry_a),"Fixture translation")
            self.assertIsNone(flow._cache_text(cache,self.request,entry_b))

    def test_visual_scope_stays_independent_of_current_bytes_and_price(self):
        old=self.identity(self.visual,attribution={})
        changed=replace(self.asset,sha256="b"*64,source_url="https://fixture.invalid/a-new.png")
        current=replace(self.request,assets=(changed,))
        self.assertEqual(old,self.identity({**self.visual,"price_display":"500"},request=current,attribution={}))
        different=replace(current,assets=(replace(changed,scope_sha256="2"*64),))
        self.assertNotEqual(old,self.identity(self.visual,request=different,attribution={}))

    def test_menu_book_group_variant_and_option_description_are_distinct_senses(self):
        row={**self.native,"menu":"Menu","menu_book_order":1,"menu_group":"lunch","channel_original":"dine-in",
             "variant_group":"size","category_original":"分類"}
        for key,value in (("menu_book_order",2),("menu_group","dinner"),("variant_group","side")):
            with self.subTest(key=key):
                self.assertNotEqual(self.identity(row),self.identity({**row,key:value}))
        self.assertEqual(self.entry(row)["context"]["menu_book_order"],"1")
        self.assertEqual(self.entry(row)["context"]["menu_group"],"lunch")
        self.assertEqual(self.entry(row)["context"]["variant_group"],"size")
        # The same printed option name can have different meaning, even
        # inside the same group. Preserve the exact description as sense.
        def option_row(description,price):
            return {**row,"options":[{"name":"試験用選択","group":"同じ分類","description":description,"price_text":price}]}
        def option_identity(item):
            value=next(e for field,_,e in self.slots(item) if field=="name" and e["context"].get("option_collection")=="options")
            return flow._text_id(value,"en"),value
        one,entry=option_identity(option_row("説明一","100"))
        two,changed=option_identity(option_row("説明二","100"))
        again,_=option_identity(option_row("説明一","200"))
        self.assertNotEqual(one,two)
        self.assertEqual(one,again)
        self.assertEqual(entry["context"]["option_description"],"説明一")
        with TemporaryDirectory() as folder:
            cache=MenuMuseCache(folder)
            flow._cache_text(cache,self.request,entry,"Option one")
            self.assertIsNone(flow._cache_text(cache,self.request,changed))

    def test_compute_provenance_once_and_only_for_rows_with_text(self):
        dense={**self.visual,"description_original":"説明","category_original":"分類",
               "notes_original":["注記一","注記二"],"section_note":"分類注記",
               "options":[{"name":"選択","group":"分類"}]}
        empty={"source_locale":"ja","sources":self.visual["sources"],"price_display":"100"}
        with patch.object(flow,"schedule_groups",wraps=flow.schedule_groups) as schedule, \
                patch.object(flow,"_translation_base_context",wraps=flow._translation_base_context) as provenance:
            slots=list(flow._translation_slots([deepcopy(dense),deepcopy(self.visual),empty],
                                                self.request,"ja",self.attribution))
        self.assertEqual(schedule.call_count,2)
        self.assertEqual(provenance.call_count,2)
        self.assertEqual(len(slots),9)
        # A mutation of one yielded context cannot affect a different field.
        first=slots[0][3]
        second=slots[1][3]
        first["context"]["provider"]="unused"
        self.assertEqual(second["context"]["provider"],"fixture")
        self.assertEqual(first["context"]["description"],"説明")
        self.assertEqual(second["context"]["name"],"試験限定品")


if __name__=="__main__":
    unittest.main()
