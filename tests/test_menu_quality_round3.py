"""Actual menu CLI regression: printed bounds and incomplete visual/PDF coverage."""
from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from PIL import Image, ImageDraw

from tabetai.application.menu_muse_cache import MenuMuseCache
from tabetai.application.menu_muse_workflow import _request
from tabetai.cli import main


PDF="https://fixture.invalid/menu.pdf"
PNG="https://fixture.invalid/menu.png"
BRANCH="https://inline.app/shop/fictional"
XML=(b'<html><body><page width="1000" height="1000"><block>'
     b'<line xMin="100" yMin="200" xMax="400" yMax="230"><word>Soup from $8</word></line>'
     b'</block></page></body></html>')


def raster(size=(90,60)):
    image=Image.new("RGB",size,"white")
    ImageDraw.Draw(image).rectangle((0,0,size[0]//2,size[1]//2),fill="red")
    result=io.BytesIO();image.save(result,format="PNG")
    return result.getvalue()


def item(asset="s1",**fields):
    return {"name_original":"Soup","name_translation":None,"category_original":None,
            "price_status":"amount","amount_display":"8","price_display":"$8","currency_display":"$",
            "variant_original":None,"notes_original":[],"dietary":[],"source_locale":"en",
            "sources":[{"asset_id":asset,"page":1}],**fields}


def reading(task,rows,*,status="complete",pages=None):
    return {"schema_version":1,"request":task["request"],"status":status,
            "inspected_pages":pages if pages is not None else [{"asset_id":"s1","page":1}],
            "unresolved":["some visual regions unavailable"] if status=="partial" else [],"items":rows}


class MenuQualityRound3Test(TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.summary=self.root/"summary.json"
        self.data={PDF:b"%PDF-synthetic",PNG:raster()}
        env=patch.dict("os.environ",{"TABETAI_CACHE_DIR":str(self.root/"cache"),"TABETAI_NO_CACHE":"0"})
        env.start();self.addCleanup(env.stop)
        self.cache=MenuMuseCache(self.root/"cache"/"menu-muse")

    def cli(self,args,payload=None,*,error=False):
        out=io.StringIO()
        stdin=io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode())) if payload is not None else io.StringIO("")
        with patch("sys.stdin",stdin), redirect_stdout(out):
            if error:
                with self.assertRaises(SystemExit) as caught:main(args)
                self.assertEqual(caught.exception.code,1)
            else:main(args)
        return json.loads(out.getvalue())

    def prepare(self,urls,*,native=None):
        row={"rank":1,"name":"Fixture","market":"TW","provider":"inline","url":BRANCH,
             "place":{"id":"fictional"},"menu_status":"partial","menu_source_locale":"en",
             "menu_photos":urls,"menu_items":native or []}
        self.summary.write_text(json.dumps({"restaurants":[row]}))
        detail={"id":"fictional","provider":"inline","menu_status":"partial","menu_photos":urls,
                "menu":native or [],"menu_source_locale":"en"}
        def fetch(url,**kwargs):
            return {"status":200,"data":self.data[url],"exact_url":True}
        with patch("tabetai.cli._selected_menu_detail",return_value=detail),             patch("tabetai.providers.transport.plain.fetch_menu_asset_response",side_effect=fetch),             patch("tabetai.providers.transport.plain.fetch_menu_asset",side_effect=AssertionError("unexpected legacy byte fetch")):
            return self.cli(["menu-prepare","--summary",str(self.summary),"--index","1","--lang","en"])

    def save(self,task,rows,*,status="complete",pages=None,error=False):
        response=self.cli(["menu-save","--run",task["run"],"--brief"],reading(task,rows,status=status,pages=pages),error=error)
        return response

    def test_pdf_without_renderer_returns_only_verified_native_or_links(self):
        def which(tool):return "/fixture/"+tool if tool in ("pdftotext","pdfinfo") else None
        def command(args):return XML if args[0]=="pdftotext" else b"Pages: 1\n"
        for native in (None,[{"name":"Water","source_locale":"en","price_text":"$2"}]):
            with self.subTest(native=native), patch("tabetai.application.menu_muse_assets.shutil.which",side_effect=which),                 patch("tabetai.application.menu_muse_assets._command",side_effect=command):
                result=self.prepare([PDF],native=native)
                self.assertEqual(result["status"],"native_partial" if native else "link_only")
                self.assertFalse(result["complete"])
                self.assertEqual(result["source_links"],[PDF])
                self.assertEqual(result["unprepared_pages"],[{"asset_id":"s1","page":1}])
                self.assertEqual(result["native_document_status"],"review_unavailable")
                self.assertIn("pdf_visual_render_unavailable",result["source_limitations"][0]["reasons"])
                self.assertEqual([row["name_original"] for row in result["items"]],["Water"] if native else [])
                self.assertNotIn("assets",result)
                self.assertNotIn("native_document_rows",result)

    def test_physical_pdf_page_count_overrides_incomplete_text_hints(self):
        def command(args):
            if args[0]=="pdftotext":return XML
            if args[0]=="pdfinfo":return b"Pages: 2\n"
            page=int(args[args.index("-f")+1])
            Image.new("RGB",(200,300),"white" if page==1 else "red").save(Path(args[-1]).with_suffix(".png"))
            return b""
        with patch("tabetai.application.menu_muse_assets.shutil.which",return_value="/fixture/poppler"),             patch("tabetai.application.menu_muse_assets._command",side_effect=command):
            result=self.prepare([PDF])
        self.assertEqual(result["status"],"review_required")
        self.assertEqual(result["request"]["assets"][0]["page_count"],2)
        self.assertEqual({a["regions"][0]["page"] for a in result["assets"]},{1,2})
        self.assertEqual(result["native_document_rows"],[])
        self.assertIn("native_pdf_page_count_mismatch",result["source_limitations"][0]["reasons"])

    def test_pdf_review_hint_keeps_original_bound_not_exact(self):
        def command(args):
            if args[0]=="pdftotext":return XML
            if args[0]=="pdfinfo":return b"Pages: 1\n"
            Image.new("RGB",(200,300),"white").save(Path(args[-1]).with_suffix(".png"))
            return b""
        with patch("tabetai.application.menu_muse_assets.shutil.which",return_value="/fixture/poppler"),             patch("tabetai.application.menu_muse_assets._command",side_effect=command):
            result=self.prepare([PDF])
        hint=result["native_document_rows"][0]
        self.assertEqual(result["native_document_status"],"review_hints_only")
        self.assertEqual(hint["name_original"],"Soup")
        self.assertEqual(hint["raw_text"],"Soup from $8")
        self.assertEqual(hint["price_status"],"starting_price")
        self.assertIsNone(hint["amount_display"])
        self.assertEqual(hint["bound_amount_display"],"8")
        self.assertEqual(hint["price_display"],"from $8")
        self.assertEqual(hint["price_qualifier_original"],"from")
        self.assertEqual(result["native_items"],[])

    def test_partial_tile_never_claims_complete_and_requires_actual_tile(self):
        self.data[PNG]=raster((2400,1800))
        with patch("tabetai.application.menu_muse_assets.MAX_VISUAL_ASSETS",1):
            task=self.prepare([PNG])
        self.assertEqual(task["unprepared_pages"],[{"asset_id":"s1","page":1}])
        self.assertNotIn("page_sha256",task["request"]["assets"][0])
        self.assertEqual(len(task["assets"]),1)
        valid=item(price_status="starting_price",amount_display=None,price_display="From $8",
                   price_qualifier_original="From")
        self.assertIn("unprepared source pages",self.save(task,[valid],error=True)["error"])
        self.assertIn("tile reference",self.save(task,[valid],status="partial",error=True)["error"])
        ref={**valid["sources"][0],"tile_id":task["assets"][0]["id"],"tile_order":1}
        invalid={**valid,"sources":[{**ref,"tile_order":2}]}
        self.assertIn("tile reference",self.save(task,[invalid],status="partial",error=True)["error"])
        result=self.save(task,[{**valid,"sources":[ref]}],status="partial")
        self.assertFalse(result["complete"])
        self.assertFalse(result["menu_inventory_complete"])
        self.assertEqual(result["unprepared_pages"],task["unprepared_pages"])
        self.assertEqual(result["result"]["items"][0]["price_display"],"From $8")
        self.assertIsNone(result["result"]["items"][0]["amount_display"])
        self.assertEqual(result["result"]["items"][0]["sources"],[ref])
        self.assertFalse(self.cache.get(_request(task["request"])).complete)
        self.assertIsNone(self.cache.get_page(_request(task["request"]),"s1",1))
        with patch("tabetai.application.menu_muse_assets.MAX_VISUAL_ASSETS",1):
            again=self.prepare([PNG])
        self.assertEqual(again["status"],"review_required")
        self.assertEqual(again["known_pages"],[])

    def test_old_recognition_bound_cache_invalidated_and_new_exact_text_reused(self):
        task=self.prepare([PNG])
        new=_request(task["request"]);old=replace(new,extraction_version="muse-menu-v1")
        old_row=item(price_display="From $8",price_qualifier_original="From")
        old_payload=reading({"request":old.to_dict()},[old_row])
        self.cache._write_entry(self.cache.path(old),old_payload)
        path,internal=self.cache._page_request(old,"s1",1)
        self.cache._write_entry(path,self.cache._rewrite_page(old_payload,internal,"content-page",1))
        # Old syntactically valid exact-price reading cannot be reused even if
        # the raw price is just "$8" (contract version itself invalidates it).
        self.cache.put(old,reading({"request":old.to_dict()},[item()]))
        again=self.prepare([PNG])
        self.assertEqual(again["request"]["extraction_version"],"muse-menu-v2")
        self.assertEqual(again["status"],"review_required")
        self.assertFalse(again["known_pages"])
        self.assertIn("exact amount",self.save(again,[old_row],error=True)["error"])
        self.assertIn("exact amount",self.save(again,[item(price_display="From $8",currency_display=None)],error=True)["error"])
        bounds=[item(price_status="starting_price",amount_display=None,price_display="From $8",price_qualifier_original="From"),
                item(price_status="up_to_price",amount_display=None,price_display="Up to $12",price_qualifier_original="Up to")]
        result=self.save(again,bounds)
        self.assertTrue(result["complete"])
        self.assertEqual([r["price_status"] for r in result["result"]["items"]],["starting_price","up_to_price"])
        hit=self.prepare([PNG])
        self.assertEqual(hit["status"],"cache_hit")
        self.assertEqual([r["price_display"] for r in hit["result"]["items"]],["From $8","Up to $12"])
        self.assertTrue(all(r["amount_display"] is None for r in hit["result"]["items"]))

    def test_available_image_and_unrenderable_pdf_retain_separate_partial_coverage(self):
        def which(tool):return "/fixture/"+tool if tool in ("pdftotext","pdfinfo") else None
        def command(args):return XML if args[0]=="pdftotext" else b"Pages: 1\n"
        with patch("tabetai.application.menu_muse_assets.shutil.which",side_effect=which),             patch("tabetai.application.menu_muse_assets._command",side_effect=command):
            task=self.prepare([PDF,PNG])
            self.assertEqual(task["status"],"review_required")
            self.assertEqual(task["unprepared_pages"],[{"asset_id":"s1","page":1}])
            self.assertEqual(task["assets"][0]["regions"][0]["asset_id"],"s2")
            result=self.save(task,[item("s2")],status="partial",pages=[{"asset_id":"s2","page":1}])
            self.assertFalse(result["complete"])
            self.assertEqual([row["name_original"] for row in result["result"]["items"]],["Soup"])
            self.assertEqual(result["result"]["items"][0]["sources"],[{"asset_id":"s2","page":1}])
            self.assertEqual(result["unprepared_pages"],task["unprepared_pages"])

    def test_known_image_plus_no_visual_pdf_returns_known_subset_not_empty_host_task(self):
        task=self.prepare([PNG])
        result=self.save(task,[item()])
        self.assertTrue(result["complete"])
        def which(tool):return "/fixture/"+tool if tool in ("pdftotext","pdfinfo") else None
        def command(args):return XML if args[0]=="pdftotext" else b"Pages: 1\n"
        with patch("tabetai.application.menu_muse_assets.shutil.which",side_effect=which),             patch("tabetai.application.menu_muse_assets._command",side_effect=command):
            result=self.prepare([PNG,PDF])
        self.assertEqual(result["status"],"validated")
        self.assertFalse(result["complete"])
        self.assertEqual(result["unprepared_pages"],[{"asset_id":"s2","page":1}])
        self.assertNotIn("assets",result)
        self.assertEqual(result["result"]["items"][0]["price_display"],"$8")

    def test_whole_hit_avoids_redundant_page_reads_and_preserves_exact_result(self):
        task=self.prepare([PNG])
        result=self.save(task,[item()])
        with patch.object(MenuMuseCache,"get_page",side_effect=AssertionError("redundant page lookup")):
            hit=self.prepare([PNG])
        self.assertEqual(hit["status"],"cache_hit")
        self.assertEqual(hit["result"],result["result"])

    def test_exact_price_with_nonprice_minimum_quantity_not_rejected(self):
        task=self.prepare([PNG])
        exact=item(price_display="minimum 2 orders, $8",price_qualifier_original="minimum 2 orders")
        result=self.save(task,[exact])
        self.assertTrue(result["complete"])
        self.assertEqual(result["result"]["items"][0]["amount_display"],"8")
