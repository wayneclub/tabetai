import {feeds,locations} from "./regional-feeds.mjs";
import {syncGroup} from "./momofuku.mjs";
import {deadline,refreshPage} from "./feed-refresh.mjs";
import sites from "./sources.json" with { type: "json" };
// Isolated read-only Worker. No credentials, user context or client writes.
import {directory,maintain,enroll} from "./public-directory.mjs";
import {Pool,scope} from "./service.mjs";

const headers={"Cache-Control":"private, no-store"};
const empty=status=>new Response(null,{status,headers});
export default {
  // Maintenance only. Reads enforce expiry even if this job has not run yet.
  async scheduled(_event,env) {
    const now=Math.floor(Date.now()/1000);
    // A missed tick can recover within the hour. Six rows describe one rotation.
    const hour=Math.floor(now/3600);
    const slot=hour%6;
    const claim=await env.DB.prepare(`INSERT INTO directory_job(slot,started) VALUES (?1,?2)
      ON CONFLICT(slot) DO UPDATE SET started=excluded.started,finished=NULL,feed_rows=NULL
      WHERE directory_job.started<?3 OR
        (directory_job.finished IS NULL AND directory_job.started<=?2-600)
      RETURNING slot`).bind(slot,now,hour*3600).first();
    if(!claim) return;
    let count=0;
    await enroll(env.DB,sites,now,deadline);
    await maintain(env.DB,now);
    // One page per hour keeps the fetch and D1 budget independent of branch count.
    const feed=feeds.find(site=>site.slot===slot);
    if(feed) {
      try { count=await refreshPage(env.DB,now,feed.origin,"asia-*",html=>locations(feed,html)); }
      catch { console.warn("Regional directory unavailable"); }
    } else if(slot===0) {
      try { count=await syncGroup(env.DB,now); }
      catch { console.warn("Directory feed unavailable"); }
    }
    await env.DB.prepare(`UPDATE pool_source SET cards=NULL, members=NULL
      WHERE (expires<=?1 OR stop_at<=?1) AND (cards IS NOT NULL OR members IS NOT NULL)`)
      .bind(now).run();
    await env.DB.prepare(`UPDATE directory_job SET finished=?1,feed_rows=?2
      WHERE slot=?3 AND started=?4`).bind(Math.floor(Date.now()/1000),count || 0,slot,now).run();
  },
  async fetch(request,env) {
    if(request.method!=="GET") return empty(405);
    const url=new URL(request.url);
    const parts=/^\/v2\/pool\/([A-Z]{2})\/([a-z_]{2,24})\/(all|sushi)\/(tw|en|cn|kr|th)$/.exec(url.pathname);
    if(!parts || url.search) return empty(404);
    const [,market,area,category,locale]=parts;
    try {
      const key=request.headers.get("CF-Connecting-IP") || "unknown";
      if(!(await env.LIMIT.limit({key})).success) return empty(429);
      const q={market,area,category,boundary:1,policy:1,meal:"any"};
      const sources=await new Pool(env.DB).lists(q,"listing_"+locale);
      if(category==="all") {
        const extra=await directory(env.DB,scope(q),Math.floor(Date.now()/1000));
        sources.push(...extra.filter(g=>!sources.some(s=>s.provider===g.provider)));
      }
      if(!sources.length) return empty(204);
      return Response.json({schema:1,path:url.pathname,sources},{headers});
    } catch { return empty(503); }
  }
};
