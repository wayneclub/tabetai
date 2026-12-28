// Only trusted operations can edit these first-party selections. No user URLs.
export async function directory(db, scope, now) {
  const {results}=await db.prepare(`SELECT listing,provider,name,url,cuisine,revision,
    min(verified+86400,deadline) AS expiry FROM directory WHERE scope=?1 AND enabled=1
    AND verified>?2-86400 AND deadline>?2 ORDER BY provider,listing LIMIT 20`).bind(scope,now).all();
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

export async function maintain(db,now,request=fetch) {
  await db.prepare("DELETE FROM directory WHERE deadline<=?1 OR enabled=0").bind(now).run();
  const {results}=await db.prepare(`SELECT listing,origin,url,revision,verified FROM directory
    WHERE enabled=1 AND verified<=?1-43200 ORDER BY verified LIMIT 12`).bind(now).all();
  await Promise.all(results.map(async row=>{
    try {
      const site=new URL(row.origin);
      if(site.protocol!=="https:" || site.port || site.username || site.password) return;
      const res=await request(site,{redirect:"manual",signal:AbortSignal.timeout(6000)});
      if(!res.ok || !res.headers.get("content-type")?.includes("text/html")) return;
      let html="";
      for await(const chunk of res.body.pipeThrough(new TextDecoderStream())) {
        html+=chunk;
        if(html.length>1500000) return;
      }
      const found=[...html.matchAll(/\bhref\s*=\s*["']([^"'?#]+)/gi)].some(m=>m[1]===row.url);
      await db.prepare(`UPDATE directory SET verified=?1,revision=revision+1
        WHERE listing=?2 AND revision=?3 AND enabled=1 AND deadline>?4`)
        .bind(found?now:0,row.listing,row.revision,now).run();
    } catch { /* Transient failure never extends the last verification. */ }
  }));
}
