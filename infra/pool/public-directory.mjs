import {officialPage} from "./official-page.mjs";
// The response lease expires, the restaurant does not. Only operator-reviewed
// evidence of permanent closure or an explicit administrative hold hides it.
export const DAY=86400;
export async function directory(db, scope, now, wide=false) {
  const {results}=await db.prepare(`WITH by_site AS (
    SELECT d.*,CASE WHEN h.missing>0 THEN 'unconfirmed'
      WHEN h.failures>0 OR (f.failures>0 AND f.attempted>=d.verified) OR d.verified<=?2-30*86400 THEN 'stale' ELSE 'verified' END AS link_status,
      row_number() OVER (PARTITION BY provider,d.origin ORDER BY verified DESC,d.listing) AS turn
    FROM directory d LEFT JOIN directory_health h ON h.listing=d.listing AND h.revision=d.revision
    LEFT JOIN directory_feed f ON f.origin=d.origin
    WHERE scope=?1 AND enabled=1 AND verified>0 AND NOT EXISTS
      (SELECT 1 FROM directory_closure c WHERE c.listing=d.listing AND c.url=d.url)
    ), ranked AS (
    SELECT listing,provider,name,url,cuisine,revision,link_status,
    row_number() OVER (PARTITION BY provider ORDER BY turn,verified DESC,listing) AS pos FROM by_site)
    SELECT listing,provider,name,url,cuisine,revision,link_status FROM ranked
    WHERE pos<=?3 ORDER BY pos,provider LIMIT 80`).bind(scope,now,wide?80:20).all();
  const groups=new Map();
  for (const {provider,revision,link_status,...row} of results) {
    const g=groups.get(provider) || {provider,mode:"supplement",generation:revision,until:now+3600,rows:[]};
    g.generation=Math.max(g.generation,revision);
    g.rows.push({...row,address:"",rating:null,reviews:null,photo_url:null,
      ...(link_status==="verified"?{}:{link_status})});
    groups.set(provider,g);
  }
  return [...groups.values()];
}

export async function enroll(db,sites) {
  if(!sites.length) return;
  await db.prepare(`INSERT INTO directory
    (scope,provider,listing,origin,url,name,cuisine,verified,deadline)
    SELECT value->>'$.scope',value->>'$.provider',value->>'$.listing',value->>'$.origin',
      value->>'$.url',value->>'$.name',value->>'$.cuisine',0,0 FROM json_each(?1)
    WHERE true ON CONFLICT(listing) DO NOTHING`).bind(JSON.stringify(sites)).run();
}

// A first verification is due after a week. Stable sites graduate to monthly checks.
export function retry(failures) {
  return Math.min(7*DAY,3600*2**Math.min(8,failures-1));
}

async function linksAt(origin,request) {
  const site=new URL(origin);
  if(site.protocol!=="https:" || site.port || site.username || site.password) return;
  const res=await officialPage(site,request,6000);
  if(!res.ok || !res.headers.get("content-type")?.includes("text/html")) {
    await res.body?.cancel();
    return;
  }
  let html="";
  for await(const chunk of res.body.pipeThrough(new TextDecoderStream())) {
    html+=chunk;
    if(html.length>1500000) return;
  }
  html=html.replace(/<!--[\s\S]*?-->|<(script|style)\b[^>]*>[\s\S]*?<\/\1>/gi,"");
  return new Set([...html.matchAll(/(?:^|\s)href\s*=\s*["']([^"'?#]+)(?=["'?#])/gi)].map(m=>m[1]));
}

export async function maintain(db,now,request=fetch) {
  const {results}=await db.prepare(`SELECT d.listing,d.origin,d.url,d.revision,h.successes,h.failures,h.missing
    FROM directory d LEFT JOIN directory_health h ON h.listing=d.listing AND h.revision=d.revision
    WHERE enabled=1 AND d.listing NOT GLOB 'mf-*' AND d.listing NOT GLOB 'asia-*'
      AND d.listing NOT GLOB 'group-*' AND coalesce(h.due,0)<=?1
      AND NOT EXISTS (SELECT 1 FROM directory_closure c WHERE c.listing=d.listing AND c.url=d.url)
    ORDER BY coalesce(h.due,0),d.verified,d.listing LIMIT 10`).bind(now).all();
  const pages=new Map();
  for(const row of results) {
    if(!pages.has(row.origin)) pages.set(row.origin,[]);
    pages.get(row.origin).push(row);
  }
  async function check([origin,rows]) {
    let links;
    try { links=await linksAt(origin,request); } catch { /* Retry with backoff. */ }
    const writes=[];
    for(const row of rows) {
      const ok=links?.has(row.url);
      const good=ok?(row.successes||0)+1:0, bad=ok?0:(row.failures||0)+1;
      const due=now+(ok?Math.min(30,good*7)*DAY:retry(bad));
      const missing=ok?0:(row.missing||0)+(links?1:0);
      writes.push(db.prepare(`INSERT OR REPLACE INTO directory_health
        SELECT listing,revision+1,?1,?2,?3,?4,?5 FROM directory
        WHERE listing=?6 AND revision=?7 AND enabled=1`).bind(now,due,good,bad,missing,row.listing,row.revision),
        db.prepare(`UPDATE directory SET verified=coalesce(?1,verified),revision=revision+1
          WHERE listing=?2 AND revision=?3 AND enabled=1`).bind(ok?now:null,row.listing,row.revision));
    }
    await db.batch(writes);
  }
  const groups=[...pages];
  for(let i=0;i<groups.length;i+=4) await Promise.all(groups.slice(i,i+4).map(check));
}
