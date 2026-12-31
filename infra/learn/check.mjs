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
const panel={providers:make(manifest.providers,"ok"),menus:make(manifest.sources,menu(["Steak","Pie"])),
  quality:make(manifest.cases,{count:5,base:1,menu_titles:1,delivery:0,options:1,location:4,distinct_urls:5,
    branches:[{provider:"kakao",id:"123",title:"Pie",basis:"menu",rank:1}]})};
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
assert.equal((await (await request("claim")).json()).pending,false);
assert.equal((await request("complete",{...job,...panel,providers:{}})).status,400);
assert.equal((await request("complete",{...job,...panel})).status,200);
assert.equal((await request("complete",{...job,...panel})).status,409);
assert.equal(db.prepare("SELECT count(*) n FROM candidates").get().n,13);
assert.equal(db.prepare("SELECT count(*) n FROM revisions").get().n,7);
const report=JSON.parse(db.prepare("SELECT report FROM daily").get().report);
assert.equal(report.providers.kakao,"timeout");
assert.equal(report.errors,1);
panel.providers.kakao="ok";
assert.ok(report.gaps.some(g=>g.reason==="temperature"));
assert.equal(report.gaps.filter(g=>g.reason==="missing_title").length,26);
db.exec("UPDATE daily SET day='2000-01-01'; UPDATE revisions SET day='2000-01-01'");
await plan(env,now,false);
const again=await (await request("claim")).json();
panel.menus=make(manifest.sources,{digest:menu(["Steak","Pie"]).digest});
panel.menus[manifest.sources[0]]=menu(["Steak","Tart"]);
panel.menus[manifest.sources[1]]={error:"review"};
const result=await (await request("complete",{...again,...panel})).json();
assert.equal(result.errors,1);
assert.equal(result.sources[manifest.sources[0]].added,1);
assert.equal(result.sources[manifest.sources[0]].removed,1);
assert.equal(db.prepare("SELECT count(*) n FROM revisions").get().n,8);
assert.equal(db.prepare("SELECT titles FROM menus WHERE source=?").get(manifest.sources[1]).titles,'["Steak","Pie"]');
console.log("Dispatch, lease, report, candidate and delta checks passed");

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
db.prepare("UPDATE daily SET report=? WHERE day=?").run(JSON.stringify(sample),day);
const publish=await release("/evaluate",env.DB,day,{...positive,revision:0});
assert.equal((await publish.json()).decision,"publish");
assert.equal((await (await release("/menus",env.DB,day)).json()).entries[id].title,"土俗村参鸡汤");
const tomorrow=new Date(now+86400000).toISOString().slice(0,10);
delete sample.day;
db.prepare("INSERT INTO daily(day,scheduled,completed,report) VALUES (?,?,?,?)").run(tomorrow,now,now,JSON.stringify(sample));
const back=await release("/evaluate",env.DB,tomorrow,{day:tomorrow,revision:1,verified:{},missing:[id]});
assert.equal((await back.json()).decision,"rollback");
assert.deepEqual((await (await release("/menus",env.DB,tomorrow)).json()).entries,{});
console.log("Paired panel, promotion, rejection, withdrawal and restored serving checks passed");
const getFeed=(path,headers={})=>worker.fetch(new Request("https://example.org/"+path,{headers}),env);
const vocab=await getFeed("v2/food");
assert.equal((await getFeed("v2/food",{"If-None-Match":vocab.headers.get("ETag")})).status,304);
import {trendDay} from "./trends.mjs";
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
console.log("Unified vocabulary and market feeds passed");
