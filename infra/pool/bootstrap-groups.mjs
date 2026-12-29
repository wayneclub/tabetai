import {officialPage} from "./official-page.mjs";
// Release-time seed for reviewed branch feeds. No submitted URLs or credentials.
import {execFileSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {groups,branches} from "./group-links.mjs";
import sites from "./sources.json" with {type:"json"};

const rows=[];
for(const group of groups) {
  const response=await officialPage(group.origin,fetch,10000);
  if(!response.ok || !response.headers.get("content-type")?.includes("text/html"))
    throw Error("Unavailable group "+group.origin);
  let html="";
  for await(const chunk of response.body.pipeThrough(new TextDecoderStream())) {
    html+=chunk;
    if(html.length>1000000) throw Error("Oversized group");
  }
  const found=branches(group,html);
  if(!found.length || found.length>60) throw Error("Invalid group snapshot");
  const links=new Set([...html.matchAll(/(?:^|\s)href\s*=\s*["']([^"'?#]+)(?=["'?#])/gi)].map(m=>m[1]));
  rows.push(...found,...sites.filter(r=>r.origin===group.origin && links.has(r.url)));
}
if(new Set(rows.map(r=>r.url)).size!==rows.length) throw Error("Duplicate branch");
console.log(rows.map(r=>r.name));
if(process.argv.includes("--apply")) {
  // Encode the payload as data. D1 accepts neither arbitrary identifiers nor
  // untrusted text interpolated into the SQL statement.
  const payload=Buffer.from(JSON.stringify(rows)).toString("hex");
  const statement=`INSERT INTO directory(scope,provider,listing,origin,url,name,cuisine,verified,deadline)
    SELECT value->>'$.scope',value->>'$.provider',value->>'$.listing',value->>'$.origin',
      value->>'$.url',value->>'$.name',value->>'$.cuisine',unixepoch(),0
      FROM json_each(CAST(X'${payload}' AS TEXT)) WHERE true
    ON CONFLICT(listing) DO UPDATE SET verified=excluded.verified,revision=directory.revision+1
      WHERE directory.enabled=1 AND directory.origin=excluded.origin AND directory.url=excluded.url
      AND directory.name=excluded.name AND directory.cuisine=excluded.cuisine
      AND directory.provider=excluded.provider AND directory.scope=excluded.scope
      AND directory.verified<excluded.verified`;
  execFileSync("wrangler",["d1","execute","tabetai-pool","--remote","--command",statement],
    {cwd:fileURLToPath(new URL(".",import.meta.url)),stdio:"inherit"});
}
