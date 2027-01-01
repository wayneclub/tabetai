// Shared branch/menu title publication has no verified source-specific,
// channel-specific retention/display grant for this installation. A public
// menu, a title match, a runner secret or an experiment is not a grant.
// Aggregate panel counters remain operational; no branch IDs or title
// strings are retained or re-served by this Worker.
import manifest from "./manifest.json" with {type:"json"};

export const TITLE_SCOPE="source_rights_unverified";
export const AGGREGATE_ONLY=true;
const states=new Set(["ok","changed","blocked","timeout"]);
const counters=["count","menu_titles","base","delivery","options","location","distinct_urls"];
const totalKeys=["slots","returned","titles","failed"];
const gapReasons=new Set(["trial_failed","short_list","temperature","option","missing_title","location","duplicate_or_missing_url"]);
const totalGroups=new Set(manifest.cases.map(key=>{
  const [market,,action]=key.split("/");
  return market+"/"+action;
}));
const number=(value,max=100000)=>Number.isSafeInteger(value)&&value>=0&&value<=max;
const object=value=>value&&typeof value==="object"&&!Array.isArray(value);

export function withheldSources() {
  // Fixed authored reference locations, never a stored page or title.
  return Object.fromEntries(manifest.sources.map(source=>[source,{state:"withheld_rights"}]));
}

// Historical rows can predate this scope decision. Project only explicitly
// permitted numeric/enum fields even for an authenticated report read;
// never echo unknown fields, branches, source bodies or change deltas.
export function aggregateReport(report) {
  const providers={},quality={},totals={},gaps=[];
  if(object(report?.providers)) for(const name of manifest.providers) {
    if(states.has(report.providers[name])) providers[name]=report.providers[name];
  }
  if(object(report?.quality)) for(const key of manifest.cases) {
    const row=report.quality[key];
    if(!object(row)) continue;
    if(row.error) {
      quality[key]={error:"trial_failed"};
      continue;
    }
    const clean={};
    for(const field of counters) if(number(row[field],5)) clean[field]=row[field];
    if(Number.isFinite(row.seconds)&&row.seconds>=0) clean.seconds=row.seconds;
    if(manifest.providers.includes(row.provider)) clean.provider=row.provider;
    quality[key]=clean;
  }
  if(object(report?.totals)) for(const key of totalGroups) {
    const row=report.totals[key];
    if(!object(row)) continue;
    totals[key]=Object.fromEntries(totalKeys.filter(k=>number(row[k])).map(k=>[k,row[k]]));
  }
  if(Array.isArray(report?.gaps)) for(const gap of report.gaps) {
    if(!object(gap)||!manifest.cases.includes(gap.key)||!gapReasons.has(gap.reason)) continue;
    gaps.push({key:gap.key,reason:gap.reason,...(number(gap.n)?{n:gap.n}:{})});
  }
  return {providers,quality,totals,gaps,errors:number(report?.errors)?report.errors:0,
    sources:withheldSources(),candidates:0,titleEvidence:TITLE_SCOPE};
}

// A corrupt row is not an empty successful panel. Historical panels may use
// an older manifest, so keep their validated subset without current-day claims.
export function readAggregateReport(raw) {
  if(typeof raw!=="string"||raw.length>500000||new TextEncoder().encode(raw).length>500000) return null;
  let parsed;
  try { parsed=JSON.parse(raw); } catch { return null; }
  if(!object(parsed)||!object(parsed.providers)||!object(parsed.quality)||!object(parsed.totals)||
    !Array.isArray(parsed.gaps)||!number(parsed.errors)) return null;
  const report=aggregateReport(parsed);
  if(!Object.keys(report.providers).length||!Object.keys(report.quality).length||!Object.keys(report.totals).length) return null;
  for(const name of manifest.providers) {
    if(Object.hasOwn(parsed.providers,name)&&!states.has(parsed.providers[name])) return null;
  }
  for(const key of manifest.cases) {
    if(!Object.hasOwn(parsed.quality,key)) continue;
    const row=parsed.quality[key];
    if(!object(row)) return null;
    if(row.error) {
      if(typeof row.error!=="string"||row.error.length>200) return null;
      continue;
    }
    if(counters.some(k=>!number(row[k],5)||row[k]>row.count)||row.delivery>row.menu_titles||
      row.menu_titles+row.base+row.options>row.count||
      (Object.hasOwn(row,"seconds")&&(!Number.isFinite(row.seconds)||row.seconds<0||row.seconds>45*60))) return null;
  }
  for(const key of totalGroups) {
    if(!Object.hasOwn(parsed.totals,key)) continue;
    const row=parsed.totals[key];
    if(!object(row)||totalKeys.some(k=>!number(row[k]))||row.slots%5||row.returned>row.slots||
      row.titles>row.returned||row.failed*5>row.slots) return null;
  }
  return report;
}
