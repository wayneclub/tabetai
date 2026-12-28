-- Reviewed identity grants are distinct from the historical seed inventory.
-- Upgrades add no grants and never resurrect a withdrawn listing.
CREATE TABLE IF NOT EXISTS venues (
 market TEXT NOT NULL, digest TEXT NOT NULL, name TEXT NOT NULL, area TEXT NOT NULL,
 provider TEXT NOT NULL, url TEXT NOT NULL, PRIMARY KEY(market,digest,provider,url)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS index_grants (
 market TEXT NOT NULL, provider TEXT NOT NULL, channel TEXT NOT NULL,
 digest TEXT NOT NULL, url TEXT NOT NULL,
 evidence TEXT NOT NULL CHECK(length(trim(evidence))>0),
 attribution TEXT NOT NULL CHECK(length(trim(attribution))>0),
 starts_at INTEGER NOT NULL, expires_at INTEGER NOT NULL CHECK(expires_at>starts_at),
 revoked_at INTEGER,
 discovery INTEGER NOT NULL DEFAULT 0 CHECK(discovery IN (0,1)),
 live_mixing INTEGER NOT NULL DEFAULT 0 CHECK(live_mixing IN (0,1)),
 retention INTEGER NOT NULL DEFAULT 0 CHECK(retention IN (0,1)),
 membership INTEGER NOT NULL DEFAULT 0 CHECK(membership IN (0,1)),
 display INTEGER NOT NULL DEFAULT 0 CHECK(display IN (0,1)),
 PRIMARY KEY (market,provider,channel,digest,url)
) WITHOUT ROWID;
