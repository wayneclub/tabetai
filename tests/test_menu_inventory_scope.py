"""Exact source inventory, freshness, and scoped visual recognition."""

import io
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from PIL import Image

from tabetai.application.menu_muse_cache import MenuAsset, MenuMuseCache, MenuMuseRequest
from tabetai.application.menu_muse_workflow import collect, prepare, finish, _identity
from tabetai.application.menu_muse_scope import source_scope

A="https://menu.example/a.png"
B="https://menu.example/b.png"
C="https://menu.example/c.png"
BRANCH="https://inline.app/shop/one"


def selected(**fields):
    return {"rank":1,"name":"Tea shop","provider":"inline","market":"TW","place":{"id":"same-id"},
            "url":BRANCH,"menu_status":"complete","menu_photos":[A,B],"menu_source_locale":"en",**fields}


class InventoryTest(TestCase):
    def test_complete_image_only_refresh_removes_only_confirmed_source(self):
        row=selected(menu_photos=[A,B,C],menu_asset_sources={C:{"provider":"partner","branch_url":"https://partner.example/shop"}})
        native,links,assets,warnings,complete,attribution=collect(row,lambda _:{"menu_status":"complete","menu_photos":[A]})
        self.assertEqual(native,[])
        self.assertEqual(links,[A,C])
        self.assertEqual(assets,[A])
        self.assertFalse(complete)
        self.assertTrue(warnings)
        self.assertEqual(attribution[C]["freshness"],"unconfirmed")
        self.assertNotIn(B,attribution)
        self.assertEqual(collect(selected(),lambda _:{"menu_status":"complete","menu_photos":[A]})[2:5],([A],[],True))

    def test_partial_and_failure_keep_stale_link_but_not_current_asset(self):
        partial=collect(selected(),lambda _:{"menu_status":"partial","menu_photos":[A]})
        self.assertEqual(partial[1:3],([A,B],[A]))
        self.assertFalse(partial[4])
        self.assertEqual(partial[-1][B]["freshness"],"unconfirmed")
        failure=collect(selected(),lambda _:None)
        self.assertEqual(failure[1:3],([A,B],[]))
        self.assertFalse(failure[4])
        self.assertTrue(failure[3])

    def test_independent_old_partner_asset_and_failed_returned_link_stay_unconfirmed(self):
        row=selected(menu_photos=[A,B,C],menu_asset_sources={C:{"provider":"partner","branch_url":"https://partner.example/shop"}})
        result=collect(row,lambda _:{"menu_status":"partial","menu_photos":[A]})
        self.assertEqual(result[1:3],([A,B,C],[A]))
        self.assertEqual(result[-1][C]["freshness"],"unconfirmed")
        failed=collect(row,lambda _:{"menu_status":"partial","menu_photos":[A,B],"_menu_failed":True})
        self.assertEqual(failed[1:3],([A,B,C],[]))
        self.assertFalse(failed[4])

    def test_official_url_provenance_not_overwritten_by_unmapped_generic_photo(self):
        row=selected(official_url="https://official.example/shop",official_menu_url=A,menu_photos=[A,B])
        attribution=collect(row)[-1]
        self.assertEqual(attribution[A]["provider"],"official")
        self.assertEqual(attribution[A]["branch_url"],"https://official.example/shop")
        self.assertEqual(attribution[B]["provider"],"inline")

    def test_stale_native_refreshed_or_explicitly_unconfirmed(self):
        old=selected(menu_items=[{"name":"Tea","price_text":"100"}],menu_checked_at=100)
        fresh={"menu_status":"complete","menu_items":[{"name":"Tea","price_text":"150"}]}
        detail=Mock(return_value=fresh)
        result=collect(old,detail,now=1001)
        self.assertEqual(result[0],[{"name":"Tea","price_text":"150"}])
        self.assertTrue(result[4])
        detail.assert_called_once()
        detail.reset_mock()
        result=collect(old,detail,now=1000)
        self.assertTrue(result[4])
        detail.assert_not_called()
        for row in (old,selected(menu_items=[{"name":"Tea","price_text":"100"}])):
            fallback=collect(row,lambda _:None,now=1001)
            self.assertEqual(fallback[0],[{**item,"menu_freshness":"unconfirmed"} for item in row["menu_items"]])
            self.assertTrue(any("prices were not refreshed" in warning for warning in fallback[3]))
            self.assertFalse(fallback[4])
            self.assertTrue(fallback[3])
            self.assertEqual(fallback[2],[])

    def test_current_attribution_and_schedule_win(self):
        row=selected(menu_asset_sources={A:{"provider":"inline","branch_url":BRANCH}},
                     menu_asset_schedule={A:[{"type":"weekly","name":"Lunch","start":"11:00","end":"14:00"}]})
        current={"menu_status":"complete","menu_photos":[A],
                 "menu_asset_sources":{A:{"provider":"official","branch_url":"https://official.example/shop"}},
                 "menu_asset_schedule":{A:[{"type":"weekly","name":"Dinner","start":"17:00","end":"22:00"}]},
                 "menu_current_assets":[A],"menu_current_checked_at":"2026-12-31T12:00:00Z"}
        attribution=collect(row,lambda _:current)[-1][A]
        self.assertEqual(attribution["provider"],"official")
        self.assertEqual(attribution["branch_url"],"https://official.example/shop")
        self.assertEqual(attribution["schedule_groups"][0]["name"],"Dinner")
        self.assertEqual(attribution["current_checked_at"],"2026-12-31T12:00:00Z")
        self.assertEqual(source_scope(A,attribution),source_scope(B,{**attribution,"current_checked_at":"later"}))
        self.assertNotEqual(source_scope(A,attribution),source_scope(A,{**attribution,"schedule_groups":[{"name":"Lunch"}]}))

    def test_exact_branch_url_and_market_are_not_place_id_aliases(self):
        row=selected()
        self.assertNotEqual(_identity(row),_identity({**row,"url":"https://inline.app/shop/two"}))
        self.assertNotEqual(_identity(row),_identity({**row,"market":"JP"}))


class VisualSourceScopeTest(TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.summary=self.root/"summary.json"
        self.cache=MenuMuseCache(self.root/"cache",enabled=True)
        out=io.BytesIO();Image.new("RGB",(64,48),"white").save(out,format="PNG")
        self.data=out.getvalue()
        self.calls=[]

    def make_summary(self,**fields):
        self.summary.write_text(json.dumps({"restaurants":[selected(**fields)]}))

    def fetch(self,url,row,conditional):
        self.calls.append((url,conditional.copy()))
        same=conditional=={"etag":'"same"'}
        return {"status":304 if same else 200,"data":None if same else self.data,
                "etag":'"same"',"last_modified":None,"exact_url":True}

    def prepare(self):
        return prepare(self.summary,1,"en",fetch=lambda *_: self.fail("unconditional legacy reader"),
                       fetch_response=self.fetch,cache=self.cache)

    @staticmethod
    def reading(task,asset_ids):
        return {"schema_version":1,"request":task["request"],"status":"complete",
                "inspected_pages":[{"asset_id":asset,"page":1} for asset in asset_ids],"unresolved":[],
                "items":[{"name_original":"Tea","source_locale":"en","name_translation":None,"category_original":None,
                    "price_status":"amount","amount_display":"100","currency_display":None,"price_display":"100",
                    "variant_original":None,"notes_original":[],"dietary":[],"sources":[{"asset_id":asset,"page":1}]}
                    for asset in asset_ids]}

    def test_equal_bytes_distinct_scopes_one_tile_separate_rows_and_revalidation(self):
        attrs={A:{"provider":"inline","branch_url":BRANCH,"channel":"lunch"},
               B:{"provider":"inline","branch_url":BRANCH,"channel":"dinner"}}
        self.make_summary(menu_asset_sources=attrs)
        task=self.prepare()
        self.assertEqual(len(task["assets"]),1)
        self.assertEqual({r["asset_id"] for r in task["assets"][0]["regions"]},{"s1","s2"})
        self.assertNotEqual(*[asset["scope_sha256"] for asset in task["request"]["assets"]])
        merged=self.reading(task,["s1","s2"])
        merged["items"][0]["sources"]+=merged["items"][1]["sources"]
        merged["items"].pop()
        with self.assertRaisesRegex(ValueError,"independent source scopes"):
            finish(task["run"],merged,cache=self.cache)
        done=finish(task["run"],self.reading(task,["s1","s2"]),cache=self.cache)
        self.assertEqual(len(done["result"]["items"]),2)
        self.assertEqual(len(list(self.cache.directory.rglob("page-*.json"))),2)
        self.calls.clear()
        hit=self.prepare()
        self.assertEqual(hit["status"],"cache_hit")
        self.assertEqual(self.calls,[(A,{"etag":'"same"'}),(B,{"etag":'"same"'})])
        self.make_summary(menu_asset_sources={**attrs,B:{**attrs[B],"channel":"pickup"}})
        task=self.prepare()
        self.assertEqual(task["status"],"review_required")
        self.assertEqual([row["asset_id"] for row in task["known_pages"]],["s1"])
        self.assertEqual([r["asset_id"] for r in task["assets"][0]["regions"]],["s2"])
        self.assertEqual(self.calls[-1],(B,{}))

    def test_same_approved_scope_changed_url_reuses_page_but_not_validator(self):
        self.make_summary(menu_photos=[A])
        task=self.prepare()
        finish(task["run"],self.reading(task,["s1"]),cache=self.cache)
        self.calls.clear()
        self.make_summary(menu_photos=[B])
        result=self.prepare()
        self.assertEqual(result["status"],"validated")
        self.assertEqual(self.calls,[(B,{})])
        self.assertNotIn("assets",result)

    def test_cache_page_scope_is_not_url_or_cross_branch_alias(self):
        scope=source_scope(A,{"provider":"inline","branch_url":BRANCH,"channel":"lunch"})
        asset=MenuAsset("s1",A,"a"*64,1,("b"*64,),scope)
        req=MenuMuseRequest(_identity(selected()),"inline","en","v1",(asset,))
        moved=replace(req,assets=(replace(asset,source_url=B),))
        different=replace(req,assets=(replace(asset,scope_sha256="c"*64),))
        self.assertEqual(self.cache._page_request(req,"s1",1)[0],self.cache._page_request(moved,"s1",1)[0])
        self.assertNotEqual(self.cache._page_request(req,"s1",1)[0],self.cache._page_request(different,"s1",1)[0])
