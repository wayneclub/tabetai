import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from tabetai.application.menu_muse_cache import (
    MenuAsset, MenuMuseRequest, MenuMuseCache, validate_muse_menu,
)


def request(*, url="https://menu.example/a", digest="a", pages=2, page_hashes=("b","c")):
    return MenuMuseRequest("JP:restaurant/../unsafe","provider","ja-JP","v1",
                           (MenuAsset("asset",url,digest*64,pages,tuple(h*64 for h in page_hashes)),))


def item(*, page=1, amount="1,900", variant="4種盛り", source="asset"):
    return {"name_original":"串焼き","name_translation":"Skewers","category_original":"主菜",
            "price_status":"amount","amount_display":amount,"currency_display":None,
            "price_display":amount,"variant_original":variant,"notes_original":["辛口"],
            "description_original":"串の盛り合わせ","description_translation":"Assorted skewers",
            "dietary":[{"label_original":"辛口","state":"explicit","evidence_original":"辛口"}],
            "sources":[{"asset_id":source,"page":page}]}


def payload(r, *, single=None, items=None):
    pages=list(range(1,r.assets[0].page_count+1)) if single is None else [single]
    return {"schema_version":1,"request":r.to_dict(),"status":"complete",
            "inspected_pages":[{"asset_id":r.assets[0].asset_id,"page":p} for p in pages],
            "unresolved":[],"items":items if items is not None else [item(page=pages[0],source=r.assets[0].asset_id)]}


class MenuMuseCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now=100
        self.cache=MenuMuseCache(self.temp.name,ttl_seconds=30,clock=lambda:self.now,enabled=True)
        self.request=request()

    def test_cache_identity_expiry_atomic_owner_file(self):
        self.assertIsNone(self.cache.get(self.request))
        original=self.cache.put(self.request,payload(self.request))
        self.assertEqual(self.cache.get(self.request),original)
        self.assertEqual(self.cache.path(self.request).parent.parent,Path(self.temp.name))
        self.assertEqual(self.cache.path(self.request).stat().st_mode&0o777,0o600)
        self.assertIsNone(self.cache.get(replace(self.request,locale="en-US")))
        self.assertIsNone(self.cache.get(replace(self.request,extraction_version="v2")))
        self.now=130
        self.assertIsNone(self.cache.get(self.request))

    def test_dedup_overlap_keeps_variants_and_tile_refs(self):
        first=item()
        first["sources"][0].update(tile_id="tile1",tile_order=1)
        overlap=item()
        overlap["sources"][0].update(tile_id="tile2",tile_order=2)
        second=item(page=2)
        different=item(variant="6種盛り",amount="2,600")
        result=validate_muse_menu(self.request,payload(self.request,items=[first,overlap,second,different]))
        self.assertEqual(len(result.items),3)
        self.assertEqual(len(result.items[0].sources),2)
        self.assertEqual(result.items[0].sources[0].tile_id,"tile1")
        self.assertEqual(result.items[1].sources[0].page,2)
        self.assertEqual(result.items[2].variant_original,"6種盛り")

    def test_refuse_mismatched_hash_unsafe_price_and_diet(self):
        data=payload(self.request)
        data["request"]["assets"][0]["sha256"]="f"*64
        with self.assertRaises(ValueError): self.cache.put(self.request,data)
        for changes in ({"currency_display":"JPY"},{"sources":[{"asset_id":"invented","page":1}]},
                        {"dietary":[{"label_original":"vegan","state":"explicit","evidence_original":None}]}):
            data=payload(self.request)
            data["items"][0].update(changes)
            with self.assertRaises(ValueError): self.cache.put(self.request,data)
        self.assertIsNone(self.cache.get(self.request))

    def test_partial_never_complete_and_coverage_requires_every_page(self):
        result=payload(self.request,single=1)
        with self.assertRaises(ValueError): self.cache.put(self.request,result)
        result.update(status="partial",unresolved=["page 2 unavailable"])
        self.assertFalse(self.cache.put(self.request,result).complete)
        self.assertFalse(self.cache.get(self.request).complete)
        result["items"][0]["price_status"]="uncertain"
        result["items"][0].update(amount_display=None,currency_display=None)
        self.assertFalse(self.cache.put(self.request,result).complete)

    def test_page_reuse_same_source_changed_url_and_changed_one_page(self):
        self.assertIsNone(self.cache.get_page(self.request,"asset",1))
        self.cache.put_page(self.request,"asset",1,payload(self.request,single=1))
        self.cache.put_page(self.request,"asset",2,payload(self.request,single=2))
        moved=request(url="https://menu.example/b")
        self.assertIsNone(self.cache.get(moved))
        found=self.cache.get_page(moved,"asset",1)
        self.assertEqual(found["request"],moved.to_dict())
        changed=request(digest="d",page_hashes=("b","e"))
        self.assertIsNotNone(self.cache.get_page(changed,"asset",1))
        self.assertIsNone(self.cache.get_page(changed,"asset",2))
        self.assertIsNone(self.cache.get_page(replace(moved,source_provider="other"),"asset",1))
        self.assertIsNone(self.cache.get_page(replace(moved,restaurant_id="other"),"asset",1))
        self.now=130
        self.assertIsNone(self.cache.get_page(moved,"asset",1))

    def test_page_without_digest_invalidates_at_asset_change_and_partial_rejected(self):
        r=request(page_hashes=())
        self.cache.put_page(r,"asset",1,payload(r,single=1))
        self.assertIsNone(self.cache.get_page(request(digest="d",page_hashes=()),"asset",1))
        bad=payload(r,single=2)
        bad.update(status="partial",unresolved=["unreadable"])
        with self.assertRaises(ValueError): self.cache.put_page(r,"asset",2,bad)
        self.assertIsNone(self.cache.get_page(r,"asset",2))

    def test_translation_key_independent_of_amount_and_asset_revision(self):
        text={"name_original":"串焼き","notes_original":["辛口"]}
        translated={"name_original":"Skewers","notes_original":["Spicy"]}
        self.assertIsNone(self.cache.get_translation(self.request,text,"ja-JP","en-US","1"))
        self.cache.put_translation(self.request,text,"ja-JP","en-US","1",translated)
        self.assertEqual(self.cache.get_translation(request(digest="d"),text,"ja-JP","en-US","1"),translated)
        self.assertIsNone(self.cache.get_translation(self.request,text,"ja-JP","zh-TW","1"))
        self.assertIsNone(self.cache.get_translation(self.request,text,"ja-JP","en-US","2"))
        with self.assertRaises(ValueError):
            self.cache.put_translation(self.request,{**text,"amount_display":"200"},"ja-JP","en-US","1",translated)

    def test_corrupt_or_symlink_cache_is_miss(self):
        path=self.cache.path(self.request)
        path.parent.mkdir()
        target=Path(self.temp.name)/"outside"
        target.write_text("do not alter")
        path.symlink_to(target)
        self.assertIsNone(self.cache.get(self.request))
        with self.assertRaises(ValueError): self.cache.put(self.request,payload(self.request))
        self.assertEqual(target.read_text(),"do not alter")

    def test_partial_attempt_does_not_downgrade_fresh_complete(self):
        self.cache.put(self.request,payload(self.request))
        partial=payload(self.request,single=1)
        partial.update(status="partial",unresolved=["missing page"])
        self.assertFalse(self.cache.put(self.request,partial).complete)
        self.assertTrue(self.cache.get(self.request).complete)

    def test_range_and_source_order_retained(self):
        data=payload(self.request,items=[item(),item(variant="large",amount="2,900")])
        data["items"][0].update(price_status="range",amount_display=None,price_display="$1,900–$2,600",
                                currency_display="$",price_qualifier_original="from",category_order=1,row_order=1)
        data["items"][1].update(channel_original="Dinner",row_order=2)
        result=self.cache.put(self.request,data)
        self.assertEqual(result.items[0].price_display,"$1,900–$2,600")
        self.assertEqual(result.items[0].row_order,1)
        self.assertEqual(result.items[1].channel_original,"Dinner")

    def test_recognition_page_reuses_target_locale_without_stale_translation(self):
        self.cache.put_page(self.request,"asset",1,payload(self.request,single=1))
        english=replace(self.request,locale="en-US")
        found=self.cache.get_page(english,"asset",1)
        self.assertIsNotNone(found)
        self.assertEqual(found["request"],english.to_dict())
        self.assertEqual(found["items"][0]["name_original"],"串焼き")
        self.assertIsNone(found["items"][0]["name_translation"])
        self.assertIsNone(found["items"][0]["description_translation"])
        self.assertEqual(found["items"][0]["description_original"],"串の盛り合わせ")
