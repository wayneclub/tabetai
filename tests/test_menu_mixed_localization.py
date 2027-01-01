"""Native and visual menu evidence stay distinct but share localization work."""

import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from tabetai.application.menu_muse_cache import MenuAsset, MenuMuseCache, MenuMuseRequest
from tabetai.application.menu_muse_workflow import _task, finish, finish_translations, prepare


URL = "https://example.com/menu.png"
SHOP = "https://inline.app/exact-shop"


def picture():
    out=io.BytesIO()
    Image.new("RGB",(64,48),"white").save(out,format="PNG")
    return out.getvalue()


def reading(task):
    asset=task["request"]["assets"][0]["asset_id"]
    return {"schema_version":1,"request":task["request"],"status":"complete",
            "inspected_pages":[{"asset_id":asset,"page":1}],"unresolved":[],"items":[{
                "name_original":"當日限定冰紅茶","name_translation":None,"source_locale":"zh-TW",
                "category_original":None,"price_status":"amount","amount_display":"85",
                "currency_display":None,"price_display":"85","variant_original":None,
                "notes_original":[],"dietary":[],"sources":[{"asset_id":asset,"page":1}]}]}


class MixedLocalizationTests(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory())
        self.root=Path(folder)
        self.summary=self.root/"summary.json"
        self.cache=MenuMuseCache(self.root/"cache")
        self.data=picture()
        self.calls=[]
        self.native=[{"name":"店家原文鮮奶茶","source_locale":"zh-TW","price_text":"NT$65",
                      "channel":"店內特價","options":[{"name":"大杯限定","price_text":"NT$20"}]}]
        self.write(self.native)

    def write(self,items):
        self.summary.write_text(json.dumps({"restaurants":[{"rank":1,"name":"Exact Tea Shop",
            "provider":"inline","url":SHOP,"market":"TW","place":{"id":"one"},
            "menu_source_locale":"zh-TW","menu_status":"partial","menu_items":items,
            "menu_photos":[URL]}]}))

    def fetch(self,url,row):
        self.calls.append(url)
        return self.data

    def prepare(self,lang="en",cache=None,fetch=None):
        return prepare(self.summary,1,lang,cache=cache or self.cache,fetch=fetch or self.fetch)

    def translated(self,result,cache=None):
        return finish_translations(result["run"],{key:"Localized "+entry["text"]
            for key,entry in result["translation_pending"].items()},cache=cache or self.cache)

    def test_mixed_provider_and_visual_rows_localize_and_reuse_independently(self):
        task=self.prepare()
        self.assertEqual(task["status"],"review_required")
        self.assertEqual(len(task["assets"]),1)
        pending=finish(task["run"],reading(task),cache=self.cache)
        self.assertEqual(pending["status"],"translation_required")
        self.assertEqual({entry["text"] for entry in pending["translation_pending"].values()},
                         {"當日限定冰紅茶","店家原文鮮奶茶","店內特價","大杯限定"})
        self.assertEqual(pending["native_items"],[])
        self.assertFalse(pending["localization_complete"])
        result=self.translated(pending)
        self.assertTrue(result["localization_complete"])
        native,visual=result["native_items"][0],result["result"]["items"][0]
        self.assertEqual(native["name_original"],"店家原文鮮奶茶")
        self.assertEqual(native["name_translation"],"Localized 店家原文鮮奶茶")
        self.assertEqual(native["channel_translation"],"Localized 店內特價")
        self.assertEqual(native["options_translation"][0]["name"],"Localized 大杯限定")
        self.assertEqual(native["options"][0]["price_text"],"NT$20")
        self.assertEqual(native["price_text"],"NT$65")
        self.assertEqual(visual["price_display"],"85")
        self.assertFalse(result["menu_inventory_complete"])
        self.assertEqual(visual["name_translation"],"Localized 當日限定冰紅茶")
        self.assertEqual(len(result["result"]["items"]),1)
        self.native[0]["price_text"]="NT$75"
        self.write(self.native)
        hit=self.prepare()
        self.assertIn(hit["status"],{"cache_hit","validated"})
        self.assertEqual(hit["translation_pending"],{})
        self.assertNotIn("assets",hit)
        self.assertEqual(hit["native_items"][0]["price_text"],"NT$75")
        self.assertEqual(hit["result"]["items"][0]["price_display"],"85")
        other=self.prepare("ja")
        self.assertEqual(other["status"],"translation_required")
        self.assertNotIn("assets",other)
        self.assertIn("店家原文鮮奶茶",{entry["text"] for entry in other["translation_pending"].values()})
        self.assertIn("當日限定冰紅茶",{entry["text"] for entry in other["translation_pending"].values()})

    def test_mixed_translation_batches_share_one_budget_without_disk_cache(self):
        rows=[{"name":f"店家原文菜單項目{n}","price_text":f"NT${n+1}"} for n in range(105)]
        self.write(rows)
        disabled=MenuMuseCache(self.root/"disabled",enabled=False)
        task=self.prepare(cache=disabled)
        result=finish(task["run"],reading(task),cache=disabled)
        seen=set()
        batches=0
        while result["status"]=="translation_required":
            ids=set(result["translation_pending"])
            self.assertTrue(ids)
            self.assertLessEqual(len(ids),100)
            self.assertFalse(ids & seen)
            seen.update(ids)
            result=self.translated(result,cache=disabled)
            batches+=1
            self.assertLessEqual(batches,2)
        self.assertEqual(batches,2)
        self.assertEqual(len(seen),106)
        self.assertEqual(len(result["native_items"]),105)
        self.assertEqual([item["price_text"] for item in result["native_items"]],[row["price_text"] for row in rows])
        self.assertEqual(result["result"]["items"][0]["price_display"],"85")
        self.assertTrue(result["localization_complete"])
        self.assertTrue(all(item["name_translation"] for item in result["native_items"]))

    def test_asset_failure_preserves_localized_partial_native_menu(self):
        def fail(url,row):
            raise OSError("source down")
        result=self.prepare(fetch=fail)
        self.assertEqual(result["status"],"translation_required")
        self.assertFalse(result["complete"])
        self.assertEqual(result["source_links"],[URL])
        self.assertTrue(any(URL in warning for warning in result["warnings"]))
        result=self.translated(result)
        self.assertEqual(result["status"],"native_partial")
        self.assertTrue(result["localization_complete"])
        self.assertFalse(result["complete"])
        self.assertEqual(result["items"][0]["price_text"],"NT$65")
        self.assertEqual(result["items"][0]["name_translation"],"Localized 店家原文鮮奶茶")

    def test_unprepared_asset_also_preserves_native_translation(self):
        self.data=b"\x89PNG\r\n\x1a\ninvalid"
        result=self.prepare()
        self.assertEqual(result["status"],"translation_required")
        self.assertFalse(result["complete"])
        result=self.translated(result)
        self.assertEqual(result["status"],"native_partial")
        self.assertEqual(result["items"][0]["name_translation"],"Localized 店家原文鮮奶茶")

    def test_omitted_or_known_tile_regions_do_not_trigger_new_visual_read(self):
        req=MenuMuseRequest("shop","inline","en","contract",(
            MenuAsset("s1",URL,"a"*64,1),MenuAsset("s2","https://example.com/new.png","b"*64,1)))
        state={"request":req.to_dict(),"restaurant":"Exact","known_pages":[{"asset_id":"s1","page":1,"items":[]}],
               "native_items":[],"links":[],"warnings":["source page bound reached"],"delivered_tiles":[]}
        known={"source_sha256":"a"*64,"page":1,"region":{}}
        omitted={"source_sha256":"c"*64,"page":1,"region":{}}
        missing={"source_sha256":"b"*64,"page":1,"region":{}}
        asset=lambda sha,evidence:{"content_sha256":sha*64,"path":"/unused/asset.png","evidence":evidence}
        batch={"assets":[asset("d",[known,omitted]),asset("e",[known,omitted,missing])],"batch_offset":0}
        task=_task(self.root,state,batch,cache=self.cache)
        self.assertEqual(len(task["assets"]),1)
        self.assertEqual(task["assets"][0]["regions"],[{"asset_id":"s2","page":1,"region":{}}])
        self.assertEqual(state["delivered_tiles"],["e"*64])
        self.assertFalse(task["menu_inventory_complete"])
