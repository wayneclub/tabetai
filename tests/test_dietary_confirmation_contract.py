"""Dietary caution survives missing evidence, local memory and host delivery."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Args
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.dietary import apply_memory, request_confirmation_fields
from tabetai.domain.signals.diet import confirmation_fields
from tabetai.localization.i18n import _t
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.recommendation import _render_card

ROOT = Path(__file__).resolve().parents[1]
LANGS = ("zh-TW", "zh-CN", "en", "ja", "ko", "es")


def expected(kind):
    cue = dict(dietary_status="unverified", requires_restaurant_confirmation=True, kind=kind)
    return {"dietary_confirmation": cue, **({"allergy_confirmation": True} if kind == "allergy" else {})}


def opts(**more):
    return Args(**{"allergy": None, "avoid": None, "no_raw": False, "prefer": None,
                   "prefer_vegetarian": False, "lang": "en", "market": "US",
                   "date": None, "time": None, "budget": None, "people": None, **more})


class RequestCueTest(TestCase):
    def test_typed_and_saved_conditions_and_no_false_safe_marker(self):
        for fields, kind in (
            (dict(allergy="peanut"), "allergy"),
            (dict(allergy="花生"), "allergy"),
            (dict(allergy="unknown-fixture-food"), "allergy"),
            (dict(avoid="pork"), "restriction"),
            (dict(no_raw=True), "restriction"),
            (dict(prefer="halal"), "restriction"),
            (dict(prefer="kosher"), "restriction"),
            (dict(prefer="vegan"), "restriction"),
            (dict(saved_needs=[dict(type="allergy", ingredient="private-fixture", person="companion")]), "allergy"),
            (dict(saved_needs=[dict(type="allergy", ingredient="private-fixture", scope="meal")]), "allergy"),
            (dict(saved_needs=[dict(type="religious_ethical", ingredient="no_alcohol")]), "restriction"),
            (dict(saved_needs=[dict(type="no_raw", person="companion")]), "restriction"),
            (dict(saved_needs=[dict(error="unreadable")]), "restriction"),
        ):
            with self.subTest(fields=fields):
                cue = confirmation_fields(opts(**fields))
                self.assertEqual(cue, expected(kind))
                self.assertNotIn("private-fixture", json.dumps(cue))
        for fields in ({}, dict(prefer="quiet,view"), dict(wish="Reviews mention peanut allergy"),
                       dict(saved_needs=[]), dict(saved_needs=[dict(type="allergy", status="removed")])):
            self.assertEqual(confirmation_fields(opts(**fields)), {})
        self.assertEqual(confirmation_fields(opts(avoid="pork"), expected("allergy")["dietary_confirmation"]),
                         expected("allergy"))
        self.assertEqual(confirmation_fields(opts(), {"dietary_status": "safe", "kind": "allergy",
                                                     "requires_restaurant_confirmation": True}), {})

    def test_actual_private_memory_formats_missing_active_expired_and_unreadable(self):
        from tabetai.application.food.memory import Preferences
        with TemporaryDirectory() as tmp:
            memory = Path(tmp) / "synthetic-memory.json"
            args = opts(dietary_memory=memory)
            self.assertEqual(request_confirmation_fields(args), {})
            memory.write_text("[]")
            self.assertEqual(request_confirmation_fields(args), {})
            memory.write_text("broken-json")
            self.assertEqual(request_confirmation_fields(args), expected("restriction"))
            memory.write_text(json.dumps([{"type": "allergy", "ingredient": "peanut",
                                           "person": "companion", "scope": "meal"}]))
            self.assertEqual(request_confirmation_fields(args), expected("allergy"))
            memory.unlink()
            saved = Preferences(memory, now="2020-01-01T00:00:00Z")
            saved.record(dict(type="allergy", ingredient="peanut", person="companion",
                              scope="meal", expires_at="2020-01-02T00:00:00Z"))
            self.assertEqual(request_confirmation_fields(args), {})
            saved.record(dict(type="allergy", ingredient="peanut", person="companion", scope="long_term"))
            self.assertEqual(request_confirmation_fields(args), expected("allergy"))
            # Reorder arrays: schema v2 loads the actual dietary key, not whichever list appears first.
            data = json.loads(memory.read_text())
            memory.write_text(json.dumps({"schema_version": 2, "preferences": data["preferences"], "dietary": data["dietary"]}))
            self.assertEqual(request_confirmation_fields(args), expected("allergy"))
            self.assertFalse(hasattr(args, "saved_needs"))
            direct = opts()
            apply_memory(direct, memory)
            self.assertEqual(confirmation_fields(direct), expected("allergy"))

    def test_visible_noncollapsible_alerts_before_facts_and_comparison_verdict_in_every_locale(self):
        row = dict(provider="opentable", id="fictional", name="Fictional", rank=1, market="US",
                   rating=4.5, reviews=100, url="https://example.invalid/fictional")
        info = dict(menu=[dict(name="Unknown rice")])
        for lang in LANGS:
            for kind, flag, key in (("allergy", {"allergy": "peanut"}, "allergy_confirmation_required"),
                                    ("restriction", {"avoid": "pork"}, "dietary_confirmation_required")):
                with self.subTest(lang=lang, kind=kind), TemporaryDirectory() as folder:
                    requested = opts(lang=lang, **flag)
                    message = _t(requested, key)
                    card = _render_card(1, row, info, None, requested, "")
                    alert = f'<div class="dietary-alert" role="alert">{message}</div>'
                    self.assertIn(alert, card)
                    self.assertIn(".dietary-alert{", card)
                    self.assertLess(card.index(alert), card.index("class=\"menu-box\""))
                    self.assertEqual(card.count(alert), 1)
                    # Re-render the comparison without request flags, the stored cue still works.
                    path, _ = _write_compare({"restaurants": [{**row, **expected(kind)}]}, folder, opts(lang=lang))
                    compare = Path(path).read_text()
                    self.assertIn(alert, compare)
                    self.assertIn(".cmp-h+.dietary-alert{", compare)
                    self.assertLess(compare.index(alert), compare.index('class="cmp-verdict"'))
                    ordinary = _render_card(1, row, info, None, opts(lang=lang), "")
                    self.assertNotIn('role="alert"', ordinary)
                    self.assertNotIn(".dietary-alert{", ordinary)
                    path, _ = _write_compare({"restaurants": [row]}, folder, opts(lang=lang))
                    self.assertNotIn(".dietary-alert{", Path(path).read_text())


# Real installed CLI and native host exchange, mocked only at the discovery
# boundary. No network, booking, account, personal memory or real venue data.
_INSTALLED = r'''
import contextlib,io,json,os,socket,sys
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack,redirect_stdout
from types import SimpleNamespace
from threading import Thread
sys.path.insert(0,str(Path(sys.argv[1])/"lib"))
root=Path(sys.argv[2])
from tabetai import cli,entry
from tabetai.application.host import host_exchange as host
from tabetai.providers.transport.errors import status_error
from tabetai.presentation.muse.compare import _write_compare
from tabetai.domain.signals.diet import confirmation_fields
assert str(Path(cli.__file__).resolve()).startswith(str(Path(sys.argv[1])/"lib"))
def no_network(*a,**kw): raise AssertionError("no network or live providers")
class Catalog:
    def __init__(self,mode):
        self.mode=mode;self.searches=[];self.details=[]
        if mode=="filled":
            self.enrich_shortlist=self.enrich
            self.menus=lambda row,locale,info:dict(menu=info.get("menu",[]))
            self.area_scope=lambda area:"tokyo/A1301"
    def search(self,query):
        self.searches.append(query)
        if self.mode=="blocked":raise status_error("",403,"Synthetic provider blocked")
        if self.mode=="empty":return []
        return [dict(provider="tabelog",id="13001001",market="JP",name="Fictional restaurant",
                     url="https://tabelog.com/tokyo/A1301/A130101/13001001/",
                     rating=3.8,reviews=300,area_genre="Ginza / ラーメン")]
    def enrich(self,row,locale,**kw):
        self.details.append(row["id"])
        return dict(provider="tabelog",id=row["id"],online_booking=False,
                    menu=[dict(name="Unknown rice")])
def run(label,mode="empty",additional=(),assisted=False):
    work=root/label;work.mkdir()
    cat=Catalog(mode)
    argv=["recommend","--area","Tokyo","--market","JP","--provider","tabelog",
          "--genre","ramen","--lang","en","--search-pages","1","--limit","1",
          "--context-mode","off","--out-dir",str(work/"cards"),*additional]
    if assisted:argv+=["--muse-assist",str(work/"host"),"--muse-once","--next-batch","--regional-alternatives",
                       "--photos","0"]
    out=io.StringIO()
    with ExitStack() as stack:
        for target,kw in (
             ("tabetai.commands.recommendation._sources",{"return_value":(cat,None)}),
             ("tabetai.commands.recommendation._google_facts",{"return_value":None}),
             ("tabetai.providers.knowledge_index.start",{}),
             ("tabetai.providers.learned_menu.read",{"return_value":{}}),
             ("socket.socket.connect",{"side_effect":no_network}),
             ("socket.getaddrinfo",{"side_effect":no_network}),
             ("urllib.request.urlopen",{"side_effect":no_network}),
             ("tabetai.providers.transport.images.fetch_image",{"side_effect":no_network}),
        ):stack.enter_context(patch(target,**kw))
        observations=[]
        if assisted and mode=="filled":
            def reply():
                try:
                    decision=host.await_file(work/"host","decision",timeout=10)
                    observations.append(decision)
                    ids=[c["id"] for c in decision["candidates"]][:decision["count"]]
                    seen={c["id"] for c in decision["candidates"] if c.get("reviews_sample")}
                    next_doc=host.finish(work/"host",{"selection":ids,"summaries":{str(i):"Fixture" for i in ids[:decision.get("show",1)] if i in seen},"translations":{}})
                    observations.append(next_doc)
                    while next_doc.get("stage")=="text":
                        next_doc=host.finish(work/"host",{"summaries":{k:"Fixture" for k in next_doc["summaries"]},"translations":{}})
                        observations.append(next_doc)
                except Exception as exc:observations.append({"test_error":str(exc)})
            worker=Thread(target=reply);worker.start()
        stack.enter_context(redirect_stdout(out))
        try: cli.main(argv)
        except SystemExit as e: assert e.code in (1,2),e
        if assisted and mode=="filled":
            worker.join(15);assert not worker.is_alive(),observations
    result=json.loads(out.getvalue())
    if not assisted and not result.get("error"):
        manifest=json.loads(Path(result["summary_json"]).read_text())
        assert result.get("dietary_confirmation")==manifest.get("dietary_confirmation")
    return result,cat,work,observations
def cue(doc,kind):
    assert doc.get("dietary_confirmation")==dict(dietary_status="unverified",
            requires_restaurant_confirmation=True,kind=kind),doc
    assert doc.get("allergy_confirmation")==(True if kind=="allergy" else None),doc
allergy,baseline,_,_=run("empty",additional=["--allergy","peanut"])
cue(allergy,"allergy");assert allergy["restaurants"]==[]
ordinary,plain,_,_=run("ordinary")
assert "dietary_confirmation" not in ordinary
assert len(baseline.searches)==len(plain.searches)==1 and not baseline.details and not plain.details
blocked,cat,work,_=run("blocked","blocked",["--allergy","peanut"],assisted=True)
cue(blocked,"allergy");cue(json.loads((work/"host/error.json").read_text()),"allergy")
assert len(cat.searches)==1 and not cat.details
invalid,cat,work,_=run("validation",additional=["--allergy","peanut","--people","0"])
cue(invalid,"allergy");assert not cat.searches
filled,cat,work,observations=run("filled","filled",["--allergy","peanut"])
cue(filled,"allergy");assert len(filled["restaurants"])==1
row=filled["restaurants"][0];cue(row,"allergy")
assert not row.get("allergy_warnings") and 'role="alert"' in Path(row["card_html"]).read_text()
with patch("tabetai.providers.transport.images.fetch_image",side_effect=no_network):
    path,_=_write_compare(filled,work,SimpleNamespace(lang="en"))
assert 'role="alert"' in Path(path).read_text()
# A host receives cues in decision and final delivery even without detections;
# we answer its ordinary existing protocol via real on-disk exchange.
assisted,cat,work,observations=run("host","filled",["--allergy","peanut"],assisted=True)
assert observations and not any("test_error" in x for x in observations),observations
for doc in observations:cue(doc,"allergy")
cue(assisted,"allergy");cue(assisted["restaurants"][0],"allergy")
cue(json.loads((work/"host/delivery.json").read_text()),"allergy")
# Ordinary exact named food uses native finished delivery even when the
# detached Muse host supplies its usual flexible slate switches. An empty
# menu-proof result must not error or silently fill with the base cuisine.
named,cat,work,_=run("named-empty",additional=["--dish","お雑煮","--allergy","peanut"],assisted=True)
cue(named,"allergy");assert named["restaurants"]==[] and not named.get("error"),named
assert len(cat.searches)==1 and cat.searches[0].keyword=="雑煮" and not cat.details
assert named["named_food_recommendation"]["status"]=="no_verified_menu_matches",named
cue(json.loads((work/"host/delivery.json").read_text()),"allergy")
assert not (work/"host/error.json").exists()
# Pre-source selected-context failure publishes the same cue in error.json.
selected,cat,work,_=run("before-source",additional=["--allergy","peanut","--context-direction",
    "claim:regional:jp:p8-tokyo-ozoni-new-year"],assisted=True)
cue(selected,"allergy");cue(json.loads((work/"host/error.json").read_text()),"allergy");assert not cat.searches
print(json.dumps({"empty_provider_calls":len(baseline.searches),"ordinary_provider_calls":len(plain.searches),
                  "blocked_provider_calls":1,"pre_source_provider_calls":0,"host_stages":[x.get("stage") for x in observations],
                  "visible_cards":len(filled["restaurants"])}))
'''


class InstalledDietaryCueTest(TestCase):
    def test_real_bundle_cli_delivery_and_early_errors(self):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            installed = work / "installed"
            bundle = subprocess.run([sys.executable, str(ROOT / "tools/build_muse_bundle.py"), "--host", "muse", str(installed)],
                                    cwd=work, capture_output=True, text=True, timeout=120)
            self.assertEqual(bundle.returncode, 0, bundle.stderr)
            env = {**os.environ, "TABETAI_NO_CACHE": "1", "TABETAI_STATS": "0", "TABETAI_UPDATE_CHECK": "0",
                   "TABETAI_GOOGLE": "0", "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(work)}
            result = subprocess.run([sys.executable, "-I", "-B", "-c", _INSTALLED, str(installed), str(work)],
                                    cwd=work, env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertEqual(json.loads(result.stdout)["empty_provider_calls"], 1)
