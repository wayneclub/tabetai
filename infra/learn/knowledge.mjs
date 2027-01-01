// Join only currently visible directory rows. Never reuse a revoked listing from a snapshot.
import {directory} from "../pool/public-directory.mjs";
import food from "./food_db_projection.mjs";
import manifest from "./manifest.json" with {type:"json"};
import {boundedJSON} from "./request-body.mjs";
const coreIds=new Set(food.core_ids), markets=new Set(food.market_order);
// Scan contract 1 includes the platform panel plus six booking-only readers.
// City keys are the fixed public directory scopes, never arbitrary queries.
const scanProviders=new Set([...manifest.providers,"covermanager","dish","resdiary","resty","toreta","zenchef"]);
const scanAreas=new Set(("CA/toronto US/nyc US/la KR/seoul TW/taipei TW/new_taipei TW/taichung TW/tainan TW/kaohsiung TW/hsinchu TW/taoyuan TW/chiayi " +
  "JP/ginza JP/umeda JP/kyoto JP/shinjuku GB/london FR/paris AU/sydney HK/hong_kong SG/singapore TH/bangkok TH/chiang_mai TH/phuket TH/pattaya " +
  "MY/kuala_lumpur VN/ho_chi_minh_city PH/manila ID/jakarta ID/bali").split(" "));
const object=value=>value!==null&&typeof value==="object"&&!Array.isArray(value);
const count=value=>Number.isSafeInteger(value)&&value>=0&&value<=100000;
const states=["advertisedComplete","observedText","partial","imageOnly","linkOnly","hintsOnly","empty","noReader","emptySearch","failed"];
const scanFields=["platforms","foods","areas","menuDetails","scanContract","semantic_sha256"];
const detailFields=["priced","categorized","described","noted","variant_rows"];
function projectScan(body,strict=false) {
  if(!object(body)||![body.platforms,body.foods,body.areas].every(object)||
    (strict&&Object.keys(body).some(k=>!scanFields.includes(k)))) return null;
  const clean={};
  if(Object.hasOwn(body,"scanContract")||Object.hasOwn(body,"semantic_sha256")) {
    if(body.scanContract!==1||typeof body.semantic_sha256!=="string"||!/^([a-f0-9]{64})$/.test(body.semantic_sha256)||
      (strict&&body.semantic_sha256!==food.semantic_sha256)) return null;
    clean.scanContract=1;
    clean.semantic_sha256=body.semantic_sha256;
  }
  for(const [field,width,admitted] of [["platforms",5,key=>scanProviders.has(key)],
    ["foods",1,key=>{const parts=key.split("/"); return parts.length===2&&markets.has(parts[0])&&coreIds.has(parts[1])}],
    ["areas",2,key=>scanAreas.has(key)]]) {
    clean[field]={};
    for(const [key,counts] of Object.entries(body[field])) {
      if(!admitted(key)) { if(strict) return null; continue; }
      if(!Array.isArray(counts)||counts.length!==width||!counts.every(count)||
        (field==="platforms"&&(counts[2]>4||counts[4]>counts[3]||(counts[2]!==3&&counts[3]!==0)))) return null;
      clean[field][key]=counts;
    }
  }
  if(!Object.keys(clean.platforms).length||!Object.keys(clean.areas).length) return null;
  if(Object.hasOwn(body,"menuDetails")) {
    if(!object(body.menuDetails)) return null;
    clean.menuDetails={};
    for(const [key,row] of Object.entries(body.menuDetails)) {
      if(!scanProviders.has(key)) { if(strict) return null; continue; }
      if(!Object.hasOwn(clean.platforms,key)||!object(row)||!states.includes(row.state)||
        ![row.items,row.photos,row.links].every(count)||row.items!==clean.platforms[key][3]||
        (strict&&Object.keys(row).some(k=>!["state","items","photos","links","source_rows",...detailFields].includes(k)))) return null;
      clean.menuDetails[key]={state:row.state,items:row.items,photos:row.photos,links:row.links};
      if(Object.hasOwn(row,"source_rows")) {
        if(!count(row.source_rows)||row.source_rows<row.items||detailFields.some(k=>!count(row[k])||row[k]>row.source_rows)) return null;
        clean.menuDetails[key].source_rows=row.source_rows;
        for(const field of detailFields) clean.menuDetails[key][field]=row[field];
      } else if(detailFields.some(k=>Object.hasOwn(row,k))) return null;
    }
  }
  return clean;
}
function readScan(record) {
  if(typeof record?.summary!=="string"||record.summary.length>64000||new TextEncoder().encode(record.summary).length>64000) return null;
  try {
    const clean=projectScan(JSON.parse(record.summary));
    return clean?{day:record.day,...clean}:null;
  } catch { return null; }
}

const reply=(data,status=200)=>Response.json(data,{status,headers:{"Cache-Control":"private, no-store"}});
const aliases=new Map();
for(const area of ["city-hall","little-india"])
  for(const p of ["eatigo","hungry_hub"])
    aliases.set("sg-nalan-"+p+"-"+area,"sg-nalan-"+area);

export function branches(market,area,groups,grants) {
  const places=new Map();
  const links=new Set();
  function add(id,provider,row) {
    if(links.has(row.url)) return;
    links.add(row.url);
    const branch=market+"/"+area+"/"+id;
    const entry=places.get(branch)??{branch,name:row.name,cuisine:row.cuisine||"",links:[]};
    entry.links.push({provider,url:row.url});
    places.set(branch,entry);
  }
  for(const group of groups) for(const row of group.rows) {
    if(row.link_status) continue;
    const id=aliases.get(row.listing)||group.provider+"/"+row.listing;
    add(id,group.provider,row);
  }
  for(const row of grants) add("grant/"+row.digest,row.provider,row);
  return [...places.values()];
}

export async function knowledge(path,env,now) {
  if(path==="/v3/knowledge") {
    const record=await env.DB.prepare("SELECT day,summary FROM knowledge_scan ORDER BY day DESC LIMIT 1").first();
    return reply({schema:3,revision:food.revision,markets:food.market_order,
      foods:coreIds.size,recipes:food.profile_count,
      foodRelease:{schema:food.schema_version,sequence:food.sequence,authoring_revision:food.authoring_revision,
        db_sha256:food.db_sha256,semantic_sha256:food.semantic_sha256},
      feeds:{trends:"/trends/{market}",index:"/v3/index/{market}/{area}"},
      menuTitleEvidence:"source_rights_unverified",
      platformFields:["bookingPatternPlusHits","verifiedLinks","menuState","items","recognized"],
      menuStates:["linkOnly","noMenuReader","emptySearch","read","failed"],
      menuDetailStates:["advertisedComplete","observedText","partial","imageOnly","linkOnly","hintsOnly","empty","noReader","emptySearch","failed"],
      areaFields:["branches","providers"],
      scan:readScan(record)});
  }
  const m=/^\/v3\/index\/([A-Z]{2})\/([a-z_]{2,32})$/.exec(path);
  if(!m) return reply({},404);
  const [,market,area]=m;
  const ts=Math.floor(now/1000);
  const [groups,grants]=await Promise.all([
    directory(env.POOL,market+"/"+area+"/1/all/any/1",ts,true,true),
    env.INDEX.prepare(`SELECT v.provider,v.digest,v.name,v.url FROM venues v JOIN index_grants g
      USING (market,provider,digest,url) WHERE v.market=?1 AND v.area=?2 AND g.channel='directory'
      AND g.attribution='none-required' AND g.revoked_at IS NULL AND g.starts_at<=?3 AND g.expires_at>?3
      AND g.discovery=1 AND g.live_mixing=1 AND g.retention=1 AND g.membership=1 AND g.display=1 LIMIT 80`)
      .bind(market,area,ts).all()
  ]);
  return reply({schema:3,market,area,branches:branches(market,area,groups,grants.results)});
}

export async function recordScan(request,db,day) {
  if(Number(request.headers.get("Content-Length")??Infinity)>64000) return reply({},413);
  const clean=projectScan(await boundedJSON(request,64000),true);
  if(!clean) return reply({},400);
  await db.prepare("INSERT OR REPLACE INTO knowledge_scan(day,summary) VALUES (?,?)").bind(day,JSON.stringify(clean)).run();
  return reply({day,platforms:Object.keys(clean.platforms).length,areas:Object.keys(clean.areas).length,foods:Object.keys(clean.foods).length});
}
