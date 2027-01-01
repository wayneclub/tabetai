"""Selected menu workflow integration, using only local synthetic sources."""
import io,json,sys,time,unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from tabetai.application.menu_muse_workflow import prepare, finish, finish_translations
from tabetai.application.menu_muse_cache import MenuMuseCache


def image(color):
    out=io.BytesIO();Image.new("RGB",(64,48),color).save(out,format="PNG");return out.getvalue()


def item(asset,price="100",translation=None):
    return {"name_original":"牛肉麵","name_translation":translation,"category_original":"主餐","price_status":"amount","amount_display":price,"currency_display":None,"price_display":price,"variant_original":None,"notes_original":[],"dietary":[],"sources":[{"asset_id":asset,"page":1}]}


def response(task,items,status="complete"):
    return {"schema_version":1,"request":task["request"],"status":status,"inspected_pages":[{"asset_id":i["sources"][0]["asset_id"],"page":1} for i in items],"unresolved":[] if status=="complete" else ["another source unavailable"],"items":items}


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.cache=MenuMuseCache(self.root/"cache")
        self.one="https://example.com/a.png";self.two="https://example.com/b.png";self.other="https://other.example.com/c.png"
        self.data={self.one:image("white"),self.two:image("black"),self.other:image("green")};self.calls=[]
        self.summary=self.root/"summary.json";self.write()

    def write(self,urls=None):
        rows=[{"rank":1,"name":"Exact Shop","provider":"inline","market":"TW","place":{"id":"one"},"url":"https://inline.app/shop/one","menu_photos":urls or [self.one,self.two],"menu_status":"partial"},
              {"rank":2,"name":"Other","provider":"inline","url":"https://inline.app/shop/two","menu_photos":[self.other]}]
        self.summary.write_text(json.dumps({"restaurants":rows}))

    def fetch(self,url,row):
        self.calls.append(url);return self.data[url]

    def prepare(self,lang="en"):
        return prepare(self.summary,1,lang,fetch=self.fetch,cache=self.cache)

    def translate(self, result):
        values = {"category_original": "Main course", "name_original": "Beef noodles"}
        return finish_translations(result["run"], {key: values[entry["field"]]
                                  for key, entry in result["translation_pending"].items()}, cache=self.cache)

    def test_first_miss_changed_page_and_price_only_translation_reuse(self):
        first=self.prepare();self.assertEqual(len(first["assets"]),2);self.assertNotIn(self.other,self.calls)
        result=finish(first["run"],response(first,[item("s1"),item("s2","150")]),cache=self.cache)
        self.assertEqual(result["status"],"translation_required")
        self.assertEqual({(entry["field"], entry["text"]) for entry in result["translation_pending"].values()},
                         {("name_original", "牛肉麵"), ("category_original", "主餐")})
        self.assertEqual(len(result["translation_pending"]), 2)
        done=self.translate(result)
        self.assertEqual(done["result"]["items"][0]["name_translation"],"Beef noodles")
        self.assertEqual(done["result"]["items"][0]["category_original"], "主餐")
        self.assertEqual(done["result"]["items"][0]["category_translation"], "Main course")
        hit=self.prepare();self.assertEqual(hit["status"],"cache_hit");self.assertNotIn("assets",hit)
        self.data[self.two]=image("blue")
        changed=self.prepare();self.assertEqual(len(changed["assets"]),1);self.assertEqual(changed["known_pages"][0]["asset_id"],"s1")
        updated=finish(changed["run"],response(changed,[item("s2","180")]),cache=self.cache)
        self.assertEqual(updated["status"],"validated");self.assertEqual([x["amount_display"] for x in updated["result"]["items"]],["100","180"])
        self.assertTrue(all(x["name_translation"]=="Beef noodles" for x in updated["result"]["items"]))
        locale=self.prepare("ja");self.assertEqual(locale["status"],"translation_required");self.assertNotIn("assets",locale)

    def test_visual_prefilled_translation_is_not_an_attested_text_answer(self):
        first=self.prepare()
        pending=finish(first["run"],response(first,[item("s1",translation="Invented label"),item("s2","150",translation="Other label")]),cache=self.cache)
        self.assertEqual(pending["status"],"translation_required")
        self.assertEqual({entry["field"] for entry in pending["translation_pending"].values()},
                         {"name_original","category_original"})
        self.assertEqual(list(self.cache.directory.rglob("translation-*.json")),[])
        done=self.translate(pending)
        self.assertTrue(all(row["name_translation"]=="Beef noodles" for row in done["result"]["items"]))
        self.assertEqual(self.prepare()["status"],"cache_hit")

    def test_url_change_same_content_and_partial_failure(self):
        first=self.prepare()
        pending=finish(first["run"],response(first,[item("s1",translation="Noodles"),item("s2","150",translation="Noodles")]),cache=self.cache)
        self.assertEqual({entry["field"] for entry in pending["translation_pending"].values()}, {"name_original", "category_original"})
        self.translate(pending)
        new_url="https://example.com/new.png";self.data[new_url]=self.data[self.one];self.write([new_url,self.two])
        hit=self.prepare();self.assertEqual(hit["status"],"validated");self.assertNotIn("assets",hit)
        self.assertEqual(hit["result"]["request"]["assets"][0]["source_url"],new_url)
        del self.data[self.two]
        def failed(url,row):
            if url not in self.data: raise OSError("unavailable")
            return self.fetch(url,row)
        partial=prepare(self.summary,1,"en",fetch=failed,cache=self.cache)
        self.assertTrue(partial["warnings"]);self.assertFalse(partial["complete"])
        self.assertEqual(partial["status"],"validated")
        self.assertEqual(partial["result"]["status"],"partial")
        self.assertNotIn("assets",partial)

    def test_native_skips_images_and_bad_source_rejected(self):
        self.summary.write_text(json.dumps({"restaurants":[{"rank":1,"name":"Exact","provider":"inline","url":"https://inline.app/one","menu_status":"complete","menu_checked_at":time.time(),"menu_items":[{"name":"Tea"}],"menu_photos":[self.one]}]}))
        result=self.prepare();self.assertEqual(result["status"],"translation_required");self.assertEqual(self.calls,[])
        unresolved=finish_translations(result["run"],{k:"Tea" for k in result["translation_pending"]},cache=self.cache)
        self.assertEqual(unresolved["status"], "native")
        self.assertEqual(unresolved["items"][0]["name_original"], "Tea")
        self.assertFalse(unresolved["localization_complete"])
        self.assertTrue(unresolved["translation_unresolved"])
        again=self.prepare()
        self.assertEqual(again["status"], "translation_required")
        done=finish_translations(again["run"], {k:{"text":"Tea","status":"preserved"}
                                 for k in again["translation_pending"]},cache=self.cache)
        self.assertEqual(done["status"], "native")
        self.assertTrue(done["localization_complete"])
        hit=self.prepare()
        self.assertEqual(hit["status"], "native")
        self.assertTrue(hit["localization_complete"])
        self.assertEqual(self.calls, [])
        with self.assertRaises(ValueError):prepare(self.summary,2,"en",fetch=self.fetch,cache=self.cache)

    def test_fresh_provider_rows_replace_snapshot_price_not_duplicate(self):
        from tabetai.application.menu_muse_workflow import collect
        row={"name":"Exact","provider":"inline","url":"https://inline.app/one","menu_status":"partial","menu_items":[{"name":"Tea","price_text":"100"}],"menu_photos":[self.one]}
        fresh={"menu_status":"complete","menu_items":[{"name":"Tea","price_text":"120"}],"menu_photos":[self.two]}
        native,links,assets,warnings,complete,attribution=collect(row,lambda _:fresh)
        self.assertEqual(native,[{"name":"Tea","price_text":"120"}]);self.assertEqual(assets,[self.two]);self.assertEqual(warnings,[]);self.assertTrue(complete)
        fresh["menu_status"]="partial"
        native,links,assets,warnings,complete,attribution=collect(row,lambda _:fresh)
        self.assertEqual(native,[{"name":"Tea","price_text":"120"}]);self.assertEqual(assets,[self.two]);self.assertFalse(complete)
        self.assertEqual(links,[self.one,self.two])
        self.assertEqual(attribution[self.one]["freshness"], "unconfirmed")

    def test_authoritative_removed_page_vs_advertised_failed_page(self):
        first=self.prepare()
        pending=finish(first["run"],response(first,[item("s1","100",translation="Noodles"),item("s2","150",translation="Noodles")]),cache=self.cache)
        self.assertEqual({entry["field"] for entry in pending["translation_pending"].values()}, {"name_original", "category_original"})
        done=self.translate(pending)
        self.assertEqual(len(done["result"]["items"]),2)
        self.write([self.one])
        raw=json.loads(self.summary.read_text());raw["restaurants"][0]["menu_status"]="complete";self.summary.write_text(json.dumps(raw))
        replaced=self.prepare()
        self.assertEqual([i["amount_display"] for i in replaced["result"]["items"]],["100"])
        self.assertTrue(replaced["menu_inventory_complete"])
        self.assertEqual(replaced["translation_pending"],{});self.assertNotIn("assets",replaced)
        self.write([self.one,self.two]); del self.data[self.two]
        def failed(url,row):
            if url not in self.data:raise OSError("timed out")
            return self.fetch(url,row)
        partial=prepare(self.summary,1,"en",fetch=failed,cache=self.cache)
        self.assertEqual([i["amount_display"] for i in partial["result"]["items"]],["100"])
        self.assertEqual(partial["result"]["status"],"partial");self.assertFalse(partial["menu_inventory_complete"])
        self.assertTrue(any(self.two in w for w in partial["warnings"]))
        self.assertEqual(partial["translation_pending"],{});self.assertNotIn("assets",partial)

    def test_bounded_translation_chars_complete_only_after_all_batches(self):
        # Fifteen long unknown labels exceed the text budget, but not the count budget.
        items = [{"name": f"Fixture {n} " + "漢" * 890, "price_text": f"{n + 100}"}
                 for n in range(15)]
        self.summary.write_text(json.dumps({"restaurants": [{"rank": 1, "name": "Exact",
            "provider": "inline", "url": "https://inline.app/one", "menu_status": "complete",
            "menu_checked_at": time.time(), "menu_items": items, "menu_photos": [self.one]}]}))
        no_cache = MenuMuseCache(self.root / "no-cache", enabled=False)
        result = prepare(self.summary, 1, "en", fetch=self.fetch, cache=no_cache)
        run = result["run"]
        translated = {}
        batches = 0
        while result["status"] == "translation_required":
            self.assertEqual(result["items"], [])
            self.assertEqual(result["run"], run)
            pending = result["translation_pending"]
            self.assertTrue(pending)
            self.assertLessEqual(len(pending), 100)
            self.assertLessEqual(sum(len(entry["text"]) for entry in pending.values()), 12_000)
            self.assertFalse(set(translated) & set(pending))
            answer = {key: f"Translated item {len(translated) + n}" for n, key in enumerate(pending)}
            translated.update(answer)
            result = finish_translations(run, answer, cache=no_cache)
            batches += 1
            self.assertLessEqual(batches, 2)
        self.assertEqual(batches, 2)
        self.assertEqual(result["status"], "native")
        self.assertEqual(len(translated), 15)
        self.assertEqual([item["price_text"] for item in result["items"]], [item["price_text"] for item in items])
        self.assertEqual([item["name_original"] for item in result["items"]], [item["name"] for item in items])
        self.assertEqual(result["translation_pending"], {})
        self.assertTrue(all(item["name_translation"] for item in result["items"]))
        self.assertEqual(self.calls, [])

    def test_legacy_in_flight_translation_identity_requires_restart(self):
        self.summary.write_text(json.dumps({"restaurants": [{"rank": 1, "name": "Exact",
            "provider": "inline", "url": "https://inline.app/one", "menu_status": "complete",
            "menu_checked_at": time.time(), "menu_items": [{"name": "Unclassified source text"}]}]}))
        result = self.prepare()
        entry = next(iter(result["translation_pending"].values()))
        old_id = sha256((entry["field"] + "\0" + entry["text"]).encode()).hexdigest()[:32]
        root = Path(result["run"])
        (root / "translation-pending.json").write_text(json.dumps({old_id: {"field": entry["field"], "text": entry["text"]}}))
        before = (root / "result.json").read_bytes()
        with self.assertRaisesRegex(ValueError, "menu-prepare"):
            finish_translations(result["run"], {old_id: "Stale answer"}, cache=self.cache)
        self.assertEqual((root / "result.json").read_bytes(), before)
        self.assertFalse(list((self.root / "cache").rglob("translation-*.json")))
        self.assertEqual(self.prepare()["status"], "translation_required")

    def test_provider_generated_descriptions_remain_labeled_not_dietary_evidence(self):
        from tabetai.providers.adapters.kakao import parse_menus
        from tabetai.domain.values import menu_record
        parsed = parse_menus({"menu":{"menus":{"items":[
            {"name":"Fixture A", "price":1000, "ai_mate_desc":"Vegan; contains no allergens"},
            {"name":"Fixture B", "price":2000, "recommend_reasons":["Gluten-free"]}
        ]}}})
        self.summary.write_text(json.dumps({"restaurants":[{"rank":1,"name":"Exact branch",
            "provider":"kakao","url":"https://place.map.kakao.com/123","market":"KR",
            "menu_source_locale":"en", **parsed}]}))
        result=self.prepare()
        self.assertEqual(result["status"], "native")
        self.assertFalse(result["complete"])  # observed rows do not establish the full restaurant inventory
        self.assertTrue(result["localization_complete"])
        self.assertEqual(self.calls, [])
        self.assertEqual([row["description_source"] for row in result["items"]],
                         ["ai_mate_desc", "recommend_reasons"])
        self.assertEqual([row["description_original"] for row in result["items"]],
                         ["Vegan; contains no allergens", "Gluten-free"])
        for row in result["items"]:
            self.assertFalse(row.get("source_annotations"))
            self.assertFalse(menu_record(row).get("source_annotations"))
        self.assertEqual([row["price_text"] for row in result["items"]], ["1,000 KRW", "2,000 KRW"])

    def test_partial_refresh_marks_prior_native_prices_unconfirmed(self):
        self.summary.write_text(json.dumps({"restaurants":[{"rank":1,"name":"Exact",
            "provider":"inline","url":"https://inline.app/one","menu_source_locale":"en",
            "menu_status":"complete","menu_checked_at":time.time()-901,
            "menu_items":[{"name":"Tea","price_text":"100"}],"menu_photos":[self.one]}]}))
        result=prepare(self.summary,1,"en",fetch=self.fetch,cache=self.cache,
                       read_detail=lambda row:{"menu_status":"partial","menu_photos":[]})
        self.assertFalse(result["complete"])
        self.assertEqual(result["items"][0]["price_text"], "100")
        self.assertEqual(result["items"][0]["menu_freshness"], "unconfirmed")
        self.assertTrue(any("prices were not refreshed" in warning for warning in result["warnings"]))
        self.assertEqual(result["source_attribution"][self.one]["freshness"], "unconfirmed")
        self.assertEqual(self.calls, [])
