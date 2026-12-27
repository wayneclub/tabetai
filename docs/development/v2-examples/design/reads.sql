-- 1. Candidate identities, not proof. More than ten requires narrowing.
SELECT DISTINCT v.venue_id,v.area_id,v.state
FROM v2_venue_aliases a INDEXED BY v2_lookup JOIN v2_venues v USING(market,venue_id)
JOIN v2_evidence e USING(market,evidence_id)
JOIN v2_grants g USING(market,grant_id)
JOIN v2_markets c USING(market)
WHERE (:area IS NULL OR v.area_id=:area) AND a.market=:market AND a.norm_version=:version AND a.norm=:norm AND c.enabled=1
 AND v.state IN ('active','uncertain')
 AND e.revoked_at IS NULL AND g.revoked_at IS NULL
 AND e.observed_at<=:now AND e.delete_at>:now AND g.expires_at>:now
 AND 'alias' IN (SELECT value FROM json_each(g.field_scope))
ORDER BY v.venue_id LIMIT 11;

-- 2. First page of active candidates. Batch hydrate permitted facts afterwards.
SELECT m.venue_id,m.position,p.generation,min(p.refresh_at,e.refresh_at,g.expires_at) AS refresh_at
FROM v2_pool_versions p JOIN v2_pool_members m USING(market,pool_id,generation)
JOIN v2_venues v USING(market,venue_id)
JOIN v2_evidence e ON e.market=m.market AND e.evidence_id=m.evidence_id
JOIN v2_grants g ON g.market=e.market AND g.grant_id=e.grant_id
JOIN v2_markets c ON c.market=m.market
WHERE p.market=:market AND p.pool_id=:pool AND p.state='active' AND c.enabled=1
 AND p.policy_version=c.policy_version AND p.built_at<=:now AND p.stop_at>:now AND v.state='active'
 AND e.revoked_at IS NULL AND g.revoked_at IS NULL
 AND e.observed_at<=:now AND e.delete_at>:now AND g.expires_at>:now
 AND 'membership' IN (SELECT value FROM json_each(g.field_scope))
ORDER BY m.position LIMIT min(50,max(0,:count));

-- 3. Internal writer only. Losing the race returns zero rows.
UPDATE v2_candidate_pools SET lease_epoch=lease_epoch+1,lease_until=:until
WHERE market=:market AND pool_id=:pool AND lease_until<=:now AND :until>:now
 AND EXISTS (SELECT 1 FROM v2_markets WHERE market=:market AND enabled=1)
RETURNING lease_epoch;
