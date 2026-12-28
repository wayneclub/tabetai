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
