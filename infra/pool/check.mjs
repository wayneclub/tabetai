import {latestChecks,renewChecked,checks} from "./verified-links.mjs";
import {officialPage} from "./official-page.mjs";
import {groups,branches as groupBranches} from "./group-links.mjs";
import {readPage} from "./alternate-pages.mjs";
import {independents,discover} from "./independent.mjs";
import {feeds,expansion,locations} from "./regional-feeds.mjs";
import {branches,syncGroup} from "./momofuku.mjs";
import {refreshPage,refreshDue} from "./feed-refresh.mjs";
// Local Wrangler emulator only. No production config or persistent state.
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {createRequire} from "node:module";
import {mkdtempSync,writeFileSync,readFileSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {directory,maintain,enroll} from "./public-directory.mjs";
import worker from "./worker.mjs";
import {Pool,scope,refresh} from "./service.mjs";

const {getPlatformProxy}=createRequire(import.meta.url)("wrangler");
const dir=mkdtempSync(join(tmpdir(),"local-pool-"));
const configPath=join(dir,"wrangler.jsonc");
writeFileSync(configPath, JSON.stringify({name:"offline-pool",compatibility_date:"2026-01-01",
  d1_databases:[{binding:"DB",database_name:"offline",database_id:"00000000-0000-0000-0000-000000000000"}]}));
const local=await getPlatformProxy({configPath,persist:false});
try {
  const db=local.env.DB;
  const schema=readFileSync(new URL("schema.sql",import.meta.url),"utf8");
  for (const statement of schema.trim().split(/;\n\n/)) await db.prepare(statement).run();
  await db.prepare(`INSERT INTO directory VALUES ('demo','yelp','test','https://example.org/',
    'https://www.yelp.com/biz/test','Test','Soup',0,500000,1,1)`).run();
  const page=async()=>new Response('<a href="https://www.yelp.com/biz/test?ref=x">go</a>',
    {headers:{"Content-Type":"text/html"}});
  await maintain(db,100000,page);
  assert.equal((await directory(db,"demo",100001))[0].mode,"supplement");
  await db.prepare("INSERT INTO directory_feed VALUES ('https://example.org/',99999,110000,0,1)").run();
  assert.equal((await directory(db,"demo",100002))[0].rows[0].link_status,undefined);
  await db.prepare("UPDATE directory_feed SET attempted=100001").run();
  assert.equal((await directory(db,"demo",100002))[0].rows[0].link_status,"stale");
  await db.prepare("DELETE FROM directory_feed").run();
  const later=100000+8*86400;
  const offline=async()=>new Response(null,{status:503});
  await maintain(db,later,offline);
  assert.equal((await directory(db,"demo",later+100*86400))[0].rows[0].link_status,"stale");
  await maintain(db,later+3601,page);
  assert.equal((await directory(db,"demo",later+3602))[0].rows[0].link_status,undefined);
  await db.prepare("INSERT INTO directory_closure SELECT listing,url,'https://example.org/closed',? FROM directory").bind(later).run();
  assert.equal((await directory(db,"demo",later+3603)).length,0);
  await db.prepare("DELETE FROM directory_closure").run();
  assert.equal((await directory(db,"demo",later+3604)).length,1);
  await db.prepare("UPDATE directory SET enabled=0 WHERE listing='test'").run();
  await maintain(db,later+200*86400,page);
  assert.equal((await db.prepare("SELECT enabled FROM directory").first()).enabled,0);
  await db.prepare("DELETE FROM directory").run();
  // Verify the restaurant-owned links have to pass maintenance before a public read.
  const singapore=JSON.parse(readFileSync(new URL("sources.json",import.meta.url),"utf8"))
    .filter(s=>s.scope==="SG/singapore/1/all/any/1");
  assert(singapore.length>0);
  await enroll(db,singapore);
  const readSingapore=()=>worker.fetch(new Request("https://example.invalid/v2/pool/SG/singapore/all/tw"),
    {DB:db,LIMIT:{limit:async()=>({success:true})}});
  assert.equal((await readSingapore()).status,204);
  await maintain(db,Math.floor(Date.now()/1000),async url=>new Response(
    singapore.filter(s=>s.origin===String(url)).map(s=>`<a href="${s.url}">Visit</a>`).join(""),
    {headers:{"Content-Type":"text/html"}}));
  const verified=await (await readSingapore()).json();
  assert(verified.sources.every(s=>s.mode==="supplement"));
  assert.deepEqual(verified.sources.flatMap(s=>s.rows.map(r=>r.url)).sort(),singapore.map(s=>s.url).sort());
  await db.prepare("DELETE FROM directory").run();
  const trial={scope:"auto",listing:"approved",origin:"https://example.org/",name:"Test",
    cuisine:"Soup",provider:"yelp",url:"https://www.yelp.com/biz/test"};
  await enroll(db,[trial],600000,800000);
  assert.equal((await directory(db,"auto",600000)).length,0);
  await maintain(db,600001,page);
  assert.equal((await directory(db,"auto",600002)).length,1);
  await maintain(db,1600000,async()=>new Response("removed",{headers:{"Content-Type":"text/html"}}));
  assert.equal((await directory(db,"auto",1600001))[0].rows[0].link_status,"unconfirmed");
  await db.prepare("UPDATE directory SET enabled=0").run();
  await enroll(db,[trial],660000,800000);
  await maintain(db,660001,page);
  assert.equal((await directory(db,"auto",660002)).length,0);
  await maintain(db,800001,page);
  const card=(name,slug)=>`<h3 class="card_title" style="color:blue">${name}</h3>
    <p>1 Example, New York 10001</p><a href="https://www.opentable.com/r/${slug}?ref=example">Make a Reservation</a>`;
  const one=card("Example","example-new-york"), two=card("Second","second-new-york");
  assert.deepEqual(branches(card("Mismatch","test-los-angeles")),[]);
  assert.equal(branches(one)[0].url,"https://www.opentable.com/r/example-new-york");
  const feed=html=>async()=>new Response(html,{headers:{"Content-Type":"text/html"}});
  const group=async t=>(await directory(db,"US/nyc/1/all/any/1",t))[0].rows;
  await syncGroup(db,900000,feed(one));
  assert.equal((await group(900000)).length,1);
  await syncGroup(db,901000,feed(one+two));
  assert.equal((await group(901000)).length,2);
  await syncGroup(db,902000,feed(two));
  assert.equal((await group(902000)).length,2);
  assert.equal((await group(902000)).find(r=>r.name==="Example").link_status,"unconfirmed");
  await db.prepare("DELETE FROM directory").run();
  const sibling={...trial,listing:"other",url:"https://www.yelp.com/biz/other"};
  await enroll(db,[trial,sibling],1000000,1500000);
  let requests=0;
  await maintain(db,1000001,async()=>{requests++;return page();});
  assert.equal(requests,1);
  assert.deepEqual((await directory(db,"auto",1000001))[0].rows.map(x=>x.listing),["approved"]);
  await maintain(db,1500001,page);
  let now=1000;
  const pool=new Pool(db,()=>now);
  const markets=JSON.parse(execFileSync("python3",["-B","-c",`
import json,sys
sys.path.insert(0,sys.argv[1])
from tabetai.providers.shared_pool import _PUBLIC
print(json.dumps(sorted(_PUBLIC)))
`,fileURLToPath(new URL("../../src",import.meta.url))],{encoding:"utf8"}));
  const queries=markets.map(market=>({market,area:"city",category:"food",meal:"dinner",policy:1,boundary:2}));
  const slots="ABCDEFG".split("").map(provider=>({provider,channel:"x",version:1}));
  const q=queries[0];
  const seed=(q,s)=>db.prepare(`INSERT INTO pool_source
    (scope,provider,channel,query_version,revision,enabled,discovery,retention,membership,display,mixing,stale,negative,expires)
    VALUES(?,?,?,1,1,1,1,1,1,1,1,1,1,99999)`).bind(scope(q),s.provider,s.channel);
  await db.batch(queries.flatMap(query=>slots.slice(0,2).flatMap(s=>[seed(query,s),seed(query,{...s,channel:"y"})])));
  assert.equal((await db.prepare("SELECT count(*) n FROM pool_source").first()).n,markets.length*4);
  const views=await Promise.all(queries.map(query=>pool.read(query,slots.slice(0,2))));
  assert.equal(new Set(views.map(v=>v.generation)).size,markets.length);
  for (const field of ["date","people","account","latitude","allergies","taste","raw_query"])
    assert.throws(()=>scope({...q,[field]:"private"}));
  await db.batch(slots.slice(2).map(s=>seed(q,s)));
  const rows=s=>Array.from({length:20},(_,i)=>({listing:s.provider+i,branch:i<5?"shared"+i:s.provider+i,position:i+1}));
  function publish(l,list,ttl=60,stage=list,complete=true) {
    const {args,revision,generation}=l;
    return pool.publish(l,{args,revision,generation,rows:list,empty:list.length===0},{rows:stage,complete},ttl,300);
  }
  // Use the Python market routes, not a parallel list of assumed providers.
  // The only grants here are synthetic and local to this disposable database.
  const routes=JSON.parse(execFileSync("python3",["-B","-c",`
import json,sys
sys.path.insert(0,sys.argv[1])
from tabetai.providers.markets import route
print(json.dumps({m: route(m,"discover").direct for m in sys.argv[2:]}))
`,fileURLToPath(new URL("../../src",import.meta.url)),...markets],{encoding:"utf8"}));
  for (const query of queries) {
    const plan=routes[query.market].map(provider=>({provider,channel:"listing",version:1}));
    assert.equal(plan.some(s=>s.provider==="yelp"),["US","CA","GB","FR","AU"].includes(query.market));
    const before=await pool.read(query,plan);
    assert.equal(before.jobs.length,0);
    assert(Object.values(before.states).every(state=>state==="denied"));
    await db.batch(plan.map(s=>seed(query,s)));
    for(const s of plan) assert(await publish(await pool.claim(query,s),rows(s)));
    const mixed=await pool.read(query,plan);
    assert.equal(mixed.jobs.length,0);
    assert.equal(mixed.branches.length,5+15*plan.length);
    assert.equal(mixed.branches[0][1].length,plan.length);
    assert.equal((await pool.read({...query,area:"other"},plan)).branches.length,0);
  }
  console.log("market plans verified",markets.length);
  // Exercise the real Worker response with an isolated read-only Python client.
  const preview={market:"US",area:"nyc",boundary:1,category:"all",meal:"any",policy:1};
  const sample=new Pool(db);
  const path="/v2/pool/US/nyc/all/tw";
  const get=(suffix="",method="GET")=>worker.fetch(new Request("https://example.invalid"+path+suffix,{method}),
    {DB:db,LIMIT:{limit:async()=>({success:true})}});
  assert.equal((await get()).status,204);
  assert.equal((await get("?people=2")).status,404);
  assert.equal((await get("","POST")).status,405);
  for(const [provider,url] of [["resy","https://resy.com/cities/new-york-ny/venues/demo"],
    ["opentable","https://www.opentable.com/restaurant/profile/12345"]]) {
    const slot={provider,channel:"listing_tw",version:1};
    await seed(preview,slot).run();
    await db.prepare("UPDATE pool_source SET expires=?1,public_cards=1 WHERE scope=?2 AND provider=?3")
      .bind(Math.floor(Date.now()/1000)+300,scope(preview),provider).run();
    const lease=await sample.claim(preview,slot);
    const rows=[{branch:provider,listing:provider,position:1}];
    const cards=[{listing:provider,name:"Demo "+provider,url,address:"",cuisine:"Soup",rating:4.2,reviews:99,photo_url:null}];
    const {args,revision,generation}=lease;
    const proof={args,revision,generation,rows,cards,empty:false};
    await assert.rejects(sample.publish(lease,proof,{rows,cards:[{...cards[0],people:2}],complete:true},60,90));
    await assert.rejects(sample.publish(lease,proof,{rows,cards:[{...cards[0],name:"Moved"}],complete:true},60,90));
    assert(await sample.publish(lease,proof,{rows,cards,complete:true},60,90));
  }
  const response=await get();
  assert.equal(response.status,200);
  assert.equal(response.headers.get("Cache-Control"),"private, no-store");
  const payload=await response.text();
  assert.equal(JSON.parse(payload).sources.length,2);
  execFileSync("python3",["-B",fileURLToPath(new URL("../../tools/check_shared_pool.py",import.meta.url))],
    {input:payload,stdio:["pipe","inherit","inherit"]});
  const timings=[];
  for(let i=0;i<110;i++) {
    const start=performance.now();
    assert.equal((await (await get()).json()).sources.length,2);
    if(i>=10) timings.push(performance.now()-start);
  }
  timings.sort((a,b)=>a-b);
  console.log({workerReads:100,p50:timings[49],p95:timings[94]});
  await sample.withdraw(preview,{provider:"resy",channel:"listing_tw",version:1});
  assert.deepEqual((await (await get()).json()).sources.map(x=>x.provider),["opentable"]);
  await db.prepare("UPDATE pool_source SET public_cards=0 WHERE scope=?1").bind(scope(preview)).run();
  assert.equal((await get()).status,204);
  assert.equal((await db.prepare("SELECT COUNT(*) n FROM pool_source WHERE scope=?1 AND cards IS NOT NULL")
    .bind(scope(preview)).first()).n,0);
  const retired={...preview,area:"retired"};
  await seed(retired,{provider:"example",channel:"listing_en"}).run();
  await db.prepare("UPDATE pool_source SET members='[]',cards='[]' WHERE scope=?1").bind(scope(retired)).run();
  const realNow=Date.now, realFetch=globalThis.fetch;
  globalThis.fetch=offline;
  try {
    Date.now=()=>2000*1000;
    await db.prepare("UPDATE pool_source SET stop_at=1500 WHERE scope=?1").bind(scope(retired)).run();
    await worker.scheduled({}, {DB:db});
    Date.now=()=>2050*1000;
    await worker.scheduled({}, {DB:db});
    assert.deepEqual(await db.prepare("SELECT started,finished FROM directory_job WHERE slot=0").first(),
                     {started:2000,finished:2000});
    Date.now=()=>2300*1000;
    await worker.scheduled({}, {DB:db});
    assert.equal((await db.prepare("SELECT COUNT(*) n FROM directory_job").first()).n,2);
  } finally { Date.now=realNow; globalThis.fetch=realFetch; }
  assert.equal((await db.prepare("SELECT cards,members FROM pool_source WHERE scope=?1").bind(scope(retired)).first()).cards,null);
  const [a,b,c]=slots;
  const read=()=>pool.read(q,slots);
  assert.equal((await read()).jobs.length,7);
  for(const s of slots.slice(0,5)) assert(await publish(await pool.claim(q,s),rows(s)));
  const partial=await read();
  assert.deepEqual(partial.jobs,slots.slice(5));
  let loads=0;
  const adapters={
    load:async s=>{ loads++; return {rows:rows(s),complete:true}; },
    review:async ({args,revision,generation})=>({ttl:60,lifetime:300,
      manifest:{args,revision,generation,rows:rows({provider:args[1]}),empty:false}})
  };
  const runs=await Promise.all([refresh(pool,q,slots,adapters),refresh(pool,q,slots,adapters)]);
  assert.equal(loads,2);
  assert.equal(runs.flatMap(Object.values).filter(v=>v==="published").length,2);
  const warm=await read();
  assert.equal(warm.branches.length,110);
  assert.deepEqual(new Set(warm.branches.map(([id])=>id)),new Set(slots.flatMap(rows).map(m=>m.branch)));
  assert.deepEqual(new Set(warm.branches.flatMap(([,sources])=>sources.map(([,id])=>id))),
    new Set(slots.flatMap(rows).map(m=>m.listing)));
  assert.equal(warm.jobs.length,0);
  const live=new Map();
  for (const s of slots) for (const m of rows(s)) {
    if (!live.has(m.branch)) live.set(m.branch,[]);
    live.get(m.branch).push([s.provider,m.listing]);
  }
  execFileSync("python3",["-B",fileURLToPath(new URL("../../tools/benchmark_variation.py",import.meta.url)),"--replay"],
    {input:JSON.stringify({live:[...live],warm:warm.branches}),stdio:["pipe","inherit","inherit"]});
  assert.equal((await pool.read(q,slots,partial.generation)).status,409);
  await db.prepare(`WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<50000)
    INSERT INTO pool_source(scope,provider,channel,query_version,revision,expires)
    SELECT 'other'||i,'A','x',1,1,1 FROM n`).run();
  // Compare the same indexed read with no active source generations.
  const misses=[];
  for(let i=0;i<120;i++){
    const start=performance.now(), miss=await pool.read({...q,policy:2},slots);
    JSON.stringify(miss);
    if(i>=20) misses.push(performance.now()-start);
    assert.equal(miss.branches.length,0);
  }
  misses.sort((a,b)=>a-b);
  console.log({deniedN:100,p50:misses[49],p95:misses[94]});
  const elapsed=[];
  for(let i=0;i<120;i++){
    const start=performance.now(), data=await read();
    const bytes=Buffer.byteLength(JSON.stringify(data));
    if(i>=20) elapsed.push(performance.now()-start);
    assert.equal(data.branches.length,110);
    if(i===119) console.log({bytes,rowsRead:data.rowsRead});
  }
  elapsed.sort((a,b)=>a-b);
  console.log({warmN:100,p50:elapsed[49],p95:elapsed[94],p99:elapsed[98]});
  now+=60;
  assert.equal((await read()).states.A,"stale");
  const claims=await Promise.all(Array.from({length:8},()=>pool.claim(q,a)));
  assert.equal(claims.filter(Boolean).length,1);
  const old=claims.find(Boolean);
  await assert.rejects(publish(old,rows(a),60,rows(b)));
  await assert.rejects(publish(old,rows(a),60,rows(a),false));
  await assert.rejects(publish(old,rows(a),60,rows(a).reverse()));
  await assert.rejects(publish(old,rows(a),60,rows(a).map(m=>({...m,people:2}))));
  assert.equal((await read()).branches.length,110);
  now+=31;
  const next=await pool.claim(q,a);
  assert.equal(await publish(old,rows(a)),false);
  assert(await publish(next,[]));
  assert.equal((await read()).states.A,"empty");
  const blocked=await pool.claim(q,b);
  await pool.withdraw(q,b);
  assert.equal(await publish(blocked,rows(b)),false);
  const after=await read();
  assert.equal(after.states.B,"denied");
  assert.equal(after.branches.find(([k])=>k==="shared0")[1].length,5);
  assert.equal((await pool.read(q,slots,warm.generation)).status,409);
  await pool.failed(await pool.claim(q,c),120);
  assert(!(await read()).jobs.some(s=>s.provider==="C"));
  now+=60;
  assert.equal((await read()).states.A,"missing");
  assert(await publish(await pool.claim(q,a),rows(a)));
  now+=301;
  assert.equal((await read()).branches.length,0);
  const set=async (q,s,update)=>db.prepare(`UPDATE pool_source SET ${update}
    WHERE scope=? AND provider=? AND channel=?`).bind(scope(q),s.provider,s.channel).run();
  const test=queries[9];
  await set(test,a,"negative=0");
  const lease=await pool.claim(test,a);
  assert.equal(await publish(lease,[]),false);
  assert(await publish(lease,rows(a)));
  const previous=await pool.read(test,[a]);
  await set(test,a,"revision=revision+1");
  assert.equal((await pool.read(test,[a])).branches.length,0);
  const restore=await pool.claim(test,a);
  assert(await publish(restore,rows(a)));
  assert.equal((await pool.read(test,[a],previous.generation)).status,409);
  assert.deepEqual((await pool.read(test,[a])).branches,previous.branches);
  await set(test,a,"expires="+(now+1));
  now++;
  assert.equal((await pool.read(test,[a])).branches.length,0);
  await set(test,a,"expires=99999");
  assert.equal((await pool.read(test,[a])).branches.length,0);
  const first=await pool.claim(queries[7],a),second=await pool.claim(queries[8],a);
  assert(first && second);
  assert.equal(await pool.claim(test,a),null);
  await pool.failed(first);
  await pool.failed(second);
  const control=new AbortController();
  control.abort();
  assert.equal((await refresh(pool,q,[a],{...adapters,signal:control.signal})).A,"cancelled");
  assert.equal(loads,2);
  for(const hours of [1,3,6]){
    const test=queries[hours];
    loads=0;
    for(let h=0;h<12;h++){
      now=1000+h*3600;
      await refresh(pool,test,[a,b],{...adapters,review:async lease=>({
        ...await adapters.review(lease),ttl:hours*3600,lifetime:hours*3600})});
    }
    assert.equal(loads,24/hours);
    console.log({hours,loads});
  }
  {
    assert.deepEqual(feeds.map(f=>f.slot).sort(),[1,2,3,4,5]);
    const feed=feeds[0];
    const seoul=feeds.find(f=>f.area==="KR/seoul");
    const venue='<div class="AnimatedCardCarousel-Card-body"><p class="heading--eyebrow ty-h4">Italian</p>'+
      '<h3 class="heading--title ty-c1">Demo</h3><a href="https://www.tablecheck.com/shops/four-seasons-hotel-seoul-demo/reserve">Book</a>';
    assert.equal(locations(seoul,venue)[0].scope,"KR/seoul/1/all/any/1");
    assert.equal(locations(seoul,venue.replace("Demo","Another")).length,0);
    const kyoto=feeds.find(f=>f.area==="JP/kyoto");
    const option='<option value="granvia-kyoto-test">和食 テスト</option>';
    const anchor='<a href="https://www.tablecheck.com/shops/granvia-kyoto-test/reserve">予約</a>';
    assert.equal(locations(kyoto,option+anchor)[0].name,"テスト");
    assert.equal(locations(kyoto,option+"<!--"+anchor+"-->").length,0);
    const card=(name,city,id)=>`<article class="store-item"><h4 class="store-name">${name}</h4>
      <p class="store-address">${city}路</p><a href="https://inline.app/booking/${feed.company}:inline-live-humaxasia/${id.repeat(20)}">訂位</a></article>`;
    const one=card("甲店","臺北市","a"), two=card("乙店","新北市","b");
    const update=(html,t)=>refreshPage(db,t,feed.origin,"asia-*",s=>locations(feed,s),
      async()=>new Response(html,{headers:{"content-type":"text/html"}}));
    assert.equal(locations(feed,one.replace("inline.app","inline.app.invalid")).length,0);
    assert.throws(()=>locations(feed,one+one.replace("臺北市","新北市")));
    await update(one,700000);
    assert.equal(await update(one+two,700001),2);
    assert.equal(await update(one+two,700001),0);
    const lookup=city=>directory(db,"TW/"+city+"/1/all/any/1",700010);
    assert.equal((await lookup("new_taipei"))[0].rows.length,1);
    await update("unavailable",700002);
    assert.equal((await lookup("taipei")).length,1);
    await update(two,700003);
    assert.equal((await lookup("taipei"))[0].rows[0].link_status,"unconfirmed");
    await db.prepare("UPDATE directory SET enabled=0 WHERE origin=?").bind(feed.origin).run();
    assert.equal(await update(one+two,700004),0);
    assert.equal((await lookup("new_taipei")).length,0);
  }
  {
    assert.equal(new Set(independents.map(s=>s.origin)).size,independents.length);
    const site=independents.find(s=>s.market==="JP");
    const link="https://www.tablecheck.com/ja/shops/"+site.key+"/reserve";
    const anchor='<a href="'+link+'?ref=tracking">Book</a>';
    assert.equal(discover(site,anchor+anchor)[0].url,link);
    for(const bad of [anchor.replace("href","data-href"),anchor.replace(site.key,"other"),
        anchor.replace(".com/",".com.invalid/"),"<!--"+anchor+"-->","<script>"+anchor+"</script>"])
      assert.deepEqual(discover(site,bad),[]);
    const wang=expansion.find(s=>s.layout==="card");
    const store='<div class="card" data-aost><div class="title">台北分店</div><p>02</p><p>台北市中山區</p>'+
      '<a href="https://inline.app/booking/'+wang.company+':inline-live-2/abcdefghijklmnopqrst?utm_source=test">Book</a>';
    assert.equal(locations(wang,store)[0].scope,"TW/taipei/1/all/any/1");
    assert.deepEqual(locations(wang,store.replace("台北市","未知市")),[]);
    assert.deepEqual(locations(wang,store.replace(wang.company,"another")),[]);
    const seoul=feeds.find(s=>s.area==="KR/seoul");
    const korean='<a href="https://www.tablecheck.com/ko/shops/four-seasons-hotel-seoul-boccalino/reserve">Book</a>';
    const denied=()=>new Response(null,{status:403});
    const seen=[];
    const read=await readPage(seoul.origin,async url=>{
      seen.push(url);
      return url===seoul.origin?denied():new Response(korean,{headers:{"Content-Type":"text/html"}});
    });
    assert.deepEqual(seen,[seoul.origin,"https://www.fourseasons.com/kr/seoul/dining/"]);
    assert.equal(locations(seoul,read.html,read.fallback)[0].name,"Boccalino");
    assert.deepEqual(locations(seoul,korean.replace("boccalino","other"),true),[]);
    let attempts=0;
    const blocked=[[site.origin,()=>refreshPage(db,1000000,site.origin,"ind-*",()=>[],async()=>{
      attempts++;return denied();
    })]];
    await refreshDue(db,1000000,blocked);
    await refreshDue(db,1003601,blocked);
    assert.equal(attempts,1);
    assert.equal((await db.prepare("SELECT outcome FROM directory_diagnostic WHERE origin=?").bind(site.origin).first()).outcome,"http_403");
  }
  {
    const origin=checks.seki.origin;
    const run={status:"completed",head_branch:"main",path:".github/workflows/directory-check.yml",
      head_repository:{full_name:"wayneclub/tabetai"},event:"schedule",id:123,created_at:new Date(900000000).toISOString()};
    const job={run_id:123,name:"verify-v2-seki",conclusion:"success"};
    const api=async url=>Response.json(url.endsWith("/jobs")?{jobs:[job]}:{workflow_runs:[run]});
    const entry={id:"123",runUrl:"https://github.com/wayneclub/tabetai/actions/runs/123",
      name:"verify-v2-schedule",title:"verify-v2-schedule",workflowFilePath:run.path,
      createdAt:{timestamp:run.created_at},branch:{name:"refs/heads/main"},
      state:{status:"WORKFLOW_RUN_STATUS_COMPLETED",conclusion:"WORKFLOW_RUN_CONCLUSION_SUCCESS"}};
    const pageOnly=async (url,options)=>{
      assert.equal(options.redirect,"manual");
      if(url.startsWith("https://api.github.com/")) return new Response(null,{status:403});
      const json=JSON.stringify({payload:{workflowRunsRoute:{workflowRuns:[entry]}}});
      return new Response('<script type="application/json" data-target="react-app.embeddedData">'+json+'</script>',
        {headers:{"content-type":"text/html"}});
    };
    assert.equal(Object.keys(await latestChecks(900010,pageOnly)).length,Object.keys(checks).length);
    assert.deepEqual(await latestChecks(1100000,pageOnly),{});
    entry.branch.name="refs/heads/other";
    assert.deepEqual(await latestChecks(900010,pageOnly),{});
    entry.branch.name="refs/heads/main";
    entry.state.conclusion="WORKFLOW_RUN_CONCLUSION_FAILURE";
    assert.deepEqual(await latestChecks(900010,pageOnly),{});
    entry.state.conclusion="WORKFLOW_RUN_CONCLUSION_SUCCESS";
    entry.title="verify-v2-pull_request";
    assert.deepEqual(await latestChecks(900010,pageOnly),{});
    for(const key of ["howlin","mercerie","tairroir"]) {
      const site=checks[key];
      const [listing,url]=Object.entries(site.ids)[0];
      const row={listing,url,origin:site.origin,provider:"example",name:"Test",scope:"test",cuisine:"Example"};
      await enroll(db,[row,{...row,listing:listing+"-other",url:url+"-other"}]);
      assert.equal(await renewChecked(db,site.origin,{key,at:100001}),1);
      const other=await db.prepare("SELECT verified FROM directory WHERE listing=?").bind(listing+"-other").first();
      assert.equal(other.verified,0);
      await db.prepare("DELETE FROM directory WHERE origin=?").bind(site.origin).run();
    }
    const proof=(await latestChecks(900010,api))[origin];
    assert.deepEqual(proof,{key:"seki",at:900000});
    assert.deepEqual(await latestChecks(1100000,api),{});
    run.event="pull_request";
    assert.deepEqual(await latestChecks(900010,api),{});
    run.event="schedule";
    job.conclusion="failure";
    assert.deepEqual(await latestChecks(900010,api),{});
    job.conclusion="success";
    run.head_repository.full_name="fork/tab";
    assert.deepEqual(await latestChecks(900010,api),{});
    await db.prepare("DELETE FROM directory WHERE origin=?").bind(origin).run();
    const listing="group-resy-23rd";
    const url="https://resy.com/cities/new-york-ny/venues/sushi-seki-23rd";
    await enroll(db,[{origin,listing,url,name:"Example",provider:"resy",scope:"test",cuisine:"Sushi"}]);
    let calls=0;
    await maintain(db,900000,async url=>{if(url===origin) calls++;return new Response(null,{status:403});},[origin]);
    assert.equal(calls,0);
    await db.prepare("INSERT OR REPLACE INTO directory_feed(origin,attempted,due) VALUES(?,?,?)").bind(origin,900010,900610).run();
    assert.equal(await renewChecked(db,origin,proof,900000),0);
    assert.equal(await renewChecked(db,origin,proof,900010),1);
    assert.equal(await renewChecked(db,origin,proof),0);
    await db.prepare(`INSERT OR REPLACE INTO directory_health
      SELECT listing,revision,900100,900100,0,0,1 FROM directory WHERE listing=?`).bind(listing).run();
    assert.equal(await renewChecked(db,origin,{...proof,at:900050},900010),0);
    assert.equal((await db.prepare("SELECT verified FROM directory WHERE listing=?").bind(listing).first()).verified,900000);
    assert.equal(await renewChecked(db,origin,{key:"seoul",at:900001}),0);
    await db.prepare("UPDATE directory SET url=? WHERE listing=?").bind(url+"-wrong",listing).run();
    assert.equal(await renewChecked(db,origin,{...proof,at:900010}),0);
  }
  const newBranch='<a href="https://resy.com/cities/new-york-ny/venues/sushi-seki-23rd">Chelsea</a>';
  assert.equal(groupBranches(groups[0],newBranch+newBranch).length,1);
  assert.equal(groupBranches(groups[0],newBranch.replace("new-york-ny","los-angeles")).length,0);
  assert.equal(groupBranches(groups[0],"<!--"+newBranch+"-->").length,0);
  const source="https://example.org/demo";
  const loadFeed=async()=>1;
  const task=async t=>refreshDue(db,t,[[source,loadFeed]]);
  assert.equal(await task(900000),1);
  assert.equal(await task(900001),0);
  assert.equal(await task(900000+86400),1);
  assert.equal((await db.prepare("SELECT outcome FROM directory_diagnostic WHERE origin=?").bind(source).first()).outcome,"parsed");
  // A delayed origin read cannot publish after a newer claim has completed.
  // Exercise actual D1 batches and explicit deferred barriers, not timers.
  for(const newerFails of [false,true]) {
    const raceOrigin="https://race-"+Number(newerFails)+".example.invalid/";
    const raceScope="race/"+Number(newerFails),originRow=listing=>({listing,provider:"resy",origin:raceOrigin,
      url:raceOrigin+listing,name:listing,cuisine:"Cafe",scope:raceScope});
    const before=2000000,after=before+601;
    let unblock,entered;
    const waiting=new Promise(resolve=>{unblock=resolve}),started=new Promise(resolve=>{entered=resolve});
    const doc=()=>new Response("<html></html>",{headers:{"Content-Type":"text/html"}});
    // Retain an independently verified prior row, so failure is not deletion.
    await refreshPage(db,before-10,raceOrigin,"*",()=>[originRow("prior-"+Number(newerFails))],async()=>doc());
    const previous=refreshDue(db,before,[[raceOrigin,()=>refreshPage(db,before,raceOrigin,"*",
      ()=>[originRow("late-"+Number(newerFails))],async()=>{entered();await waiting;return doc()})]]);
    await started;
    const newer=await refreshDue(db,after,[[raceOrigin,()=>refreshPage(db,after,raceOrigin,"*",
      ()=>[originRow("new-"+Number(newerFails))],async()=>newerFails?new Response(null,{status:503}):doc())]]);
    assert.equal(newer,newerFails?0:1);
    unblock();
    assert.equal(await previous,0);
    const diag=await db.prepare("SELECT checked,outcome FROM directory_diagnostic WHERE origin=?").bind(raceOrigin).first();
    assert.equal(diag.checked,after);
    assert.equal(diag.outcome,newerFails?"http_503":"parsed");
    const rows=(await directory(db,raceScope,after+1,true,true)).flatMap(g=>g.rows);
    assert.deepEqual(rows.map(r=>r.listing),newerFails?[]:["new-0"]);
    assert.equal(await db.prepare("SELECT listing FROM directory WHERE listing=?").bind("late-"+Number(newerFails)).first(),null);
    const prior=await db.prepare("SELECT verified FROM directory WHERE listing=?").bind("prior-"+Number(newerFails)).first();
    assert.equal(prior.verified,before-10);
  }
  const redirect=location=>new Response(null,{status:308,headers:{location}});
  const canonical=await officialPage("https://www.example.org/",async site=>
    site==="https://example.org/home"?page():redirect("https://example.org/home"));
  assert.equal(canonical.status,200);
  for(const url of ["http://example.org/","https://example.org.invalid/","https://admin@example.org/",
                    "https://example.org:444/","https://example.org/?new=1"]) {
    let calls=0;
    await assert.rejects(officialPage("https://example.org/",async()=>{calls++;return redirect(url);}),/redirect_denied/);
    assert.equal(calls,1);
  }
  await assert.rejects(officialPage("https://example.org/",async()=>redirect("/again")),/redirect_loop/);
  console.log("pool invariants OK");
} finally {
  await local.dispose();
  rmSync(dir,{recursive:true,force:true});
}
