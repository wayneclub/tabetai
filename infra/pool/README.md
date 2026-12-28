# Shared candidate lists — local integration only

Three different paths exist. Mixed discovery builds a per-request candidate set
from live catalogs. The v1 JP index looks up a named restaurant. This isolated
v2 Worker can supply approved secondary lists for mixed discovery. The v2
reader is off in the shipped configuration. No real source grants, scheduled
feeds, production database binding or deployment are included.

## Read path

The recommendation command constructs the eligible catalogs before attempting
reuse. With no host configuration or with TABETAI_NO_CACHE=1 it goes straight
to live reads. A test host can set TABETAI_POOL_ORIGIN to the HTTPS origin of
an independently provisioned Worker in the project's workers.dev namespace.
Never put a secret in a public bundle. There is no user setup or local database.
The URL contains only a public market, area code, category (all or sushi) and
locale. No raw query, address, party details, visits, cursor or private list
is uploaded. Like any HTTP service the Worker sees the connection IP, used
for rate limiting. Responses are private, no-store. No public write API exists.

The pilot uses boundary and policy 1, meal any, channel listing_LOCALE, query
version 1. Scope is intentionally narrow. The primary source stays live.
Only eligible, non-paginated secondary Resy, OpenTable, iFoodie and Tripadvisor
lists can be reused. Inline, paginated and other readers remain live. Explicit
providers, follow-ups, custom keywords, parties, budgets, dates and times bypass
reuse. The CLI's assumed party of two is removed from the public query.
All eligible slots share one asynchronous request with a 400 ms wait budget.
Rejected, incomplete, absent, near-expiry or malformed sources fall back to
the normal catalog independently. Shared rows are tagged with generation and
freshness in coverage. They are candidates only. Never infer bookability,
seat inventory, dietary safety or permission to transact from a cached row.

## Data owner

Use schema.sql only in an isolated empty database. Existing experiments
without cards and public_cards need a fresh fixture or a separately reviewed
migration including the invalidation trigger. Do not run this on the JP index.
Keep the DB and LIMIT bindings separate. The trust boundary is the existing
internal publisher. The manifest and independently staged ordered rows must
agree. Both may additionally include exactly matching cards, one per listing,
with only listing, name, url, address, cuisine, rating, reviews and photo_url.
Require a distinct public_cards grant as well as all existing rights. The
projection and membership change in the same fenced update. Withdrawing or
changing rights clears both. Hard expiry is enforced on read. The scheduled
handler deletes expired projections and memberships when invoked. No trigger
has been configured on a remote account.

Before real use, approve each source and field, verify completeness and ranking
parity against live discovery, configure independent production review and refresh
inputs, establish refresh and cleanup schedules, test withdrawal and cost and
pass the R8 release checks. No client can authorize a platform by asking for it.
Rollback disables the reader by removing the origin. Withdraw grants separately.

## Verification

With Wrangler available to Node, run node infra/pool/check.mjs from the project
root. It uses a temporary local D1 binding, synthetic grants and public examples.
It publishes two fixture sources, exercises the Worker, then passes the exact
response bytes to tools/check_shared_pool.py. That script intercepts HTTP and
stops the recommendation command after the secondary lists are wired. It asserts
two provider hits, one mocked live fallback, and two admitted candidates.
This is not a remote Worker, full ranking, mobile or real-user measurement.

Local smoke run with two one-row sources, ten warmups and 100 timed reads
including Worker JSON decoding gave P50 4.02 ms and P95 6.26 ms. Network,
upstream fetches and rendering are excluded. Recheck in the target environment.
