// Join only currently visible directory rows. Never reuse a revoked listing from a snapshot.
import {directory} from "../pool/public-directory.mjs";
import food from "./food_db_projection.mjs";
const coreIds=new Set(food.core_ids);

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
      scan:record?{day:record.day,...JSON.parse(record.summary)}:null});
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
  const body=await request.json().catch(()=>null);
  if(!body?.platforms || !body?.foods || !body?.areas) return reply({},400);
  const clean={};
  // The coverage runner may skip a duplicate only when the accepted scan
  // carried the current release identity. Historic unmarked scans remain
  // readable but cannot supply duplicate-suppression provenance.
  if(Object.hasOwn(body,"scanContract") || Object.hasOwn(body,"semantic_sha256")) {
    if(body.scanContract!==1 || body.semantic_sha256!==food.semantic_sha256) return reply({},400);
    clean.scanContract=1;
    clean.semantic_sha256=food.semantic_sha256;
  }
  for(const [field,pattern,width] of [["platforms",/^[a-z][a-z0-9_]{1,40}$/,5],
      ["foods",/^[A-Z]{2}\/[a-z0-9_]+$/,1],["areas",/^[A-Z]{2}\/[a-z_]+$/,2]]) {
    clean[field]={};
    for(const [key,counts] of Object.entries(body[field])) {
      if(!pattern.test(key)||!Array.isArray(counts)||counts.length!==width||
          counts.some(n=>!Number.isSafeInteger(n)||n<0||n>100000)||
          (field==="foods"&&!coreIds.has(key.split("/")[1]))) return reply({},400);
      clean[field][key]=counts;
    }
  }
  if(body.menuDetails!==undefined) {
    if(!body.menuDetails || typeof body.menuDetails!=="object" || Array.isArray(body.menuDetails)) return reply({},400);
    clean.menuDetails={};
    const states=["advertisedComplete","observedText","partial","imageOnly","linkOnly","hintsOnly","empty","noReader","emptySearch","failed"];
    for(const [key,row] of Object.entries(body.menuDetails)) {
      if(!Object.hasOwn(clean.platforms,key)||!row||!states.includes(row.state)||
         [row.items,row.photos,row.links].some(n=>!Number.isSafeInteger(n)||n<0||n>100000)||
         row.items!==clean.platforms[key][3]) return reply({},400);
      clean.menuDetails[key]={state:row.state,items:row.items,photos:row.photos,links:row.links};
      if(row.source_rows!==undefined) {
        const fields=["priced","categorized","described","noted","variant_rows"];
        if(!Number.isSafeInteger(row.source_rows)||row.source_rows<row.items||row.source_rows>100000||
           fields.some(k=>!Number.isSafeInteger(row[k])||row[k]<0||row[k]>row.source_rows)) return reply({},400);
        clean.menuDetails[key].source_rows=row.source_rows;
        for(const field of fields) clean.menuDetails[key][field]=row[field];
      }
    }
  }
  if(!Object.keys(clean.platforms).length || !Object.keys(clean.areas).length) return reply({},400);
  await db.prepare("INSERT OR REPLACE INTO knowledge_scan(day,summary) VALUES (?,?)").bind(day,JSON.stringify(clean)).run();
  return reply({day,platforms:Object.keys(clean.platforms).length,areas:Object.keys(clean.areas).length,foods:Object.keys(clean.foods).length});
}
