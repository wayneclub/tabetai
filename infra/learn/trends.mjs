// Trend collection and Muse use the same calendar day across all four feeds.
export const trendDay = now => new Date(now+9*3600000).toISOString().slice(0,10);
const markets = ["JP","TW","KR","US"];
const invalid = () => Response.json({error:"invalid trend feed"},{status:400});
export async function publishTrends(request,db,today) {
  if (Number(request.headers.get("Content-Length") ?? Infinity)>65536) return invalid();
  const data=await request.json().catch(()=>null);
  if (!data || data.schema_version!==1 || !markets.includes(data.market)
      || !/^\d{4}-\d\d-\d\d$/.test(data.learned) || data.learned>today
      || !/^\d{4}-\d\d-\d\d$/.test(data.expires) || data.expires<today
      || Date.parse(data.expires)-Date.parse(data.learned)!==45*86400000
      || !Array.isArray(data.trends) || !data.trends.every(row =>
        typeof row?.dish==="string" && row.dish.trim() && Number.isFinite(row.searches))) return invalid();
  const result=await db.prepare(`INSERT INTO food_trends VALUES (?,?,?,?)
    ON CONFLICT(market) DO UPDATE SET learned=excluded.learned,expires=excluded.expires,payload=excluded.payload
    WHERE excluded.learned>=food_trends.learned`)
    .bind(data.market,data.learned,data.expires,JSON.stringify(data)).run();
  return Response.json({market:data.market,updated:!!result.meta.changes});
}

export async function readTrends(db,market,today) {
  const row=await db.prepare("SELECT payload FROM food_trends WHERE market=? AND expires>=?")
    .bind(market.toUpperCase(),today).first();
  return row ? new Response(row.payload,{headers:{"Content-Type":"application/json","Cache-Control":"public, max-age=300"}})
    : Response.json({},{status:404});
}
