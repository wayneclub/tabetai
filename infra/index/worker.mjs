import food from "../../src/tabetai/knowledge/food-v2.json" with {type:"json"};

// A positive edge entry cannot prove that an identity is still shareable.
// Always read the authoritative binding. Never issue validators or refresh a client copy.
const lookup = /* lookup */`
SELECT v.name, v.area, v.provider, v.url
FROM venues v JOIN index_grants g
  ON g.market=v.market AND g.provider=v.provider AND g.digest=v.digest AND g.url=v.url
WHERE v.market=?1 AND v.digest=?2 AND v.provider='tabelog' AND g.channel='directory' AND g.attribution='none-required'
  AND g.starts_at<=?3 AND g.expires_at>?3 AND g.revoked_at IS NULL
  AND g.discovery=1 AND g.retention=1 AND g.display=1
LIMIT 2`;

const headers = {"Cache-Control":"private, no-store"};
const empty = status => new Response(null, {status, headers});

export default {
  async fetch(request, env) {
    if (request.method !== "GET") return empty(405);
    const url = new URL(request.url);
    const match = /^\/v1\/JP\/([a-f0-9]{64})$/.exec(url.pathname);
    const vocabulary = url.pathname === "/v2/food";
    if ((!match && !vocabulary) || url.search) return empty(404);
    try {
      const key = request.headers.get("CF-Connecting-IP") || "unknown";
      if (!(await env.LIMIT.limit({key})).success) return empty(429);
      if (vocabulary) {
        const etag = `"food-v2-${food.revision}"`;
        const headers = {"Cache-Control":"public, max-age=0, must-revalidate", ETag:etag};
        if (request.headers.get("If-None-Match") === etag) return new Response(null, {status:304, headers});
        return Response.json(food, {headers});
      }
      const {results} = await env.DB.prepare(lookup)
        .bind("JP", match[1], Math.floor(Date.now()/1000)).all();
      if (results.length !== 1) return empty(204);
      const venue = results[0];
      if (venue.provider !== "tabelog" ||
          !/^https:\/\/tabelog\.com\/[a-z]+\/A[0-9]{4}\/A[0-9]{6}\/[0-9]{8}\/$/.test(venue.url)) {
        return empty(204);
      }
      return Response.json({schema:1, market:"JP", venue}, {headers});
    } catch {
      return empty(503);
    }
  }
};
