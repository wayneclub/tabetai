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
