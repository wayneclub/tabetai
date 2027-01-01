import {checks,latestChecks,renewChecked} from "./verified-links.mjs";
import {independents,discover} from "./independent.mjs";
import {feeds,expansion,locations} from "./regional-feeds.mjs";
import {groups,branches} from "./group-links.mjs";
import {origin,syncGroup} from "./momofuku.mjs";
import {refreshDue,refreshPage} from "./feed-refresh.mjs";
import sites from "./sources.json" with { type: "json" };
// Pool reads are read-only; POST /stats relays disclosed anonymous install statistics (stats.mjs).
import {directory,maintain,enroll,pageLinks} from "./public-directory.mjs";
import {Pool,scope} from "./service.mjs";
import {handleStats} from "./stats.mjs";

const headers={"Cache-Control":"private, no-store"};
const empty=status=>new Response(null,{status,headers});
export default {
  // Recover a missed tick without double processing a concurrent invocation.
  async scheduled(_event,env) {
    const now=Math.floor(Date.now()/1000);
    const tick=Math.floor(now/300);
    const slot=tick%6;
    const claim=await env.DB.prepare(`INSERT INTO directory_job(slot,started) VALUES (?1,?2)
      ON CONFLICT(slot) DO UPDATE SET started=excluded.started,finished=NULL,feed_rows=NULL
      WHERE directory_job.started<?3 OR
        (directory_job.finished IS NULL AND directory_job.started<=?2-600)
      RETURNING slot`).bind(slot,now,tick*300).first();
    if(!claim) return;
    if(slot===0 || !(await env.DB.prepare("SELECT 1 FROM directory_health LIMIT 1").first()))
      await enroll(env.DB,sites);
    // One owner per source. Never let an independent health check overwrite
    // a successful group verification on the next tick.
    const managed=[checks.seki.origin,checks.howlin.origin];
    await maintain(env.DB,now,fetch,managed);
    const editorial=(origin,html)=>{
      const links=pageLinks(html);
      return sites.filter(s=>s.origin===origin && links.has(s.url));
    };
    const tasks=[
      [checks.howlin.origin,()=>refreshPage(env.DB,now,checks.howlin.origin,"howlinla",
        html=>editorial(checks.howlin.origin,html))],
      ...groups.map(g=>[g.origin,()=>refreshPage(env.DB,now,g.origin,"*",html=>
        [...branches(g,html),...editorial(g.origin,html)])]),
      ...[...feeds,...expansion].map(f=>[f.origin,()=>refreshPage(env.DB,now,f.origin,"asia-*",(html,alt)=>locations(f,html,alt))]),
      [origin,()=>syncGroup(env.DB,now)],
      ...independents.map(site=>[site.origin,()=>refreshPage(env.DB,now,site.origin,"ind-*",html=>discover(site,html))])
    ];
    let action;
    for(const task of tasks) {
      const [site,load]=task;
      if(!Object.values(checks).some(c=>c.origin===site)) continue;
      task[1]=async()=>{
        // Try direct discovery first so new branches can still be found.
        try { return await load(); }
        catch(error) {
          if(error.message!=="http_403") throw error;
          action??=latestChecks(now).catch(()=>({}));
          const confirmed=await renewChecked(env.DB,site,(await action)[site],now);
          if(!confirmed) throw error;
          return {confirmed};
        }
      };
    }
    const count=await refreshDue(env.DB,now,tasks);
    await env.DB.prepare(`UPDATE pool_source SET cards=NULL, members=NULL
      WHERE (expires<=?1 OR stop_at<=?1) AND (cards IS NOT NULL OR members IS NOT NULL)`)
      .bind(now).run();
    await env.DB.prepare(`UPDATE directory_job SET finished=?1,feed_rows=?2
      WHERE slot=?3 AND started=?4`).bind(Math.floor(Date.now()/1000),count || 0,slot,now).run();
  },
  async fetch(request,env) {
    const url=new URL(request.url);
    if(url.pathname==="/stats") return handleStats(request,env);
    if(request.method!=="GET") return empty(405);
    const parts=/^\/v2\/pool\/([A-Z]{2})\/([a-z_]{2,24})\/(all|sushi)\/(tw|en|cn|kr|th)$/.exec(url.pathname);
    if(!parts || url.search) return empty(404);
    const [,market,area,category,locale]=parts;
    try {
      const key=request.headers.get("CF-Connecting-IP") || "unknown";
      if(!(await env.LIMIT.limit({key})).success) return empty(429);
      const q={market,area,category,boundary:1,policy:1,meal:"any"};
      const sources=await new Pool(env.DB).lists(q,"listing_"+locale);
      if(category==="all") {
        const extra=await directory(env.DB,scope(q),Math.floor(Date.now()/1000),request.headers.get("X-Directory-Limit")==="80");
        sources.push(...extra.filter(g=>!sources.some(s=>s.provider===g.provider)));
      }
      if(!sources.length) return empty(204);
      return Response.json({schema:1,path:url.pathname,sources},{headers});
    } catch { return empty(503); }
  }
};
