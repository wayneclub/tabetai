-- Isolated pool database. Only a trusted reviewer provisions these opaque keys.
CREATE TABLE pool_source (
 scope TEXT NOT NULL, provider TEXT NOT NULL, channel TEXT NOT NULL, query_version INTEGER NOT NULL,
 revision INTEGER NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
 discovery INTEGER NOT NULL DEFAULT 0, retention INTEGER NOT NULL DEFAULT 0,
 membership INTEGER NOT NULL DEFAULT 0, display INTEGER NOT NULL DEFAULT 0,
 mixing INTEGER NOT NULL DEFAULT 0, stale INTEGER NOT NULL DEFAULT 0,
 negative INTEGER NOT NULL DEFAULT 0, expires INTEGER NOT NULL,
 epoch INTEGER NOT NULL DEFAULT 0, lease_until INTEGER NOT NULL DEFAULT 0,
 retry_at INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0,
 generation INTEGER NOT NULL DEFAULT 0, published_revision INTEGER,
 public_cards INTEGER NOT NULL DEFAULT 0, cards TEXT,
 members TEXT, refresh_at INTEGER, stop_at INTEGER,
 PRIMARY KEY(scope,provider,channel,query_version)
) WITHOUT ROWID;

CREATE INDEX active_refresh ON pool_source(lease_until,provider,channel) WHERE lease_until>0;

-- A grant change invalidates both a cached head and any previously issued lease.
CREATE TRIGGER invalidate_grant AFTER UPDATE OF enabled,discovery,retention,membership,
  display,mixing,negative,stale,expires,public_cards ON pool_source
BEGIN
  UPDATE pool_source SET epoch=epoch+1,revision=revision+1,lease_until=0,
    cards=NULL,members=NULL,refresh_at=NULL,stop_at=NULL
  WHERE scope=NEW.scope AND provider=NEW.provider AND channel=NEW.channel AND query_version=NEW.query_version;
END;

-- Authored outbound links only. Never copied from marketplace result pages.
CREATE TABLE directory (
 scope TEXT NOT NULL, provider TEXT NOT NULL, listing TEXT PRIMARY KEY,
 origin TEXT NOT NULL, url TEXT NOT NULL, name TEXT NOT NULL, cuisine TEXT NOT NULL,
 verified INTEGER NOT NULL, deadline INTEGER NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
 revision INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX directory_scope ON directory(scope,enabled,verified);

CREATE TRIGGER directory_change AFTER UPDATE OF scope,provider,origin,url,name,cuisine,enabled,deadline ON directory
BEGIN
 UPDATE directory SET verified=0,revision=revision+1 WHERE listing=NEW.listing;
END;

CREATE TABLE IF NOT EXISTS directory_attempt (
 listing TEXT PRIMARY KEY REFERENCES directory(listing) ON DELETE CASCADE,
 attempted INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS directory_job (
 slot INTEGER PRIMARY KEY CHECK(slot BETWEEN 0 AND 5),
 started INTEGER NOT NULL, finished INTEGER, feed_rows INTEGER
);

-- Additive metadata only. A failed read never changes venue identity.
CREATE TABLE IF NOT EXISTS directory_health (
 listing TEXT PRIMARY KEY REFERENCES directory(listing) ON DELETE CASCADE,
 revision INTEGER NOT NULL, checked INTEGER NOT NULL, due INTEGER NOT NULL,
 successes INTEGER NOT NULL, failures INTEGER NOT NULL, missing INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS directory_closure (
 listing TEXT PRIMARY KEY REFERENCES directory(listing) ON DELETE CASCADE,
 url TEXT NOT NULL, evidence TEXT NOT NULL CHECK(evidence LIKE 'https://%'),
 confirmed INTEGER NOT NULL CHECK(confirmed>0)
);

CREATE TABLE IF NOT EXISTS directory_feed (
 origin TEXT PRIMARY KEY, attempted INTEGER NOT NULL, due INTEGER NOT NULL,
 successes INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS directory_diagnostic (
 origin TEXT PRIMARY KEY, checked INTEGER NOT NULL, outcome TEXT NOT NULL
);
