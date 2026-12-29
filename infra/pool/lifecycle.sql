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
