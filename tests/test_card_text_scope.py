"""Independent regression for actual context-sensitive private card translation."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.host.card_assist import apply_text, public_text_request, text_request, visible_items
from tabetai.localization import translate as tr
from tabetai.localization.card_text import card_scope, ref
from tabetai.presentation.muse.common import venue_title
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.presentation.muse.updates import edit_translation_ids
from types import SimpleNamespace


class ScopedCardText(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"overlay-v2.json"
        env=patch.dict(os.environ,{"TABETAI_TRANSLATION_CACHE":str(self.path),"TABETAI_NO_CACHE":"0"})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(tr.reload_local)
        tr.reload_local()
        self.a={"name":"あかつき","provider":"tabelog","url":"https://fixture.invalid/a"}
        self.b={**self.a,"url":"https://fixture.invalid/b"}
        self.item={"name":"あかつき","description":"Fixture preparation A","source_locale":"ja","source_url":"https://fixture.invalid/a/menu"}
        self.review={"title":"あかつき","excerpt":"Fixture guest comment.","rating":4}
        self.info={"menu":[self.item],"reviews_recent":[self.review]}

    def test_actual_host_role_scope_no_cache_and_renderer(self):
        refs=visible_items([(self.a,self.info,None),(self.b,self.info,None)],scoped=True)
        pending,stats=tr.collect_pending(refs,"en")
        literal=[entry for entry in pending if entry["source"]=="あかつき"]
        self.assertEqual(len(literal),6)
        self.assertEqual(len({entry["id"] for entry in literal}),6)
        request=text_request([(self.a,self.info,None),(self.b,self.info,None)],pending,"en")
        self.assertNotIn("translation_refs",public_text_request(request))
        self.assertNotIn("fixture.invalid",json.dumps(public_text_request(request),ensure_ascii=False))
        self.assertIn("translation_context",public_text_request(request))
        values={}
        expected={}
        for key,(context,source) in request["translations"].items():
            entry=request["translation_refs"][key]
            if source=="あかつき":
                label=f'Fixture {context} {entry["branch_scope"][-6:]}'
                values[key]=label
                expected[(entry["branch_scope"],context)]=label
            else:
                values[key]=source
        from tabetai.application.host.card_assist import request_ref
        current={("en",request_ref(request,key)):value for key,value in values.items()}
        with patch.dict(os.environ,{"TABETAI_NO_CACHE":"1"}), patch.object(tr,"_private_overlay",side_effect=AssertionError("private read")):
            apply_text(request,{"summaries":{key:"Fixture summary" for key in request["summaries"]},"translations":values})
            with tr.preserve_labels((),current):
                args=SimpleNamespace(lang="en",date=None,time=None,people=2,area="Tokyo",genre=None,budget=None)
                for row in (self.a,self.b):
                    branch=ref("あかつき","venue_name",row=row).branch
                    card=_render_card(1,row,self.info,None,args,"",None,[])
                    for context in ("venue_name","menu_item","review_title"):
                        self.assertIn(expected[(branch,context)],card)
                    other=next(key for key in expected if key[0]!=branch)
                    self.assertNotIn(expected[other],card)
            self.assertFalse(self.path.exists())
        self.assertIsNone(tr.lookup("あかつき","en",reference=ref("あかつき","venue_name",row=self.a)))

    def test_role_branch_item_sense_locale_ttl_and_unknown_scope(self):
        source=ref("あかつき","menu_item",row=self.a,info=self.info,item=self.item,origin="menu")
        with patch.object(tr.time,"time",return_value=100000):
            self.assertEqual(tr.save_translations({source:"Fixture dish A"}, "en"),1)
            tr.reload_local()
            self.assertEqual(tr.lookup(source.source,"en",reference=source),"Fixture dish A")
            for different in (ref(source.source,"venue_name",row=self.a),
                              ref(source.source,"review_title",row=self.a,item=self.review),
                              ref(source.source,"menu_item",row=self.b,info=self.info,item=self.item,origin="menu"),
                              ref(source.source,"menu_item",row=self.a,info=self.info,item={**self.item,"description":"Fixture B"},origin="menu"),
                              ref(source.source,"menu_item",row=self.a,info=self.info,item={**self.item,"source_locale":None},origin="menu")):
                self.assertIsNone(tr.lookup(different.source,"en",reference=different))
            price_only=ref(source.source,"menu_item",row=self.a,info=self.info,item={**self.item,"price_jpy":999},origin="menu")
            self.assertEqual(price_only,source)
            self.assertEqual(tr.lookup(source.source,"en",reference=price_only),"Fixture dish A")
            self.assertIsNone(tr.lookup(source.source,"ko",reference=source))
            self.assertEqual(tr.save_translations({ref(source.source,"menu_item"):"Unknown scope"},"en"),0)
            restricted=ref(source.source,"menu_item",row=self.a,info={**self.info,"no_store":True},item=self.item,origin="menu")
            self.assertFalse(restricted.cacheable)
            self.assertIsNone(tr.lookup(restricted.source,"en",reference=restricted))
            self.assertEqual(tr.save_translations({restricted:"No-store answer"},"en"),0)
        with patch.object(tr.time,"time",return_value=100000+tr.CACHE_TTL):
            self.assertIsNone(tr.lookup(source.source,"en",reference=source))
            tr.reload_local()
            self.assertIsNone(tr.lookup(source.source,"en",reference=source))

    def test_reviewed_seed_cannot_rename_a_shop_and_legacy_overlay_is_ignored(self):
        self.assertEqual(tr.lookup("炙り","en","menu_item"),"seared")
        with card_scope(self.a):
            self.assertEqual(venue_title(SimpleNamespace(lang="en"),"炙り"),("炙り",None))
            self.assertIsNone(tr.lookup("炙り","en","review_title"))
        legacy=Path(self.tmp.name)/"tabetai-translations.json"
        legacy.write_text(json.dumps({"en":{"あかつき":"Old ambiguous response"}}))
        legacy.chmod(0o600)
        before=legacy.read_bytes()
        with patch.dict(os.environ,{"TABETAI_TRANSLATION_CACHE":str(legacy)}):
            tr.reload_local()
            candidate=ref("あかつき","venue_name",row=self.a)
            self.assertIsNone(tr.lookup("あかつき","en",reference=candidate))
            self.assertEqual(tr.save_translations({candidate:"Do not overwrite old evidence"},"en"),0)
        self.assertEqual(legacy.read_bytes(),before)

    def test_manual_exact_markup_never_substitutes_shared_literals_or_other_text(self):
        menu=ref("あかつき","menu_item",row=self.a,item=self.item,origin="menu").key("en")[:32]
        review=ref("あかつき","review_title",row=self.a,item=self.review).key("en")[:32]
        markup=f'<h2>あかつき</h2><span data-translation-id="{menu}">あかつき</span><span data-translation-id="{review}">あかつき</span><p>あかつき unrelated</p>'
        rendered,matched,applied,unfinished=edit_translation_ids(markup,{menu:"Dish",review:"Title"})
        self.assertEqual(unfinished,set())
        self.assertEqual(applied,{menu,review})
        self.assertEqual(matched,{menu,review})
        self.assertIn(">Dish</span>",rendered)
        self.assertIn(">Title</span>",rendered)
        self.assertIn("<h2>あかつき</h2>",rendered)
        self.assertIn("<p>あかつき unrelated</p>",rendered)

    def test_no_store_same_literal_keeps_exact_run_context_without_overlay(self):
        items=[{**self.item,"description":"Fixture dish "+letter} for letter in ("A","B")]
        info={"menu":items,"no_store":True}
        refs=[ref("あかつき","menu_item",row=self.a,info=info,item=item,origin="menu") for item in items]
        self.assertEqual(len(set(refs)),2)
        self.assertTrue(all(candidate.renderable and not candidate.cacheable and candidate.scope.startswith("u:") for candidate in refs))
        from tabetai.localization.card_text import from_entry
        self.assertEqual([from_entry(candidate.payload()) for candidate in refs],refs)
        with patch.object(tr,"_private_overlay",side_effect=AssertionError("No-store cache read")):
            pending,_=tr.collect_pending(refs,"en")
            self.assertEqual(len(pending),2)
            values={candidate:"Fixture dish "+letter for candidate,letter in zip(refs,("A","B"))}
            self.assertEqual(tr.save_translations(values,"en"),0)
            with tr.preserve_labels((),{("en",candidate):answer for candidate,answer in values.items()}):
                args=SimpleNamespace(lang="en",date=None,time=None,people=2,area="Tokyo",genre=None,budget=None)
                card=_render_card(1,self.a,info,None,args,"",None,[])
                for candidate,answer in values.items():
                    self.assertEqual(tr.lookup(candidate.source,"en",reference=candidate),answer)
                    self.assertIn(f'data-translation-id="{candidate.key("en")[:32]}">{answer}</span>',card)
            self.assertFalse(self.path.exists())
        invalid=ref("あかつき","menu_item",row=self.a,info={"menu_scope":{"unsupported":"context"}},item=self.item,origin="menu")
        self.assertFalse(invalid.renderable)
        with tr.preserve_labels((),{("en",invalid):"Unsafe unknown scope answer"}):
            self.assertIsNone(tr.lookup(invalid.source,"en",reference=invalid))
