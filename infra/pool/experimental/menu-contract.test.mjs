import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {gzipSync} from "node:zlib";
import {FIELDS,LIMITS,MemoryObjects,MenuPool} from "./menu-contract.mjs";

const sha=bytes=>createHash("sha256").update(bytes).digest("hex");
const scope=Object.freeze({market:"JP",branch:"https://authored.invalid/branch-a",
  provider:"fixture",source:"https://authored.invalid/book-a",channel:"dine-in",book:"book-a",
  daypart:"lunch",timezone:"Asia/Tokyo"});
const page=(id,disposition)=>({id,sha256:sha("fictional-page-"+id),...(disposition?{disposition}:{})});
const grant=(s=scope,extra={})=>({scope:s,revision:1,synthetic:true,branch_verified:true,
  valid_from:100,valid_until:100_000,fresh_ms:1000,stale_ms:2000,retain:[...FIELDS],display:[...FIELDS],
  derivative:{fields:["name_original"],locales:["en"]},...extra});
const sample=(s=scope,observed=1000,extra={})=>({scope:s,source_locale:"ja",observed_at:observed,
  pages:[page("p1")],categories:[{id:"c1",name_original:"架空選択"}],
  items:[{id:"i1",category_id:"c1",name_original:"架空料理",description_original:"試験用の説明",
    variant_original:"小サイズ",price:{text:"120円〜",currency:"JPY",qualifier:"より"},
    notes_original:["税別との原文注記"],sources:[{page_id:"p1"}]}],...extra});
const inventory=s=>({observed_at:s.observed_at,pages:s.pages});
const emptyCounts={puts:0,gets:0,deletes:0};
const changes=pool=>pool.db.prepare("SELECT total_changes() n").get().n;
const head=pool=>pool.db.prepare("SELECT * FROM menu_contract_heads").get();
const canonical=value=>{
  const ordered=v=>Array.isArray(v)?v.map(ordered):v&&typeof v==="object"?
    Object.fromEntries(Object.keys(v).sort().map(k=>[k,ordered(v[k])])):v;
  return Buffer.from(JSON.stringify(ordered(value))+"\n");
};
class Hooks extends MemoryObjects {
  async put(key,bytes) {
    await super.put(key,bytes);
    if(this.onPut)await this.onPut(key,bytes);
  }
  async get(key) {
    const bytes=await super.get(key);
    return this.onGet?await this.onGet(key,bytes):bytes;
  }
}
function fixture({objects=new Hooks(),rights=grant(),now=1000}={}) {
  const time={now},pool=new MenuPool({objects,clock:()=>time.now});
  if(rights)assert.equal(pool.setGrant(rights).status,"granted");
  return {pool,objects,time};
}
async function publish(pool,snapshot,status="published") {
  const begun=pool.begin(snapshot.scope,inventory(snapshot));assert.equal(begun.status,"leased");
  const result=await pool.publish(begun.lease,{status:"complete",snapshot});
  assert.equal(result.status,status,JSON.stringify(result));return result;
}
test("ungranted, unverified and real-source scopes deny before payload/object operations",async()=>{
  const {pool,objects}=fixture({rights:null});
  assert.equal(pool.begin(scope,{get pages(){throw new Error("must not access")}}).status,"denied");
  assert.equal((await pool.read(scope)).status,"denied");
  assert.equal((await pool.publish("bad",{get snapshot(){throw new Error("must not access")}})).status,"superseded");
  for(const g of [grant(scope,{branch_verified:false}),grant(scope,{synthetic:false}),
    grant({...scope,source:"https://example.org/real"}),grant({...scope,source:"https://authored.invalid/book?token=fixture"}),
    grant({...scope,branch:"https://user@authored.invalid/branch"})])
    assert.equal(pool.setGrant(g).status,"rejected");
  assert.deepEqual(objects.counts,emptyCounts);
  assert.equal(pool.db.prepare("SELECT count(*) n FROM menu_contract_heads").get().n,0);
});

test("source provenance permission required before inspecting or retaining inventory",async()=>{
  for(const right of ["retain","display"]){
    const {pool,objects}=fixture({rights:grant(scope,{[right]:FIELDS.filter(f=>f!=="source_provenance")})});
    const before=changes(pool);
    assert.deepEqual(pool.begin(scope,{get pages(){throw Error("ungranted inventory access");}}),
      {status:"denied",reason:"field_denied"});
    assert.equal(pool.db.prepare("SELECT count(*) n FROM menu_contract_leases").get().n,0);
    assert.equal(pool.db.prepare("SELECT observed_at FROM menu_contract_grants").get().observed_at,null);
    assert.equal(changes(pool),before);assert.deepEqual(objects.counts,emptyCounts);
  }
});

test("canonical original snapshot, one object GET per hit, no DB writes, validated conditional only",async()=>{
  const {pool,objects}=fixture(),snapshot=sample(),published=await publish(pool,snapshot);
  assert.deepEqual(objects.counts,{puts:1,gets:1,deletes:0});
  const metadata=JSON.parse(head(pool).manifest);
  assert.equal(published.etag,'"'+sha(Buffer.from(head(pool).manifest))+'"');
  assert.equal(metadata.object.decoded_sha256,sha(canonical(snapshot)));
  assert.match(metadata.object.key,/^menus\/[0-9a-f]{64}\/1\/1\/[0-9a-f-]{36}\/[0-9a-f]{64}\.json\.gz$/);
  const before=changes(pool);
  const found=await pool.read(scope);
  assert.equal(found.status,"fresh");assert.deepEqual(found.snapshot,snapshot);
  assert.equal(found.observed_at,1000);assert.equal(found.checked_at,1000);
  assert.equal(found.fresh_until,2000);assert.equal(found.expires_at,4000);
  assert.equal(found.object,undefined);assert.equal(found.object_url,undefined);
  const unchanged=await pool.read(scope,{ifNoneMatch:published.etag});
  assert.equal(unchanged.status,"not_modified");assert.equal(unchanged.snapshot,undefined);
  assert.equal(objects.counts.gets,3);assert.equal(changes(pool),before);
  const weak=await pool.read(scope,{ifNoneMatch:"W/"+published.etag});
  assert.equal(weak.status,"fresh");assert.equal(objects.counts.gets,4);
});

test("market, exact branch/provider/source/channel/book/daypart/timezone are separately granted",async()=>{
  const {pool,objects}=fixture();const base=await publish(pool,sample());
  const variants=[{market:"KR"},{branch:"https://authored.invalid/branch-b"},{provider:"fixture-b"},
    {source:"https://authored.invalid/book-b"},{channel:"pickup"},{book:"book-b"},{daypart:"dinner"},{timezone:"Asia/Seoul"}];
  const keys=new Set([JSON.parse(head(pool).manifest).object.key]);
  for(const variant of variants) {
    const other={...scope,...variant},before=objects.counts.gets;
    assert.equal((await pool.read(other,{ifNoneMatch:base.etag})).status,"denied");
    assert.equal(objects.counts.gets,before);
    assert.equal(pool.setGrant(grant(other)).status,"granted");
    await publish(pool,sample(other));
    const found=await pool.read(other);assert.deepEqual(found.snapshot.scope,other);
    const manifests=pool.db.prepare("SELECT manifest FROM menu_contract_heads").all();
    for(const row of manifests)keys.add(JSON.parse(row.manifest).object.key);
  }
  assert.equal(keys.size,variants.length+1);assert.equal(objects.size,variants.length+1);
});

test("retain and display separately required for price; derivative eligibility is not translation",async()=>{
  for(const right of ["retain","display"]) {
    const {pool,objects}=fixture({rights:grant(scope,{[right]:FIELDS.filter(f=>f!=="price")})});
    const s=sample(),lease=pool.begin(scope,inventory(s)).lease;
    assert.deepEqual(await pool.publish(lease,{status:"complete",snapshot:s}),{status:"denied",reason:"field_denied"});
    assert.deepEqual(objects.counts,emptyCounts);
  }
  const {pool,objects}=fixture();await publish(pool,sample());
  const before=objects.counts.gets;
  for(const query of [{targetLocale:"ko",fields:["name_original"]},{targetLocale:"en",fields:["price"]},
    {targetLocale:"en",fields:["description_original"]},{targetLocale:"en"},{fields:["name_original"]}]) {
    assert.equal((await pool.read(scope,query)).status,"denied");
  }
  assert.equal(objects.counts.gets,before);
  const allowed=await pool.read(scope,{targetLocale:"en",fields:["name_original"]});
  assert.deepEqual(allowed.derivative,{targetLocale:"en",fields:["name_original"]});
  assert.equal(allowed.snapshot.items[0].name_original,"架空料理");
  assert.equal(allowed.snapshot.items[0].name_translation,undefined);
});

test("unknown/nested translated/private/raw/normalized-price fields and non-plain objects fail before put",async()=>{
  class HiddenRows extends Array {*[Symbol.iterator](){}}
  const corruptions=[
    s=>s.raw_image="fixture-text",s=>s.items[0].name_translation="not original",
    s=>s.items[0].private_profile="fixture",s=>s.items[0].description_original="https://authored.invalid/private",
    s=>s.items[0].notes_original=["fixture@example.invalid"],s=>s.items[0].price.amount_minor=120,
    s=>s.items[0].sources=[{page_id:"unseen"}],s=>s.items.push(structuredClone(s.items[0])),
    s=>s.categories.push(structuredClone(s.categories[0])),s=>s.scope={...scope,daypart:"dinner"},
    s=>s.items=new HiddenRows(...s.items),s=>s.items=new Proxy(s.items,{}),
    s=>Object.defineProperty(s.items[0],"name_original",{enumerable:true,get(){throw Error("bad getter")}}),
  ];
  for(const corrupt of corruptions){
    const {pool,objects}=fixture(),s=structuredClone(sample()),lease=pool.begin(scope,inventory(s)).lease;
    corrupt(s);assert.equal((await pool.publish(lease,{status:"complete",snapshot:s})).status,"failed");
    assert.deepEqual(objects.counts,emptyCounts);
  }
  const {pool,objects}=fixture({rights:grant(scope,{retain:["source_provenance"],display:["source_provenance"],
    derivative:{fields:[],locales:[]}})});
  const s=sample();s.items=new HiddenRows(...s.items);s.categories=[];
  assert.equal((await pool.publish(pool.begin(scope,inventory(s)).lease,{status:"complete",snapshot:s})).status,"failed");
  assert.deepEqual(objects.counts,emptyCounts);
});

test("complete inventory requires exact ordered page references and independent covered dispositions",async()=>{
  for(const variant of ["unaccounted","changed","wrong_order","notes_missing","rows_on_empty"]){
    const {pool,objects}=fixture(),s=sample();
    s.pages=[page("p1",variant==="rows_on_empty"?"empty":undefined),
      page("p2",variant==="notes_missing"?"notes-only":undefined)];
    const lease=pool.begin(scope,inventory(s)).lease;
    if(variant==="changed")s.pages[1].sha256="0".repeat(64);
    if(variant==="wrong_order")s.pages.reverse();
    assert.equal((await pool.publish(lease,{status:"complete",snapshot:s})).status,"failed",variant);
    assert.deepEqual(objects.counts,emptyCounts);
  }
  const {pool,time}=fixture(),s=sample();
  s.pages.push(page("p2","empty"),page("p3","notes-only"));
  s.page_notes=[{page_id:"p3",notes_original:["架空の原文注記"]}];
  await publish(pool,s);assert.deepEqual((await pool.read(scope)).snapshot,s);
  time.now=1100;
  const empty=sample(scope,1100,{pages:[page("p4","empty")],items:[],categories:[]});
  await publish(pool,empty);assert.deepEqual((await pool.read(scope)).snapshot.items,[]);
});

test("partial/failed checks preserve head but only explicitly allowed stale as-of; cannot replay old observation",async()=>{
  const {pool,objects,time}=fixture(),s=sample(),p=await publish(pool,s);
  time.now=1200;
  const rev=head(pool).revision,before=objects.counts.puts;
  assert.equal(pool.begin(scope,{status:"partial"}).status,"partial");
  assert.equal(head(pool).revision,rev);
  const stale=await pool.read(scope,{ifNoneMatch:p.etag});
  assert.equal(stale.status,"stale");assert.deepEqual(stale.snapshot,s);assert.equal(stale.observed_at,1000);
  assert.equal(pool.begin(scope,inventory(s)).status,"rejected");
  assert.equal(pool.begin(scope,{observed_at:1199,pages:s.pages}).status,"rejected");
  assert.equal(objects.counts.puts,before);
  time.now=1201;const fresh=sample(scope,time.now);await publish(pool,fresh);
  assert.equal((await pool.read(scope)).status,"fresh");
  time.now=2201;assert.equal((await pool.read(scope)).status,"stale");
  time.now=4201;const get=objects.counts.gets;
  assert.equal((await pool.read(scope)).status,"unavailable");assert.equal(objects.counts.gets,get);
  const noStale=fixture({rights:grant(scope,{stale_ms:0})});
  await publish(noStale.pool,sample());
  noStale.time.now=1100;
  const lease=noStale.pool.begin(scope,inventory(sample(scope,1100))).lease;
  assert.equal((await noStale.pool.publish(lease,{status:"failed"})).status,"failed");
  const n=noStale.objects.counts.gets;
  assert.equal((await noStale.pool.read(scope)).status,"unavailable");assert.equal(noStale.objects.counts.gets,n);
});

test("failure watermark exists before first head; equal observation cannot change content or freshness",async()=>{
  const {pool,objects,time}=fixture();
  assert.equal(pool.begin(scope,{status:"failed"}).status,"failed");
  assert.equal(pool.begin(scope,inventory(sample())).status,"rejected");
  time.now=1100;
  const s=sample(scope,1100),p=await publish(pool,s);
  time.now=1200;
  assert.equal((await publish(pool,s,"unchanged")).etag,p.etag);
  assert.equal(head(pool).checked_at,1100);assert.equal(objects.counts.puts,1);
  const conflict=structuredClone(s);conflict.items[0].price.text="別価格";
  const lease=pool.begin(scope,inventory(conflict)).lease;
  assert.deepEqual(await pool.publish(lease,{status:"complete",snapshot:conflict}),
    {status:"failed",reason:"observation_conflict"});
  assert.equal((await pool.read(scope)).status,"stale");
  assert.equal(pool.begin(scope,inventory(s)).status,"rejected");
  time.now=1000;assert.equal((await pool.read(scope)).status,"unavailable");
});

test("pending observation cannot be preempted by older inventory; one lease claim and CAS winner",async()=>{
  const {pool,objects,time}=fixture();
  let release,entered;
  const gate=new Promise(r=>{release=r;}),started=new Promise(r=>{entered=r;});
  const s=sample(),lease=pool.begin(scope,inventory(s)).lease;
  objects.onPut=async()=>{objects.onPut=null;entered();await gate;};
  const pending=pool.publish(lease,{status:"complete",snapshot:s});
  await started;
  assert.equal((await pool.publish(lease,{status:"complete",snapshot:s})).status,"superseded");
  assert.equal(pool.begin(scope,{observed_at:999,pages:s.pages}).status,"rejected");
  assert.equal(objects.counts.deletes,0);
  time.now=1100;const latest=sample(scope,1100);latest.items[0].name_original="別の架空料理";
  await publish(pool,latest);
  release();assert.equal((await pending).status,"superseded");
  assert.equal(objects.size,1);assert.deepEqual((await pool.read(scope)).snapshot,latest);
  assert.equal((await pool.publish(lease,{status:"complete",snapshot:s})).status,"superseded");
});

test("revocation and expiry deny immediately including in-flight stage/read; replacement uses new grant",async()=>{
  const staged=fixture(),s=sample();
  staged.objects.onPut=()=>{staged.pool.revoke(scope,1);};
  assert.equal((await staged.pool.publish(staged.pool.begin(scope,inventory(s)).lease,
    {status:"complete",snapshot:s})).status,"superseded");
  assert.deepEqual(staged.objects.counts,{puts:1,gets:0,deletes:1});
  assert.equal(staged.objects.size,0);
  assert.equal(staged.pool.setGrant(grant()).status,"rejected");
  assert.equal((await staged.pool.read(scope)).status,"denied");
  const reading=fixture();await publish(reading.pool,s);
  reading.objects.onGet=(_key,bytes)=>{reading.pool.revoke(scope,2);return bytes;};
  assert.equal((await reading.pool.read(scope)).status,"denied");
  const before={...reading.objects.counts};
  assert.equal((await reading.pool.read(scope)).status,"denied");
  assert.equal(reading.pool.begin(scope,inventory(s)).status,"denied");
  assert.deepEqual(reading.objects.counts,before);
  // Logical denial is immediate even though a bounded private orphan remains.
  assert.equal(reading.objects.size,1);
  reading.objects.onGet=null;
  assert.equal(reading.pool.setGrant(grant(scope,{revision:2})).status,"rejected");
  assert.equal(reading.pool.setGrant(grant(scope,{revision:3})).status,"granted");
  assert.equal((await reading.pool.read(scope)).status,"unavailable");
  reading.time.now=1100;await publish(reading.pool,sample(scope,1100));
  assert.equal(reading.objects.size,1);
  reading.time.now=100_000;const counts={...reading.objects.counts};
  assert.equal((await reading.pool.read(scope)).status,"denied");assert.deepEqual(reading.objects.counts,counts);
});

test("head change during retrieval rejects old body and stage/verification failure retains prior allowed head",async()=>{
  const {pool,objects,time}=fixture();await publish(pool,sample());
  const original=head(pool).revision;
  time.now=1100;objects.onPut=()=>{throw Error("store interrupted after put");};
  const s=sample(scope,1100),lease=pool.begin(scope,inventory(s)).lease;
  assert.equal((await pool.publish(lease,{status:"complete",snapshot:s})).status,"failed");
  assert.equal(head(pool).revision,original);assert.equal(objects.size,1);
  assert.equal((await pool.read(scope)).status,"stale");
  objects.onPut=null;time.now=1200;
  objects.onGet=()=>Buffer.from("not gzip");
  const broken=sample(scope,1200);
  assert.equal((await pool.publish(pool.begin(scope,inventory(broken)).lease,{status:"complete",snapshot:broken})).status,"failed");
  assert.equal(head(pool).revision,original);assert.equal(objects.size,1);
  objects.onGet=null;time.now=1300;
  objects.onGet=async(_key,body)=>{
    objects.onGet=null;await publish(pool,sample(scope,1300));return body;
  };
  assert.equal((await pool.read(scope)).status,"unavailable");
  assert.equal((await pool.read(scope)).status,"fresh");
});

test("read rejects missing or corrupt bytes, oversized manifest, bounded gzip bomb/trailing members",async()=>{
  const {pool,objects}=fixture(),s=sample();await publish(pool,s);
  const row=head(pool),manifest=JSON.parse(row.manifest),valid=await objects.get(manifest.object.key);
  for(const body of [null,Buffer.from("corrupt"),Buffer.alloc(LIMITS.compressed+1)]) {
    objects.onGet=()=>body;
    assert.equal((await pool.read(scope)).status,"unavailable");
  }
  objects.onGet=null;
  const before=objects.counts.gets;
  pool.db.prepare("UPDATE menu_contract_heads SET manifest=?").run(" ".repeat(LIMITS.manifest+1));
  assert.equal((await pool.read(scope)).status,"unavailable");assert.equal(objects.counts.gets,before);
  for(const body of [Buffer.concat([valid,gzipSync(Buffer.alloc(0))]),
    Buffer.concat([valid,Buffer.from([0,0])]),gzipSync(Buffer.alloc(LIMITS.decoded+1,65))]) {
    const poisoned=structuredClone(manifest),digest=sha(body);
    poisoned.object.size=body.length;poisoned.object.sha256=digest;
    poisoned.object.key=manifest.object.key.replace(manifest.object.sha256,digest);
    pool.db.prepare("UPDATE menu_contract_heads SET manifest=?").run(canonical(poisoned).toString());
    objects.onGet=()=>body;
    assert.equal((await pool.read(scope)).status,"unavailable");
  }
  pool.db.prepare("UPDATE menu_contract_heads SET manifest=?").run(row.manifest);
  objects.onGet=null;assert.equal((await pool.read(scope)).status,"fresh");
});

test("item/page/decoded/compressed and object capacity limits fail closed",async()=>{
  const excessive=(
    n,desc=()=>"fixture text"
  )=>sample(scope,1000,{items:Array.from({length:n},(_,i)=>({id:"i"+i,name_original:"Fixture "+i,
    description_original:desc(i),sources:[{page_id:"p1"}]})),categories:[]});
  for(const s of [excessive(LIMITS.items+1),
    excessive(LIMITS.items,()=> "x".repeat(2048)),
    excessive(600,i=>Array.from({length:31},(_,j)=>sha("fixture-entropy-"+i+"-"+j)).join(""))]) {
    const {pool,objects}=fixture(),lease=pool.begin(scope,inventory(s)).lease;
    assert.equal((await pool.publish(lease,{status:"complete",snapshot:s})).status,"failed");
    assert.deepEqual(objects.counts,emptyCounts);
  }
  const {pool,objects}=fixture();
  assert.equal(pool.begin(scope,{observed_at:1000,pages:Array.from({length:LIMITS.pages+1},(_,i)=>page("p"+i))}).status,"rejected");
  assert.deepEqual(objects.counts,emptyCounts);
  const bounded=fixture({objects:new MemoryObjects({maxObjects:1})});
  await publish(bounded.pool,sample());bounded.time.now=1100;
  const newer=sample(scope,1100);
  assert.equal((await bounded.pool.publish(bounded.pool.begin(scope,inventory(newer)).lease,
    {status:"complete",snapshot:newer})).status,"failed");
  assert.equal(bounded.objects.size,1);assert.equal((await bounded.pool.read(scope)).status,"stale");
});

test("new authoritative inventory makes old pointer historical before publication; watermark survives expiry/regrant",async()=>{
  const {pool,objects,time}=fixture(),s=sample(),old=await publish(pool,s);
  time.now=1100;const next=sample(scope,1100,{pages:[{id:"p1",sha256:sha("new-authored-page")} ]});
  const pending=pool.begin(scope,inventory(next));assert.equal(pending.status,"leased");
  assert.equal(head(pool).check_status,"changed");
  const stale=await pool.read(scope,{ifNoneMatch:old.etag});
  assert.equal(stale.status,"stale");assert.deepEqual(stale.snapshot,s);
  assert.equal((await pool.publish(pending.lease,{status:"complete",snapshot:next})).status,"published");
  assert.equal((await pool.read(scope)).status,"fresh");assert.equal(objects.size,1);

  const noStale=fixture({rights:grant(scope,{stale_ms:0})});
  const old2=await publish(noStale.pool,s);noStale.time.now=1100;
  assert.equal(noStale.pool.begin(scope,inventory(next)).status,"leased");
  const gets=noStale.objects.counts.gets;
  assert.equal((await noStale.pool.read(scope,{ifNoneMatch:old2.etag})).status,"unavailable");
  assert.equal(noStale.objects.counts.gets,gets);

  const expires=fixture({rights:grant(scope,{valid_until:900_000,fresh_ms:300_000})});
  const first=expires.pool.begin(scope,inventory(s));assert.equal(first.status,"leased");
  expires.time.now=1100;
  const latest=expires.pool.begin(scope,inventory(next));assert.equal(latest.status,"leased");
  expires.time.now=121_101;
  assert.equal(expires.pool.begin(scope,inventory(s)).status,"rejected");
  assert.equal(expires.pool.setGrant(grant(scope,{revision:2,valid_until:900_000,fresh_ms:300_000})).status,"granted");
  assert.equal(expires.pool.begin(scope,inventory(s)).status,"rejected");
  assert.equal(expires.pool.begin(scope,{status:"failed"}).status,"failed");
  assert.equal(expires.pool.revoke(scope,2).status,"revoked");
  assert.equal(expires.pool.setGrant(grant(scope,{revision:3,valid_until:900_000,fresh_ms:300_000})).status,"granted");
  assert.equal(expires.pool.begin(scope,{observed_at:121_100,pages:next.pages}).status,"rejected");
  expires.time.now=121_102;assert.equal(expires.pool.begin(scope,{observed_at:expires.time.now,pages:next.pages}).status,"leased");
  assert.deepEqual(expires.objects.counts,emptyCounts);
});
