import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync,readdirSync} from "node:fs";
import {join} from "node:path";
import {gzipSync} from "node:zlib";
import {createArtifactHandler} from "./food_market_artifacts.mjs";

const hash=bytes=>createHash("sha256").update(bytes).digest("hex");
const compare=(a,b)=>{
  const A=[...a], B=[...b];
  for(let i=0;i<Math.min(A.length,B.length);i++) {
    const n=A[i].codePointAt(0)-B[i].codePointAt(0);if(n)return n;
  }
  return A.length-B.length;
};
const encode=x=>Array.isArray(x)?"["+x.map(encode).join(",")+"]":
  x!==null&&typeof x==="object"?"{"+Object.keys(x).sort(compare).map(k=>JSON.stringify(k)+":"+encode(x[k])).join(",")+"}":JSON.stringify(x);
const canon=value=>Buffer.from(encode(value)+"\n");
const markets=["JP","US","KR","TW"];
const core={schema_version:1,status:"search_only",vocabulary_revision:1,
  entities:{tea:{labels:{en:"Tea",ja:"茶",ko:"차","zh-TW":"茶","zh-CN":"茶"},aliases:[],parents:[],tags:[]},
    green_tea:{labels:{en:"Green tea","zh-TW":"綠茶","zh-CN":"绿茶",ja:"緑茶",ko:"녹차"},aliases:[],parents:["tea"],tags:[]}},
  crosswalk:{schema_version:1,status:"approved",vocabulary_revision:1,foods:{tea:{old:null,relation:"none"},
    green_tea:{old:"dish:tea",relation:"same",different:["dish:other"]}}}};
const pack=market=>({schema_version:1,status:"search_only",market,recipes_scope:"typical_example",dietary_status:"unverified",
  config:{language:"en",picks:["tea","green_tea"],cities:{"10":["tea"],"2":["tea"],"\uF900":["tea"],"𐀀":["tea"]},defaults:{},queries:{tea:{}}},
  profiles:{tea:{market,ingredients:["tea"],method:"Steep",flavor:"Fresh",check:["caffeine"]},
    green_tea:{market,ingredients:["tea"],method:"Steep",flavor:"Fresh",check:["caffeine"]}}});
function add(objects,value,compat=null,bytes=canon(value)) {
  const sha256=hash(bytes),key="objects/"+sha256+".json";
  objects.set(key,bytes);
  return {version:"sha256:"+sha256,schema_version:1,size:bytes.length,sha256,key,
    ...(compat!==null?{compatible_core_sha256:compat}:{})};
}
function fixture() {
  const objects=new Map(),global=add(objects,core);
  const manifest={schema_version:1,channel:"local_canary",sequence:1,authoring_revision:"sha256:"+"a".repeat(64),
    built_at:"2026-12-31T00:00:00Z",global,markets:Object.fromEntries(markets.map(m=>[m,add(objects,pack(m),[global.sha256])])),withdrawals:[]};
  return {manifest,objects};
}
const request=(path,headers={},method="GET")=>new Request("https://example.org"+path,{headers,method});
const pathFor=descriptor=>"/v4/food/"+descriptor.key;
const manifestPath="/v4/food/manifest";
const body=async response=>Buffer.from(await response.arrayBuffer());
async function exact(handler,path,expected) {
  const etag='"'+hash(expected)+'"';
  const response=await handler(request(path));
  assert.equal(response.status,200,path);assert.equal(response.headers.get("ETag"),etag);
  assert.equal(response.headers.get("Cache-Control"),"no-store");
  assert.equal(Number(response.headers.get("Content-Length")),expected.length);
  assert.deepEqual(await body(response),expected);
  const conditional=await handler(request(path,{"If-None-Match":etag}));
  assert.equal(conditional.status,304,path);assert.equal(conditional.headers.get("ETag"),etag);
  assert.equal(conditional.headers.get("Cache-Control"),"no-store");assert.equal((await body(conditional)).length,0);
  for(const invalid of ["*",'W/'+etag,etag+', "other"','"other"']) {
    const other=await handler(request(path,{"If-None-Match":invalid}));
    assert.equal(other.status,200);assert.deepEqual(await body(other),expected);
  }
}
{
  const {manifest,objects}=fixture(),raw=canon(manifest),handler=createArtifactHandler(raw,objects);
  await exact(handler,manifestPath,raw);
  for(const descriptor of [manifest.global,...Object.values(manifest.markets)])
    await exact(handler,pathFor(descriptor),objects.get(descriptor.key));
  for(const path of [manifestPath+"?tamper=1",manifestPath+"?"])
    assert.equal((await handler(request(path))).status,400);
  for(const path of [manifestPath+"/",manifestPath.replace("manifest","Manifest"),"/v2/food","/v4/food/objects/../unlisted",
    "/v4/food/objects/"+"A".repeat(64)+".json","/v4/food/objects/%2e%2e%2funlisted"])
    assert.equal((await handler(request(path))).status,404);
  for(const method of ["HEAD","POST","PUT","DELETE","OPTIONS"]) {
    const response=await handler(request(manifestPath,{},method));
    assert.equal(response.status,405);assert.equal(response.headers.get("Allow"),"GET");
  }
  const extra=add(objects,{unreferenced:true});
  assert.equal((await handler(request(pathFor(extra),{"If-None-Match":'"'+extra.sha256+'"'}))).status,404);
}
{
  const {manifest,objects}=fixture();
  const revoked=manifest.markets.TW;
  manifest.withdrawals=[revoked.sha256];
  let raw=canon(manifest),handler=createArtifactHandler(raw,objects);
  await exact(handler,manifestPath,raw);
  assert.equal((await handler(request(pathFor(revoked),{"If-None-Match":'"'+revoked.sha256+'"'}))).status,404);
  await exact(handler,pathFor(manifest.markets.JP),objects.get(manifest.markets.JP.key));
  manifest.withdrawals.push(manifest.global.sha256);
  manifest.withdrawals.sort();
  raw=canon(manifest);handler=createArtifactHandler(raw,objects);
  await exact(handler,manifestPath,raw);
  assert.equal((await handler(request(pathFor(manifest.global)))).status,404);
  assert.equal((await handler(request(pathFor(manifest.markets.KR)))).status,503);
  manifest.markets={};handler=createArtifactHandler(canon(manifest),objects);
  assert.equal((await handler(request(manifestPath))).status,200);
}
{
  // The validated withdrawal pointer must be readable even when replacement
  // content is missing or has been altered. A matching tag cannot hide that.
  const {manifest,objects}=fixture(),descriptor=manifest.markets.US;
  manifest.withdrawals=[manifest.markets.TW.sha256];
  for(const damaged of [null,Buffer.alloc(descriptor.size,0),Buffer.alloc(descriptor.size+1,0),Buffer.alloc(256*1024+1,0)]) {
    if(damaged===null) objects.delete(descriptor.key);else objects.set(descriptor.key,damaged);
    const handler=createArtifactHandler(canon(manifest),objects);
    assert.equal((await handler(request(manifestPath))).status,200);
    assert.equal((await handler(request(pathFor(descriptor),{"If-None-Match":'"'+descriptor.sha256+'"'}))).status,503);
    assert.equal((await handler(request(pathFor(manifest.markets.KR)))).status,200);
    assert.equal((await handler(request(pathFor(manifest.markets.TW)))).status,404);
  }
}
{
  const {manifest,objects}=fixture();
  const invalid=[
    {...manifest,channel:"production"},{...manifest,sequence:0},{...manifest,sequence:2**53},
    {...manifest,built_at:"2026-02-31T00:00:00Z"},{...manifest,built_at:"0000-01-01T00:00:00Z"},{...manifest,authoring_revision:"bad"},
    {...manifest,global:{...manifest.global,key:"../other.json"}},
    {...manifest,global:{...manifest.global,size:256*1024+1}},
    {...manifest,global:{...manifest.global,version:"sha256:"+"e".repeat(64)}},
    {...manifest,global:{...manifest.global,schema_version:2}},
    {...manifest,markets:{...manifest.markets,XX:manifest.markets.JP}},
    {...manifest,markets:{JP:{...manifest.markets.JP,compatible_core_sha256:["b".repeat(64)]}}},
    {...manifest,markets:{JP:manifest.markets.TW,TW:manifest.markets.TW}},
    {...manifest,withdrawals:["b".repeat(64),"b".repeat(64)]},{...manifest,withdrawals:["b".repeat(64),"a".repeat(64)]},
    {...manifest,markets:{JP:{...manifest.markets.JP,compatible_core_sha256:Array.from({length:9},(_,i)=>i.toString(16).repeat(64)).concat(manifest.global.sha256).sort()}}},
    {...manifest,unexpected:"draft"},
  ];
  for(const bad of invalid) {
    const handler=createArtifactHandler(canon(bad),objects);
    assert.equal((await handler(request(manifestPath))).status,503);
  }
  const good=canon(manifest);
  for(const bad of [Buffer.from("{}\n"),Buffer.alloc(64*1024+1),Buffer.from([0xff]),Buffer.concat([Buffer.from([0xef,0xbb,0xbf]),good]),
    Buffer.from(good.toString().replace('"sequence":1','"sequence":1,"sequence":1')),
    Buffer.from(good.toString().replace('"sequence":1','"sequence":1.0')),
    Buffer.from(good.toString().replace('"sequence":1','"sequence": 1')),good.subarray(0,good.length-1)]) {
    assert.equal((await createArtifactHandler(bad,objects)(request(manifestPath))).status,503);
  }
}
{
  // Existing profiles need no marker. New example-only rows carry an exact
  // marker in their canonical bytes and therefore obtain a distinct digest.
  const {manifest,objects}=fixture(),previous=manifest.markets.TW,marked=pack("TW");
  marked.profiles.green_tea.check_scope="example_only";
  const previousBytes=objects.get(previous.key),markedPart=add(objects,marked,[manifest.global.sha256]);
  assert.notEqual(markedPart.sha256,previous.sha256);
  manifest.markets.TW=markedPart;
  const handler=createArtifactHandler(canon(manifest),objects);
  await exact(handler,pathFor(markedPart),objects.get(markedPart.key));
  assert.equal((await handler(request(pathFor(previous),{"If-None-Match":'"'+hash(previousBytes)+'"'}))).status,404);
  // A malformed marker must not become a verified/complete claim or be
  // hidden behind a correct hash and a matching conditional validator.
  for(const invalid of [null,false,true,0,1,[],{},["example_only"],"","verified","complete","EXAMPLE_ONLY","example_only "]) {
    const bad=pack("TW");
    bad.profiles.green_tea.check_scope=invalid;
    manifest.markets.TW=add(objects,bad,[manifest.global.sha256]);
    const part=manifest.markets.TW,badHandler=createArtifactHandler(canon(manifest),objects);
    for(const headers of [{},{"If-None-Match":'"'+part.sha256+'"'}]) {
      const response=await badHandler(request(pathFor(part),headers));
      assert.equal(response.status,503);assert.equal((await body(response)).length,0);
    }
  }
  const unrelated=pack("TW");
  unrelated.profiles.green_tea.check_scope="example_only";
  unrelated.profiles.green_tea.certified=true;
  manifest.markets.TW=add(objects,unrelated,[manifest.global.sha256]);
  assert.equal((await createArtifactHandler(canon(manifest),objects)(request(pathFor(manifest.markets.TW)))).status,503);
}
{
  for(const bad of [
    {...pack("TW"),market:"JP"},{...pack("TW"),dietary_status:"verified"},
    {...pack("TW"),status:"reviewed"},{...pack("TW"),claims:[]},
    {...pack("TW"),profiles:{missing:{market:"TW",ingredients:[],method:"m",flavor:"f",check:[]}}},
    {...pack("TW"),config:{...pack("TW").config,picks:["unknown"]}},
    {...pack("TW"),config:{...pack("TW").config,picks:[]}},
    {...pack("TW"),profiles:{tea:pack("TW").profiles.tea}},
    ...[{ingredients:[]},{check:[]},{method:"x".repeat(1001)},{check:["unrecognized"]},{check:["x".repeat(251)]},
       {ingredients:Array.from({length:101},()=>"tea")},{flavor:"in\nvalid"}].map(change=>
      ({...pack("TW"),profiles:{...pack("TW").profiles,green_tea:{...pack("TW").profiles.green_tea,...change}}})),
  ]) {
    const {manifest,objects}=fixture();
    const part=add(objects,bad,[manifest.global.sha256]);manifest.markets.TW=part;
    const handler=createArtifactHandler(canon(manifest),objects);
    assert.equal((await handler(request(pathFor(part),{"If-None-Match":'"'+part.sha256+'"'}))).status,503);
  }
  for(const bad of [{...core,claims:[]},{...core,status:"reviewed"},
    {...core,crosswalk:{...core.crosswalk,foods:{}}},
    {...core,crosswalk:{...core.crosswalk,foods:{...core.crosswalk.foods,tea:{old:"dish:tea",relation:"same"}}}},
    {...core,crosswalk:{...core.crosswalk,foods:{...core.crosswalk.foods,green_tea:{old:"dish:tea",relation:"same",different:["dish:tea"]}}}},
    {...core,entities:{...core.entities,tea:{...core.entities.tea,parents:["green_tea"]}}}]) {
    const {manifest,objects}=fixture();manifest.global=add(objects,bad);manifest.markets={};
    assert.equal((await createArtifactHandler(canon(manifest),objects)(request(pathFor(manifest.global)))).status,503);
  }
  const {manifest,objects}=fixture();
  const bad=Buffer.from(canon(pack("JP")).toString().replace('"status":"search_only"','"status":"search_only","status":"search_only"'));
  manifest.markets.JP=add(objects,null,[manifest.global.sha256],bad);
  assert.equal((await createArtifactHandler(canon(manifest),objects)(request(pathFor(manifest.markets.JP)))).status,503);
}
{
  const {manifest,objects}=fixture(),raw=canon(manifest),saved=Buffer.from(raw);
  const descriptor=manifest.global,copy=Buffer.from(objects.get(descriptor.key));
  const handler=createArtifactHandler(raw,objects);
  raw.fill(0);objects.get(descriptor.key).fill(0);objects.clear();
  await exact(handler,manifestPath,saved);await exact(handler,pathFor(descriptor),copy);
}
console.log("Local food artifact handler: exact bytes, validators, scope, withdrawal, schema and corruption checks passed");

if(process.argv[2]) {
  // The caller may pass an actual offline compiler output directory for
  // cross-language canonical-byte parity and illustrative gzip byte counts.
  const directory=process.argv[2],raw=readFileSync(join(directory,"manifest.json")),manifest=JSON.parse(raw);
  const objects=new Map(readdirSync(join(directory,"objects")).filter(name=>/^[0-9a-f]{64}\.json$/.test(name))
    .map(name=>["objects/"+name,readFileSync(join(directory,"objects",name))]));
  const handler=createArtifactHandler(raw,objects);
  await exact(handler,manifestPath,raw);
  for(const descriptor of [manifest.global,...Object.values(manifest.markets)])
    await exact(handler,pathFor(descriptor),objects.get(descriptor.key));
  const size=bytes=>({raw:bytes.length,gzip:gzipSync(bytes,{level:9}).length});
  const measured={manifest:size(raw),global:size(objects.get(manifest.global.key)),markets:{},
    total:[raw,...objects.values()].map(size).reduce((a,b)=>({raw:a.raw+b.raw,gzip:a.gzip+b.gzip}),{raw:0,gzip:0})};
  for(const [market,descriptor] of Object.entries(manifest.markets)) {
    const one=size(objects.get(descriptor.key));
    measured.markets[market]={...one,cold_selected_raw:measured.manifest.raw+measured.global.raw+one.raw,
      cold_selected_gzip:measured.manifest.gzip+measured.global.gzip+one.gzip};
  }
  console.log("Compiler parity and gzip fixture byte counts:",JSON.stringify(measured));
}
