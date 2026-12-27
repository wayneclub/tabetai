# V2 shared read API and publication contract

Proposed HTTPS JSON under `/v2/{market}`. UTF-8, UTC Unix seconds, explicit allowlists and server validation. Success envelopes carry schema, market and status. US examples are synthetic. Reject private URLs, photos, exact location, dates, party size, preferences, accounts and transaction data. Suppress request bodies, full URLs and reversible per-query identifiers in logs.

| Route | Contract |
|---|---|
| GET /capabilities | Market enablement, policy version, accepted normalization versions, tasks and public sources. Cache by version. Check host capabilities independently. |
| POST /resolve | Read-only. Name up to 128 characters with optional area_id, lang and norm_version, or provider with listing_id. Recompute keys. Return at most ten and mark overflow truncated. One uncertain hit is possible. Ambiguity requires at least two. |
| GET /venues/{venue_id} | Project permitted fields with optional lang and source evidence. Successor hints never redirect bookings. |
| POST /venues/batch | Read-only. One market, 1–50 unique IDs, fields and optional lang. Per-ID outcome. |
| GET /pools | Area, cuisine, meal, optional cursor and limit (default 30, maximum 50). Server controls scope version. Include branch projections, generation, freshness and coverage without per-item requests. |

## Synthetic examples

### POST /v2/JP/resolve

~~~json
{"name":"미혼스시 긴자 본점","lang":"ko","area_id":"ginza-district","norm_version":1}
~~~

~~~json
{"schema":2,"market":"JP","status":"possible","truncated":false,"candidates":[{"venue_id":"v17","original":"見本鮨 銀座本店","match":"transliterated","branch_verified":false,"area_id":"ginza-district"}]}
~~~

### GET /v2/JP/venues/v17?fields=name,price&lang=ko

~~~json
{"schema":2,"market":"JP","status":"ok","venue_id":"v17","revision":8,"original":"見本鮨 銀座本店","facts":[{"field":"price","qualifier":"dinner","value":{"currency":"JPY","low":5000,"high":8000,"unit":"person","tax":"unknown"},"source":"demo","observed_at":1800000000,"refresh_at":1800003600,"delete_at":1800086400}]}
~~~

### GET /v2/US/pools?area_id=manhattan&cuisine_id=sushi&meal=dinner&limit=30

~~~json
{"schema":2,"market":"US","status":"partial","pool_id":"p9","generation":7,"scope_version":"s1","refresh_at":1800003600,"stop_at":1800086400,"coverage":[{"provider":"demo","state":"incomplete"}],"members":[{"venue_id":"v25","revision":3,"original":"Sample Sushi","source":"demo","missing":["price"]}],"next_cursor":null}
~~~

## Errors and reuse

200 may carry miss. Use 400 for invalid fields, 403 for denied access, 404 for unknown IDs, 409 for incompatible versions and 410 for withdrawal. Bind cursors to market, filters, generation and position. On 409 restart at page one with private seen IDs. Respect Retry-After on 429. On timeout or 503 allow independently permitted live reads within jittered source budgets. Never bypass a denial.

Use fresh, stale, partial or miss. Partial takes precedence over stale with refresh_at indicating age. Empty eligible membership is a miss. Track complete, incomplete, late, refused, unsupported and failed separately. Apply the earliest expiry across all pages, grants and facts. Default to no-store for sensitive projections, resolve and batch. Only cache permitted GETs with market, locale, fields, policy, generation and revision in the key. Recheck permissions and expiry before 304.

## Internal operations

Authenticate a separate service identity per scope. Keep these operations off the public endpoint.

1. Ingest by market, grant, source, observation and stable evidence ID. Validate host, redirects, field types and grants. Identical replay is harmless. Reject conflicting payloads under one ID.
2. Verify listing against branch, method, evidence and expected revision. Atomically retire obsolete proof and increment revision. Keep conflicts unresolved. Append facts by field and source time. Missing or older data cannot erase newer evidence.
3. Claim by conditional update using server time and increasing lease_epoch. Losers can use a valid generation or permitted live fill. Avoid duplicate refresh.
4. Publish a staged generation keyed by epoch. Freeze membership and coverage. In one transaction check lease validity, expected old generation, current policy, scope, content and completeness before switching. Replay returns the original outcome. Reap abandoned staging. Retain eligible prior data on quality regression.
5. Revoke by grant, evidence, listing or branch with reason and effective time. Block reads first, invalidate derivatives and purge according to rights. Recheck policy on every restore. Versions only increase. Repeated withdrawal cannot restore content.
