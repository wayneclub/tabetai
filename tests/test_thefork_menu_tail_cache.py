"""A confirmed TheFork menu-photo tail is scoped to a proven overview prefix."""

from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tabetai.providers.adapters import thefork as adapter
from tabetai.providers.clients import thefork as client
from tabetai.providers.transport import disk_cache


FIXTURE=Path(__file__).parent/"fixtures"/"thefork"/"menu.json"
RID="4712"


class TheForkMenuTailTest(unittest.TestCase):
    def setUp(self):
        self.now=1000.0
        folder=self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,TABETAI_CACHE_DIR=folder,TABETAI_NO_CACHE="0"))
        self.enterContext(patch.object(disk_cache,"time",SimpleNamespace(time=lambda:self.now)))
        self.menu=json.loads(FIXTURE.read_text())
        self.overview=client.menu_photo_overview(self.menu["restaurant"]["menu"]["menuPhotos"])
        self.assertEqual(self.overview["total"],6)
        self.assertEqual(len(self.overview["ids"]),1)
        self.calls=[]
        self.reply=self.response()
        self.overview_reply={"data":self.menu}
        self.client=client.TheForkClient(opener=self.open)

    def response(self,rid=RID):
        # Synthetic remaining rows, using the recorded MENU list fields.
        rows=[{"id":f"synthetic-{i}","imageUrl":f"https://cdn.thefork.com/menu/{i}.jpg",
               "alt":None,"__typename":"CustomerPhoto" if i==1 else "RestaurantPhoto"} for i in range(5)]
        return {"data":{"restaurant":{"legacyId":int(rid),"menu":{"menuPhotos":{
            "list":rows,"pagination":{"totalCount":6}}}}}}

    def open(self,referer,url,*,method,headers,body):
        self.assertEqual(method,"POST")
        self.assertEqual(url,client.GRAPHQL_URL)
        operations=json.loads(body)
        self.assertEqual(len(operations),1)
        name=operations[0]["operationName"]
        self.assertIn(name,("SelectedMenuPhotos","RestaurantMenuOverview"))
        self.calls.append(operations[0])
        return 200,json.dumps([self.overview_reply if name=="RestaurantMenuOverview" else self.reply])

    def fetch(self,*,rid=RID,locale="en",overview=None,offset=1):
        return self.client.fetch_menu_photos(rid,locale,offset=offset,overview=self.overview if overview is None else overview)

    def test_exact_tail_is_reused_for_five_minutes(self):
        first=self.fetch()
        self.now+=299
        self.assertEqual(self.fetch(),first)
        self.assertEqual(len(self.calls),1)
        self.now+=1
        self.assertEqual(self.fetch(),first)
        self.assertEqual(len(self.calls),2)

    def test_catalog_uses_overview_scope_and_never_publishes_guest_photos(self):
        bundle=self.client.batch([{"operationName":"RestaurantMenuOverview","query":client.QUERY_MENU,
                                  "variables":{"restaurantId":RID}}])
        self.assertTrue(bundle["_confirmed_menu_overview"])
        self.assertIn("__typename",self.calls[0]["query"].split("menuPhotos: photos",1)[1].split("foodPhotos",1)[0])
        picked=adapter.normalize_detail_bundle(RID,bundle)
        self.assertEqual(picked["_menu_photo_overview"],self.overview)
        catalog=adapter.create_catalog(self.client)
        one=catalog.selected_menu(picked,"en",picked)
        two=catalog.selected_menu(picked,"en",picked)
        self.assertEqual(one,two)
        self.assertEqual(len(self.calls),2)
        self.assertNotIn("https://cdn.thefork.com/menu/1.jpg",one["menu_photos"])
        self.assertEqual(len(one["menu_photos"]),5)
        self.assertEqual(one["menu_photo_offset"],6)
        self.assertTrue(one["menu_assets_partial"])  # advertised PDF inventory remains incomplete

    def test_changed_scope_and_no_cache_require_live_requests(self):
        self.fetch()
        self.fetch(locale="fr")
        changed=deepcopy(self.overview)
        changed["revision"]="f"*64
        self.fetch(overview=changed)
        self.reply=self.response("9999")
        self.fetch(rid="9999")
        self.reply=self.response()
        self.now+=100
        with patch.dict(os.environ,TABETAI_NO_CACHE="1"):
            self.fetch();self.fetch()
        self.assertEqual(len(self.calls),6)
        self.now=1300
        self.fetch()
        self.assertEqual(len(self.calls),7)

    def test_unproven_tail_never_cached(self):
        for i in range(10):
            with self.subTest(case=i):
                scope={**self.overview,"revision":f"{i:064x}"}
                response=self.response()
                page=response["data"]["restaurant"]["menu"]["menuPhotos"]
                if i==0: page["list"]=[]
                if i==1: page["list"].pop()
                if i==2: page["pagination"]["totalCount"]=7
                if i==3: page.pop("pagination")
                if i==4: page["list"][0].pop("id")
                if i==5: page["list"][0]["id"]=page["list"][1]["id"]
                if i==6: page["list"][0]["id"]=self.menu["restaurant"]["menu"]["menuPhotos"]["list"][0]["id"]
                if i==7: response["data"]["restaurant"]["legacyId"]=9999
                if i==8: response["errors"]=[{"message":"partial"}]
                if i==9: page["list"][0]["imageUrl"]="https://["
                self.reply=response
                before=len(self.calls)
                self.fetch(overview=scope)
                self.fetch(overview=scope)
                self.assertEqual(len(self.calls)-before,2)

    def test_unverified_prefix_or_multiple_pages_never_cached(self):
        for scope in ({}, {**self.overview,"total":20}, {**self.overview,"ids":[]}):
            before=len(self.calls)
            self.fetch(overview=scope)
            self.fetch(overview=scope)
            self.assertEqual(len(self.calls)-before,2)

    def test_overview_with_graphql_errors_cannot_seed_scope(self):
        self.overview_reply={"data":self.menu,"errors":[{"message":"partial"}]}
        op={"operationName":"RestaurantMenuOverview","query":client.QUERY_MENU,"variables":{"restaurantId":RID}}
        first=self.client.batch([op])
        self.assertNotIn("_confirmed_menu_overview",first)
        self.assertIsNone(adapter.normalize_detail_bundle(RID,first)["_menu_photo_overview"])
        self.overview_reply={"data":self.menu}
        second=self.client.batch([op])
        self.assertTrue(second["_confirmed_menu_overview"])
        self.assertEqual(self.client.batch([op]),second)
        self.assertEqual(len(self.calls),2)
