// Local canary only. Fixture-supplied bytes are never read from a binding or
// fetched over the network. The compiler owns culinary semantic approval.
const MANIFEST_LIMIT=64*1024;
const ARTIFACT_LIMIT=256*1024;
const MARKETS=new Set(["JP","US","KR","TW"]);
const HASH=/^[0-9a-f]{64}$/;
const ID=/^[a-z][a-z0-9_]{0,63}$/;
const LOCALE=/^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$/;
const exactHash=value=>typeof value==="string"&&HASH.test(value);
const nonempty=value=>typeof value==="string"&&value.trim().length>0;
const integer=value=>Number.isSafeInteger(value)&&value>0;
const record=value=>value!==null&&typeof value==="object"&&!Array.isArray(value);
const strings=value=>Array.isArray(value)&&value.every(nonempty);
const stringRecord=value=>record(value)&&Object.entries(value).every(([k,v])=>nonempty(k)&&nonempty(v));
const keys=(obj,required,optional=[])=>record(obj)&&required.every(k=>Object.hasOwn(obj,k))&&
  Object.keys(obj).every(k=>required.includes(k)||optional.includes(k));
const sortedUnique=(value,maximum,required=false)=>Array.isArray(value)&&value.length<=maximum&&
  (!required||value.length>0)&&value.every(exactHash)&&value.every((x,i)=>i===0||value[i-1]<x);
const printable=(value,max)=>nonempty(value)&&[...value].length<=max&&!/[\p{C}\p{Z}]/u.test(value.replaceAll(" ",""));
const searchLabel=value=>printable(value,100)&&!/^[-\s]/u.test(value);
const idText=value=>typeof value==="string"&&/^[a-z][a-z0-9_]*$/.test(value)&&value.length<=100;
const uniqueList=(value,validate,{min=0,max=100}={})=>Array.isArray(value)&&value.length>=min&&value.length<=max&&
  value.every(validate)&&new Set(value).size===value.length;
const profileList=value=>Array.isArray(value)&&value.length>=1&&value.length<=100&&value.every(x=>printable(x,250));
// Matches the canary profile schema's precaution vocabulary; these remain
// possible concerns, never a claim about a venue or a dietary certification.
const PRECAUTIONS=new Set("beef pork chicken poultry lamb fish shellfish shrimp crab crustacean seafood wheat gluten barley rye buckwheat milk egg soy sesame peanut nuts alliums alcohol raw honey mustard caffeine sugar meat".split(" "));

function ownedBytes(value,limit) {
  const bytes=value instanceof Uint8Array?value:value instanceof ArrayBuffer?new Uint8Array(value):null;
  if(!bytes||bytes.byteLength===0||bytes.byteLength>limit) throw Error("invalid artifact byte length");
  return new Uint8Array(bytes);
}

// Python's sorted-key JSON order is by Unicode code point, not UTF-16 code
// units or JavaScript's special enumeration order for integer-like keys.
function compareKeys(a,b) {
  const left=[...a],right=[...b];
  for(let i=0;i<Math.min(left.length,right.length);i++) {
    const difference=left[i].codePointAt(0)-right[i].codePointAt(0);
    if(difference) return difference;
  }
  return left.length-right.length;
}
function canonical(value, depth=0) {
  if(depth>64) throw Error("artifact too deeply nested");
  if(value===null||typeof value==="boolean") return JSON.stringify(value);
  if(typeof value==="number") {
    if(!Number.isSafeInteger(value)) throw Error("invalid artifact number");
    return String(value);
  }
  if(typeof value==="string") {
    if(/[\uD800-\uDFFF]/u.test(value)) throw Error("invalid Unicode scalar");
    return JSON.stringify(value);
  }
  if(Array.isArray(value)) return "["+value.map(v=>canonical(v,depth+1)).join(",")+"]";
  if(record(value)) return "{"+Object.keys(value).sort(compareKeys).map(k=>
    canonical(k,depth+1)+":"+canonical(value[k],depth+1)).join(",")+"}";
  throw Error("invalid artifact JSON");
}
function parseCanonical(bytes) {
  const text=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(bytes);
  const value=JSON.parse(text);
  // This also rejects duplicate keys, noncanonical whitespace, escapes and
  // number spellings. Responses always use the original byte buffer.
  if(canonical(value)+"\n"!==text) throw Error("noncanonical artifact JSON");
  return value;
}
async function digest(bytes) {
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),
    n=>n.toString(16).padStart(2,"0")).join("");
}
function utc(value) {
  if(typeof value!=="string"||!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z$/.test(value)||value.startsWith("0000-")) return false;
  const date=new Date(value);
  return !Number.isNaN(date.valueOf())&&date.toISOString().slice(0,19)===value.slice(0,19);
}
function descriptor(value,market=false) {
  const required=["version","schema_version","size","sha256","key"];
  if(market) required.push("compatible_core_sha256");
  return keys(value,required)&&value.schema_version===1&&integer(value.size)&&value.size<=ARTIFACT_LIMIT&&
    exactHash(value.sha256)&&value.version==="sha256:"+value.sha256&&value.key==="objects/"+value.sha256+".json"&&
    (!market||sortedUnique(value.compatible_core_sha256,8,true));
}
function manifestShape(value) {
  if(!keys(value,["schema_version","channel","sequence","authoring_revision","built_at","global","markets","withdrawals"])||
      value.schema_version!==1||value.channel!=="local_canary"||!integer(value.sequence)||
      typeof value.authoring_revision!=="string"||!/^sha256:[0-9a-f]{64}$/.test(value.authoring_revision)||
      !utc(value.built_at)||!descriptor(value.global)||!record(value.markets)||
      !sortedUnique(value.withdrawals,1024)) throw Error("invalid canary manifest");
  const refs=new Map([[value.global.sha256,{descriptor:value.global,market:null}]]);
  for(const [market,part] of Object.entries(value.markets)) {
    if(!MARKETS.has(market)||!descriptor(part,true)||!part.compatible_core_sha256.includes(value.global.sha256)||refs.has(part.sha256))
      throw Error("invalid market descriptor");
    refs.set(part.sha256,{descriptor:part,market});
  }
  return refs;
}
function crosswalkShape(value,entities) {
  if(!keys(value,["schema_version","status","vocabulary_revision","foods"])||value.schema_version!==1||
      value.status!=="approved"||!integer(value.vocabulary_revision)||!record(value.foods)||
      Object.keys(value.foods).length!==Object.keys(entities).length) return false;
  const same=new Set();
  for(const [id,row] of Object.entries(value.foods)) {
    if(!Object.hasOwn(entities,id)||!keys(row,["old","relation"],["note","different"])||
        !["same","broader","narrower","related","none"].includes(row.relation)||
        !(row.relation==="none"?row.old===null:nonempty(row.old))||
        (Object.hasOwn(row,"note")&&!nonempty(row.note))||
        (Object.hasOwn(row,"different")&&!strings(row.different)&&!stringRecord(row.different))) return false;
    const different=Array.isArray(row.different)?row.different:Object.keys(row.different||{});
    if(different.includes(row.old)) return false;
    if(row.relation==="same") {
      if(same.has(row.old)) return false;
      same.add(row.old);
    }
  }
  return true;
}
function coreShape(value) {
  if(!keys(value,["schema_version","status","vocabulary_revision","entities","crosswalk"])||value.schema_version!==1||
      value.status!=="search_only"||!integer(value.vocabulary_revision)||!record(value.entities)||
      !Object.keys(value.entities).length||!crosswalkShape(value.crosswalk,value.entities)) return false;
  const entities=value.entities;
  if(!Object.entries(entities).every(([id,row])=>ID.test(id)&&keys(row,["labels","aliases","parents","tags"])&&
      record(row.labels)&&Object.hasOwn(row.labels,"en")&&Object.entries(row.labels).every(([k,text])=>LOCALE.test(k)&&searchLabel(text))&&
      uniqueList(row.aliases,searchLabel)&&uniqueList(row.parents,idText)&&row.parents.every(k=>Object.hasOwn(entities,k))&&uniqueList(row.tags,idText))) return false;
  const done=new Set();
  function visit(id,path) {
    if(path.has(id)||path.size>=32) return false;
    if(done.has(id)) return true;
    path.add(id);
    if(!entities[id].parents.every(parent=>visit(parent,path))) return false;
    path.delete(id);
    done.add(id);
    return true;
  }
  return Object.keys(entities).every(id=>visit(id,new Set()));
}
function configShape(value,entities) {
  if(!keys(value,["language","picks","cities","defaults"],["queries"])||typeof value.language!=="string"||
      !LOCALE.test(value.language)||value.language.length>100||!uniqueList(value.picks,idText,{min:1})||!value.picks.every(k=>Object.hasOwn(entities,k))||
      !record(value.cities)||!Object.entries(value.cities).every(([city,ids])=>printable(city,ARTIFACT_LIMIT)&&uniqueList(ids,idText,{min:1})&&ids.every(k=>value.picks.includes(k)))||
      !stringRecord(value.defaults)||!Object.entries(value.defaults).every(([word,k])=>printable(word,ARTIFACT_LIMIT)&&Object.hasOwn(entities,k)&&!Object.hasOwn(entities,word))) return false;
  return !Object.hasOwn(value,"queries")||(record(value.queries)&&Object.entries(value.queries).every(([id,rule])=>
    ID.test(id)&&keys(rule,[],["word","aliases"])&&(Object.hasOwn(entities,id)||nonempty(rule.word))&&
    (!Object.hasOwn(rule,"word")||nonempty(rule.word))&&(!Object.hasOwn(rule,"aliases")||
      (strings(rule.aliases)&&new Set(rule.aliases).size===rule.aliases.length))));
}
function marketShape(value,market,entities) {
  return keys(value,["schema_version","status","market","config","recipes_scope","dietary_status","profiles"])&&
    value.schema_version===1&&value.status==="search_only"&&value.market===market&&
    value.recipes_scope==="typical_example"&&value.dietary_status==="unverified"&&configShape(value.config,entities)&&record(value.profiles)&&
    value.config.picks.every(id=>Object.hasOwn(value.profiles,id))&&
    Object.entries(value.profiles).every(([id,row])=>Object.hasOwn(entities,id)&&
      keys(row,["market","ingredients","method","flavor","check"],["check_scope"])&&
      (!Object.hasOwn(row,"check_scope")||row.check_scope==="example_only")&&row.market===market&&profileList(row.ingredients)&&
      printable(row.method,1000)&&printable(row.flavor,1000)&&profileList(row.check)&&row.check.every(check=>PRECAUTIONS.has(check)));
}
function status(code,headers={}) {
  return new Response(null,{status:code,headers:{"Cache-Control":"no-store",...headers}});
}
function representation(bytes,hash,request) {
  const etag='"'+hash+'"';
  const headers={ETag:etag,"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store"};
  if(request.headers.get("If-None-Match")===etag) return status(304,headers);
  return new Response(bytes,{status:200,headers:{...headers,"Content-Length":String(bytes.byteLength)}});
}

/** Construct a request handler using only an immutable snapshot of fixture bytes. */
export function createArtifactHandler(manifestBytes,objects) {
  let raw,manifest,refs,manifestTag;
  const supplied=new Map(),validated=new Map();
  try {
    raw=ownedBytes(manifestBytes,MANIFEST_LIMIT);
    manifest=parseCanonical(raw);
    refs=manifestShape(manifest);
    for(const [hash,{descriptor:part}] of refs) {
      if(manifest.withdrawals.includes(hash)) continue;
      try {
        const data=objects instanceof Map?objects.get(part.key):Object.hasOwn(objects||{},part.key)?objects[part.key]:null;
        const bytes=ownedBytes(data,ARTIFACT_LIMIT);
        if(bytes.byteLength===part.size) supplied.set(hash,bytes);
      } catch { /* unavailable fixture artifact */ }
    }
    manifestTag=digest(raw).catch(()=>null);
  } catch { /* fail closed without serving a corrupt manifest */ }

  // Verification is done once per fixture object, before even a 304. The
  // manifest remains independently usable to report withdrawals if a listed
  // replacement object is unavailable or corrupt.
  async function checked(hash) {
    if(!validated.has(hash)) validated.set(hash,(async()=>{
      const ref=refs.get(hash),bytes=supplied.get(hash);
      if(!ref||!bytes||await digest(bytes)!==hash) return null;
      const value=parseCanonical(bytes);
      if(!ref.market) return coreShape(value)?{bytes,value}:null;
      const core=await checked(manifest.global.sha256);
      return core&&marketShape(value,ref.market,core.value.entities)?{bytes,value}:null;
    })().catch(()=>null));
    return validated.get(hash);
  }
  return async request=>{
    if(request.method!=="GET") return status(405,{Allow:"GET"});
    let url;
    try { url=new URL(request.url); } catch { return status(400); }
    if(!["https:","http:"].includes(url.protocol)||url.href.includes("?")||url.href.includes("#")) return status(400);
    const isManifest=url.pathname==="/v4/food/manifest";
    const object=/^\/v4\/food\/objects\/([0-9a-f]{64})\.json$/.exec(url.pathname);
    if(!isManifest&&!object) return status(404);
    if(!manifestTag||!(await manifestTag)) return status(503);
    if(isManifest) return representation(raw,await manifestTag,request);
    const hash=object[1];
    if(!refs.has(hash)||manifest.withdrawals.includes(hash)) return status(404);
    const data=await checked(hash);
    return data?representation(data.bytes,hash,request):status(503);
  };
}
