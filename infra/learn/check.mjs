import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import worker,{plan} from "./worker.mjs";
import manifest from "./manifest.json" with {type:"json"};

const db=new DatabaseSync(":memory:");
db.exec(readFileSync(new URL("./schema.sql",import.meta.url),"utf8"));
const env={LEARN_KEY:crypto.randomUUID(),DB:{
  prepare(sql) {
    const stmt=db.prepare(sql);
    return {bind(...values) {
      return {first:()=>stmt.get(...values),all:()=>({results:stmt.all(...values)}),
        run:()=>({meta:stmt.run(...values)})};
    },first:()=>stmt.get(),all:()=>({results:stmt.all()})};
  },
  batch:ops=>ops.map(op=>op.run())
}};
const pair=await crypto.subtle.generateKey({name:"RSASSA-PKCS1-v1_5",hash:"SHA-256",
  modulusLength:2048,publicExponent:new Uint8Array([1,0,1])},true,["sign","verify"]);
env.APP_PKCS8=Buffer.from(await crypto.subtle.exportKey("pkcs8",pair.privateKey)).toString("base64");
const now=Date.now();
const request=(path,data={},auth=env.LEARN_KEY)=>{
  const body=JSON.stringify(data);
  return worker.fetch(new Request("https://example.org/"+path,{method:"POST",body,
    headers:{Authorization:"Bearer "+auth,"Content-Length":String(Buffer.byteLength(body))}}),env);
};
const make=(keys,value)=>Object.fromEntries(keys.map(k=>[k,value]));
const menu=titles=>({titles,digest:createHash("sha256").update(JSON.stringify(titles)).digest("hex")});
const prohibitedTitle="UNLICENSED_TITLE_SENTINEL";
const prohibitedBranch="UNLICENSED_BRANCH_SENTINEL";
const panel={providers:make(manifest.providers,"ok"),menus:make(manifest.sources,menu([prohibitedTitle])),
  quality:make(manifest.cases,{count:5,base:1,menu_titles:1,delivery:0,options:1,location:4,distinct_urls:5,
    branches:[{provider:"kakao",id:prohibitedBranch,title:prohibitedTitle,basis:"menu",rank:1}]})};
assert.equal((await request("claim",{},"bad")).status,401);
await plan(env,now,true,async(url,opts)=>{
  if(url.endsWith("/access_tokens")) {
    const [header,payload,signature]=opts.headers.Authorization.slice(7).split(".");
    assert.ok(await crypto.subtle.verify("RSASSA-PKCS1-v1_5",pair.publicKey,Buffer.from(signature,"base64url"),
      Buffer.from(header+"."+payload)));
    assert.deepEqual(JSON.parse(opts.body),{repositories:["tabetai"],permissions:{actions:"write"}});
    return Response.json({token:"ephemeral",permissions:{actions:"write"}});
  }
  assert.equal(opts.headers.Authorization,"Bearer ephemeral");
  assert.ok(url.endsWith("/platform-apis.yml/dispatches"));
  assert.equal(JSON.parse(opts.body).ref,"main");
  return new Response(null,{status:204});
});
panel.providers.kakao="timeout";
const job=await (await request("claim")).json();
assert.ok(job.lease);
assert.deepEqual(job.cases,manifest.cases);
assert.deepEqual(job.providers,manifest.providers);
assert.deepEqual(job.sources,[]);
assert.deepEqual(job.prior,{});
assert.equal(job.aggregate_only,true);
assert.equal((await (await request("claim")).json()).pending,false);
assert.equal((await request("complete",{...job,...panel,providers:{}})).status,400);
assert.equal((await request("complete",null)).status,400);
const caseKey=manifest.cases[0],goodRow=panel.quality[caseKey];
for(const bad of [null,[],"bad",{...goodRow,seconds:-1},{...goodRow,seconds:2701},
  {...goodRow,seconds:"1"},{error:{private:prohibitedTitle}}]) {
  assert.equal((await request("complete",{...job,...panel,quality:{...panel.quality,[caseKey]:bad}})).status,400);
}
assert.equal(db.prepare("SELECT completed FROM daily WHERE day=?").get(job.day).completed,null);
// Request starts under a valid lease but the body arrives after its expiry.
// Freeze the clock and release the body explicitly, without sleeping.
const originalClock=Date.now;
let clock=originalClock(),releaseBody;
const delayedBytes=new TextEncoder().encode(JSON.stringify({...job,...panel}));
const delayedBody=new ReadableStream({start(controller){releaseBody=()=>{controller.enqueue(delayedBytes);controller.close()}}});
try {
  Date.now=()=>clock;
  const delayed=worker.fetch(new Request("https://example.org/complete",{method:"POST",body:delayedBody,duplex:"half",
    headers:{Authorization:"Bearer "+env.LEARN_KEY,"Content-Length":String(delayedBytes.byteLength)}}),env);
  clock+=46*60000;
  releaseBody();
  assert.equal((await delayed).status,409);
} finally { Date.now=originalClock; }
assert.equal(db.prepare("SELECT completed FROM daily WHERE day=?").get(job.day).completed,null);
assert.equal((await request("complete",{...job,...panel})).status,200);
assert.equal((await request("complete",{...job,...panel})).status,409);
for(const table of ["candidates","menus","revisions","learning_release"])
  assert.equal(db.prepare("SELECT count(*) n FROM "+table).get().n,0);
const persisted=db.prepare("SELECT report FROM daily").get().report;
assert.ok(!persisted.includes(prohibitedTitle)&&!persisted.includes(prohibitedBranch)&&!persisted.includes('"branches"'));
const report=JSON.parse(db.prepare("SELECT report FROM daily").get().report);
assert.equal(report.providers.kakao,"timeout");
assert.equal(report.errors,1);
panel.providers.kakao="ok";
assert.ok(report.gaps.some(g=>g.reason==="temperature"));
assert.equal(report.gaps.filter(g=>g.reason==="missing_title").length,manifest.cases.length);
assert.equal(report.titleEvidence,"source_rights_unverified");
assert.equal(report.candidates,0);
assert.equal(report.quality[manifest.cases[0]].menu_titles,1);
const healthReply=()=>worker.fetch(new Request("https://example.org/health"),env);
assert.equal((await healthReply()).status,200);
const reportReply=()=>worker.fetch(new Request("https://example.org/report",{headers:{Authorization:"Bearer "+env.LEARN_KEY}}),env);
for(const invalid of ["broken","{}",JSON.stringify({...report,quality:{}}),JSON.stringify({...report,errors:report.errors+1}),JSON.stringify({...report,gaps:[]})]) {
  db.prepare("UPDATE daily SET report=?").run(invalid);
  const status=await healthReply();
  assert.equal(status.status,503);
  assert.equal((await status.json()).stale,true);
  assert.equal(db.prepare("SELECT report FROM daily").get().report,invalid);
  const rows=await (await reportReply()).json();
  assert.equal(rows[0].status,"invalid_report");
}
db.prepare("UPDATE daily SET report=?").run(persisted);
assert.equal((await healthReply()).status,200);
db.exec("UPDATE daily SET day='2000-01-01'");
await plan(env,now,false);
const again=await (await request("claim")).json();
panel.menus={}; // The new client never requests or sends title source data.
const result=await (await request("complete",{...again,...panel})).json();
assert.equal(result.errors,0);
assert.equal(result.sources[manifest.sources[0]].state,"withheld_rights");
assert.equal(result.totals[manifest.cases[0].split("/")[0]+"/search"].titles,3);
for(const table of ["candidates","menus","revisions","learning_release"])
  assert.equal(db.prepare("SELECT count(*) n FROM "+table).get().n,0);
console.log("Dispatch, lease, count-only report and denied title retention checks passed");

const {evaluate,release}=await import("./release.mjs");
const day=new Date(now).toISOString().slice(0,10);
const sample=structuredClone(report);
sample.day=day;
sample.providers.naver="ok";
const id="KR/naver/321/삼계탕";
const paired=Object.fromEntries(manifest.cases.map(k=>[k,[1,k.startsWith("KR/삼계탕/")?2:1]]));
const positive={day,paired,verified:{[id]:"土俗村参鸡汤"},missing:[],reads:1};
for(const action of ["search","recommend"]) {
  sample.quality["KR/삼계탕/"+action].branches=[{branch:"KR/naver/321",rank:1}];
}
const first=evaluate(sample,{},positive);
assert.equal(first.decision,"publish");
assert.equal(evaluate(sample,{}, {...positive,paired:{}}).decision,"hold");
assert.equal(first.evaluation.metrics["KR/recommend"].after,first.evaluation.metrics["KR/recommend"].before+1);
assert.equal(evaluate(sample,first.entries,positive).decision,"hold");
const negative=evaluate(sample,first.entries,{day,verified:{},missing:[id]});
assert.equal(negative.decision,"rollback");
assert.deepEqual(negative.entries,{});
assert.equal(evaluate(sample,{}, {...positive,verified:{[id]:"아메리카노"}}).decision,"hold");
const failed=structuredClone(sample);
failed.quality["TW/牛肉麵/search"]={error:"trial_failed"};
assert.equal(evaluate(failed,{},positive).decision,"hold");
for(const [market,provider,term,title,invalid] of [
  ["JP","tabelog","ラーメン","らーめん","ラーメン sauce"],
  ["JP","tabelog","焼鳥","焼き鳥","焼き鳥風味"],
  ["US","opentable","burger","hamburger","burger sauce"],
  ["TW","inline","滷肉飯","魯肉飯","滷肉飯套餐"],
  ["TW","inline","牛肉麵","風味牛肉麵","牛肉麵風味洋芋片"],
  ["TW","inline","牛肉麵","牛肉麵","不提供牛肉麵"],
  ["TW","inline","牛肉麵","牛肉麵","牛肉麵 不供應"],
  ["US","opentable","Buffalo wings","No. 1 Buffalo Wings","No Buffalo Wings"],
  ["US","opentable","Buffalo wings","Buffalo Wings","Buffalo Wings unavailable"],
  ["KR","naver","아이스 아메리카노","No sugar Iced Americano","No Iced Americano"],
  ...["없음","맛 젤리","판매 종료","미판매","제공 안 함"].map(suffix=>
    ["KR","naver","아이스 아메리카노","아이스 아메리카노 (설탕 없음)","아이스 아메리카노 "+suffix])]) {
  const test=structuredClone(sample);
  const branch=market+"/"+provider+"/sample";
  const key=branch+"/"+term;
  for(const action of ["search","recommend"]) test.quality[market+"/"+term+"/"+action].branches=[{branch,rank:1}];
  const counts=Object.fromEntries(manifest.cases.map(k=>[k,[1,k.startsWith(market+"/"+term+"/")?2:1]]));
  const accepted=evaluate(test,{}, {day,paired:counts,verified:{[key]:title},missing:[]});
  assert.equal(accepted.decision,"publish");
  assert.equal(accepted.entries[key].title,title);
  assert.equal(evaluate(test,{}, {day,paired:counts,verified:{[key]:invalid},missing:[]}).decision,"hold");
  // A previously accepted false title is neither served by the current
  // release nor counted in its new evidence baseline.
  assert.deepEqual(evaluate(test,{[key]:{title:invalid,day}},
    {day,verified:{},missing:[]}).entries,{});
}
// Seed historical pre-gate rows only in the isolated in-memory fixture.
sample.quality["KR/삼계탕/search"].branches=[{branch:prohibitedBranch,title:prohibitedTitle,rank:1}];
sample.unknown=prohibitedTitle;
sample.sources={[manifest.sources[0]]:{titles:[prohibitedTitle]}};
db.prepare("UPDATE daily SET report=? WHERE day=?").run(JSON.stringify(sample),day);
db.prepare("INSERT INTO learning_release(day,decision,entries,evaluation) VALUES(?,?,?,?)")
  .run(day,"publish",JSON.stringify({[id]:{title:prohibitedTitle,day}}),JSON.stringify({unknown:prohibitedTitle}));
db.prepare("INSERT INTO revisions(source,day,digest,added,removed) VALUES(?,?,?,?,?)")
  .run(manifest.sources[0],day,"0".repeat(64),JSON.stringify([prohibitedTitle]),"[]");
const publish=await release("/evaluate",env.DB,day,{...positive,revision:1});
assert.equal((await publish.json()).reason,"source_rights_unverified");
const publicFeed=await release("/menus",env.DB,day);
assert.equal(publicFeed.headers.get("Cache-Control"),"private, no-store");
assert.deepEqual((await publicFeed.json()).entries,{});
const learning=await (await release("/learning",env.DB,day)).json();
assert.equal(learning.count,0);
assert.equal(learning.decision,"withheld_rights");
for(const path of ["study","simulate-withdrawal","retry-learning","evaluate"]) {
  const response=await request(path,positive);
  const body=await response.json();
  assert.equal(body.pending,false,path);
  assert.equal(body.reason,"source_rights_unverified",path);
  assert.ok(!JSON.stringify(body).includes(prohibitedTitle),path);
}
const historical=await worker.fetch(new Request("https://example.org/report",
  {headers:{Authorization:"Bearer "+env.LEARN_KEY}}),env);
const historicalBody=await historical.text();
assert.equal(historical.status,200);
assert.ok(!historicalBody.includes(prohibitedTitle)&&!historicalBody.includes(prohibitedBranch)&&!historicalBody.includes('"branches"'));
assert.ok(JSON.parse(historicalBody).some(row=>row.quality[manifest.cases[0]].menu_titles===1));
const changes=await worker.fetch(new Request("https://example.org/changes",
  {headers:{Authorization:"Bearer "+env.LEARN_KEY}}),env);
assert.deepEqual(await changes.json(),[]);
assert.equal(db.prepare("SELECT count(*) n FROM learning_release").get().n,1);
assert.equal(db.prepare("SELECT count(*) n FROM revisions").get().n,1);
console.log("Offline evaluator and historical rights-denied release/read gates passed");
const getFeed=(path,headers={})=>worker.fetch(new Request("https://example.org/"+path,{headers}),env);
assert.equal((await getFeed("v2/food")).status,401);
assert.equal((await getFeed("v3/recipes")).status,404);
import {trendDay,publishTrends,readTrends} from "./trends.mjs";
assert.equal(trendDay(Date.parse("2026-12-31T14:59:59Z")),"2026-12-31");
assert.equal(trendDay(Date.parse("2026-12-31T15:00:00Z")),"2027-01-01");
const feed={schema_version:1,market:"TW",learned:trendDay(now),expires:trendDay(now+45*86400000),trends:[]};
assert.equal((await request("trends",feed,"wrong")).status,401);
assert.equal((await request("trends",{...feed,market:"XX"})).status,400);
assert.equal((await request("trends",feed)).status,200);
const older={...feed,learned:trendDay(now-86400000),expires:trendDay(now+44*86400000)};
assert.equal((await (await request("trends",older)).json()).updated,false);
assert.deepEqual(await (await getFeed("trends/tw")).json(),feed);
assert.equal((await getFeed("trends/us")).status,404);
const trendRow={dish:"麻辣燙",searches:2,parts:[1.6,2.2,2.3],of_peak:0.8};
for(const bad of [{...feed,private_blob:prohibitedTitle},{...feed,waiting:[]},
  {...feed,learned:"2026-02-30",expires:"2026-04-16"},
  {...feed,trends:[{...trendRow,branch_title:prohibitedTitle}]},
  {...feed,trends:[{...trendRow,dish:"https://example.invalid/private"}]},
  {...feed,trends:[{...trendRow,parts:[2,2,0]}]},
  {...feed,trends:[{...trendRow,source:"datalab"}]},
  {...feed,trends:[trendRow,trendRow]},
  {...feed,trends:[null]}]) assert.equal((await request("trends",bad)).status,400);
assert.deepEqual(await (await getFeed("trends/tw")).json(),feed);
const impossible={...feed,learned:"2026-02-30",expires:"2026-04-16"};
const impossibleBody=JSON.stringify(impossible);
assert.equal((await publishTrends(new Request("https://example.invalid/trends",{method:"POST",body:impossibleBody,
  headers:{"Content-Length":String(Buffer.byteLength(impossibleBody))}}),env.DB,"2026-03-03")).status,400);
for(const size of [1,65537,-1,NaN]) {
  const req=new Request("https://example.invalid/trends",{method:"POST",body:JSON.stringify(feed),headers:{"Content-Length":String(size)}});
  assert.equal((await publishTrends(req,env.DB,trendDay(now))).status,400);
}
assert.equal((await request("trends",{...feed,trends:[trendRow]})).status,200);
const history={...feed,trends:[{...trendRow,private_blob:prohibitedTitle}],unknown:prohibitedTitle};
const historyBytes=JSON.stringify(history);
db.prepare("UPDATE food_trends SET payload=? WHERE market='TW'").run(historyBytes);
const projected=await (await getFeed("trends/tw")).json();
assert.deepEqual(projected,{...feed,trends:[trendRow]});
assert.equal(db.prepare("SELECT payload FROM food_trends WHERE market='TW'").get().payload,historyBytes);
db.prepare("UPDATE food_trends SET payload=? WHERE market='TW'").run(JSON.stringify({...feed,trends:[{dish:"麻辣燙",searches:2}]}));
assert.equal((await getFeed("trends/tw")).status,404);
assert.equal((await getFeed("trends/tw")).headers.get("Cache-Control"),"no-store");
// Verify all four authored feed shapes (including real JP waiting rows and
// empty US publication) against a fixed source day, not the machine clock.
for(const market of ["JP","TW","KR","US"]) {
  const authored=JSON.parse(readFileSync(new URL(`../../editorial/food-authoring/context/food-trends-${market.toLowerCase()}.json`,import.meta.url),"utf8"));
  const saved=JSON.stringify(authored);
  const trendDb=new DatabaseSync(":memory:");
  trendDb.exec(readFileSync(new URL("./schema.sql",import.meta.url),"utf8"));
  const d={prepare(sql){const stmt=trendDb.prepare(sql); return {bind(...v){return {run:()=>({meta:stmt.run(...v)}),first:()=>stmt.get(...v)}}}}};
  const localWrite=payload=>{const body=JSON.stringify(payload);return publishTrends(new Request("https://example.invalid/trends",{method:"POST",body,headers:{"Content-Length":String(Buffer.byteLength(body))}}),d,authored.learned)};
  assert.equal((await localWrite(authored)).status,200,market);
  assert.deepEqual(await (await readTrends(d,market,authored.learned)).json(),authored,market);
  assert.equal((await readTrends(d,market,authored.expires)).headers.get("Cache-Control"),"public, max-age=0, must-revalidate");
  assert.equal((await readTrends(d,market,"9999-12-31")).status,404);
  if(market==="JP") {
    const damaged={...authored,waiting:[{...authored.waiting[0],extra:prohibitedTitle},...authored.waiting.slice(1)]};
    assert.equal((await localWrite(damaged)).status,400);
    trendDb.prepare("UPDATE food_trends SET payload=? WHERE market='JP'").run(JSON.stringify(damaged));
    assert.deepEqual(await (await readTrends(d,"JP",authored.learned)).json(),authored);
  }
  assert.equal(JSON.stringify(authored),saved);
  trendDb.close();
}
console.log("Retired vocabulary routes, strict trend publication and historical projection passed");

import {branches} from "./knowledge.mjs";
const group=(provider,slug)=>({provider,rows:[{listing:'sg-nalan-'+provider+'-'+slug,name:'Nalan',url:'https://example.org/'+provider+'/'+slug}]});
const joined=branches("SG","singapore",[group("eatigo","city-hall"),group("hungry_hub","city-hall"),group("eatigo","little-india")],[]);
assert.equal(joined.length,2);
assert.equal(joined[0].links.length,2);
for(const file of ["pool/schema","pool/lifecycle","index/schema"])
  db.exec(readFileSync(new URL("../"+file+".sql",import.meta.url),"utf8"));
env.POOL=env.INDEX=env.DB;
db.exec(`INSERT INTO directory VALUES('CA/toronto/1/all/any/1','resy','a','https://example.org/','https://resy.com/a','One','Cafe',unixepoch(),0,1,1)`);
const places=async()=> (await (await getFeed("v3/index/CA/toronto")).json()).branches.length;
assert.equal(await places(),1);
db.exec("UPDATE directory SET enabled=0");
assert.equal(await places(),0);
db.exec(`INSERT INTO venues VALUES('CA','b','Two','toronto','resy','https://resy.com/b')`);
assert.equal(await places(),0);
db.exec(`INSERT INTO index_grants VALUES('CA','resy','directory','b','https://resy.com/b','review','none-required',0,unixepoch()+1000,NULL,1,1,1,1,1)`);
assert.equal(await places(),1);
db.exec("UPDATE index_grants SET revoked_at=unixepoch()");
assert.equal(await places(),0);
// Stale rows may remain visible in the Pool, but pre-ranking eligibility
// must stop them displacing a verified branch from the Learn directory.
const {directory}=await import("../pool/public-directory.mjs");
const scope="CA/fixture/1/all/any/1",nowSeconds=Math.floor(now/1000);
const add=db.prepare("INSERT INTO directory(scope,provider,listing,origin,url,name,cuisine,verified,deadline) VALUES(?,?,?,?,?,?,?,?,0)");
const health=db.prepare("INSERT INTO directory_health VALUES(?,?,?,?,?,?,?)");
for(let i=0;i<81;i++) {
  const listing="fixture-"+i,stale=i<80;
  add.run(scope,"resy",listing,"https://example.invalid/","https://example.invalid/"+listing,listing,"Cafe",nowSeconds-(stale?1:2));
  if(stale) health.run(listing,1,nowSeconds,nowSeconds,1,1,0);
}
const poolRows=(await directory(env.POOL,scope,nowSeconds,true))[0].rows;
assert.equal(poolRows.length,80);
assert.ok(poolRows.every(row=>row.link_status==="stale"));
const learnRows=(await (await getFeed("v3/index/CA/fixture")).json()).branches;
assert.equal(learnRows.length,1);
assert.equal(learnRows[0].name,"fixture-80");
assert.equal((await request("v3/scan",{},"wrong")).status,401);
assert.equal((await request("v3/scan",{platforms:{resy:[1,1,3,1,0]},foods:{},areas:{"CA/toronto":[1,1]}})).status,200);
const knowledge=await (await getFeed("v3/knowledge")).json();
assert.equal(knowledge.schema,3);
assert.equal(knowledge.foodRelease.schema,2);
assert.equal(knowledge.markets.length,14);
assert.equal(knowledge.foods,226);
assert.equal(knowledge.recipes,202);
assert.equal(Object.hasOwn(knowledge.feeds,"food"),false);
assert.equal(Object.hasOwn(knowledge.feeds,"recipes"),false);
assert.equal(Object.hasOwn(knowledge.feeds,"menus"),false);
assert.equal(knowledge.menuTitleEvidence,"source_rights_unverified");
assert.equal((await request("v3/scan",{platforms:{resy:[1,1,3,1,0]},foods:{"KR/samgyetang":[1]},areas:{"CA/toronto":[1,1]}})).status,200);
assert.equal((await request("v3/scan",{platforms:{resy:[1,1,3,1,0]},foods:{"KR/not_a_core_id":[1]},areas:{"CA/toronto":[1,1]}})).status,400);
const scoped={platforms:{resy:[1,1,3,0,0]},foods:{},areas:{"CA/toronto":[1,1]},
  menuDetails:{resy:{state:"linkOnly",items:0,photos:0,links:1,source_rows:0,priced:0,categorized:0,described:0,noted:0,variant_rows:0}}};
assert.equal((await request("v3/scan",scoped)).status,200);
assert.equal((await (await getFeed("v3/knowledge")).json()).scan.menuDetails.resy.state,"linkOnly");
assert.equal((await (await getFeed("v3/knowledge")).json()).scan.menuDetails.resy.source_rows,0);
assert.equal((await request("v3/scan",{...scoped,menuDetails:{resy:{state:"linkOnly",items:3,photos:0,links:1}}})).status,400);

// A same-day public scan can prove its exact generated-release provenance;
// historic unmarked scans and wrong-digest submissions never gain the marker.
assert.equal(Object.hasOwn((await (await getFeed("v3/knowledge")).json()).scan,"scanContract"),false);
const marked={...scoped,scanContract:1,semantic_sha256:knowledge.foodRelease.semantic_sha256};
for(const invalid of [{...marked,scanContract:true},{...marked,semantic_sha256:"0".repeat(64)},
  {...scoped,scanContract:1},{...scoped,semantic_sha256:marked.semantic_sha256}])
  assert.equal((await request("v3/scan",invalid)).status,400);
assert.equal((await request("v3/scan",marked)).status,200);
const scanned=(await (await getFeed("v3/knowledge")).json()).scan;
assert.equal(scanned.scanContract,1);
assert.equal(scanned.semantic_sha256,knowledge.foodRelease.semantic_sha256);
const storedScan=db.prepare("SELECT summary FROM knowledge_scan").get().summary;
for(const invalid of [{...marked,private_blob:prohibitedTitle},{...marked,platforms:[]},
  {...marked,foods:12},{...marked,areas:{"CA/private_branch":[1,1]}},
  {...marked,platforms:{resy:[1,1,10,0,0]}},{...marked,platforms:{resy:[1,1,3,1,2]}},
  {...marked,platforms:{...marked.platforms,private_branch:[0,0,0,0,0]}},
  {...marked,menuDetails:{resy:{...marked.menuDetails.resy,private_url:prohibitedTitle}}}])
  assert.equal((await request("v3/scan",invalid)).status,400);
assert.equal(db.prepare("SELECT summary FROM knowledge_scan").get().summary,storedScan);
// Historical fields and unknown scope keys never reach public metadata.
const oldScan={...marked,day:"wrong",private_blob:prohibitedTitle,
  semantic_sha256:"0".repeat(64),platforms:{...marked.platforms,private_branch:[0,0,0,0,0]},
  areas:{...marked.areas,"CA/private_branch":[1,1]},
  menuDetails:{resy:{...marked.menuDetails.resy,private_url:prohibitedTitle}}};
const oldScanBytes=JSON.stringify(oldScan);
db.prepare("UPDATE knowledge_scan SET summary=?").run(oldScanBytes);
const oldPublic=await (await getFeed("v3/knowledge")).json();
assert.deepEqual(oldPublic.foodRelease,knowledge.foodRelease);
assert.deepEqual(oldPublic.scan,{...scanned,semantic_sha256:"0".repeat(64)});
assert.equal(db.prepare("SELECT summary FROM knowledge_scan").get().summary,oldScanBytes);
for(const raw of ["broken","{}",JSON.stringify({...marked,platforms:{resy:[1,1,3,0,1]}})]) {
  db.prepare("UPDATE knowledge_scan SET summary=?").run(raw);
  const publicReply=await getFeed("v3/knowledge");
  assert.equal(publicReply.status,200);
  const publicBody=await publicReply.json();
  assert.equal(publicBody.scan,null);
  assert.deepEqual(publicBody.foodRelease,knowledge.foodRelease);
  assert.equal(db.prepare("SELECT summary FROM knowledge_scan").get().summary,raw);
}
console.log("V3 area, grant withdrawal, branch join and strict historical scan passed");
