// No network or persisted data. A pre-existing cache must not win over D1.
import assert from "node:assert/strict";
import worker from "./worker.mjs";

const url = "https://example.invalid/v1/JP/" + "a".repeat(64);
const row = {provider:"tabelog", area:"Ginza", name:"Demo",
             url:"https://tabelog.com/tokyo/A0000/A000000/00000001/"};
let rows = [row], reads = 0, allowed = true;
const env = {
  LIMIT: {limit: async () => ({success:allowed})},
  DB: {prepare: () => ({bind: () => ({all: async () => {
    reads++;
    if (!rows) throw new Error("offline");
    return {results:rows};
  }})})}
};
globalThis.caches = {default:{match: async () => Response.json({old:true})}};
async function check(status, options = {}, path = url) {
  const reply = await worker.fetch(new Request(path, options), env, {});
  assert.equal(reply.status, status);
  assert.match(reply.headers.get("Cache-Control"), /no-store/);
  assert.equal(reply.headers.get("ETag"), null);
  if (status === 200) assert.deepEqual((await reply.json()).venue, row);
  else assert.equal(await reply.text(), "");
}
await check(200);
rows = [];
await check(204);
await check(204, {headers: {"If-None-Match": '"old"', "If-Modified-Since": new Date().toUTCString()}});
rows = [row,row];
await check(204);
rows = null;
await check(503);
allowed = false;
await check(429);
await check(405, {method:"POST"});
await check(404, {}, url.replace("JP","US"));
assert.equal(reads, 5);

const foodUrl = "https://example.invalid/v2/food";
await check(429, {}, foodUrl);
allowed = true;
await check(404, {}, foodUrl + "?area=unused");
await check(405, {method:"POST"}, foodUrl);
const release = await worker.fetch(new Request(foodUrl), env);
const pack = await release.json();
assert.equal(pack.schema_version, 2);
assert.equal(pack.status, "search_only");
assert.ok(pack.markets.KR.picks.includes("samgyetang"));
const headers = {"If-None-Match":release.headers.get("ETag")};
assert.equal(headers["If-None-Match"], `"food-v2-${pack.revision}"`);
assert.equal((await worker.fetch(new Request(foodUrl, {headers}), env)).status, 304);
assert.equal(reads, 5);
