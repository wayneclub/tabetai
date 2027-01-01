import {knowledge,recordScan} from "./knowledge.mjs";
import {publishTrends,readTrends,trendDay} from "./trends.mjs";
import {release} from "./release.mjs";
import {boundedJSON} from "./request-body.mjs";
import {installationToken} from "./app.mjs";
import manifest from "./manifest.json" with {type:"json"};
import {AGGREGATE_ONLY,TITLE_SCOPE,readAggregateReport,withheldSources} from "./source-rights.mjs";

const workflow = "https://api.github.com/repos/wayneclub/tabetai/actions/workflows/platform-apis.yml/dispatches";
const dayOf = now => new Date(now).toISOString().slice(0,10);
const json = (data,status=200) => Response.json(data,{status,headers:{"Cache-Control":"no-store"}});
function requireValid(condition) {
  if (!condition) throw new TypeError("invalid report");
}
const object=value=>value!==null&&typeof value==="object"&&!Array.isArray(value);
function exact(data, keys) {
  requireValid(object(data) && Object.keys(data).length===keys.length && keys.every(k=>Object.hasOwn(data,k)));
}

export function summarize(input) {
  requireValid(object(input));
  exact(input.providers,manifest.providers);
  exact(input.quality,manifest.cases);
  // New clients send no title source data. An already in-flight legacy
  // client with the exact historic source keyset is accepted only for
  // its aggregate counts; titles, hashes and branch IDs are discarded.
  requireValid(input.menus && typeof input.menus==="object" && !Array.isArray(input.menus));
  if(Object.keys(input.menus).length) exact(input.menus,manifest.sources);
  else exact(input.menus,[]);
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
    requireValid(object(row));
    const [market,,action]=key.split("/");
    const group=totals[market+"/"+action]??={slots:0,returned:0,titles:0,failed:0};
    group.slots+=5;
    if (row.error) {
      requireValid(typeof row.error==="string"&&row.error.length<=200);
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
    if(Object.hasOwn(row,"seconds")) {
      requireValid(Number.isFinite(row.seconds)&&row.seconds>=0&&row.seconds<=45*60);
      clean.seconds=row.seconds;
    }
    if(manifest.providers.includes(row.provider)) clean.provider=row.provider;
    // No title or branch identifier is authorized for cross-user retention.
    // Even a legacy client including the field must not copy it to report.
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
  return json({day:job.day,lease,cases:manifest.cases,providers:manifest.providers,
    sources:[],prior:{},aggregate_only:AGGREGATE_ONLY});
}

function exactPanel(report) {
  return report&&Object.keys(report.providers).length===manifest.providers.length&&
    Object.keys(report.quality).length===manifest.cases.length;
}
function currentReport(report) {
  if(!exactPanel(report)) return null;
  try {
    const expected=summarize({providers:report.providers,quality:report.quality,menus:{}});
    if(expected.errors!==report.errors||JSON.stringify(expected.gaps)!==JSON.stringify(report.gaps)||
      Object.keys(expected.totals).length!==Object.keys(report.totals).length||
      Object.entries(expected.totals).some(([key,row])=>!report.totals[key]||
        Object.entries(row).some(([field,value])=>report.totals[key][field]!==value))) return null;
    return report;
  } catch { return null; }
}

async function complete(db,input) {
  if(!object(input)) return json({error:"invalid report"},400);
  const {day,lease}=input;
  if(typeof day!=="string" || typeof lease!=="string") return json({},400);
  const report=summarize(input);
  // One fenced write, using the clock after bounded body validation. A
  // duplicate, superseded or expired lease cannot commit a report.
  report.sources=withheldSources();
  report.candidates=0;
  report.titleEvidence=TITLE_SCOPE;
  const now=Date.now();
  const accepted=await db.prepare(`UPDATE daily SET completed=?,report=?,lease=NULL
    WHERE day=? AND lease=? AND completed IS NULL AND until_ms>? RETURNING day`)
    .bind(now,JSON.stringify(report),day,lease,now).first();
  if(!accepted) return json({error:"expired or duplicate"},409);
  return json({day,errors:report.errors,totals:report.totals,sources:report.sources});
}

export default {
  async scheduled(event,env) {
    if(event.cron==="41 5 * * 3") return trigger(env,workflow.replace("platform-apis","food-trends"));
    if(event.cron==="23 6 * * *") return trigger(env,workflow.replace("platform-apis","directory-check"));
    const now=event.scheduledTime;
    await env.DB.prepare("DELETE FROM candidates WHERE last_seen<?").bind(dayOf(now-90*86400000)).run();
    await env.DB.batch(["daily","revisions","learning_release","knowledge_scan"].map(t=>env.DB.prepare("DELETE FROM "+t+" WHERE day<?").bind(dayOf(now-90*86400000))));
    // Retry only the aggregate daily panel; no title publication job
    // needs to be dispatched after a completed report.
    await plan(env,now,true);
  },
  async fetch(request,env) {
    const path=new URL(request.url).pathname;
    const now=Date.now();
    if(request.method==="GET" && path.startsWith("/v3/")) {
      if(new URL(request.url).search) return json({},400);
      return knowledge(path,env,now);
    }
    if(request.method==="GET" && /^\/trends\/(jp|kr|tw|us)$/.test(path))
      return readTrends(env.DB,path.slice(-2),trendDay(now));
    if(request.method==="GET" && ["/menus","/learning"].includes(path))
      return release(path,env.DB,dayOf(now));
    if(path==="/health" && request.method==="GET") {
      const job=await env.DB.prepare("SELECT day,scheduled,completed,attempts,report FROM daily ORDER BY day DESC LIMIT 1").first();
      const report=job?.completed?currentReport(readAggregateReport(job.report)):null;
      const stale=!job || job.day<dayOf(now-97*60000) ||
        (job.completed?!report:now>job.scheduled+60*60000);
      return json({day:job?.day,completed:job?.completed,attempts:job?.attempts,stale,
        errors:report?.errors,totals:report?.totals,states:report?.providers},stale?503:200);
    }
    if(!env.LEARN_KEY || request.headers.get("Authorization")!=="Bearer "+env.LEARN_KEY) return json({},401);
    if(request.method==="GET" && path==="/report") {
      const rows=await env.DB.prepare("SELECT day,report FROM daily WHERE completed IS NOT NULL ORDER BY day DESC LIMIT 7").all();
      return json(rows.results.map(r=>{
        const report=readAggregateReport(r.report);
        // Older smaller panels remain readable as historical aggregates. An
        // exact current panel must also match its stored aggregate totals.
        return report&&(!exactPanel(report)||currentReport(report))?{day:r.day,...report}:{day:r.day,status:"invalid_report"};
      }));
    }
    if(request.method==="GET" && path==="/changes")
      return json([]); // Historic unlicensed title deltas are not served.
    if(request.method!=="POST") return json({},405);
    if(path==="/v3/scan") return recordScan(request,env.DB,dayOf(now));
    if(path==="/trends") return publishTrends(request,env.DB,trendDay(now));
    if(path==="/study" || path==="/simulate-withdrawal") return release(path,env.DB,dayOf(now));
    if(path==="/evaluate") {
      if(Number(request.headers.get("Content-Length")??Infinity)>60000) return json({},413);
      return release(path,env.DB,dayOf(now));
    }
    if(path==="/directory") {
      await trigger(env,workflow.replace("platform-apis","directory-check"));
      return json({dispatched:true});
    }
    if(path==="/retry-learning")
      return json({pending:false,reason:TITLE_SCOPE,aggregate_only:AGGREGATE_ONLY});
    if(path==="/dispatch" || path==="/plan") return json(await plan(env,now,path==="/dispatch"));
    if(path==="/claim") return claim(env.DB,now);
    if(path!=="/complete") return json({},404);
    if(Number(request.headers.get("Content-Length")??Infinity)>500000) return json({},413);
    try { return await complete(env.DB,await boundedJSON(request,500000)); }
    catch(err) {
      if(err instanceof SyntaxError || err.message==="invalid report") return json({error:"invalid report"},400);
      throw err;
    }
  }
};
