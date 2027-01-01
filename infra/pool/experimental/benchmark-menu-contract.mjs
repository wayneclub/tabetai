// Offline capacity and operation benchmark for the experimental menu pool.
// No production input, provider URL, credential, cloud binding or live HTTP.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {DatabaseSync} from "node:sqlite";
import {performance} from "node:perf_hooks";
import {pathToFileURL} from "node:url";
import {gzipSync,gunzipSync} from "node:zlib";
import {MenuPool,MemoryObjects} from "./menu-contract.mjs";

const hash=value=>createHash("sha256").update(value).digest("hex");
const jsonBytes=value=>Buffer.byteLength(JSON.stringify(value));
const MARKET_INFO={
  JP:{locale:"ja",timezone:"Asia/Tokyo",currency:"JPY",names:["試験用柚子", "架空の香味", "仮想仕立て", "試作穀物", "実験焙煎", "例示香草"],
    adjectives:["軽やか", "穏やか", "香ばしい", "彩り", "爽やか", "あっさり", "温かな"],
    methods:["蒸し仕上げ", "焼き仕上げ", "冷製仕立て", "煮込み仕立て", "混ぜ合わせ", "柔らか仕上げ"],
    descriptions:["架空メニューの試験用記述。", "比較用の食感と盛り付け。", "試験用の選択肢を区別。", "試作用の提供方法を記録。"],
    notes:["小皿は別注文の例", "取り分け例の注記", "架空の提供条件", "試験用の追加項目"],sections:["試験前菜","架空主菜","試作副菜","例示飲物","比較デザート"],variants:["小サイズ例","大サイズ例","試験組合せ"]},
  US:{locale:"en",timezone:"America/New_York",currency:"USD",names:["fictional garden", "fixture citrus", "mock grain", "test orchard", "invented herb", "sample toast"],
    adjectives:["bright", "gentle", "fragrant", "warm", "crisp", "toasted", "cool"],
    methods:["pan-finished", "oven-finished", "steamed", "chilled", "folded", "slow-simmered"],
    descriptions:["Fictional menu comparison text.", "Texture and presentation are fixture descriptors.", "A distinct invented service option.", "A test-only serving arrangement."],
    notes:["Example serving note", "Fictional set option", "Fixture extra selection", "Sample side pairing"],sections:["Fixture starters","Invented main dishes","Test sides","Mock drinks","Example sweet course"],variants:["Fixture small","Fixture large","Sample combination"]},
  KR:{locale:"ko",timezone:"Asia/Seoul",currency:"KRW",names:["시험용 과일", "가상 향미", "예시 곡물", "모의 채소", "실험용 허브", "테스트 빵"],
    adjectives:["산뜻한", "부드러운", "향긋한", "따뜻한", "바삭한", "가벼운", "고소한"],
    methods:["찜 마무리", "구이 마무리", "차가운 구성", "졸임 구성", "혼합 구성", "부드러운 조리"],
    descriptions:["가상 메뉴 비교 문구.", "식감과 제공 방식은 시험 자료.", "독립적인 가상 선택 항목.", "테스트용 제공 구성을 기록."],
    notes:["시험용 추가 항목", "가상 세트 구성", "모의 사이드 선택", "예시 제공 조건"],sections:["시험 전채","가상 주메뉴","예시 반찬","모의 음료","비교 디저트"],variants:["시험 소량","시험 대량","예시 조합"]},
  TW:{locale:"zh-TW",timezone:"Asia/Taipei",currency:"TWD",names:["測試果香", "虛構穀物", "假想香草", "示例蔬菜", "試作柑橘", "模擬麵包"],
    adjectives:["清新", "柔和", "香脆", "溫熱", "清香", "輕盈", "淡雅"],
    methods:["清蒸示例", "烘烤示例", "冷製試作", "燉煮試作", "混合示例", "柔和調製"],
    descriptions:["虛構菜單比較文字。", "口感與呈現只屬於測試資料。", "另一項獨立的虛構選擇。", "記錄測試用的呈現形式。"],
    notes:["示例份量註記", "虛構套餐選項", "測試加點組合", "模擬配菜選項"],sections:["測試前菜","虛構主餐","示例配菜","模擬飲品","比較甜點"],variants:["測試小份","測試大份","示例組合"]},
};
// Fictional names add independent variety beyond the reusable culinary
// vocabulary; no real restaurant name or provider phrase is used. Exact
// original row IDs and varied optional fields are preserved.
const SYLLABLES={
  JP:["ネ","ル","ミ","ト","ラ","モ","キ","サ","ユ","ノ","ホ","ワ","ク","フ","セ","ヨ","ム","ロ"],
  US:["al","bar","cen","dor","en","fal","gar","hel","ir","jun","kel","lum","mar","nor","or","pel","qua","ren","sel","tor"],
  KR:["나","라","모","두","미","보","서","우","자","쿠","티","푸","하","누","레","세","고","리"],
  TW:["晨","風","霧","晴","海","山","星","谷","雲","溪","芽","月","禾","森","林","泉","野","石","露","虹"],
};
const FIELDS=["name_original","category_original","description_original","variant_original","price","notes_original","source_provenance"];
const SIZES=[25,100,1000];
const SAMPLE_RUNS=32;
const SCOPES_PER_COHORT=16;
const ESTIMATE_SCOPES=[10_000,100_000,1_000_000];

function seeded(seed) {
  let value=parseInt(hash(seed).slice(0,8),16)||1;
  return n=>{value^=value<<13;value^=value>>>17;value^=value<<5;return (value>>>0)%n;};
}
function pick(array,next) {return array[next(array.length)];}
function price(market,next,revision) {
  const info=MARKET_INFO[market];
  const value=market==="US"?400+next(5600):market==="KR"?3000+next(27000):120+next(5880);
  const amount=value+revision-1;
  const text=info.currency+" "+(market==="US"?(amount/100).toFixed(2):String(amount));
  return {text,currency:info.currency};
}
export function scopes() {
  const result=[];
  for(const [market,info] of Object.entries(MARKET_INFO)) for(let branch=1;branch<=2;branch++) for(const channel of ["dine-in","pickup"]) {
    const branchUrl=`https://authored-menu.invalid/${market.toLowerCase()}/fixture-${branch}`;
    result.push({market,branch:branchUrl,provider:"synthetic-authored",source:branchUrl+"/"+channel,
      channel,book:channel==="dine-in"?"fixture-room-menu":"fixture-pickup-menu",
      daypart:channel==="dine-in"?"lunch":"dinner",timezone:info.timezone});
  }
  return result;
}
export function snapshotFor(scope,itemCount,revision,now) {
  assert.ok(SIZES.includes(itemCount));
  const info=MARKET_INFO[scope.market],key=JSON.stringify(scope),next=seeded(key+":"+itemCount);
  const categoryCount=Math.min(16,Math.ceil(itemCount/8)),pageCount=Math.ceil(itemCount/50);
  const categories=Array.from({length:categoryCount},(_,index)=>({id:"category-"+(index+1),
    name_original:`${info.sections[index%info.sections.length]} ${index+1}`}));
  const pages=Array.from({length:pageCount},(_,index)=>({id:"page-"+(index+1)}));
  const items=Array.from({length:itemCount},(_,index)=>{
    const adjective=pick(info.adjectives,next),ingredient=pick(info.names,next),method=pick(info.methods,next);
    const invented=Array.from({length:4+next(3)},()=>pick(SYLLABLES[scope.market],next)).join("");
    const row={id:"item-"+(index+1),category_id:categories[Math.floor(index*categoryCount/itemCount)].id,
      name_original:`${adjective} ${ingredient} ${invented} ${method} ${String(index+1).padStart(4,"0")}`,
      sources:[{page_id:pages[Math.floor(index/50)].id}]};
    if(next(5)!==0) {
      const clauses=1+next(3);
      row.description_original=Array.from({length:clauses},()=>`${pick(info.descriptions,next)} ${pick(info.names,next)} ${pick(info.adjectives,next)} ${pick(info.methods,next)}`).join(" ")+
        ` ${invented}-${index+1}`;
    }
    if(next(3)===0)row.variant_original=pick(info.variants,next);
    if(next(7)!==0)row.price=price(scope.market,next,index<50&&index%5===0?revision:1);
    if(next(4)===0)row.notes_original=[...new Set(Array.from({length:1+next(2)},()=>pick(info.notes,next)))];
    return row;
  });
  const notes_original=[info.notes[revision%info.notes.length]];
  // These are hashes of authored fictional page representations, not image or
  // provider content. Only the first page changes with this price/note revision.
  for(let index=0;index<pages.length;index++)pages[index].sha256=hash(JSON.stringify({key,categories,
    rows:items.slice(index*50,(index+1)*50),notes:index===0?notes_original:[]}));
  return {scope,source_locale:info.locale,observed_at:now,pages,categories,items,notes_original};
}
function grantFor(scope,now,revision=1) {
  return {scope,revision,synthetic:true,branch_verified:true,valid_from:now-100,valid_until:now+1_000_000,
    fresh_ms:60_000,stale_ms:0,retain:[...FIELDS],display:[...FIELDS],derivative:{fields:[],locales:[]}};
}

class ObservedObjects extends MemoryObjects {
  constructor() {
    super();this.benchPayloads=[];this.benchSizes=new Map();
  }
  async put(key,bytes,...rest) {
    const result=await super.put(key,bytes,...rest);
    const compressed=Buffer.from(bytes),raw=gunzipSync(compressed);
    const sizes={raw:raw.length,gzip_stored:compressed.length,gzip_level9:gzipSync(raw,{level:9}).length};
    this.benchPayloads.push(sizes);this.benchSizes.set(key,sizes);
    return result;
  }
  async delete(key,...rest) {
    const result=await super.delete(key,...rest);this.benchSizes.delete(key);return result;
  }
  retained() {
    const totals=[...this.benchSizes.values()].reduce((a,b)=>({raw:a.raw+b.raw,gzip_stored:a.gzip_stored+b.gzip_stored,gzip_level9:a.gzip_level9+b.gzip_level9}),{raw:0,gzip_stored:0,gzip_level9:0});
    assert.equal(totals.gzip_stored,this.bytes);assert.equal(this.benchSizes.size,this.size);
    return {count:this.size,...totals};
  }
}
function observeDB() {
  const db=new DatabaseSync(":memory:"),rawPrepare=db.prepare.bind(db),rawExec=db.exec.bind(db);
  const counts={get:0,all:0,run:0,iterate:0,exec:0,rows_returned:0},plans=new Map();
  db.prepare=sql=>{
    const stmt=rawPrepare(sql);
    for(const name of ["get","all","run","iterate"]) {
      const invoke=stmt[name].bind(stmt);
      stmt[name]=(...args)=>{
        counts[name]++;
        if((name==="get"||name==="all")&&/^\s*(?:SELECT|WITH)\b/i.test(sql)&&!plans.has(sql))plans.set(sql,args);
        const returned=invoke(...args);
        if(name==="get"&&returned!==undefined)counts.rows_returned++;
        if(name==="all")counts.rows_returned+=returned.length;
        return returned;
      };
    }
    return stmt;
  };
  db.exec=sql=>{counts.exec++;return rawExec(sql);};
  return {db,rawPrepare,counts,plans};
}
function changes(db) {return db.rawPrepare("SELECT total_changes() AS changes").get().changes;}
function footprint(db) {
  const query=sql=>db.rawPrepare(sql).all();
  const page=sql=>query(`PRAGMA ${sql}`)[0][sql];
  const objects=query(`SELECT d.name, COALESCE(s.type,'schema') type, SUM(d.pgsize) bytes, SUM(d.payload) payload_bytes,
    SUM(d.unused) unused_bytes, COUNT(*) pages FROM dbstat d LEFT JOIN sqlite_schema s ON s.name=d.name GROUP BY d.name,s.type ORDER BY d.name`);
  const rows=Object.fromEntries(query("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
    .map(({name})=>[name,query('SELECT count(*) AS n FROM "'+name.replaceAll('"','""')+'"')[0].n]));
  return {page_size:page("page_size"),allocated_bytes:page("page_size")*page("page_count"),free_bytes:page("page_size")*page("freelist_count"),rows,
    payload_bytes:objects.reduce((n,x)=>n+x.payload_bytes,0),table_bytes:objects.filter(x=>x.type==="table").reduce((n,x)=>n+x.bytes,0),
    index_bytes:objects.filter(x=>x.type==="index").reduce((n,x)=>n+x.bytes,0),objects};
}
function meter(db,objects) {return {...db.counts,...objects.counts,sqlite_row_changes:changes(db)};}
function subtract(after,before) {return Object.fromEntries(Object.keys(after).map(key=>[key,after[key]-before[key]]));}
function sum(rows) {return rows.reduce((out,row)=>{for(const [k,v] of Object.entries(row))out[k]=(out[k]||0)+v;return out;},{});}
function distribution(values,{time=false}={}) {
  const sorted=[...values].sort((a,b)=>a-b),n=sorted.length;
  const round=x=>time?Math.round(x*1000)/1000:x;
  const rank=p=>sorted[Math.ceil(p*n)-1];
  return {n,min:round(sorted[0]),p50:round(rank(.5)),p95:round(rank(.95)),max:round(sorted[n-1]),mean:round(sorted.reduce((a,b)=>a+b,0)/n)};
}
function objectVolume(rows) {return {raw:distribution(rows.map(x=>x.raw)),gzip_stored:distribution(rows.map(x=>x.gzip_stored)),gzip_level9:distribution(rows.map(x=>x.gzip_level9))};}
function variation(rows) {
  const values=rows.map(({snapshot})=>{
    const items=snapshot.items,descriptions=items.filter(x=>x.description_original).map(x=>x.description_original);
    assert.equal(new Set(items.map(x=>x.name_original)).size,items.length);
    assert.equal(new Set(descriptions).size,descriptions.length);
    return {unique_names:items.length,unique_descriptions:descriptions.length,pages:snapshot.pages.length,
      priced:items.filter(x=>x.price).length,noted:items.filter(x=>x.notes_original).length,variants:items.filter(x=>x.variant_original).length};
  });
  return Object.fromEntries(Object.keys(values[0]).map(field=>[field,distribution(values.map(x=>x[field]))]));
}
function projectedStorage(empty,filled,retained) {
  // This is a small-sample linear scale of retained channel scopes, not
  // branches or observed adoption; page allocation is intentionally separate
  // from B-tree payload. Gzip level 6 is actual stored fixture data;
  // level 9 is an offline hypothetical encoding of those exact bytes.
  const d1Payload=Math.max(0,filled.payload_bytes-empty.payload_bytes),d1Allocated=Math.max(0,filled.allocated_bytes-empty.allocated_bytes);
  return Object.fromEntries(ESTIMATE_SCOPES.map(n=>[n,{
    retained_objects:Math.round(retained.count*n/SCOPES_PER_COHORT),
    object_decoded_decimal_gb:retained.raw*n/SCOPES_PER_COHORT/1e9,
    object_stored_gzip_decimal_gb:retained.gzip_stored*n/SCOPES_PER_COHORT/1e9,
    object_hypothetical_gzip_level9_decimal_gb:retained.gzip_level9*n/SCOPES_PER_COHORT/1e9,
    sqlite_payload_delta_decimal_gb:d1Payload*n/SCOPES_PER_COHORT/1e9,
    sqlite_allocated_delta_decimal_gb:d1Allocated*n/SCOPES_PER_COHORT/1e9,
  }]));
}
async function measuredRead(pool,db,objects,scope,options,expected,loops) {
  const observed=[],times=[],payload=[],envelopes=[];
  for(let n=0;n<loops;n++) {
    const before=meter(db,objects),start=performance.now();
    const got=await pool.read(scope,options);
    times.push(performance.now()-start);
    const delta=subtract(meter(db,objects),before);observed.push(delta);
    assert.equal(delta.sqlite_row_changes,0,"read cannot write metadata");
    assert.equal(delta.run,0);assert.equal(delta.exec,0);
    assert.equal(delta.puts,0);assert.equal(delta.deletes,0);
    if(expected.status==="fresh") {
      assert.equal(got.status,"fresh");assert.deepEqual(got.snapshot,expected.snapshot);
      assert.equal(delta.gets,1,"one object read, independent of item/page count");
      payload.push(jsonBytes(got.snapshot));
    } else {
      assert.equal(got.status,expected.status);assert.equal(Object.hasOwn(got,"snapshot"),false);
      assert.equal(delta.gets,expected.status==="not_modified"?1:0);
      payload.push(0);
    }
    if(expected.etag)assert.equal(got.etag,expected.etag);
    envelopes.push(jsonBytes(got));
  }
  const total=sum(observed);
  return {requests:loops,operation_totals:total,operations_per_request:Object.fromEntries(Object.entries(total).map(([k,v])=>[k,v/loops])),
    snapshot_json_payload_bytes:distribution(payload),local_envelope_json_bytes:distribution(envelopes),local_ms:distribution(times,{time:true})};
}
async function cohort(itemCount) {
  const observation=observeDB(),objects=new ObservedObjects();let now=Date.UTC(2027,0,1);
  const pool=new MenuPool({db:observation.db,objects,clock:()=>now});
  try {
    const empty=footprint(observation),selected=scopes();assert.equal(selected.length,SCOPES_PER_COHORT);
    const grantBefore=meter(observation,objects);
    for(const scope of selected) assert.equal(pool.setGrant(grantFor(scope,now)).status,"granted");
    const grantOps=subtract(meter(observation,objects),grantBefore);
    const grants=footprint(observation),published=[];
    let first;
    for(let revision=1;revision<=2;revision++) {
      for(const scope of selected) {
        now+=1;const snapshot=snapshotFor(scope,itemCount,revision,now);
        const before=meter(observation,objects),begin=pool.begin(scope,{observed_at:snapshot.observed_at,pages:structuredClone(snapshot.pages)});
        assert.equal(begin.status,"leased");
        const result=await pool.publish(begin.lease,{status:"complete",snapshot});
        assert.equal(result.status,"published",JSON.stringify({status:result.status,reason:result.reason}));
        const delta=subtract(meter(observation,objects),before);
        assert.equal(delta.puts,1);assert.equal(delta.gets,1,"publish verifies immutable staged body once");
        assert.equal(delta.deletes,revision===1?0:1);
        published.push({scope,snapshot,etag:result.etag,revision,delta});
      }
      if(revision===1)first={db:footprint(observation),objects:objects.retained()};
    }
    const filled=footprint(observation),retained=objects.retained(),currentSizes=objectVolume([...objects.benchSizes.values()]);
    assert.equal(objects.benchPayloads.length,2*SCOPES_PER_COHORT);assert.equal(retained.count,SCOPES_PER_COHORT);
    const current=published.filter(x=>x.revision===2);
    // All scopes are round-tripped once, including both channels and markets.
    for(const item of current) {
      const before=meter(observation,objects),got=await pool.read(item.scope);
      assert.equal(got.status,"fresh");assert.deepEqual(got.snapshot,item.snapshot);assert.equal(got.etag,item.etag);
      const delta=subtract(meter(observation,objects),before);assert.equal(delta.gets,1);assert.equal(delta.sqlite_row_changes,0);
    }
    // Use the largest current fictional object in this size cohort for the
    // timing sample rather than assuming all localized text has equal length.
    const chosen=[...current].sort((a,b)=>jsonBytes(b.snapshot)-jsonBytes(a.snapshot))[0];
    const fresh=await measuredRead(pool,observation,objects,chosen.scope,{}, {status:"fresh",snapshot:chosen.snapshot,etag:chosen.etag},SAMPLE_RUNS);
    const conditional=await measuredRead(pool,observation,objects,chosen.scope,{ifNoneMatch:chosen.etag},{status:"not_modified",etag:chosen.etag},SAMPLE_RUNS);
    const unchangedBefore=meter(observation,objects);
    const unchangedLease=pool.begin(chosen.scope,{observed_at:chosen.snapshot.observed_at,pages:structuredClone(chosen.snapshot.pages)});
    assert.equal(unchangedLease.status,"leased");
    const unchanged=await pool.publish(unchangedLease.lease,{status:"complete",snapshot:structuredClone(chosen.snapshot)});
    const unchangedOps=subtract(meter(observation,objects),unchangedBefore);
    assert.equal(unchanged.status,"unchanged");assert.equal(unchanged.etag,chosen.etag);
    assert.equal(unchangedOps.puts,0);assert.equal(unchangedOps.gets,1);assert.equal(unchangedOps.deletes,0);
    const revBefore=meter(observation,objects);assert.equal(pool.revoke(chosen.scope,2).status,"revoked");
    const revoke=subtract(meter(observation,objects),revBefore);
    assert.equal(revoke.gets,0);assert.equal(revoke.puts,0);
    const denied=await measuredRead(pool,observation,objects,chosen.scope,{ifNoneMatch:chosen.etag},{status:"denied"},SAMPLE_RUNS);
    const afterRevocation=objects.retained();
    // A higher explicitly synthetic grant is a distinct revision, not a
    // revival of the revoked one. The old head cannot serve in the gap.
    now+=1;assert.equal(pool.setGrant(grantFor(chosen.scope,now,3)).status,"granted");
    const gapBefore=meter(observation,objects),gap=await pool.read(chosen.scope);
    const gapOps=subtract(meter(observation,objects),gapBefore);
    assert.equal(gap.status,"unavailable");assert.equal(gapOps.gets,0);assert.equal(gapOps.sqlite_row_changes,0);
    const replacementSnapshot=snapshotFor(chosen.scope,itemCount,3,now);
    const replacementBefore=meter(observation,objects),replacementLease=pool.begin(chosen.scope,{observed_at:now,pages:structuredClone(replacementSnapshot.pages)});
    assert.equal(replacementLease.status,"leased");
    const replacement=await pool.publish(replacementLease.lease,{status:"complete",snapshot:replacementSnapshot});
    const replacementOps=subtract(meter(observation,objects),replacementBefore);
    assert.equal(replacement.status,"published");assert.equal(replacementOps.puts,1);assert.equal(replacementOps.gets,1);assert.equal(replacementOps.deletes,1);
    const afterReplacement=objects.retained();assert.equal(afterReplacement.count,SCOPES_PER_COHORT);
    // Fail a complete-source check before acquiring a lease, and separately
    // fail a leased extraction. Neither touches the prior immutable object;
    // with the default no-stale grant, subsequent reads must have no body.
    const other=current.filter(x=>x!==chosen);
    now+=1;
    const failureBefore=meter(observation,objects);
    assert.equal(pool.begin(other[0].scope,{status:"failed"}).status,"failed");
    const failedSourceOps=subtract(meter(observation,objects),failureBefore);
    const failedRead=await measuredRead(pool,observation,objects,other[0].scope,{ifNoneMatch:other[0].etag},{status:"unavailable"},1);
    now+=1;const partialSnapshot=snapshotFor(other[1].scope,itemCount,3,now);
    const partialBefore=meter(observation,objects);
    const partialLease=pool.begin(other[1].scope,{observed_at:now,pages:partialSnapshot.pages});
    assert.equal(partialLease.status,"leased");
    assert.equal((await pool.publish(partialLease.lease,{status:"partial"})).status,"partial");
    const partialOps=subtract(meter(observation,objects),partialBefore);
    for(const ops of [failedSourceOps,partialOps]) {
      assert.equal(ops.puts,0);assert.equal(ops.gets,0);assert.equal(ops.deletes,0);
    }
    const partialRead=await measuredRead(pool,observation,objects,other[1].scope,{ifNoneMatch:other[1].etag},{status:"unavailable"},1);
    const afterFailedChecks=objects.retained();
    assert.deepEqual(afterFailedChecks,afterReplacement);
    const planDetails=[...observation.plans].flatMap(([sql,args])=>{
      try{return observation.rawPrepare("EXPLAIN QUERY PLAN "+sql).all(...args).map(x=>String(x.detail));}catch{return ["unavailable local plan"];}
    });
    return {items_per_snapshot:itemCount,scopes:selected.length,markets:Object.keys(MARKET_INFO),channels:2,revisions_published:published.length,
      body_size_all_publications:objectVolume(objects.benchPayloads.slice(0,2*SCOPES_PER_COHORT)),current_object_size:currentSizes,
      fixture_variation:variation(current),sqlite:{empty,grants,first_revision:first.db,second_revision:filled},
      retention:{first_revision:first.objects,second_revision:retained,after_one_revocation:afterRevocation,after_higher_grant_replacement:afterReplacement,after_failed_checks:afterFailedChecks},
      initial_grant_ops:grantOps,publication_ops:sum(published.map(x=>x.delta)),unchanged_publication_ops:unchangedOps,
      revoke_ops:revoke,revoked_scope_higher_grant_gap_ops:gapOps,higher_grant_replacement_ops:replacementOps,source_failure_ops:failedSourceOps,partial_publication_ops:partialOps,
      reads:{fresh,conditional,denied,after_source_failure:failedRead,after_partial_publication:partialRead},
      local_select_query_plan_details:[...new Set(planDetails)].sort(),linear_scope_projection:projectedStorage(empty,filled,retained)};
  } finally {observation.db.close();}
}
export async function benchmark() {
  // Reject accidental live HTTP in this developer-only experiment. All
  // objects and database connections are supplied in memory.
  const originalFetch=globalThis.fetch;
  globalThis.fetch=async()=>{throw Error("offline benchmark attempted network");};
  try {
    const cohorts=[];for(const size of SIZES)cohorts.push(await cohort(size));
    return {kind:"synthetic_offline_menu_contract_capacity",actual_cloud_operations:0,real_source_inputs:0,
      timing_scope:"local in-memory SQLite and fixture object adapter only; no real network or D1/R2 billing measurements",cohorts};
  } finally {globalThis.fetch=originalFetch;}
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href) {
  if(process.argv.length!==2)throw Error("offline benchmark takes no input arguments");
  console.log(JSON.stringify(await benchmark(),null,2));
}
