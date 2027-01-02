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
import argparse,io,json,os,socket,sys
from contextlib import ExitStack,redirect_stdout
from datetime import date,datetime,timezone
from pathlib import Path
from types import SimpleNamespace
from threading import Lock
from unittest.mock import patch
installed,output=map(Path,sys.argv[1:3])
sys.path.insert(0,str(installed/"lib"))
from tabetai import cli,entry
from tabetai.application.food import context_guidance
from tabetai.application.recommendation.context import prepare_context
from tabetai.knowledge.db_schema import CatalogError
from tabetai.storage.food_repository import FoodRepository
from tabetai.providers.adapters import tabelog,opentable,google_maps,naver
assert str(Path(cli.__file__).resolve()).startswith(str(installed/"lib"))
AS_OF="2027-01-03T00:00:00Z"
DAY=date(2027,1,3)
parse_original=cli.parse_args
class FixtureClock(datetime):
    @classmethod
    def now(cls,tz=None):
        moment=datetime(2027,1,3,tzinfo=timezone.utc)
        return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)
def parse_at_fixture_clock(*args,**kwargs):
    with patch("datetime.datetime",FixtureClock):
        return parse_original(*args,**kwargs)
# Each case uses fictional provider-shaped responses. Dates/occasions are
# explicit user themes, not assertions about actual holiday calendars.
# Naver strict target rows have no structured native locality. Ordinary directory profiles
# have native address evidence; this never promotes strict targets. Maps text is not owner menu evidence.
CASES=(
  ("JP","Tokyo","tabelog","雑煮","claim:regional:jp:p8-tokyo-ozoni-new-year",
   ["--occasion-id","occasion:new_year"],"2027-01-05",True),
  ("KR","Seoul","naver","사과","claim:regional:kr:p8-apple-chuseok",
   ["--occasion-id","occasion:kr_chuseok"],"2027-09-10",False),
  ("TW","台南","google_maps","芒果","claim:regional:tw:p8-tainan-mango-harvest",
   ["--date","2027-06-15"],"2027-06-15",False),
  ("TW","台北","google_maps","草莓","claim:regional:tw:p8-taipei-strawberry-harvest",
   ["--date","2027-01-15"],"2027-01-15",False),
  ("US","Los Angeles","opentable","Pumpkin pie","claim:regional:us:p8-pumpkin-pie-thanksgiving",
   ["--occasion-id","occasion:us_thanksgiving"],"2027-11-10",True),
)
def forbidden(*a,**kw):
    raise AssertionError("network prohibited in installed acceptance")
def profile_html(payload):
    return '<script id="primary-window-vars">'+json.dumps({
        "windowVariables":{"__INITIAL_STATE__":{"restaurantProfile":payload}}})+"</script>"
class Catalog:
    def __init__(self,case,zero=False):
        self.zero=zero
        self.market,self.area,self.provider,self.food,*_=case
        self.asked,self.details=[],[]
        self.raw={}
        self.raw_listings={}
        if self.provider != "google_maps":
            self.restaurant_id={"JP":tabelog.rst_id,"US":opentable.restaurant_id,"KR":naver.restaurant_id}[self.market]
            self.context_directory_page=self._ordinary_page
            self.context_lead_detail=lambda row,locale:self._enrich(row,locale,ordinary=True)
        self.transport_lock=Lock()
    def _jp_raw(self,i,target):
        n=13001000+i+(100 if target else 0)
        label=f"Fictional {'Target' if target else 'Generic'} {i}"
        url=f"https://tabelog.com/en/tokyo/A1301/A130101/{n}/"
        cuisine="Japanese" if target else "Sushi"
        text=(f'<div class="list-rst js-bookmark js-rst-cassette-wrap" data-detail-url="{url}">'
              f'<a class="cpy-rst-name">{label}</a><span class="list-rst__rating-val">3.8</span>'
              f'<em class="cpy-review-count">300</em><div class="cpy-area-genre">Ginza / {cuisine}</div></div>')
        row=tabelog.parse_list(text)[0]
        row["provider"]="tabelog"
        self.raw_listings[row["id"]]=text
        self.raw[row["id"]]=(i,target,label)
        return row
    def _us_raw(self,i,target):
        rid=880000+i+(100 if target else 0)
        label=f"Fictional {'Target' if target else 'Generic'} {i}"
        raw={"restaurantId":rid,"name":label,
             "address":{"line1":"Fixture street","city":"Los Angeles","state":"CA","country":"US"},
             "coordinates":{"latitude":34.054+i*0.0001,"longitude":-118.245},
             "primaryCuisine":{"name":"American"},"neighborhood":{"name":"Downtown"},
             "statistics":{"reviews":{"allTimeTextReviewCount":300,
                                       "ratings":{"overall":{"rating":4.5}}}}}
        listing={**raw}
        if target and i==1:
            # The native shortlist must recover typed city from same-rid SSR,
            # rather than assume a query-derived city from the listing.
            listing["address"]={"line1":"Fixture street"}
        row=opentable._parse_multi_search_restaurants({"data":{"restaurantSearchV2":{"searchResults":{"restaurants":[listing]}}}},"www.opentable.com")[0]
        self.raw[row["id"]]=(i,target,raw)
        return row
    def _tw_raw(self,i,target):
        from tabetai.domain.google_place import place_id
        ident=place_id(f"0x99:0x{i+(100 if target else 0):x}")
        raw={"place_id":ident,"name":f"Fictional {'Target' if target else 'Generic'} {i}",
             "rating":4.5,"reviews":300,"kinds":["Dessert restaurant"],
             "address":self.area+"市 Fictional street","telephone":None,
             "lat":23.0 if self.area=="台南" else 25.0,"lng":120.2 if self.area=="台南" else 121.5,
             "url":"https://www.google.com/maps?cid="+str(880000+i+(100 if target else 0)),
             "about":self.food if target else "蛋糕"}
        row=google_maps._row(raw,self.area)
        self.raw[row["id"]]=(i,target,raw)
        return row
    def _kr_raw(self,i,target):
        ident=str(880000+i+(100 if target else 0))
        raw={"id":ident,"name":f"Fictional {'Target' if target else 'Generic'} {i}",
             "category":"한식","visitorReviewScore":4.5,"visitorReviewCount":300,
             "roadAddress":"서울 Fictional road"}
        row=naver._normalize_row(raw,self.area)
        self.raw[row["id"]]=(i,target,raw)
        return row
    def search(self,query):
        # Crucially, generic requests never receive the requested food.
        # A matching native provider query changes the fictional results.
        # A hallucinated generic card cannot pass the selected test.
        keyword=(query.keyword or "").strip()
        # Respect the ordinary adapter's actual native term precedence.
        # Tabelog consumes keyword/genre; a parsed dish is otherwise a
        # search-category plus menu verification, not a keyword guarantee.
        term=(tabelog._search_filters(query)[1].get("sw","") if self.provider=="tabelog"
              else keyword or (query.dish[0] if query.dish else ""))
        target=term.casefold()==self.food.casefold()
        self.asked.append({"keyword":keyword,"dish":query.dish,"genre":query.genre,"transport_term":term})
        parser={"JP":self._jp_raw,"US":self._us_raw,"TW":self._tw_raw,"KR":self._kr_raw}[self.market]
        # Existing dated discovery issues exact-name branch lookups. Preserve
        # the same fixture branch; these are not new directory queries.
        if keyword.startswith("Fictional "):
            _,kind,ordinal=keyword.split()
            return [parser(int(ordinal),kind=="Target")]
        return [] if target and self.zero else [parser(i,target) for i in range(1,4 if target else 6)]
    def _ordinary_page(self, query):
        # Retain target-stage instrumentation but dispatch the ordinary pass
        # through the installed, real native adapters. Stub only read transport.
        self.asked.append({"keyword":query.keyword or "", "dish":query.dish,
                           "genre":query.genre, "transport_term":query.keyword or ""})
        parser={"JP":self._jp_raw,"US":self._us_raw,"KR":self._kr_raw}[self.market]
        originals=[parser(i,False) for i in range(1,6)]
        if self.market=="JP":
            html="".join(self.raw_listings[r["id"]].replace("/en/tokyo/",f"/{query.locale}/tokyo/") for r in originals)
            with patch.object(tabelog,"fetch",return_value=html) as read:
                rows=tabelog.TabelogCatalog().context_directory_page(query)
        elif self.market=="US":
            adapter=opentable.OpenTableCatalog()
            adapter._directory_centers[(query.area,query.market)]={"lat":34.051,"lng":-118.24}
            payload={"data":{"restaurantSearchV2":{"searchResults":{"restaurants":[self.raw[r["id"]][2] for r in originals]}}}}
            with patch.object(adapter,"_listing_payload",return_value=payload) as read:
                rows=adapter.context_directory_page(query)
        else:
            with patch.object(naver.client,"list_restaurants",return_value={"items":[self.raw[r["id"]][2] for r in originals]}) as read:
                rows=naver.NaverCatalog().context_directory_page(query)
        assert read.call_count==1,(self.market,"extra ordinary directory transport",read.call_count)
        return rows
    def enrich(self,row,locale,**kw):
        # Per-branch synthetic transport patches must not replace another
        # candidate's concurrent mock. The actual adapter still exercises
        # its native detail/course/review reader and internal concurrency.
        with self.transport_lock:
            return self._enrich(row,locale)
    def _enrich(self,row,locale,ordinary=False):
        self.details.append(row["id"])
        i,target,raw=self.raw[row["id"]]
        # Target 1 is truly matching if the native provider has actual menu
        # and locality evidence. Target 2 has a different menu; target 3
        # advertises the food but a conflicting or missing branch location.
        dish=self.food if target and i!=2 else {"JP":"寿司","US":"Toast","TW":"蛋糕","KR":"국수"}[self.market]
        if self.market=="JP":
            url=row["url"]
            region="大阪府" if target and i==3 else "東京都"
            city="中央区"
            node={"@type":"Restaurant","url":url,"name":raw,"servesCuisine":"Japanese",
                  "aggregateRating":{"ratingValue":3.8,"ratingCount":300},
                  "address":{"@type":"PostalAddress","addressLocality":city,"addressRegion":region,
                             "addressCountry":"JP"}}
            if ordinary:
                # Shape observed on a localized public Tabelog Restaurant profile.
                node["@id"]=node.pop("url")
                node["address"].update(addressRegion="東京",addressLocality="東京都中央区架空町")
            page='<script type="application/ld+json">'+json.dumps(node,ensure_ascii=False)+'</script>'
            # Actual Tabelog shortlist reads a linked native course solely
            # on the party page; there is no fabricated a-la-carte title.
            party='<div class="rstdtl-course-list"><a href="'+url+'party/123/"><p class="rstdtl-course-list__course-title-text">'+dish+'</p></a><span data-real-price="1200"></span></div>'
            def fetch_native(target, _locale):
                if target.endswith("/party/"):
                    return party
                if target==url:
                    return page
                return ""  # real empty review/menu response
            adapter=tabelog.TabelogCatalog()
            with patch.object(tabelog,"fetch",side_effect=fetch_native):
                if ordinary:
                    return adapter.context_lead_detail(row,locale)
                info=adapter.enrich_shortlist(row,"en")
                info.update(adapter.menus(row,"en",info))
            return {**info,"online_booking":False}
        if self.market=="US":
            r={**raw}
            if target and i==3:
                r["address"]={**raw["address"],"city":"San Diego"}
            # Exact, provider-native denominator and bins. No invented
            # frequency window, review IDs or sentiment/aspect labels.
            r["statistics"]={"reviews":{"allTimeTextReviewCount":300,"ratings":{
                "overall":{"rating":4.5},"count":300,
                "overallRatingsDistribution":{"1":10,"2":10,"3":20,"4":40,"5":220}}}}
            page=profile_html({"restaurant":r,"menus":{"menuData":[{"title":"Dinner",
                 "currency":"USD","sections":[{"title":"Dessert","items":[{"title":dish,"price":"12"}]}]}]}})
            session=SimpleNamespace(fetch_text=lambda *a:(row["url"],page))
            adapter=opentable.OpenTableCatalog()
            with patch.object(opentable.browser_http,"get_session",return_value=session),                  patch.object(adapter,"reviews",return_value={"reviews":[]}):
                if ordinary:
                    return adapter.context_lead_detail(row,locale)
                info=adapter.enrich_shortlist(row,locale)
            return {**info,"online_booking":False,"_photos_deferred":False}
        if self.market=="TW":
            # Maps supplies a raw place and free-form text, not a current
            # owner menu or audited structured city. Do not invent either.
            return {**google_maps._row(raw,self.area),"online_booking":False}
        base={**raw}
        if ordinary:
            base.update(roadAddress="서울 중구 명동길 15",address="서울특별시 중구 명동 121-3")
        business={"base":base,"visitorReviewStats":{"review":{"avgRating":4.5,"totalCount":300}},
                  "placeMenus":{"items":[{"name":dish,"price":{"displayText":"10000원"}}]}}
        adapter=naver.NaverCatalog()
        if ordinary:
            with patch.object(naver.client,"restaurant",return_value=business):
                return adapter.context_lead_detail(row,locale)
        with patch.object(naver.client,"place_page",return_value=(business,{"items":[]},None)),              patch.object(naver.client,"local_identity",return_value=None):
            detail=adapter.enrich_shortlist(row,locale)
        return {**detail,"online_booking":False}
def common(stack):
    for target,kw in (
        ("tabetai.cli.parse_args",{"side_effect":parse_at_fixture_clock}),
        ("tabetai.application.food.context_guidance.now_utc",{"return_value":AS_OF}),
        ("tabetai.commands.recommendation._google_facts",{"return_value":None}),
        ("tabetai.providers.knowledge_index.start",{}),
        ("tabetai.providers.learned_menu.read",{"return_value":{}}),
        ("tabetai.domain.review_comparison.today_at_destination",{"return_value":DAY}),
        ("socket.socket.connect",{"side_effect":forbidden}),
        ("socket.getaddrinfo",{"side_effect":forbidden}),
        ("urllib.request.urlopen",{"side_effect":forbidden}),
    ):
        stack.enter_context(patch(target,**kw))
def guide(case, *, off=False, topic=None):
    market,area,provider,food,claim,extra,day,positive=case
    args=["food","guide","--area",area,"--market",market,"--date",day,"--language","zh-TW","--no-memory"]
    if not off and extra[0]=="--occasion-id":
        args+=extra
    if off:
        args+=["--context-mode","off"]
    if topic:
        args+=["--topic",topic]
    stdout=io.StringIO()
    with ExitStack() as stack:
        common(stack)
        stack.enter_context(redirect_stdout(stdout))
        entry._food_read(args)
    return json.loads(stdout.getvalue())
def run(case,mode,folder,*,additional=(),zero=False):
    market,area,provider,food,claim,extra,day,positive=case
    catalog=Catalog(case,zero)
    args=["recommend","--area",area,"--market",market,"--provider",provider,
          "--people","2","--search-pages","1","--limit","5","--lang","en",
          "--with-compare","--out-dir",str(folder)]
    args += extra if mode!="ordinary_named" and (mode!="off" or extra[0]=="--date") else []
    if mode=="off":
        args+=["--context-mode","off","--review-mode","off"]
    elif mode in ("selected","flexible"):
        args+=["--context-direction",claim]
        if mode=="flexible":
            args+=["--context-flexible"]
    elif mode=="explicit":
        args+=["--keyword",food]
    elif mode=="ordinary_named":
        args+=["--dish", "お雑煮" if market=="JP" else food]
    args+=list(additional)
    stdout=io.StringIO()
    def prepare(options,**kw):
        return prepare_context(options,as_of=AS_OF,**kw)
    with ExitStack() as stack:
        common(stack)
        stack.enter_context(patch("tabetai.commands.recommendation._sources",return_value=(catalog,None)))
        stack.enter_context(patch("tabetai.application.recommendation.context.prepare_context",side_effect=prepare))
        if mode=="failure":
            stack.enter_context(patch.object(FoodRepository,"context_claims",side_effect=CatalogError("fixture unavailable projection")))
        stack.enter_context(redirect_stdout(stdout))
        try:
            cli.main(args)
        except SystemExit as exc:
            assert exc.code in (1,2),exc
    res=json.loads(stdout.getvalue())
    rows=res.get("restaurants",[])
    counts=[len(catalog.asked),len(catalog.details),len(rows)]
    assert counts[0]<=12+(mode=="flexible") and counts[1]<=(10 if mode=="flexible" else 5),counts
    cards=[Path(row["card_html"]) for row in rows]
    assert all(path.exists() for path in cards)
    assert "private-fixture-review-" not in stdout.getvalue()
    return res,counts,catalog.asked
report=[]
for case in CASES:
    market,area,provider,food,claim,extra,day,positive=case
    key=market+"-"+("taipei" if area=="台北" else "main")
    guidance=guide(case)
    leads=[x for x in guidance["context_directions"] if x["claim_id"]==claim]
    assert len(leads)==1 and leads[0]["evidence_tier"]=="provisional" and leads[0]["search"].casefold()==food.casefold(),guidance
    assert leads[0]["requires_menu_check"] and leads[0]["rank_impact"]=="none"
    assert "context_directions" not in guide(case,off=True)
    default,counts,normal_queries=run(case,"default",output/(key+"-default"))
    off,off_counts,off_queries=run(case,"off",output/(key+"-off"))
    # Existing parallel named-slot lookups may complete in either order.
    def query_counts(queries):
        from collections import Counter
        return Counter(json.dumps(q,sort_keys=True,ensure_ascii=False) for q in queries)
    def directory_queries(queries):
        return [q for q in queries if not q["keyword"].startswith("Fictional ")]
    assert counts==off_counts and query_counts(normal_queries)==query_counts(off_queries) and counts[2]==5,(key,counts,off_counts)
    assert not any(q["keyword"] for q in directory_queries(normal_queries)),(key,normal_queries)
    assert [(x["name"],x["score"]) for x in default["restaurants"]]==[(x["name"],x["score"]) for x in off["restaurants"]],key
    assert not any(x.get("provisional_context") for x in default["restaurants"]),key
    selected,selected_counts,selected_queries=run(case,"selected",output/(key+"-selected"))
    assert selected_queries and all(q["keyword"].casefold()==food.casefold() for q in directory_queries(selected_queries)),(key,selected_queries,selected)
    assert {r["name"] for r in selected.get("restaurants",[])}==({"Fictional Target 1"} if positive else set()),(key,selected_counts,selected)
    ctx=selected["context_recommendation"]
    assert ctx["rank_mode"]=="ordinary" and ctx["points_changed_candidates"]==0,ctx
    assert ctx["selected_context_status"]==("matched" if positive else "no_verified_matches"),ctx
    assert ctx["context_candidate_matches"]==int(positive),ctx
    assert ctx["context_candidate_coverage"],ctx
    matched=[r for r in selected.get("restaurants",[]) if r.get("provisional_context")]
    assert len(matched)==int(positive),(key,matched,selected)
    if matched:
        assert "Provisional" in Path(matched[0]["card_html"]).read_text()
    # Explicit matching term remains the actual native query; it is never
    # replaced by the contextual food, and no generic card receives advice.
    explicit,explicit_counts,explicit_queries=run(case,"explicit",output/(key+"-explicit"))
    assert explicit_queries and all(q["keyword"].casefold()==food.casefold()
                                    for q in directory_queries(explicit_queries)),(key,explicit_queries)
    assert selected_counts[0]<=max(counts[0],explicit_counts[0]),(key,selected_counts,counts,explicit_counts)
    assert explicit["context_recommendation"]["rank_mode"]=="ordinary"
    assert explicit["context_recommendation"]["selection_source"]=="explicit_food"
    assert {r["name"] for r in explicit["restaurants"]}=={r["name"] for r in selected["restaurants"]}
    assert explicit["context_alternatives"]==[] and selected["context_alternatives"]==[]
    ordinary_named,named_counts,named_queries=run(case,"ordinary_named",output/(key+"-ordinary-named"))
    assert named_queries and all(q["transport_term"].casefold()==food.casefold()
                                for q in directory_queries(named_queries)),(key,named_queries)
    assert all(row["name"].startswith("Fictional Target") and row["name"]!="Fictional Target 2"
               for row in ordinary_named.get("restaurants",[])),(key,ordinary_named)
    if market in ("JP","US"):
        assert {r["name"] for r in ordinary_named["restaurants"]}=={"Fictional Target 1"},(key,ordinary_named)
    if market=="TW":
        assert ordinary_named["restaurants"]==[],(key,ordinary_named)
    assert ordinary_named["named_food_recommendation"]["matched"]==named_counts[2]
    flexible,flex_counts,flex_queries=run(case,"flexible",output/(key+"-flexible"))
    audit=flexible["discovery"]["context_fallback"]
    assert audit["directory_calls"]==int(market!="TW") and audit["detail_checks"]<=5,(key,audit)
    assert flex_counts[:2]==[selected_counts[0]+audit["directory_calls"],selected_counts[1]+audit["detail_checks"]],(key,flex_counts,audit)
    if audit["directory_calls"]:
        assert not flex_queries[-1]["keyword"] and not flex_queries[-1]["dish"]
    if market in ("JP","KR","US"):
        zero,zero_counts,zero_queries=run(case,"flexible",output/(key+"-zero"),zero=True)
        za=zero["discovery"]["context_fallback"]
        assert zero.get("restaurants")==[] and za["directory_calls"]==1,(key,zero_counts,za)
        assert len(zero["context_alternatives"])==3,(key,za,zero["context_alternatives"])
        assert za["detail_checks"]==3 and za["slot_checks"]==0,(key,za)
        assert not zero_queries[-1]["transport_term"],zero_queries
    assert [r["name"] for r in flexible["restaurants"]]==[r["name"] for r in selected["restaurants"]]
    general=flexible["context_alternatives"]
    assert len(general)==(3 if positive or market=="KR" else 0),(key,audit,general)
    assert all(g["context_status"]=="unverified" and g["requires_restaurant_confirmation"] for g in general)
    if positive:
        assert "Fictional Target 3" not in {r["name"] for r in general} # contradictory locality
    if flexible.get("compare_html"):
        assert all(g["name"] not in Path(flexible["compare_html"]).read_text() for g in general)
    assert default["review_recommendation"]["rank_mode"]=="neutral"
    assert selected["review_recommendation"]["points_changed_candidates"]==0
    report.append({"market":market,"area":area,"claim":claim,"guide_native_query":leads[0]["search"],
                   "context_status":ctx["status"],"selected_status":ctx["selected_context_status"],
                   "candidate_coverage":ctx["context_candidate_coverage"],"proof_stages":ctx["context_stage_counts"],
                   "ordinary_named_provider_calls":named_counts,"ordinary_named_status":ordinary_named["named_food_recommendation"]["status"],
                   "flexible_general_leads":len(general),"flexible_provider_calls":flex_counts,"review_rank_mode":selected["review_recommendation"]["rank_mode"],
                   "review_coverage":explicit["review_recommendation"]["coverage"],
                   "provisional_matches":len(matched),"ordinary_off_provider_calls":off_counts,
                   "default_provider_calls":counts,"selected_provider_calls":selected_counts,
                   "explicit_provider_calls":explicit_counts,"ordinary_query":normal_queries[0],
                   "selected_query":selected_queries[0],"cards":selected_counts[2],
                   "proof":("verified native branch and menu" if positive else
                            "Map source text; exact locality and owner menu unavailable" if market=="TW" else "native menu; exact locality unavailable")})
# Real host auto handoff generates a memory path even with no saved rules.
# Capture its exact command at the process-launch boundary; then use actual
# CLI options, dietary loader and context preparation (no worker or network).
from tabetai.application.host import host_exchange
from tabetai.commands.recommendation import _check_options
from tabetai.providers.markets import verified_context_scope
host_args=["recommend","--area","Tokyo","--market","JP","--provider","tabelog",
           "--occasion-id","occasion:new_year","--muse-assist","auto","--detach","--lang","en"]
with ExitStack() as stack:
    common(stack)
    stack.enter_context(patch.object(sys,"orig_argv",[sys.executable,"bin/tabetai.py",*host_args]))
    stack.enter_context(patch.object(host_exchange,"detach",side_effect=lambda directory,command:{"command":command}))
    command=entry._handoff(host_args)()["command"][2:]
assert "--next-batch" in command and "--dietary-memory" in command
selected_host_args=host_args+["--context-direction",CASES[0][4]]
with ExitStack() as stack:
    common(stack)
    stack.enter_context(patch.object(sys,"orig_argv",[sys.executable,"bin/tabetai.py",*selected_host_args]))
    stack.enter_context(patch.object(host_exchange,"detach",side_effect=lambda directory,command:{"command":command}))
    selected_command=entry._handoff(selected_host_args)()["command"][2:]
assert "--context-direction" in selected_command and "--dietary-memory" in selected_command
assert not set(("--next-batch","--regional-alternatives","--muse-once")).intersection(selected_command)
memory=Path(command[command.index("--dietary-memory")+1])
assert str(memory).startswith(str(output))
def host_preflight(command):
    captured={}
    def validate(_,options):
        _check_options(options)
        ranker=prepare_context(options,as_of=AS_OF,scope_resolver=verified_context_scope)
        from tabetai.application.recommendation.context import apply_context_direction
        apply_context_direction(options,ranker)
        captured.update(summary=ranker.summary(),keyword=options.keyword)
        return {"preflight":True}
    with ExitStack() as stack:
        common(stack)
        stack.enter_context(patch.object(cli._Commands,"recommend",validate))
        stack.enter_context(redirect_stdout(io.StringIO()))
        cli.main(command)
    return captured
host_status={}
for name,value in (("missing",None),("empty","[]"),("invalid","not-json"),
                   ("active",json.dumps([{"type":"allergy","ingredient":"peanuts","status":"active"}]))):
    if value is None:
        memory.unlink(missing_ok=True)
    else:
        memory.write_text(value)
    summary=host_preflight(command)["summary"]
    host_status[name]=summary
    if name in ("missing","empty"):
        assert summary["status"]=="provisional_only",summary
        assert host_preflight(selected_command)["keyword"]=="雑煮"
    else:
        assert summary["status"]=="fallback" and summary["points_changed_candidates"]==0,summary
memory.unlink(missing_ok=True)
# A failed local evidence read does not disturb ordinary provider results.
failure,failed_counts,_=run(CASES[0],"failure",output/"JP-failure")
assert "context_catalog_unavailable" in failure["context_recommendation"]["unknowns"]
assert failed_counts==report[0]["ordinary_off_provider_calls"]
# The visible venue card explicitly says confirmation is needed for an
# allergy, even when a menu item provides no ingredient evidence.
allergy,_,_=run(CASES[0],"explicit",output/"JP-allergy",additional=("--allergy","peanuts"))
assert allergy["restaurants"],allergy
for row in allergy["restaurants"]:
    assert row.get("dietary_confirmation"),row
    assert "confirm" in Path(row["card_html"]).read_text().casefold()
# Selected context plus a hard restriction must fail before provider search.
blocked,blocked_counts,_=run(CASES[0],"selected",output/"JP-blocked",additional=("--allergy","peanuts"))
assert blocked_counts==[0,0,0],(blocked,blocked_counts)
report[0]["host_memory_status"]={k:v["status"] for k,v in host_status.items()}
report[0]["allergy_visible_cards"]=len(allergy["restaurants"])
report[0]["blocked_selected_provider_calls"]=blocked_counts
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
            self.assertEqual(len(cases),5)
            self.assertEqual(sum(case["provisional_matches"] for case in cases),2)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--installed":
        raise SystemExit("Usage: test_default_recommendation_installed.py --installed <Muse bundle>")
    with TemporaryDirectory() as output:
        print(json.dumps(run_installed_matrix(sys.argv[2], output), indent=2))
