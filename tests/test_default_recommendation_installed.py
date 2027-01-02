"""Offline installed recommendation acceptance; fictional venues, real pinned food data.

The source catalog, packaged CLI, rank pipeline, renderer and comparison are
real. Provider rows and review populations are explicitly synthetic. No
request, booking or payment can escape this process.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
_CHECK = r'''
import io,json,os,socket,sys
from contextlib import ExitStack,redirect_stdout
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch
installed,output=map(Path,sys.argv[1:3])
sys.path.insert(0,str(installed/"lib"))
from tabetai import cli
from tabetai.application.recommendation.context import prepare_context
from tabetai.knowledge.db_schema import CatalogError
from tabetai.storage.food_repository import FoodRepository
from tabetai.domain.review_comparison import review_analysis
assert str(Path(cli.__file__).resolve()).startswith(str(installed/"lib"))
AS_OF="2027-01-03T00:00:00Z"
DAY=date(2027,1,3)
# Freeze only the real CLI argument-validation clock; still run actual
# destination-local date/time validation, including the future-date gate.
parse_original=cli.parse_args
class FixtureClock(datetime):
    @classmethod
    def now(cls,tz=None):
        moment=datetime(2027,1,3,tzinfo=timezone.utc)
        return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)
def parse_at_fixture_clock(*args,**kwargs):
    with patch("datetime.datetime",FixtureClock):
        return parse_original(*args,**kwargs)
CASES=(
  ("JP","東京","Tokyo","tabelog","ozoni","claim:regional:jp:p8-tokyo-ozoni-new-year",
   ["--occasion-id","occasion:new_year"]),
  ("TW","台南","台南","google_maps","mango","claim:regional:tw:p8-tainan-mango-harvest",
   ["--date","2027-06-15"]),
  ("KR","Seoul","Seoul","naver","사과","claim:regional:kr:p8-apple-chuseok",
   ["--occasion-id","occasion:kr_chuseok"]),
  ("US","Los Angeles","Los Angeles","google_maps","pumpkin pie","claim:regional:us:p8-pumpkin-pie-thanksgiving",
   ["--occasion-id","occasion:us_thanksgiving"]),
)
KINDS={"platform_difference","distribution","aspects","review_frequency","trend_90d"}
class Catalog:
    def __init__(self,market,city,provider,food):
        self.market,self.city,self.provider,self.food=market,city,provider,food
        self.asked,self.details=[],[]
    def search(self,query):
        self.asked.append(query)
        # Five equally eligible fictional places; exact same-branch evidence
        # only for the first, an unverified menu hint for the second.
        return [dict(provider=self.provider,id=f"fixture{i}",market=self.market,city=self.city,
                     name=f"Fictional Venue {i}",url=f"https://example.invalid/fixture{i}",
                     rating=3.8-i*.01,reviews=300,available_times=[],
                     area_genre=f"{self.city} / Fixture category {i}") for i in range(1,6)]
    def enrich(self,row,locale,**kw):
        self.details.append(row["id"])
        detail={"online_booking":False}
        if row["id"] in ("fixture1","fixture2"):
            detail["menu"]=[{"name":self.food,"source":"menu"}]
            if row["id"]=="fixture2":
                detail["menu_hints_only"]=True
        if self.market=="KR" and row["id"]=="fixture3":
            detail["menu"]=[{"name":"apple","source":"menu"}]  # not an approved exact lexical label
        if self.market=="JP" and row["id"]=="fixture1":
            # Entirely synthetic complete native publication history: a
            # frequency shift observation is not a fraud or quality label.
            prior,recent=50,30
            days=([DAY-timedelta(days=8+i%28) for i in range(prior)]
                  +[DAY-timedelta(days=1+i%7) for i in range(recent)])
            detail["review_comparison"]={"frequency":{
                "branch":self.provider+":"+row["id"],"market":self.market,
                "source":self.provider,"origin":"native",
                "start":str(DAY-timedelta(days=35)),"end":str(DAY-timedelta(days=1)),
                "method":"all_published_ratings","date_basis":"published","complete":True,
                "verified_branch":True,"comparable":True,"known_seasonal_or_method_break":False,
                "population_n":len(days),
                "votes":[{"review_id":f"private-fixture-review-{n}","published_at":str(d)}
                         for n,d in enumerate(days)]}}
        return detail
def forbidden(*a,**kw):
    raise AssertionError("network prohibited in installed acceptance")
def run(case,mode,folder):
    market,area,city,provider,food,claim_id,extra=case
    catalog=Catalog(market,city,provider,food)
    context_mode=[] if mode!="off" else ["--context-mode","off","--review-mode","off"]
    # Off accepts the same ordinary search/date, but no advisory-only inputs.
    extra=extra if mode!="off" or extra[0]=="--date" else []
    argv=["recommend","--area",area,"--market",market,"--provider",provider,
          "--people","2","--search-pages","1","--limit","5","--lang","en",
          "--with-compare","--out-dir",str(folder),*extra,*context_mode]
    stdout=io.StringIO()
    def prepare(options,**kw):
        return prepare_context(options,as_of=AS_OF,**kw)
    with ExitStack() as stack:
        for target,kwargs in (
            ("tabetai.cli.parse_args",{"side_effect":parse_at_fixture_clock}),
            ("tabetai.commands.recommendation._sources",{"return_value":(catalog,None)}),
            ("tabetai.commands.recommendation._google_facts",{"return_value":None}),
            ("tabetai.providers.knowledge_index.start",{}),
            ("tabetai.providers.learned_menu.read",{"return_value":{}}),
            ("tabetai.application.recommendation.context.prepare_context",{"side_effect":prepare}),
            ("tabetai.domain.review_comparison.today_at_destination",{"return_value":DAY}),
            ("socket.socket.connect",{"side_effect":forbidden}),
            ("socket.getaddrinfo",{"side_effect":forbidden}),
            ("urllib.request.urlopen",{"side_effect":forbidden}),
        ):
            stack.enter_context(patch(target,**kwargs))
        if mode=="failure":
            stack.enter_context(patch.object(FoodRepository,"context_claims",side_effect=CatalogError("synthetic unavailable projection")))
        stack.enter_context(redirect_stdout(stdout))
        cli.main(argv)
    result=json.loads(stdout.getvalue())
    assert len(result["restaurants"])==5,result
    counts=[len(catalog.asked),len(catalog.details),len(result["restaurants"])]
    # Dated existing inventory discovery fans out to nearby-slot searches.
    # The no-date scenarios are one directory search; default and rollback
    # must execute exactly the same preexisting transport budget.
    expected=[12,5,5] if "--date" in extra else [1,5,5]
    assert counts==expected,(market,mode,counts)
    records=result["restaurants"]
    cards=[Path(row["card_html"]) for row in records]
    assert all(path.exists() for path in cards) and Path(result["compare_html"]).exists()
    assert "private-fixture-review-" not in stdout.getvalue()
    return result,counts
report=[]
for case in CASES:
    market,area,city,provider,food,claim_id,extra=case
    default,counts=run(case,"default",output/(market+"-default"))
    off,other_counts=run(case,"off",output/(market+"-off"))
    ctx=default["context_recommendation"]
    analysis=default["review_recommendation"]
    assert ctx["mode"]=="apply" and ctx["origin"]=="ordinary",ctx
    assert ctx["rank_mode"]=="ordinary" and ctx["points_changed_candidates"]==0,ctx
    assert ctx["reviewed_signals"]==0,ctx  # current public channel has no reviewed rank claims
    assert any(x["claim_id"]==claim_id and x["evidence_tier"]=="provisional"
               for x in ctx.get("provisional_directions",[])),(market,ctx)
    matches=[row for row in default["restaurants"] if row.get("provisional_context")]
    assert {row["name"] for row in matches}=={"Fictional Venue 1"},(market,matches)
    assert "Provisional" in Path(matches[0]["card_html"]).read_text(),market
    assert analysis["rank_mode"]=="neutral" and set(analysis["enabled"])==KINDS,analysis
    assert analysis["points_changed_candidates"]==0
    assert off["context_recommendation"]["status"]=="off"
    assert off["review_recommendation"]["mode"]=="off"
    assert not any("provisional_context" in row for row in off["restaurants"])
    assert counts==other_counts,(market,counts,other_counts)
    assert [(x["name"],x["score"]) for x in default["restaurants"]]==[(x["name"],x["score"]) for x in off["restaurants"]],market
    if market=="JP":
        assert analysis["coverage"]["review_frequency"]["observed"]==1,analysis
        failed,failed_counts=run(case,"failure",output/"JP-failure")
        fc=failed["context_recommendation"]
        assert "context_catalog_unavailable" in fc["unknowns"] and fc["points_changed_candidates"]==0,fc
        assert [(x["name"],x["score"]) for x in failed["restaurants"]]==[(x["name"],x["score"]) for x in off["restaurants"]]
        assert failed_counts==counts
    report.append({"market":market,"claim":claim_id,"context_mode":ctx["mode"],"context_status":ctx["status"],
                   "review_rank_mode":analysis["rank_mode"],"review_coverage":analysis["coverage"],
                   "provisional_matches":len(matches),"ordinary_off_provider_calls":other_counts,
                   "default_provider_calls":counts,"cards":5})
print(json.dumps(report,ensure_ascii=False))
'''


def run_installed_matrix(installed, output):
    env = {**os.environ, "TABETAI_NO_CACHE": "1", "TABETAI_STATS": "0", "TABETAI_UPDATE_CHECK": "0",
           "TABETAI_GOOGLE": "0", "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(output)}
    result = subprocess.run([sys.executable, "-I", "-B", "-c", _CHECK, str(Path(installed).resolve()),
                             str(Path(output).resolve())], cwd=output, env=env,
                            capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise AssertionError(result.stderr + result.stdout)
    return json.loads(result.stdout)


class InstalledDefaultsTest(TestCase):
    def test_four_market_default_and_rollback_with_real_bundle(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            installed = root / "installed"
            built = subprocess.run([sys.executable, str(ROOT/"tools/build_muse_bundle.py"),
                                    "--host", "muse", str(installed)], cwd=root,
                                   capture_output=True, text=True, timeout=120)
            self.assertEqual(built.returncode, 0, built.stderr)
            cases = run_installed_matrix(installed, root)
            self.assertEqual({case["market"] for case in cases}, {"JP","TW","KR","US"})
            self.assertTrue(all(case["provisional_matches"]==1 for case in cases))


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--installed":
        raise SystemExit("Usage: test_default_recommendation_installed.py --installed <Muse bundle>")
    with TemporaryDirectory() as output:
        print(json.dumps(run_installed_matrix(sys.argv[2], output), indent=2))
