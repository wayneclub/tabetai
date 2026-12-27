-- SQLite design test only. Install once after schema.sql.
-- A single guarded UPDATE activates staging. A failure rolls back retirement too.
CREATE TRIGGER v2_retire_previous
BEFORE UPDATE OF state ON v2_pool_versions
WHEN OLD.state='staging' AND NEW.state='active'
BEGIN
 UPDATE v2_pool_versions SET state='retired'
 WHERE market=NEW.market AND pool_id=NEW.pool_id AND state='active';
END;

CREATE TRIGGER v2_release_lease
AFTER UPDATE OF state ON v2_pool_versions
WHEN OLD.state='staging' AND NEW.state='active'
BEGIN
 UPDATE v2_candidate_pools SET lease_until=0
 WHERE market=NEW.market AND pool_id=NEW.pool_id AND lease_epoch=NEW.generation;
END;

CREATE TRIGGER v2_guard_INSERT_NEW
BEFORE INSERT ON v2_pool_members
WHEN EXISTS (SELECT 1 FROM v2_pool_versions WHERE market=NEW.market AND pool_id=NEW.pool_id
 AND generation=NEW.generation AND state IN ('active','retired','blocked'))
BEGIN
 SELECT RAISE(ABORT,'freeze active members');
END;

CREATE TRIGGER v2_guard_UPDATE_OLD
BEFORE UPDATE ON v2_pool_members
WHEN EXISTS (SELECT 1 FROM v2_pool_versions WHERE market=OLD.market AND pool_id=OLD.pool_id
 AND generation=OLD.generation AND state IN ('active','retired','blocked'))
BEGIN
 SELECT RAISE(ABORT,'freeze active members');
END;

CREATE TRIGGER v2_guard_UPDATE_NEW
BEFORE UPDATE ON v2_pool_members
WHEN EXISTS (SELECT 1 FROM v2_pool_versions WHERE market=NEW.market AND pool_id=NEW.pool_id
 AND generation=NEW.generation AND state IN ('active','retired','blocked'))
BEGIN
 SELECT RAISE(ABORT,'freeze active members');
END;

CREATE TRIGGER v2_guard_DELETE_OLD
BEFORE DELETE ON v2_pool_members
WHEN EXISTS (SELECT 1 FROM v2_pool_versions WHERE market=OLD.market AND pool_id=OLD.pool_id
 AND generation=OLD.generation AND state IN ('active'))
BEGIN
 SELECT RAISE(ABORT,'freeze active members');
END;
