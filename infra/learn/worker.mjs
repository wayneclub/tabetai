import {knowledge,recordScan} from "./knowledge.mjs";
import food from "../../src/tabetai/knowledge/food-v2.json" with {type:"json"};
import {publishTrends,readTrends,trendDay} from "./trends.mjs";
import {release,latest} from "./release.mjs";
import {installationToken} from "./app.mjs";
import manifest from "./manifest.json" with {type:"json"};

const workflow = "https://api.github.com/repos/wayneclub/tabetai/actions/workflows/platform-apis.yml/dispatches";
const dayOf = now => new Date(now).toISOString().slice(0,10);
const json = (data,status=200) => Response.json(data,{status,headers:{"Cache-Control":"no-store"}});
function requireValid(condition) {
  if (!condition) throw new TypeError("invalid report");
}
function exact(data, keys) {
  requireValid(data && Object.keys(data).length===keys.length && keys.every(k=>Object.hasOwn(data,k)));
}

export function summarize(input) {
  exact(input.providers,manifest.providers);
  exact(input.quality,manifest.cases);
  exact(input.menus,manifest.sources);
  const providers={}, quality={}, gaps=[], totals={};
  let errors=0;
  for (const name of manifest.providers) {
    const state=input.providers[name];
    requireValid(["ok","changed","blocked","timeout"].includes(state));
    providers[name]=state;
    if(state==="changed" || state==="timeout") errors++;
  }
  for (const key of manifest.cases) {
    const row=input.quality[key];
    const [market,,action]=key.split("/");
    const group=totals[market+"/"+action]??={slots:0,returned:0,titles:0,failed:0};
    group.slots+=5;
    if (row.error) {
      quality[key]={error:"trial_failed"};
      errors++;
      group.failed++;
      gaps.push({key,reason:"trial_failed"});
      continue;
    }
    const clean={};
    for (const field of ["count","menu_titles","base","delivery","options","location","distinct_urls"]) {
      const v=row[field];
      requireValid(Number.isInteger(v) && v>=0 && v<=5 && v<=row.count);
      clean[field]=v;
    }
    requireValid(clean.delivery<=clean.menu_titles && clean.menu_titles+clean.base+clean.options<=clean.count);
    if(Number.isFinite(row.seconds)) clean.seconds=row.seconds;
    if(manifest.providers.includes(row.provider)) clean.provider=row.provider;
    if(row.branches) {
      requireValid(Array.isArray(row.branches) && row.branches.length<=row.count);
      clean.branches=row.branches.map(({provider,id,rank,basis,title,protected:keep})=>{
        requireValid(manifest.providers.includes(provider) && typeof id==="string" &&
          /^[A-Za-z0-9_-]{1,100}$/.test(id) && Number.isInteger(rank) && rank>=1 && rank<=row.count);
        const branch=market+"/"+provider+"/"+id;
        if(title===undefined) return keep?{branch,rank,protected:true}:{branch,rank};
        requireValid(["item","menu","delivery_item","pickup_item"].includes(basis) &&
          typeof title==="string" && title.length<=300 && title.length>0);
        return {branch,rank,basis,title};
      });
    }
    quality[key]=clean;
    group.returned+=clean.count;
    group.titles+=clean.menu_titles;
    const missing=clean.count-clean.menu_titles-clean.base-clean.options;
    for(const [reason,n] of Object.entries({short_list:5-clean.count,temperature:clean.base,
      option:clean.options,missing_title:missing,location:clean.count-clean.location,
      duplicate_or_missing_url:clean.count-clean.distinct_urls})) {
      if(n) gaps.push({key,reason,n});
    }
  }
  gaps.sort((a,b)=>(b.n??0)-(a.n??0));
  return {providers,quality,totals,gaps,errors};
}

async function trigger(env,url,send=fetch) {
    const response=await send(url,{method:"POST",redirect:"manual",headers:{
      "User-Agent":"Tabetai-Learn","Authorization":"Bearer "+await installationToken(env,send),
      "Accept":"application/vnd.github+json","Content-Type":"application/json"
    },body:JSON.stringify({ref:"main"})});
    if(!response.ok) throw new Error("dispatch HTTP "+response.status);
}

export async function plan(env,now,dispatch,send=fetch) {
  const day=dayOf(now);
  const db=env.DB;
  await db.prepare("INSERT OR IGNORE INTO daily(day,scheduled) VALUES (?,?)").bind(day,now).run();
  const job=await db.prepare("SELECT completed,until_ms,attempts FROM daily WHERE day=?").bind(day).first();
  if(job.completed || job.until_ms>now || job.attempts>=3) return {day,pending:false};
  if(dispatch) {
    await trigger(env,workflow,send);
  }
  return {day,pending:true,dispatched:dispatch};
}

async function claim(db,now) {
  const lease=crypto.randomUUID();
  const job=await db.prepare(`UPDATE daily SET lease=?,until_ms=?,attempts=attempts+1
    WHERE day=? AND completed IS NULL AND coalesce(until_ms,0)<=? AND attempts<3 RETURNING day`)
    .bind(lease,now+45*60000,dayOf(now),now).first();
  if(!job) return json({pending:false});
  const data=await db.prepare("SELECT source,digest FROM menus").all();
  return json({day:job.day,lease,cases:manifest.cases,prior:Object.fromEntries(data.results.map(r=>[r.source,r.digest]))});
}

async function complete(db,input,now) {
  const {day,lease}=input;
  if(typeof day!=="string" || typeof lease!=="string") return json({},400);
  const valid=await db.prepare("SELECT 1 FROM daily WHERE day=? AND lease=? AND completed IS NULL AND until_ms>?")
    .bind(day,lease,now).first();
  if(!valid) return json({error:"expired or duplicate"},409);
  const report=summarize(input);
  const prior=await db.prepare("SELECT * FROM menus").all();
  const writes=[];
  report.sources={};
  const guard="EXISTS(SELECT 1 FROM daily WHERE day=? AND lease=? AND completed IS NULL)";
  const seen=new Map();
  for(const [key,row] of Object.entries(report.quality)) {
    const food=key.split("/")[1];
    for(const item of row.branches??[]) {
      if(!item.title) continue;
      const values=[item.branch,food,item.basis,item.title];
      seen.set(JSON.stringify(values),values);
    }
  }
  report.candidates=seen.size;
  const records=[...seen.values()];
  for(let i=0;i<records.length;i+=20) {
    writes.push(db.prepare(`INSERT INTO candidates
      SELECT value->>0,value->>1,value->>2,value->>3,?,? FROM json_each(?) WHERE ${guard}
      ON CONFLICT(branch,food,basis,title) DO UPDATE SET last_seen=excluded.last_seen`)
      .bind(day,day,JSON.stringify(records.slice(i,i+20)),day,lease));
  }
  for(const source of manifest.sources) {
    const old=prior.results.find(r=>r.source===source);
    const {digest,titles,error}=input.menus[source];
    if(error) {
      report.sources[source]={state:error==="review"?"review":"unavailable"};
      report.errors++;
      continue;
    }
    requireValid(typeof digest==="string" && /^[0-9a-f]{64}$/.test(digest));
    if(old?.digest===digest) {
      writes.push(db.prepare("UPDATE menus SET confirmed=? WHERE source=? AND "+guard).bind(day,source,day,lease));
      report.sources[source]={state:"unchanged",count:JSON.parse(old.titles).length};
      continue;
    }
    requireValid(Array.isArray(titles) && titles.length>0 && titles.length<=500 &&
      titles.every(t=>typeof t==="string" && t.length>0 && t.length<=300));
    const body=JSON.stringify(titles);
    const hash=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(body));
    requireValid(Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,"0")).join("")===digest);
    const before=new Set(old?JSON.parse(old.titles):[]);
    const after=new Set(titles);
    requireValid(after.size===titles.length);
    const added=titles.filter(t=>!before.has(t)),removed=[...before].filter(t=>!after.has(t));
    if(before.size && removed.length>before.size/2) {
      report.sources[source]={state:"review"};
      report.errors++;
      continue;
    }
    writes.push(db.prepare(`INSERT INTO revisions SELECT ?,?,?,?,? WHERE ${guard}`)
      .bind(source,day,digest,JSON.stringify(added),JSON.stringify(removed),day,lease));
    writes.push(db.prepare(`INSERT OR REPLACE INTO menus SELECT ?,?,?,?,? WHERE ${guard}`)
      .bind(source,digest,body,day,day,day,lease));
    report.sources[source]={state:old?"changed":"initial",count:titles.length,added:added.length,removed:removed.length};
  }
  writes.push(db.prepare("UPDATE daily SET completed=?,report=?,lease=NULL WHERE day=? AND lease=? AND completed IS NULL")
    .bind(now,JSON.stringify(report),day,lease));
  const results=await db.batch(writes);
  if(!results.at(-1).meta.changes) return json({error:"duplicate"},409);
  return json({day,errors:report.errors,totals:report.totals,sources:report.sources});
}

export default {
  async scheduled(event,env) {
    if(event.cron==="41 5 * * 3") return trigger(env,workflow.replace("platform-apis","food-trends"));
    if(event.cron==="23 6 * * *") return trigger(env,workflow.replace("platform-apis","directory-check"));
    const now=event.scheduledTime;
    await env.DB.prepare("DELETE FROM candidates WHERE last_seen<?").bind(dayOf(now-90*86400000)).run();
    await env.DB.batch(["daily","revisions","learning_release","knowledge_scan"].map(t=>env.DB.prepare("DELETE FROM "+t+" WHERE day<?").bind(dayOf(now-90*86400000))));
    if(event.cron==="37 3 * * *" && (await latest(env.DB)).day!==dayOf(now) &&
       await env.DB.prepare("SELECT 1 FROM daily WHERE day=? AND completed IS NOT NULL").bind(dayOf(now)).first())
      return trigger(env,workflow);
    await plan(env,now,true);
  },
  async fetch(request,env) {
    const path=new URL(request.url).pathname;
    const now=Date.now();
    if(request.method==="GET" && path.startsWith("/v3/")) {
      if(new URL(request.url).search) return json({},400);
      return knowledge(path,env,now);
    }
    if(request.method==="GET" && path==="/v2/food") {
      const headers={ETag:'"food-v2-'+food.revision+'"',"Cache-Control":"public, max-age=0, must-revalidate"};
      return request.headers.get("If-None-Match")===headers.ETag
        ? new Response(null,{status:304,headers}) : Response.json(food,{headers});
    }
    if(request.method==="GET" && /^\/trends\/(jp|kr|tw|us)$/.test(path))
      return readTrends(env.DB,path.slice(-2),trendDay(now));
    if(request.method==="GET" && ["/menus","/learning"].includes(path))
      return release(path,env.DB,dayOf(now));
    if(path==="/health" && request.method==="GET") {
      const job=await env.DB.prepare("SELECT day,scheduled,completed,attempts,report FROM daily ORDER BY day DESC LIMIT 1").first();
      const report=JSON.parse(job?.report??"null");
      const stale=!job || job.day<dayOf(now-97*60000) || (!job.completed && now>job.scheduled+60*60000);
      return json({day:job?.day,completed:job?.completed,attempts:job?.attempts,stale,
        errors:report?.errors,totals:report?.totals,states:report?.providers},stale?503:200);
    }
    if(!env.LEARN_KEY || request.headers.get("Authorization")!=="Bearer "+env.LEARN_KEY) return json({},401);
    if(request.method==="GET" && path==="/report") {
      const rows=await env.DB.prepare("SELECT day,report FROM daily WHERE completed IS NOT NULL ORDER BY day DESC LIMIT 7").all();
      return json(rows.results.map(r=>({day:r.day,...JSON.parse(r.report)})));
    }
    if(request.method==="GET" && path==="/changes")
      return json((await env.DB.prepare("SELECT * FROM revisions ORDER BY day DESC LIMIT 20").all()).results);
    if(request.method!=="POST") return json({},405);
    if(path==="/v3/scan") return recordScan(request,env.DB,dayOf(now));
    if(path==="/trends") return publishTrends(request,env.DB,trendDay(now));
    if(path==="/study" || path==="/simulate-withdrawal") return release(path,env.DB,dayOf(now));
    if(path==="/evaluate") {
      if(Number(request.headers.get("Content-Length")??Infinity)>60000) return json({},413);
      return release(path,env.DB,dayOf(now),await request.json());
    }
    if(path==="/directory") {
      await trigger(env,workflow.replace("platform-apis","directory-check"));
      return json({dispatched:true});
    }
    if(path==="/retry-learning") {
      if((await latest(env.DB)).day===dayOf(now)) return json({pending:false});
      await trigger(env,workflow);
      return json({dispatched:true});
    }
    if(path==="/dispatch" || path==="/plan") return json(await plan(env,now,path==="/dispatch"));
    if(path==="/claim") return claim(env.DB,now);
    if(path!=="/complete") return json({},404);
    if(Number(request.headers.get("Content-Length")??Infinity)>500000) return json({},413);
    try { return await complete(env.DB,await request.json(),now); }
    catch(err) {
      if(err instanceof SyntaxError || err.message==="invalid report") return json({error:"invalid report"},400);
      throw err;
    }
  }
};
