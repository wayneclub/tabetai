// Only trusted operations can edit these first-party selections. No user URLs.
export async function directory(db, scope, now) {
  const {results}=await db.prepare(`WITH by_site AS (
    SELECT *,row_number() OVER (PARTITION BY provider,origin ORDER BY verified DESC,listing) AS turn
    FROM directory WHERE scope=?1 AND enabled=1 AND verified>0 AND verified>?2-86400 AND deadline>?2
    ), ranked AS (
    SELECT listing,provider,name,url,cuisine,revision,
    row_number() OVER (PARTITION BY provider ORDER BY turn,verified DESC,listing) AS pos,
    min(verified+86400,deadline) AS expiry FROM by_site)
    SELECT listing,provider,name,url,cuisine,revision,expiry FROM ranked
    WHERE pos<=20 ORDER BY pos,provider LIMIT 80`).bind(scope,now).all();
  const groups=new Map();
  for (const {provider,expiry,revision,...row} of results) {
    const g=groups.get(provider) || {provider,mode:"supplement",generation:revision,until:expiry,rows:[]};
    g.until=Math.min(g.until,expiry);
    g.generation=Math.max(g.generation,revision);
    g.rows.push({...row,address:"",rating:null,reviews:null,photo_url:null});
    groups.set(provider,g);
  }
  return [...groups.values()];
}

// Trusted editorial inputs only. A new entry starts invisible and must pass
// the same origin check as renewals. Disabled rows block automatic reinsertion.
export async function enroll(db,sites,now,deadline) {
  if(now>=deadline || !sites.length) return;
  await db.prepare(`INSERT INTO directory
    (scope,provider,listing,origin,url,name,cuisine,verified,deadline)
    SELECT value->>'$.scope',value->>'$.provider',value->>'$.listing',value->>'$.origin',
      value->>'$.url',value->>'$.name',value->>'$.cuisine',0,?2 FROM json_each(?1)
    WHERE true ON CONFLICT(listing) DO NOTHING`).bind(JSON.stringify(sites),deadline).run();
}

export async function maintain(db,now,request=fetch) {
  await db.prepare("DELETE FROM directory WHERE deadline<=?1").bind(now).run();
  const {results}=await db.prepare(`SELECT d.listing,origin,url,revision,verified FROM directory d
    LEFT JOIN directory_attempt a ON a.listing=d.listing
    WHERE enabled=1 AND d.listing NOT GLOB 'mf-*' AND d.listing NOT GLOB 'asia-*' AND verified<=?1-43200 AND coalesce(attempted,0)<=?1-3600
    ORDER BY coalesce(attempted,0),verified,d.listing LIMIT 10`).bind(now).all();
  if(!results.length) return;
  await db.batch(results.map(({listing})=>db.prepare(`INSERT INTO directory_attempt VALUES (?,?)
    ON CONFLICT(listing) DO UPDATE SET attempted=excluded.attempted`).bind(listing,now)));
  // A hotel or group may publish many distinct restaurant links on one page.
  const pages = new Map();
  for (const row of results) {
    if (!pages.has(row.origin)) pages.set(row.origin, []);
    pages.get(row.origin).push(row);
  }
  async function check([origin, rows]) {
    try {
      const site=new URL(origin);
      if(site.protocol!=="https:" || site.port || site.username || site.password) return;
      const res=await request(site,{redirect:"manual",signal:AbortSignal.timeout(6000)});
      if(!res.ok || !res.headers.get("content-type")?.includes("text/html")) {
        await res.body?.cancel();
        return;
      }
      let html="";
      for await(const chunk of res.body.pipeThrough(new TextDecoderStream())) {
        html+=chunk;
        if(html.length>1500000) return;
      }
      const links=new Set([...html.matchAll(/(?:^|\s)href\s*=\s*["']([^"'?#]+)(?=["'?#])/gi)].map(m=>m[1]));
      await db.batch(rows.map(row=>db.prepare(`UPDATE directory SET verified=?1,revision=revision+1
        WHERE listing=?2 AND revision=?3 AND enabled=1 AND deadline>?4`)
        .bind(links.has(row.url)?now:0,row.listing,row.revision,now)));
    } catch { /* Transient failure never extends the last verification. */ }
  }
  // Bound active response buffers and connections.
  const groups=[...pages];
  for(let i=0;i<groups.length;i+=4) await Promise.all(groups.slice(i,i+4).map(check));
}
