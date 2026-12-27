-- Design specimen for an empty SQLite database only. No production migration.
-- IDs are opaque. Timestamps are UTC Unix seconds. Enable foreign keys in tests.
CREATE TABLE v2_markets (
 market TEXT PRIMARY KEY NOT NULL CHECK(length(market)=2), currency TEXT NOT NULL,
 policy_version INTEGER NOT NULL, enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1))
);
CREATE TABLE v2_areas (
 market TEXT NOT NULL REFERENCES v2_markets, area_id TEXT NOT NULL,
 kind TEXT NOT NULL, parent_id TEXT, tz TEXT NOT NULL, boundary_version INTEGER NOT NULL,
 PRIMARY KEY(market,area_id), FOREIGN KEY(market,parent_id) REFERENCES v2_areas
);
CREATE TABLE v2_terms (
 market TEXT NOT NULL REFERENCES v2_markets, kind TEXT NOT NULL CHECK(kind IN ('area','cuisine')),
 term_id TEXT NOT NULL, lang TEXT NOT NULL, norm TEXT NOT NULL, norm_version INTEGER NOT NULL,
 PRIMARY KEY(market,kind,norm_version,norm,term_id,lang)
);
CREATE TABLE v2_market_policies (
 market TEXT NOT NULL REFERENCES v2_markets, scope TEXT NOT NULL, task TEXT NOT NULL,
 provider TEXT NOT NULL, channel TEXT NOT NULL, priority INTEGER NOT NULL,
 enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
 PRIMARY KEY(market,scope,task,provider,channel)
);
CREATE TABLE v2_grants (
 market TEXT NOT NULL REFERENCES v2_markets, grant_id TEXT NOT NULL, source TEXT NOT NULL,
 field_scope TEXT NOT NULL CHECK(json_valid(field_scope) AND json_type(field_scope)='array'), attribution TEXT, expires_at INTEGER NOT NULL, revoked_at INTEGER,
 PRIMARY KEY(market,grant_id)
);
CREATE TABLE v2_evidence (
 market TEXT NOT NULL, evidence_id TEXT NOT NULL, grant_id TEXT NOT NULL,
 source_ref TEXT NOT NULL, observed_at INTEGER NOT NULL, refresh_at INTEGER NOT NULL,
 delete_at INTEGER NOT NULL, revoked_at INTEGER,
 PRIMARY KEY(market,evidence_id), FOREIGN KEY(market,grant_id) REFERENCES v2_grants,
 CHECK(observed_at<=refresh_at AND refresh_at<=delete_at)
);
CREATE INDEX v2_expiry ON v2_evidence(delete_at);
CREATE INDEX v2_revoke ON v2_evidence(market,grant_id);
CREATE TABLE v2_venues (
 market TEXT NOT NULL, venue_id TEXT NOT NULL, area_id TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('active','uncertain','closed','merged','withdrawn')),
 revision INTEGER NOT NULL DEFAULT 1, successor_id TEXT,
 PRIMARY KEY(market,venue_id), FOREIGN KEY(market,area_id) REFERENCES v2_areas,
 FOREIGN KEY(market,successor_id) REFERENCES v2_venues,
 CHECK(successor_id IS NULL OR successor_id<>venue_id)
);
CREATE TABLE v2_venue_aliases (
 market TEXT NOT NULL, alias_id TEXT NOT NULL, venue_id TEXT NOT NULL,
 lang TEXT NOT NULL, script TEXT NOT NULL, name TEXT NOT NULL,
 norm TEXT NOT NULL, norm_version INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('original','official','common','transliterated','former')),
 confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1),
 verified_at INTEGER, evidence_id TEXT NOT NULL,
 PRIMARY KEY(market,alias_id), FOREIGN KEY(market,venue_id) REFERENCES v2_venues,
 FOREIGN KEY(market,evidence_id) REFERENCES v2_evidence,
 UNIQUE(market,venue_id,lang,script,norm_version,norm,evidence_id)
);
CREATE INDEX v2_lookup ON v2_venue_aliases(market,norm_version,norm,venue_id);
CREATE TABLE v2_provider_listings (
 market TEXT NOT NULL, provider TEXT NOT NULL, listing_id TEXT NOT NULL,
 public_url TEXT NOT NULL, evidence_id TEXT NOT NULL,
 PRIMARY KEY(market,provider,listing_id), FOREIGN KEY(market,evidence_id) REFERENCES v2_evidence
);
CREATE TABLE v2_identity_proofs (
 market TEXT NOT NULL, proof_id TEXT NOT NULL, venue_id TEXT NOT NULL,
 provider TEXT NOT NULL, listing_id TEXT NOT NULL, method TEXT NOT NULL,
 verdict TEXT NOT NULL CHECK(verdict IN ('candidate','verified','conflict','revoked')),
 verified_at INTEGER, evidence_id TEXT NOT NULL,
 PRIMARY KEY(market,proof_id), FOREIGN KEY(market,venue_id) REFERENCES v2_venues,
 FOREIGN KEY(market,provider,listing_id) REFERENCES v2_provider_listings,
 FOREIGN KEY(market,evidence_id) REFERENCES v2_evidence,
 CHECK(verdict<>'verified' OR verified_at IS NOT NULL)
);
CREATE UNIQUE INDEX v2_one_branch ON v2_identity_proofs(market,provider,listing_id)
 WHERE verdict='verified';
CREATE INDEX v2_links ON v2_identity_proofs(market,venue_id,verdict);
CREATE TABLE v2_venue_facts (
 market TEXT NOT NULL, venue_id TEXT NOT NULL, field TEXT NOT NULL,
 qualifier TEXT NOT NULL DEFAULT '', value_json TEXT NOT NULL CHECK(json_valid(value_json)),
 evidence_id TEXT NOT NULL,
 PRIMARY KEY(market,venue_id,field,qualifier,evidence_id),
 FOREIGN KEY(market,venue_id) REFERENCES v2_venues,
 FOREIGN KEY(market,evidence_id) REFERENCES v2_evidence
);
CREATE TABLE v2_candidate_pools (
 market TEXT NOT NULL, pool_id TEXT NOT NULL, area_id TEXT NOT NULL,
 cuisine_id TEXT NOT NULL, meal TEXT NOT NULL, scope_version TEXT NOT NULL,
 lease_epoch INTEGER NOT NULL DEFAULT 0, lease_until INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(market,pool_id), FOREIGN KEY(market,area_id) REFERENCES v2_areas,
 UNIQUE(market,area_id,cuisine_id,meal,scope_version)
);
CREATE TABLE v2_pool_versions (
 market TEXT NOT NULL, pool_id TEXT NOT NULL, generation INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('staging','active','retired','blocked')),
 policy_version INTEGER NOT NULL, coverage_json TEXT NOT NULL CHECK(json_valid(coverage_json)),
 built_at INTEGER NOT NULL, refresh_at INTEGER NOT NULL, stop_at INTEGER NOT NULL,
 PRIMARY KEY(market,pool_id,generation),
 FOREIGN KEY(market,pool_id) REFERENCES v2_candidate_pools,
 CHECK(built_at<=refresh_at AND refresh_at<=stop_at)
);
CREATE UNIQUE INDEX v2_active_pool ON v2_pool_versions(market,pool_id) WHERE state='active';
CREATE TABLE v2_pool_members (
 market TEXT NOT NULL, pool_id TEXT NOT NULL, generation INTEGER NOT NULL,
 venue_id TEXT NOT NULL, position INTEGER NOT NULL CHECK(position>=1),
 reason TEXT NOT NULL, evidence_id TEXT NOT NULL,
 PRIMARY KEY(market,pool_id,generation,venue_id),
 UNIQUE(market,pool_id,generation,position),
 FOREIGN KEY(market,pool_id,generation) REFERENCES v2_pool_versions,
 FOREIGN KEY(market,venue_id) REFERENCES v2_venues,
 FOREIGN KEY(market,evidence_id) REFERENCES v2_evidence
);
CREATE INDEX v2_reverse_members ON v2_pool_members(market,venue_id);
