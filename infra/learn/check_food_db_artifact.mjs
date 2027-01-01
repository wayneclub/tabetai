// Exact wire and projection parity against the generated SQLite release.
// No Cloudflare binding, network or production data write.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import {DatabaseSync} from "node:sqlite";
import {fileURLToPath} from "node:url";
import projection from "./food_db_projection.mjs";
import {createFoodDbHandler} from "./food_db_artifact.mjs";
globalThis.fetch=()=>{throw Error("unexpected network")};
const url=new URL("../../src/tabetai/knowledge/",import.meta.url);
const manifestBytes=readFileSync(new URL("food-manifest.json",url));
const dbBytes=readFileSync(new URL("food.db",url));
const hash=bytes=>createHash("sha256").update(bytes).digest("hex");
const parsed=JSON.parse(manifestBytes);
const db=new DatabaseSync(fileURLToPath(new URL("food.db",url)),{readOnly:true});
assert.deepEqual(db.prepare("SELECT id FROM ref WHERE tier='search_only' ORDER BY ordinal").all().map(x=>x.id),projection.core_ids);
assert.deepEqual(db.prepare("SELECT id FROM market ORDER BY ordinal").all().map(x=>x.id),projection.market_order);
assert.equal(db.prepare("SELECT count(*) n FROM profile").get().n,projection.profile_count);
assert.equal(JSON.parse(db.prepare("SELECT value FROM meta WHERE key='semantic_sha256'").get().value),projection.semantic_sha256);
assert.equal(parsed.db.semantic_sha256,projection.semantic_sha256);
assert.equal(parsed.db.sha256,hash(dbBytes));
assert.equal(parsed.db.sha256,projection.db_sha256);
assert.equal(parsed.revision,projection.revision);
assert.equal(parsed.authoring_revision,projection.authoring_revision);
db.close();
const request=(path,options={})=>new Request("https://example.invalid"+path,options);
const get=(handler,path,options)=>handler(request(path,options));
const manifestPath="/v4/food/manifest", dbPath="/v4/food/food.db";
let handler=createFoodDbHandler(manifestBytes,dbBytes);
for(const [path,bytes] of [[manifestPath,manifestBytes],[dbPath,dbBytes]]) {
  const received=await get(handler,path);
  assert.equal(received.status,200);
  assert.equal(received.headers.get("ETag"),'"'+hash(bytes)+'"');
  assert.equal(received.headers.get("Content-Length"),String(bytes.length));
  assert.equal(received.headers.get("Cache-Control"),"no-store");
  assert.deepEqual(Buffer.from(await received.arrayBuffer()),bytes);
  const tag='"'+hash(bytes)+'"';
  const cached=await get(handler,path,{headers:{"If-None-Match":tag}});
  assert.equal(cached.status,304);
  assert.equal(cached.headers.get("ETag"),tag);
  assert.equal((await cached.arrayBuffer()).byteLength,0);
  for(const invalid of ["W/"+tag,"*",tag+', "other"','"other"']) {
    assert.equal((await get(handler,path,{headers:{"If-None-Match":invalid}})).status,200);
  }
  assert.equal((await get(handler,path,{method:"HEAD"})).status,405);
  assert.equal((await get(handler,path,{method:"POST"})).status,405);
  assert.equal((await get(handler,path+"?unused=1")).status,404);
  assert.equal((await get(handler,path+"/")).status,404);
}
assert.equal((await get(handler,"/v2/food")).status,404);
assert.equal((await get(handler,"/v4/food/objects/"+parsed.db.sha256+".json")).status,404);
const canonical=v=>{
  if(v===null||typeof v!=="object") return JSON.stringify(v);
  if(Array.isArray(v)) return "["+v.map(canonical).join(",")+"]";
  return "{"+Object.keys(v).sort().map(k=>JSON.stringify(k)+":"+canonical(v[k])).join(",")+"}";
};
const encode=v=>Buffer.from(canonical(v)+"\n");
const corrupt=Buffer.from(dbBytes);
corrupt[100]^=1;
for(const data of [undefined,corrupt,dbBytes.subarray(0,dbBytes.length-1),new Uint8Array(8*1024*1024+1)]) {
  handler=createFoodDbHandler(manifestBytes,data);
  assert.equal((await get(handler,manifestPath)).status,200);
  const denied=await get(handler,dbPath,{headers:{"If-None-Match":'"'+parsed.db.sha256+'"'}});
  assert.equal(denied.status,503);
  assert.equal(denied.headers.get("ETag"),null);
}
const revoked=encode({...parsed,withdrawals:[parsed.db.sha256]});
handler=createFoodDbHandler(revoked,dbBytes);
assert.equal((await get(handler,manifestPath)).status,200);
assert.equal((await get(handler,dbPath,{headers:{"If-None-Match":'"'+parsed.db.sha256+'"'}})).status,410);
for(const bad of [Buffer.from(manifestBytes.toString().trim()),Buffer.from('{"schema_version":2,'+manifestBytes.toString().slice(1)),
  encode({...parsed,sequence:0}),encode({...parsed,channel:"public"}),encode({...parsed,built_at:"2027-02-30T00:00:00Z"}),
  encode({...parsed,db:{...parsed.db,key:"../food.db"}}),encode({...parsed,db:{...parsed.db,size:8*1024*1024+1}}),
  encode({...parsed,withdrawals:[parsed.db.sha256,parsed.db.sha256]}),new Uint8Array(64*1024+1)]) {
  handler=createFoodDbHandler(bad,dbBytes);
  assert.equal((await get(handler,manifestPath)).status,503);
  assert.equal((await get(handler,dbPath)).status,503);
}
const fake=Buffer.alloc(dbBytes.length,0);
handler=createFoodDbHandler(encode({...parsed,db:{...parsed.db,sha256:hash(fake)}}),fake);
assert.equal((await get(handler,dbPath)).status,503);
const mutable=Buffer.from(dbBytes),mutableManifest=Buffer.from(manifestBytes);
handler=createFoodDbHandler(mutableManifest,mutable);
mutable.fill(0);mutableManifest.fill(0);
assert.equal((await get(handler,dbPath)).status,200);
assert.deepEqual(Buffer.from(await (await get(handler,manifestPath)).arrayBuffer()),manifestBytes);
console.log("SQLite projection parity, exact byte/ETag, withdrawal, size, corruption and path checks passed");
