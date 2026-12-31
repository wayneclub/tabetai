// Validate a release from live first-party HTML with the same parsers as cron.
// Never accept a caller-supplied URL or write the feed's operational success flag.
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {independents,discover} from "./independent.mjs";
import {expansion,feeds,locations} from "./regional-feeds.mjs";
import {groups,branches} from "./group-links.mjs";
import {readPage} from "./alternate-pages.mjs";
import sites from "./sources.json" with {type:"json"};

const jobs=[
  ...independents.map(site=>[site,html=>discover(site,html)]),
  ...[...expansion,...feeds.filter(f=>f.area==="KR/seoul")].map(site=>[site,(html,alt)=>locations(site,html,alt)]),
  [groups[0],html=>{
    const found=branches(groups[0],html);
    const clean=html.replace(/<!--[\s\S]*?-->|<(script|style)\b[^>]*>[\s\S]*?<\/\1>/gi,"");
    const links=new Set([...clean.matchAll(/<a\s[^>]*?href="([^"?#]+)"/gi)].map(m=>m[1]));
    return [...found,...sites.filter(s=>s.origin===groups[0].origin && links.has(s.url))];
  }]
];
if(process.argv.includes("--toronto")) {
  const selected=jobs.filter(([s])=>s.market==="CA");
  jobs.splice(0,jobs.length,...selected);
}
const rows=[];
async function collect() {
  while(jobs.length) {
    const [site,parse]=jobs.shift();
    try {
      // The hotel also publishes a localized directory. Use that page directly
      // on release, without cookies, redirect following or stored HTML.
      const {html,fallback}=site.area==="KR/seoul"?{
        html:execFileSync("curl",["-q","--fail","--silent","--max-time","10","--max-filesize","1000000",
          "https://www.fourseasons.com/kr/seoul/dining/"],{encoding:"utf8"}),fallback:true
      }:await readPage(site.origin);
      const batch=parse(html,fallback);
      if(!batch.length || batch.length>60) throw Error("invalid count");
      rows.push(...batch);
    } catch(error) {
      console.error("Skipped",site.origin,error.message);
    }
  }
}
await Promise.all(Array.from({length:4},collect));
rows.sort((a,b)=>a.listing.localeCompare(b.listing));
for(const key of ["url","listing"]) {
  const seen=new Set(sites.filter(r=>!rows.includes(r)).map(r=>r[key]));
  for(const row of rows) {
    if(seen.has(row[key])) throw Error("Duplicate "+key);
    seen.add(row[key]);
  }
}
for(const row of rows) console.log(JSON.stringify(row));
if(process.argv.includes("--apply") && rows.length) {
  const payload=Buffer.from(JSON.stringify(rows)).toString("hex");
  const statement=`INSERT INTO directory(scope,provider,listing,origin,url,name,cuisine,verified,deadline)
    SELECT value->>'$.scope',value->>'$.provider',value->>'$.listing',value->>'$.origin',
      value->>'$.url',value->>'$.name',value->>'$.cuisine',unixepoch(),0
      FROM json_each(CAST(X'${payload}' AS TEXT)) WHERE NOT EXISTS
      (SELECT 1 FROM directory d WHERE d.url=value->>'$.url' AND d.listing<>value->>'$.listing')
    ON CONFLICT(listing) DO UPDATE SET verified=excluded.verified,revision=directory.revision+1
      WHERE directory.enabled=1 AND directory.origin=excluded.origin AND directory.url=excluded.url
      AND directory.name=excluded.name AND directory.cuisine=excluded.cuisine
      AND directory.provider=excluded.provider AND directory.scope=excluded.scope
      AND directory.verified<excluded.verified`;
  execFileSync("wrangler",["d1","execute","tabetai-pool","--remote","--command",statement],
    {cwd:fileURLToPath(new URL(".",import.meta.url)),stdio:"inherit"});
}
