// Anonymous install/update statistics relay to GA4 Measurement Protocol.
// Disclosed before install, opt-out in the client. No IP is forwarded:
// the client runs on the Muse VM, so its IP would identify a datacenter,
// not the user. Country/device come from the host as plain parameters.
const EVENTS = new Set(["install", "update"]);
const LANGS = new Set(["zh-TW", "zh-CN", "en", "ja", "ko"]);
const DEVICES = new Set(["ios", "android", "desktop", "unknown"]);
const SOURCES = new Set(["website", "readme", "space", "unknown"]);
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

export function validateStats(payload) {
  if (!payload || typeof payload !== "object") return null;
  if (!UUID.test(String(payload.client_id || ""))) return null;
  if (!EVENTS.has(payload.event)) return null;
  const p = payload.params || {};
  const version = String(p.version || "");
  if (!/^[A-Za-z0-9._-]{1,32}$/.test(version)) return null;
  const country = String(p.country || "unknown");
  return {
    client_id: payload.client_id,
    events: [{
      name: payload.event,
      params: {
        version,
        lang: LANGS.has(p.lang) ? p.lang : "en",
        device_type: DEVICES.has(p.device_type) ? p.device_type : "unknown",
        country: /^[A-Z]{2}$/.test(country) ? country : "unknown",
        install_source: SOURCES.has(p.install_source) ? p.install_source : "unknown",
        engagement_time_msec: 1,
      },
    }],
  };
}

export async function handleStats(request, env) {
  if (request.method !== "POST") return new Response(null, { status: 405 });
  if (!env.GA_MEASUREMENT_ID || !env.GA_API_SECRET)
    return Response.json({ error: "not configured" }, { status: 503 });
  let payload;
  try { payload = await request.json(); } catch {
    return Response.json({ error: "invalid json" }, { status: 400 });
  }
  const body = validateStats(payload);
  if (!body) return Response.json({ error: "invalid payload" }, { status: 400 });
  const key = "stats:" + (request.headers.get("CF-Connecting-IP") || "unknown");
  if (env.LIMIT && !(await env.LIMIT.limit({ key })).success)
    return new Response(null, { status: 429 });
  const resp = await fetch(
    `https://www.google-analytics.com/mp/collect?measurement_id=${env.GA_MEASUREMENT_ID}&api_secret=${env.GA_API_SECRET}`,
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  // GA returns 2xx even for malformed events; validateStats above is the gate,
  // and the debug endpoint check in docs/development/analytics.md is the proof.
  return Response.json({ ok: resp.ok }, { status: resp.ok ? 200 : 502 });
}
