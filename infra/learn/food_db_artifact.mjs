// Offline fixture only. No live or deployed Worker route reads this module.
// The compiler and local SQLite reader own semantic approval; the wire seam
// validates the exact issued bytes and independent withdrawal manifest.
const MANIFEST_LIMIT=64*1024, DB_LIMIT=8*1024*1024;
const HASH=/^[0-9a-f]{64}$/;
const MAGIC=new TextEncoder().encode("SQLite format 3\0");
const record=v=>v!==null&&typeof v==="object"&&!Array.isArray(v);
const exact=(obj,keys)=>record(obj)&&Object.keys(obj).length===keys.length&&keys.every(k=>Object.hasOwn(obj,k));
const hash=v=>typeof v==="string"&&HASH.test(v);
const integer=v=>Number.isSafeInteger(v)&&v>0;
function canonical(v) {
  if(v===null||typeof v==="boolean"||typeof v==="string"||typeof v==="number") return JSON.stringify(v);
  if(Array.isArray(v)) return "["+v.map(canonical).join(",")+"]";
  if(record(v)) return "{"+Object.keys(v).sort().map(k=>JSON.stringify(k)+":"+canonical(v[k])).join(",")+"}";
  throw Error("invalid manifest value");
}
function own(raw,limit) {
  const v=raw instanceof Uint8Array?raw:raw instanceof ArrayBuffer?new Uint8Array(raw):null;
  if(!v||v.byteLength===0||v.byteLength>limit) throw Error("invalid artifact size");
  return new Uint8Array(v);
}
function utc(v) {
  if(typeof v!=="string"||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$/.test(v)||v.startsWith("0000-")) return false;
  const time=new Date(v);
  return !Number.isNaN(time.valueOf())&&time.toISOString().slice(0,19)===v.slice(0,19);
}
function parseManifest(raw) {
  const text=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(raw);
  const v=JSON.parse(text);
  if(!exact(v,["schema_version","channel","sequence","revision","authoring_revision","built_at","db","withdrawals"])||
      ![2,3].includes(v.schema_version)||!["bundled","local_preview"].includes(v.channel)||
      !integer(v.sequence)||!integer(v.revision)||typeof v.authoring_revision!=="string"||
      !/^sha256:[0-9a-f]{64}$/.test(v.authoring_revision)||!utc(v.built_at)||
      !exact(v.db,["key","sha256","semantic_sha256","size"])||v.db.key!=="food.db"||
      !hash(v.db.sha256)||!hash(v.db.semantic_sha256)||!integer(v.db.size)||v.db.size>DB_LIMIT||
      !Array.isArray(v.withdrawals)||v.withdrawals.length>1024||
      !v.withdrawals.every((d,i)=>hash(d)&&(!i||v.withdrawals[i-1]<d))||
      canonical(v)+"\n"!==text) throw Error("invalid food DB manifest");
  return v;
}
async function digest(bytes) {
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),n=>n.toString(16).padStart(2,"0")).join("");
}
function sqliteHeader(bytes) {
  if(bytes.byteLength<100||!MAGIC.every((n,i)=>bytes[i]===n)) return false;
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  const page=view.getUint16(16)===1?65536:view.getUint16(16);
  return page>=512&&page<=65536&&(page&(page-1))===0&&bytes.byteLength%page===0&&
    view.getUint32(28)*page===bytes.byteLength&&view.getUint32(60)===2&&view.getUint32(68)===0x54424644&&
    bytes[18]===1&&bytes[19]===1; // No WAL sidecar required.
}
const response=(status,headers={})=>new Response(null,{status,headers:{"Cache-Control":"no-store",...headers}});
function representation(bytes,sha,request,type) {
  const ETag='"'+sha+'"', headers={ETag,"Content-Type":type,"Cache-Control":"no-store"};
  if(request.headers.get("If-None-Match")===ETag) return response(304,headers);
  return new Response(bytes,{status:200,headers:{...headers,"Content-Length":String(bytes.byteLength)}});
}
export function createFoodDbHandler(manifestBytes,dbBytes) {
  let manifest,raw,tag,verified;
  try {
    raw=own(manifestBytes,MANIFEST_LIMIT);
    manifest=parseManifest(raw);
    tag=digest(raw).catch(()=>null);
    // A verified manifest may still convey withdrawals when replacement bytes
    // are missing. No 304 or 200 ever conveys a corrupt/withdrawn DB.
    verified=(async()=>{
      if(manifest.withdrawals.includes(manifest.db.sha256)) return null;
      const bytes=own(dbBytes,DB_LIMIT);
      if(bytes.byteLength!==manifest.db.size||!sqliteHeader(bytes)||await digest(bytes)!==manifest.db.sha256) return null;
      return bytes;
    })().catch(()=>null);
  } catch { /* malformed manifest remains unavailable */ }
  return async request=>{
    const url=new URL(request.url);
    if(url.href.includes("?")||url.hash||!["/v4/food/manifest","/v4/food/food.db"].includes(url.pathname)) return response(404);
    if(request.method!=="GET") return response(405,{Allow:"GET"});
    if(!manifest||!await tag) return response(503);
    if(url.pathname==="/v4/food/manifest") return representation(raw,await tag,request,"application/json; charset=utf-8");
    if(manifest.withdrawals.includes(manifest.db.sha256)) return response(410);
    const bytes=await verified;
    return bytes?representation(bytes,manifest.db.sha256,request,"application/vnd.sqlite3"):response(503);
  };
}
