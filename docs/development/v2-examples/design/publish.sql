-- Internal operation only. previous=0 means no active version.
-- The trusted writer binds server time, reviewed size and expected policy revision.
UPDATE v2_pool_versions AS p SET state='active'
WHERE market=:market AND pool_id=:pool AND generation=:epoch
 AND policy_version=:policy AND state='staging' AND built_at<=:now AND refresh_at>:now
 AND :epoch>:previous AND :size>0
 AND EXISTS (SELECT 1 FROM v2_candidate_pools c JOIN v2_markets k USING(market)
             WHERE c.market=p.market AND c.pool_id=p.pool_id
             AND k.enabled=1 AND k.policy_version=:policy
             AND c.lease_epoch=:epoch AND c.lease_until>:now)
 AND COALESCE((SELECT generation FROM v2_pool_versions
               WHERE market=:market AND pool_id=:pool AND state='active'),0)=:previous
 AND (SELECT count(*) FROM v2_pool_members
      WHERE market=:market AND pool_id=:pool AND generation=:epoch)=:size
 AND (SELECT count(*) FROM v2_pool_members m
      JOIN v2_venues v USING(market,venue_id)
      JOIN v2_evidence e USING(market,evidence_id)
      JOIN v2_grants g USING(market,grant_id)
      WHERE m.market=:market AND m.pool_id=:pool AND m.generation=:epoch
      AND v.state='active' AND g.revoked_at IS NULL AND e.revoked_at IS NULL
      AND e.observed_at<=:now AND e.refresh_at>:now
      AND e.delete_at>=p.stop_at AND g.expires_at>=p.stop_at
      AND 'membership' IN (SELECT value FROM json_each(g.field_scope)))=:size
RETURNING generation;
