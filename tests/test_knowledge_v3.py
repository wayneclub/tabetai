"""Public branch, recipe, market coverage and adapter contracts."""
from datetime import date
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]
from daily_learning import panel
from knowledge_scan import platforms, booking_signals, city, scan
from learn_menu_gaps import reread
from tabetai.domain.market_food import BUNDLED
from tabetai.domain.menu_release import apply
from tabetai.domain.result_knowledge import annotate
from tabetai.providers import knowledge_index as index
from tabetai.providers.adapters.official_site import SYSTEMS
from tabetai.providers.profiles import PROFILES


class KnowledgeTest(TestCase):
    def test_all_markets_and_adapters_are_in_scope(self):
        self.assertEqual(set(platforms()), {p.name for p in PROFILES} | set(SYSTEMS))
        for action in ("search", "recommend"):
            self.assertEqual({m for _, (m, a, _) in panel() if a == action}, set(BUNDLED.markets))
        signals = booking_signals(1, lambda *a, **kw: '<a href="https://www.opentable.com/r/test">')
        self.assertGreater(signals["opentable"], 0)

    def test_alias_join_preserves_branch_and_direct_evidence(self):
        rows = [{"id": i, "provider": "naver", "url": "https://place.naver.com/" + i} for i in ("3", "4")]
        apply(rows, "KR", "samgyetang", {"KR/naver/3/삼계탕": {"day": "2026-12-30", "title": "삼계탕"}},
              date(2026, 12, 31))
        self.assertTrue(rows[0]["food_match"]["learned"])
        self.assertNotIn("food_match", rows[1])

    def test_recipe_is_not_restaurant_evidence(self):
        d = {"results": [{"name": "Example"}]}
        annotate(d, SimpleNamespace(market="TW", keyword="牛肉麵"))
        self.assertEqual(d["food_knowledge"]["recipe"]["dietary_status"], "unverified")
        self.assertNotIn("food_match", d["results"][0])

    def test_matching_branch_only_and_no_name_in_request(self):
        opts = SimpleNamespace(market="CA", area="多倫多", name="Demo", explicit_provider=False,
                               vacancy_date=None, vacancy_time=None, people=None)
        url = "https://resy.com/cities/toronto-on/venues/demo"
        row = {"name": "Demo", "branch": "CA/toronto/a", "links": [{"provider": "resy", "url": url}]}
        data = {"schema": 3, "market": "CA", "area": "toronto", "branches": [row]}
        response = MagicMock(status=200)
        response.geturl.return_value = index.BASE + "/v3/index/CA/toronto"
        response.__enter__.return_value = response
        with patch.object(index, "urlopen", return_value=response) as read, patch.dict("os.environ", TABETAI_NO_CACHE="0"):
            response.read.return_value = json.dumps(data).encode()
            index.start(opts)
            self.assertEqual(read.call_args.args[0].full_url, response.geturl.return_value)
            self.assertEqual(index.named(opts)["url"], url)
            data["branches"].append(dict(row, branch="CA/toronto/b"))
            response.read.return_value = json.dumps(data).encode()
            index.start(opts)
            self.assertIsNone(index.named(opts))
            self.assertEqual(index.decode(data, "US", "toronto"), {})
            # A wrong-scope payload may have malformed rows; fall back to live lookup.
            response.read.return_value = json.dumps({"schema": 2, "branches": [None]}).encode()
            index.start(opts)
            self.assertIsNone(index.named(opts))

    def test_area_scan_preserves_unknown_and_real_zero(self):
        from collections import Counter
        with patch("knowledge_scan.urlopen", side_effect=TimeoutError):
            self.assertEqual(city("JP/shinjuku"), ("JP/shinjuku", None))
        with patch("knowledge_scan.shared_pool._PUBLIC", {"JP": ("shinjuku", "ginza")}), \
             patch("knowledge_scan.city", side_effect=lambda scope: (scope, None if scope.endswith("shinjuku") else [])), \
             patch("knowledge_scan.platforms", return_value=["tabelog"]), \
             patch("knowledge_scan.sample", return_value=("tabelog", (1, 0, 0), Counter())), \
             patch("knowledge_scan.booking_signals", return_value=Counter()):
            self.assertEqual(scan()["areas"], {"JP/ginza": [0, 0]})

    def test_scan_dedup_requires_complete_same_day_same_database_provenance(self):
        import knowledge_scan as tool
        from copy import deepcopy
        day, digest = "2027-01-01", "a"*64
        scopes = {f"{m}/{a}":[0,0] for m, keys in tool.shared_pool._PUBLIC.items() for a in keys}
        names = tool.platforms()
        body = {"schema":3,"foodRelease":{"semantic_sha256":digest},"scan":{
            "day":day,"scanContract":1,"semantic_sha256":digest,
            "areas":scopes,"foods":{},"platforms":{n:[0,0,3,0,0] for n in names},
            "menuDetails":{n:{"state":"observedText","items":0,"photos":0,"links":0} for n in names}}}
        self.assertTrue(tool.already_complete(body, day, digest))
        variants = []
        for key in ("scanContract","semantic_sha256"):
            other=deepcopy(body); del other["scan"][key]; variants.append(other)
        other=deepcopy(body); other["scan"]["day"]="2026-12-31"; variants.append(other)
        other=deepcopy(body); other["foodRelease"]["semantic_sha256"]="b"*64; variants.append(other)
        other=deepcopy(body); other["scan"]["semantic_sha256"]="b"*64; variants.append(other)
        for key in ("areas","platforms","menuDetails"):
            other=deepcopy(body); other["scan"][key].pop(next(iter(other["scan"][key]))); variants.append(other)
        for state in ("partial","failed","unknown",["empty"]):
            other=deepcopy(body); other["scan"]["menuDetails"][names[0]]["state"]=state; variants.append(other)
        other=deepcopy(body); other["scan"]["platforms"][names[0]][2]=4; variants.append(other)
        other=deepcopy(body); other["scan"]["scanContract"]=True; variants.append(other)
        for variant in variants:
            self.assertFalse(tool.already_complete(variant,day,digest))

    def test_exact_duplicate_avoids_scan_subprocess_and_upload_unknown_does_not(self):
        import knowledge_scan as tool
        import subprocess
        from datetime import datetime,timezone
        day=datetime.now(timezone.utc).date().isoformat(); digest="a"*64
        names=tool.platforms()
        body={"schema":3,"foodRelease":{"semantic_sha256":digest},"scan":{"day":day,"scanContract":1,
            "semantic_sha256":digest,"areas":{f"{m}/{a}":[0,0] for m,keys in tool.shared_pool._PUBLIC.items() for a in keys},
            "foods":{},"platforms":{n:[0,0,3,0,0] for n in names},
            "menuDetails":{n:{"state":"empty","items":0,"photos":0,"links":0} for n in names}}}
        response=MagicMock(status=200)
        response.geturl.return_value=tool.BASE+"/v3/knowledge"
        response.read.return_value=json.dumps(body).encode()
        response.__enter__.return_value=response
        with patch.object(tool,"bundled_catalog",return_value=SimpleNamespace(semantic_sha256=digest)), \
             patch.object(tool,"urlopen",return_value=response) as fetch, \
             patch.object(subprocess,"run") as runner, patch.object(tool,"call") as upload, patch("builtins.print"):
            tool.run()
            fetch.assert_called_once()
            self.assertEqual(fetch.call_args.args[0].full_url,tool.BASE+"/v3/knowledge")
            runner.assert_not_called(); upload.assert_not_called()
        def fake_scan(args,**kwargs):
            Path(args[-1]).write_text(json.dumps({"platforms":{},"areas":{},"foods":{}}))
        with patch.object(tool,"bundled_catalog",return_value=SimpleNamespace(semantic_sha256=digest)), \
             patch.object(tool,"urlopen",side_effect=TimeoutError), \
             patch.object(subprocess,"run",side_effect=fake_scan) as runner, \
             patch.object(tool,"call",return_value={}) as upload, patch("builtins.print"):
            tool.run()
            runner.assert_called_once()
            upload.assert_called_once_with("/v3/scan",{"platforms":{},"areas":{},"foods":{},
                "scanContract":1,"semantic_sha256":digest})

    @skipUnless(shutil.which("node"), "requires Node for cross-runtime coverage contract")
    def test_runner_scope_round_trips_through_strict_worker_and_dedup(self):
        import knowledge_scan as tool
        from copy import deepcopy
        digest = tool.bundled_catalog().semantic_sha256
        day = "2027-01-01"
        names = tool.platforms()
        scope = {f"{market}/{area}": [0, 0] for market, areas in tool.shared_pool._PUBLIC.items() for area in areas}
        complete = {
            "scanContract": tool.SCAN_CONTRACT, "semantic_sha256": digest,
            "platforms": {name: [0, 0, 3, 0, 0] for name in names}, "areas": scope,
            "foods": {}, "menuDetails": {name: {"state": "empty", "items": 0, "photos": 0, "links": 0}
                                        for name in names},
        }
        partial = deepcopy(complete)
        partial["menuDetails"][names[0]]["state"] = "partial"
        invalid = deepcopy(complete)
        invalid["platforms"]["unknown_provider"] = [0, 0, 0, 0, 0]
        script = """
import {readFileSync} from 'node:fs';
import {recordScan,knowledge} from './infra/learn/knowledge.mjs';
globalThis.fetch=()=>{throw Error('offline coverage contract attempted network')};
const input=JSON.parse(readFileSync(0,'utf8'));
let row=null;
const db={prepare:()=>({bind:(day,summary)=>({run:async()=>{row={day,summary}}}),first:async()=>row})};
const results=[];
for(const body of input.bodies){
  const text=JSON.stringify(body);
  const response=await recordScan(new Request('https://example.invalid/v3/scan',{
    method:'POST',headers:{'Content-Length':String(Buffer.byteLength(text))},body:text}),db,input.day);
  const publicResponse=await knowledge('/v3/knowledge',{DB:db},Date.now());
  results.push({status:response.status,public:await publicResponse.json()});
}
console.log(JSON.stringify(results));
"""
        result = subprocess.run(
            [shutil.which("node"), "--input-type=module", "-e", script], cwd=ROOT,
            input=json.dumps({"day": day, "bodies": [complete, partial, invalid]}),
            text=True, capture_output=True, check=True, timeout=15,
        )
        good, incomplete, denied = json.loads(result.stdout)
        self.assertEqual([good["status"], incomplete["status"], denied["status"]], [200, 200, 400])
        self.assertEqual(good["public"]["scan"], {"day": day, **complete})
        self.assertTrue(tool.already_complete(good["public"], day, digest))
        self.assertFalse(tool.already_complete(incomplete["public"], day, digest))
        self.assertEqual(denied["public"]["scan"], incomplete["public"]["scan"])

    def test_disagreeing_detail_id_is_rejected(self):
        c = MagicMock()
        c.search.return_value = [{"id": "a", "url": "https://example.org/a"}]
        c.restaurant_id.return_value = "a"
        c.detail.return_value = {"id": "b", "name": "Different"}
        self.assertFalse(reread(c, "CA", "a", "Toronto", "poutine"))
        c.menus.assert_not_called()

    def test_menu_scan_compares_source_scope_without_false_completeness(self):
        from knowledge_scan import menu_summary
        cases = [
            ({}, {"menu": [{"name": "Tea"}]}, "observedText", 1),
            ({"menu_counts": {"food": 0, "lunch": 0, "drink": 1}}, {"drink_menu": [{"name": "Tea"}]}, "advertisedComplete", 1),
            ({}, {"menu_status": "partial", "menu": [{"name": "Tea"}]}, "partial", 1),
            ({}, {"menu_photos": ["https://example.org/menu.jpg"]}, "imageOnly", 0),
            ({}, {"menu_url": "https://example.org/menu.pdf", "menu_status": "partial"}, "linkOnly", 0),
            ({}, {"menu": [{"name": "Tea"}], "menu_hints_only": True}, "hintsOnly", 0),
            ({}, {"menu": [{"name": "Tea", "source": "delivery"}]}, "empty", 0),
        ]
        for info, data, state, items in cases:
            rows, details = menu_summary(info, data)
            self.assertEqual((details["state"], len(rows)), (state, items))

    def test_scan_price_category_and_notes_counts_are_source_only(self):
        from knowledge_scan import menu_summary
        data = {"menu":[{"name":"Soup", "price_text":"100", "section":"Mains", "notes":["spicy"]},
                        {"name":"Tea", "sold_out":True, "description":"Source description"}]}
        _, summary = menu_summary({}, data)
        self.assertEqual((summary["items"],summary["source_rows"],summary["priced"],
                          summary["categorized"],summary["noted"],summary["described"]), (1,2,1,1,1,1))
