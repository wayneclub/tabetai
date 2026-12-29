import {officialPage} from "./official-page.mjs";
// Only a validated origin snapshot may renew the corresponding branch identities.
import {DAY,retry} from "./public-directory.mjs";

export async function refreshPage(db,now,origin,pattern,parse,request=fetch) {
  const res=await officialPage(origin,request);
  if(!res.ok || !res.headers.get("content-type")?.includes("text/html")) {
    await res.body?.cancel();
    throw new Error(res.ok?"not_html":"http_"+res.status);
  }
  let html="";
  for await(const chunk of res.body.pipeThrough(new TextDecoderStream())) {
    html+=chunk;
    if(html.length>1000000) throw new Error("oversized");
  }
  const rows=parse(html);
  if(!rows.length || rows.length>60) return; // a broken parser cannot renew any rows
  const input=JSON.stringify(rows);
  await db.batch([
    db.prepare(`INSERT OR REPLACE INTO directory_health
      SELECT listing,revision,?4,?4,0,0,1 FROM directory WHERE origin=?1
      AND listing GLOB ?3 AND verified>0 AND NOT EXISTS
      (SELECT 1 FROM json_each(?2) WHERE value->>'$.listing'=directory.listing
        AND value->>'$.name'=directory.name AND value->>'$.scope'=directory.scope
        AND value->>'$.cuisine'=directory.cuisine AND value->>'$.url'=directory.url)`).bind(origin,input,pattern,now),
    db.prepare(`INSERT INTO directory(scope,provider,listing,origin,url,name,cuisine,verified,deadline)
      SELECT value->>'$.scope',value->>'$.provider',value->>'$.listing',?1,value->>'$.url',
      value->>'$.name',value->>'$.cuisine',?2,?3 FROM json_each(?4) WHERE true
      ON CONFLICT(listing) DO UPDATE SET verified=excluded.verified,revision=directory.revision+1
      WHERE directory.enabled=1 AND directory.origin=?1
      AND directory.provider=excluded.provider AND directory.name=excluded.name
      AND directory.cuisine=excluded.cuisine AND directory.url=excluded.url AND directory.scope=excluded.scope AND directory.verified<?2`)
      .bind(origin,now,0,input)
  ]);
  return rows.length;
}

// Pick the oldest due origin. A short lease lets a later tick recover on interruption.
export async function refreshDue(db,now,tasks) {
  const pending=await db.prepare(`SELECT value AS site FROM json_each(?1)
    LEFT JOIN directory_feed ON origin=value WHERE coalesce(due,0)<=?2
    ORDER BY coalesce(due,0),key LIMIT 2`).bind(JSON.stringify(tasks.map(([origin])=>origin)),now).all();
  let count=0;
  for(const {site} of pending.results) {
    const job=await db.prepare(`INSERT INTO directory_feed(origin,attempted,due) VALUES(?1,?2,?2+600)
      ON CONFLICT(origin) DO UPDATE SET attempted=?2,due=?2+600 WHERE directory_feed.due<=?2
      RETURNING successes,failures`).bind(site,now).first();
    if(!job) continue;
    let added;
    let outcome;
    try {
      const load=tasks.find(([origin])=>origin===site)[1];
      added=await load();
      outcome=added?"parsed":"empty";
    } catch(error) {
      // Never store a URL, body, exception message or stack from the upstream.
      const message=String(error?.message || "");
      outcome=/^(http_\d{3}|redirect_denied|redirect_loop|not_html|oversized)$/.test(message)?message:
        message.includes("D1_")?"database":message.includes("ambiguous")?"ambiguous":
        error?.name==="TimeoutError"?"timeout":"transport";
    }
    await db.prepare("INSERT OR REPLACE INTO directory_diagnostic VALUES(?1,?2,?3)")
      .bind(site,now,outcome).run();
    const good=added?job.successes+1:0, bad=added?0:job.failures+1;
    await db.prepare(`UPDATE directory_feed SET due=?1,successes=?2,failures=?3
      WHERE origin=?4 AND attempted=?5`).bind(now+(added?DAY*Math.min(7,good):retry(bad)),good,bad,site,now).run();
    count+=added||0;
  }
  return count;
}
