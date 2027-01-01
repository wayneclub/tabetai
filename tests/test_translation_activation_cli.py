"""Actual source-checkout CLI on synthetic, offline translation fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest


ROOT=Path(__file__).resolve().parents[1]


class TranslationActivationCLI(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)
        self.cache=self.root/"cache"
        self.overlay=self.root/"overlay.json"
        self.env={**os.environ,"HOME":str(self.root),"TABETAI_CACHE_DIR":str(self.cache),
                  "TABETAI_TRANSLATION_CACHE":str(self.overlay),"TABETAI_NO_CACHE":"0",
                  "TABETAI_WORKER":"0","PYTHONDONTWRITEBYTECODE":"1"}

    def cli(self,*args,payload=None,no_cache=False,error=False):
        env={**self.env,"TABETAI_NO_CACHE":"1" if no_cache else "0"}
        result=subprocess.run([sys.executable,"-B",str(ROOT/"tools/tabetai_cli.py"),*map(str,args)],
                              input=json.dumps(payload,ensure_ascii=False) if payload is not None else "",
                              text=True,capture_output=True,env=env,timeout=20)
        self.assertEqual(result.returncode,1 if error else 0,result.stderr+result.stdout)
        return json.loads(result.stdout)

    def menu(self,*,price="100",url="https://inline.app/shop/fixture"):
        summary=self.root/"menu-summary.json"
        summary.write_text(json.dumps({"restaurants":[{"rank":1,"name":"Synthetic fixture","provider":"inline","market":"JP",
            "url":url,"menu_status":"complete","menu_checked_at":time.time(),"menu_photos":["https://unused.invalid/menu.png"],
            "menu_items":[{"name":"House Ramen","name_original":"ラーメン","source_locale":"ja","translation_locale":"en",
                           "translation_fields":["name_translation"]},
                          {"name":"架空限定料理","source_locale":"ja","price_text":price}]}]},ensure_ascii=False))
        return summary

    def test_native_localization_actual_commands_scope_locale_ttl_and_no_cache(self):
        def prepare(summary,lang="en",**kwargs):
            return self.cli("menu-prepare","--summary",summary,"--index",1,"--lang",lang,**kwargs)
        first=prepare(self.menu())
        self.assertEqual(first["status"],"translation_required")
        self.assertNotIn("assets",first)
        key, entry=next(iter(first["translation_pending"].items()))
        self.assertEqual(entry["text"],"架空限定料理")
        done=self.cli("menu-save","--run",first["run"],"--translations","--brief",payload={key:"Fixture rendering"})
        self.assertEqual(done["status"],"native")
        self.assertEqual([row["name_translation"] for row in done["items"]],["House Ramen","Fixture rendering"])
        self.assertTrue(done["localization_complete"])
        cache_files=list(self.cache.rglob("translation-*.json"))
        self.assertEqual(len(cache_files),1)
        self.assertEqual(cache_files[0].stat().st_mode & 0o777,0o600)
        hit=prepare(self.menu(price="200"))
        self.assertEqual(hit["status"],"native")
        self.assertEqual(hit["items"][1]["price_text"],"200")
        self.assertEqual(hit["items"][1]["name_translation"],"Fixture rendering")
        snapshot={path:path.read_bytes() for path in cache_files}
        bypass=prepare(self.menu(price="200"),no_cache=True)
        self.assertEqual(bypass["status"],"translation_required")
        self.assertEqual({path:path.read_bytes() for path in cache_files},snapshot)
        other=prepare(self.menu(url="https://inline.app/shop/another-fixture"))
        self.assertEqual(other["status"],"translation_required")
        switched=prepare(self.menu(),"zh-TW")
        self.assertEqual(switched["status"],"translation_required")
        self.assertEqual([entry["text"] for entry in switched["translation_pending"].values()],["架空限定料理"])
        done_tw=self.cli("menu-save","--run",switched["run"],"--translations","--brief",
                         payload={key:"測試料理" for key in switched["translation_pending"]})
        self.assertEqual(done_tw["items"][0]["name_translation"],"拉麵")
        # Expire only the temporary synthetic local English record.
        stale=json.loads(cache_files[0].read_text())
        stale.update(stored_at=time.time()-180,expires_at=time.time()-1)
        cache_files[0].write_text(json.dumps(stale,ensure_ascii=False))
        expired=prepare(self.menu())
        self.assertEqual(expired["status"],"translation_required")

    def test_manual_render_ids_no_cache_and_public_export_excludes_private_overlay(self):
        from tabetai.localization.card_text import ref
        card=self.root/"card.html"
        row={"rank":1,"name":"Example","card_html":str(card),"plan":"Fixture original",
             "rating":4,"reviews":10,"score":80,"url":"https://fixture.invalid/shop","provider":"tabelog"}
        candidate=ref("Fixture original","menu_item",row=row,origin="menu")
        key=candidate.key("en")[:32]
        card.write_text(f'<span data-translation-id="{key}">Fixture original</span>')
        summary=self.root/"recommend-summary.json"
        summary.write_text(json.dumps({"stage":"full","query":{"lang":"en"},"restaurants":[row]}))
        task=self.root/"strings-to-translate.json"
        task.write_text(json.dumps({"lang":"en","strings":[{"id":key,**candidate.payload()}]}))
        answer=self.root/"translations.json"
        answer.write_text('{"unknown":"Wrong"}')
        before=summary.read_bytes(),card.read_bytes()
        self.cli("render-translations","--summary",summary,"--translations",answer,"--lang","en",no_cache=True,error=True)
        self.assertEqual((summary.read_bytes(),card.read_bytes()),before)
        answer.write_text(json.dumps({key:"Fixture original"}))
        echo=self.cli("render-translations","--summary",summary,"--translations",answer,"--lang","en",no_cache=True)
        self.assertEqual(echo["remaining_pending"],["Fixture original"])
        self.assertEqual(echo["translated"],0)
        self.assertFalse(self.overlay.exists())
        answer.write_text(json.dumps({key:"Fixture localized"}))
        done=self.cli("render-translations","--summary",summary,"--translations",answer,"--lang","en",no_cache=True)
        self.assertEqual(done["remaining_pending"],[])
        self.assertEqual(done["cache_written_local_overlay"],0)
        self.assertIn("Fixture localized",card.read_text())
        self.assertFalse(self.overlay.exists())
        self.overlay.write_text('{"en":{"Private fixture source":"Private fixture target"}}')
        self.overlay.chmod(0o600)
        out=self.root/"public-seed.json"
        export=self.cli("export-translations","--out",out)
        self.assertEqual(export["exported_entries"],0)
        self.assertEqual(export["translations"],{})
        self.assertEqual(json.loads(out.read_text()),{})
        self.assertNotIn("Private fixture",json.dumps(export))
        self.assertEqual(out.stat().st_mode & 0o777,0o600)

    def test_partial_manual_translation_continuation_is_cumulative_and_stale_reply_fails(self):
        from tabetai.localization.card_text import ref
        card=self.root/"card.html"
        row={"rank":1,"name":"Example","card_html":str(card),"rating":4,"reviews":10,"score":80,
             "url":"https://fixture.invalid/shop","provider":"tabelog"}
        candidates=(ref("あかつき","menu_item",row=row,item={"description":"Fixture dish"},origin="menu"),
                    ref("あかつき","review_title",row=row,item={"excerpt":"Fixture review"}))
        keys=[candidate.key("en")[:32] for candidate in candidates]
        card.write_text("".join(f'<span data-translation-id="{key}">{candidate.source}</span>'
                                for key,candidate in zip(keys,candidates))+"<p>あかつき unchanged</p>")
        summary=self.root/"recommend-summary.json"
        summary.write_text(json.dumps({"stage":"full","query":{"lang":"en"},"restaurants":[row]}))
        task=self.root/"strings-to-translate.json"
        task.write_text(json.dumps({"lang":"en","strings":[{"id":key,**candidate.payload()}
                                                           for key,candidate in zip(keys,candidates)]}))
        answer=self.root/"translations.json"
        def apply(mapping,**kwargs):
            answer.write_text(json.dumps(mapping))
            return self.cli("render-translations","--summary",summary,"--translations",answer,"--lang","en",no_cache=True,**kwargs)
        first=apply({keys[0]:"Fixture dish"})
        self.assertEqual(first["translated"],1)
        self.assertEqual(first["unapplied_ids"],[keys[1]])
        second=apply({keys[1]:"Fixture review"})
        self.assertEqual(second["translated"],2)
        self.assertEqual(second["unapplied_ids"],[])
        self.assertEqual(second["remaining_pending"],[])
        self.assertIn(">Fixture dish</span>",card.read_text())
        self.assertIn(">Fixture review</span>",card.read_text())
        self.assertIn("<p>あかつき unchanged</p>",card.read_text())
        before=card.read_bytes(),summary.read_bytes()
        again=apply({keys[0]:"Fixture dish"})
        self.assertEqual(again["translated"],2)
        self.assertEqual(again["cards_updated"],0)
        self.assertEqual((card.read_bytes(),summary.read_bytes()),before)
        apply({keys[0]:"Stale conflicting dish"},error=True)
        self.assertEqual((card.read_bytes(),summary.read_bytes()),before)
        self.assertFalse(self.overlay.exists())
        card.write_text(card.read_text().replace(">Fixture dish</span>",">Tampered</span>"))
        tampered=card.read_bytes(),summary.read_bytes()
        apply({},error=True)
        self.assertEqual((card.read_bytes(),summary.read_bytes()),tampered)

    def test_nested_native_qualifiers_are_localized_separately_and_price_changes_reuse(self):
        summary=self.root/"variant-summary.json"
        variants=[{"name":"並盛り","price_text":"100","price_qualifier_original":"税別"},
                  {"name":"大盛り","price_text":"200","price_qualifier":"税別"}]
        row={"rank":1,"name":"Synthetic fixture","provider":"inline","market":"JP",
             "url":"https://inline.app/shop/variants-fixture","menu_status":"complete",
             "menu_checked_at":time.time(),"menu_items":[{"name":"ラーメン","source_locale":"ja","variations":variants}]}
        def prepare():
            row["menu_checked_at"]=time.time()
            summary.write_text(json.dumps({"restaurants":[row]},ensure_ascii=False))
            return self.cli("menu-prepare","--summary",summary,"--index",1,"--lang","en")
        prepared=prepare()
        pending=prepared["translation_pending"]
        from tabetai.application.menu_muse_cache import MenuMuseCache
        from tabetai.application.menu_muse_workflow import _request, TRANSLATION_POLICY
        old_cache=MenuMuseCache(self.cache/"menu-muse",enabled=True)
        request=_request(json.loads((Path(prepared["run"])/"request.json").read_text())["request"])
        key,entry=next((key,entry) for key,entry in pending.items() if entry["field"]=="variant_original")
        self.assertEqual(entry["context"]["option_locale_policy"],"nested-evidence-v2")
        old_context={name:value for name,value in entry["context"].items() if name!="option_locale_policy"}
        old_cache.put_translation(request,{"variant_original":entry["text"]},entry["source_locale"],"en",
                                  TRANSLATION_POLICY,{"variant_original":"Stale parent-locale answer"},context=old_context)
        prepared=prepare()
        self.assertIn(key,prepared["translation_pending"])
        pending=prepared["translation_pending"]
        qualifiers={key:entry for key,entry in pending.items() if entry["field"]=="price_qualifier_original"}
        self.assertEqual(len(qualifiers),2)
        self.assertEqual({entry["text"] for entry in qualifiers.values()},{"税別"})
        self.assertEqual({entry["context"]["option"] for entry in qualifiers.values()},{"並盛り","大盛り"})
        answers={key:{"並盛り":"Regular portion","大盛り":"Large portion","税別":"Tax excluded"}[entry["text"]]
                 for key,entry in pending.items()}
        done=self.cli("menu-save","--run",prepared["run"],"--translations","--brief",payload=answers)
        self.assertTrue(done["localization_complete"])
        self.assertEqual(done["items"][0]["variations"],variants)
        self.assertEqual([item["price_qualifier"] for item in done["items"][0]["variations_translation"]],
                         ["Tax excluded","Tax excluded"])
        variants[0]["price_text"]="150"
        warm=prepare()
        self.assertEqual(warm["status"],"native")
        self.assertTrue(warm["localization_complete"])
        self.assertEqual(warm["items"][0]["variations"],variants)
        variants[0]["price_qualifier_original"]="税込"
        changed=prepare()
        self.assertEqual([entry["text"] for entry in changed["translation_pending"].values()],["税込"])
        self.assertFalse(changed["localization_complete"])

    def test_explicit_nested_option_locale_overrides_parent_and_null_is_unknown(self):
        from tabetai.domain.values import menu_record
        original={"name":"House Ramen","source_locale":"en","variations":[
                  {"name":"並盛り","price_qualifier_original":"税別","source_locale":"ja"},
                  {"name":"特製","source_locale":None},{"name":"Large portion"}]}
        normalized=menu_record(original)
        self.assertEqual(normalized["variations"],original["variations"])
        summary=self.root/"mixed-option-summary.json"
        summary.write_text(json.dumps({"restaurants":[{"rank":1,"name":"Synthetic fixture","provider":"inline",
            "market":"JP","url":"https://inline.app/shop/mixed-option-fixture","menu_status":"complete",
            "menu_checked_at":time.time(),"menu_items":[normalized]}]},ensure_ascii=False))
        pending=self.cli("menu-prepare","--summary",summary,"--index",1,"--lang","en")
        self.assertFalse(pending["localization_complete"])
        entries={entry["text"]:entry["source_locale"] for entry in pending["translation_pending"].values()}
        self.assertEqual(entries,{"並盛り":"ja","税別":"ja","特製":"und"})
        done=self.cli("menu-save","--run",pending["run"],"--translations","--brief",
                      payload={key:{"並盛り":"Regular portion","税別":"Tax excluded","特製":"House special"}[entry["text"]]
                               for key,entry in pending["translation_pending"].items()})
        self.assertTrue(done["localization_complete"])
        self.assertEqual(done["items"][0]["variations"],original["variations"])
        self.assertEqual(done["items"][0]["variations_translation"],[
            {"name":"Regular portion","price_qualifier":"Tax excluded"},{"name":"House special"},{"name":"Large portion"}])
