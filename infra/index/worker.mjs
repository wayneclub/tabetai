export default {
  async fetch(request, env, ctx) {
    if (request.method !== "GET") return new Response(null, {status:405});
    const url = new URL(request.url);
    const match = /^\/v1\/JP\/([a-f0-9]{64})$/.exec(url.pathname);
    if (!match || url.search) return new Response(null, {status:404});
    const key = request.headers.get("CF-Connecting-IP") || "unknown";
    if (!(await env.LIMIT.limit({key})).success) return new Response(null, {status:429});
    const cache = caches.default;
    const hit = await cache.match(url.href);
    if (hit) return hit;
    const {results} = await env.DB.prepare(
      "SELECT name, area, provider, url FROM venues WHERE market=? AND digest=? LIMIT 2"
    ).bind("JP", match[1]).all();
    if (results.length !== 1) return new Response(null, {status:204});
    const reply = Response.json({schema:1, market:"JP", venue:results[0]},
      {headers:{"Cache-Control":"public, max-age=3600"}});
    ctx.waitUntil(cache.put(url.href, reply.clone()));
    return reply;
  }
};
