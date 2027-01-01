"""Adversarial local SQLite preview and bundled read-only runtime checks."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tabetai.knowledge.catalog import (
    KnowledgeCatalog, CatalogError, _LOOKUP_SQL, bundled_catalog,
)
from tabetai.knowledge.db_schema import canonical_bytes, semantic_hash, parse_manifest
from tabetai.knowledge import preview

# Test inputs are immutable generated *project* assets, never a user's database.
PACKAGED = ROOT / "src/tabetai/knowledge"


def fixture(sequence=1, mutate=None, withdrawals=()):
    old = (PACKAGED / "food.db").read_bytes()
    meta = parse_manifest((PACKAGED / "food-manifest.json").read_bytes())
    db = sqlite3.connect(":memory:")
    try:
        db.deserialize(old)
        db.execute("UPDATE meta SET value=? WHERE key='channel'", (json.dumps("local_preview"),))
        db.execute("UPDATE meta SET value=? WHERE key='sequence'", (json.dumps(sequence),))
        if mutate:
            mutate(db)
        db.execute("DELETE FROM meta WHERE key='semantic_sha256'")
        semantic = semantic_hash(db)
        db.execute("INSERT INTO meta VALUES('semantic_sha256',?)", (json.dumps(semantic),))
        db.commit()
        raw = db.serialize()
    finally:
        db.close()
    manifest = {**meta, "channel": "local_preview", "sequence": sequence,
                "withdrawals": sorted(set(withdrawals)),
                "db": {"size": len(raw), "sha256": sha256(raw).hexdigest(),
                       "key": "food.db", "semantic_sha256": semantic}}
    return canonical_bytes(manifest), raw


class CatalogTest(unittest.TestCase):
    def test_bundled_point_lookup_and_order(self):
        c = bundled_catalog()
        self.assertTrue(c.trusted_menu_labels and c.trusted_dietary_policy)
        self.assertEqual(c.channel, "bundled")
        self.assertEqual(len(c.market_configs()), 14)
        self.assertEqual(list(c.core_entities()), c.core()["entity_order"])
        self.assertEqual(len(c.core_entities()), 226)
        self.assertEqual(c.market_config("KR")["language"], "ko")
        self.assertEqual(c.profile("ramen", requested_market="KR")["market"], "JP")
        self.assertIsNone(c.profile("not-a-real-id"))
        self.assertEqual(set(row["canonical_id"] for row in c.lookup("ラーメン")), {"ramen"})
        self.assertTrue(all(row["tier"] == "names_only" or row["tier"] == "search_only"
                            for row in c.lookup("ラーメン")))
        self.assertGreater(len(c.lookup("牛肉麵")), 1)  # no arbitrary winner
        self.assertEqual(len(c.context("japan_topic_names")), 290)
        self.assertEqual(c.topic_lookup("おでん")[0], "おでん")

    def test_lookup_uses_index_and_read_connection_cannot_write(self):
        c = bundled_catalog()
        db = c._connection()
        plan = [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + _LOOKUP_SQL, ("ramen", 1))]
        self.assertTrue(any("SEARCH l USING PRIMARY KEY" in text for text in plan), plan)
        self.assertFalse(any("SCAN r" in text for text in plan), plan)
        for sql in ("DROP TABLE ref", "ATTACH DATABASE ':memory:' AS rogue",
                    "PRAGMA writable_schema=ON", "SELECT load_extension('missing')"):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.Error):
                db.execute(sql)

    def test_pinned_bundled_connections_are_thread_local(self):
        c = bundled_catalog()
        current = c._connection()
        results = []
        worker_error = []
        def run():
            try:
                results.append((c._connection() is current, c.profile("ramen")["market"]))
            except BaseException as exc:
                worker_error.append(exc)
            finally:
                c.close()
        thread = threading.Thread(target=run)
        thread.start()
        thread.join()
        self.assertEqual(worker_error, [])
        self.assertEqual(results, [(False, "JP")])
        self.assertIs(c._connection(), current)

    def test_external_self_asserted_bundled_not_trusted(self):
        p = PACKAGED
        c = KnowledgeCatalog.from_bytes((p / "food-manifest.json").read_bytes(),
                                        (p / "food.db").read_bytes(), expected_channel="bundled")
        self.addCleanup(c.close)
        self.assertFalse(c.trusted_dietary_policy)
        self.assertFalse(c.trusted_menu_labels)
        self.assertFalse(c.menu_eligible("ramen", "ja"))
        self.assertEqual(c.profile("ramen")["market"], "JP")

    def test_mutated_preview_crosswalk_recomputed_hash_is_not_approval(self):
        def mutate(db):
            pk = db.execute("SELECT pk FROM entity WHERE id='beef_noodle_soup'").fetchone()[0]
            row = json.loads(db.execute("SELECT payload FROM relation WHERE core_pk=?", (pk,)).fetchone()[0])
            self.assertEqual(row["relation"], "broader")
            row["relation"] = "narrower"
            db.execute("UPDATE relation SET payload=? WHERE core_pk=?",
                       (json.dumps(row, ensure_ascii=False, separators=(",", ":")), pk))
        manifest, raw = fixture(mutate=mutate)
        with self.assertRaisesRegex(CatalogError, "crosswalk approval digest"):
            KnowledgeCatalog.from_bytes(manifest, raw)

        def forge_approval(db):
            mutate(db)
            approval = {"schema_version": 1, "status": "approved", "vocabulary_revision": 4,
                        "foods": {key: json.loads(raw) for key, raw in db.execute(
                            "SELECT e.id,r.payload FROM relation r JOIN entity e ON e.pk=r.core_pk")}}
            digest = sha256(canonical_bytes(approval)).hexdigest()
            db.execute("UPDATE meta SET value=? WHERE key='crosswalk_approval_sha256'", (json.dumps(digest),))
        manifest, raw = fixture(mutate=forge_approval)
        with self.assertRaisesRegex(CatalogError, "crosswalk metadata"):
            KnowledgeCatalog.from_bytes(manifest, raw)

    def test_preview_profile_removed_scope_and_menu_label_not_trusted(self):
        def remove_marker(db):
            pk = db.execute("SELECT pk FROM entity WHERE id='gamjatang'").fetchone()[0]
            row = json.loads(db.execute("SELECT payload FROM profile WHERE entity_pk=?", (pk,)).fetchone()[0])
            self.assertEqual(row.pop("check_scope"), "example_only")
            db.execute("UPDATE profile SET payload=? WHERE entity_pk=?",
                       (json.dumps(row, ensure_ascii=False, separators=(",", ":")), pk))
        manifest, raw = fixture(mutate=remove_marker)
        c = KnowledgeCatalog.from_bytes(manifest, raw)
        self.addCleanup(c.close)
        self.assertFalse(c.trusted_dietary_policy)
        self.assertFalse(c.trusted_menu_labels)
        self.assertFalse(c.menu_eligible("ramen", "ja"))
        self.assertEqual(c.core()["menu"]["eligible"], {})
        self.assertIsNotNone(c.profile("gamjatang"))  # ordinary example still visible

    def test_malformed_market_query_and_default_recomputed_hash_rejects(self):
        def change_db(db, change):
            raw = db.execute("SELECT config FROM market WHERE id='KR'").fetchone()[0]
            config = json.loads(raw)
            change(config)
            db.execute("UPDATE market SET config=? WHERE id='KR'",
                       (json.dumps(config, ensure_ascii=False, separators=(",", ":")),))
        def invalid_rule(config):
            config["queries"]["sushi"] = 42
        def conflicting_query(config):
            config["queries"]["sushi"]["aliases"].append("拉麵")
        def unnormalized_default(config):
            config["defaults"][" NOT-NORMALIZED "] = "ramen"
        for change, reason in ((invalid_rule, "invalid nested market query"),
                               (conflicting_query, "ambiguous nested market query"),
                               (unnormalized_default, "invalid market default")):
            with self.subTest(reason=reason):
                raw_manifest, raw_db = fixture(mutate=lambda db: change_db(db, change))
                with self.assertRaisesRegex(CatalogError, reason):
                    KnowledgeCatalog.from_bytes(raw_manifest, raw_db)

    def test_schema_or_lookup_tamper_recomputed_hash_rejects(self):
        def add_view(db):
            db.execute("CREATE VIEW extra AS SELECT * FROM ref")
        def corrupt_lookup(db):
            row = db.execute("SELECT form,ref_pk,flags FROM lookup WHERE flags=3 LIMIT 1").fetchone()
            db.execute("UPDATE lookup SET flags=1 WHERE form=? AND ref_pk=?", row[:2])
        for mutate, reason in ((add_view, "unexpected database schema"),
                               (corrupt_lookup, "lookup index")):
            with self.subTest(reason=reason):
                manifest, raw = fixture(mutate=mutate)
                with self.assertRaisesRegex(CatalogError, reason):
                    KnowledgeCatalog.from_bytes(manifest, raw)


@unittest.skipUnless(preview.fcntl is not None and hasattr(os, "O_NOFOLLOW"), "private POSIX preview cache")
class PreviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.one = fixture(1)
        cls.two = fixture(2)
        cls.three = fixture(3)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "release"
        self.source.mkdir(mode=0o700)
        self.cache = self.root / "private-cache"
        self.enterContext(patch.dict(os.environ, {"TABETAI_NO_CACHE": "0"}))

    def install(self, pair):
        (self.source / "food-manifest.json").write_bytes(pair[0])
        (self.source / "food.db").write_bytes(pair[1])

    def load(self, cache=True):
        result = preview.load_local_preview(self.source / "food.db",
                                            cache_dir=self.cache if cache else None)
        if result.catalog is not None:
            self.addCleanup(result.catalog.close)
        return result

    @property
    def cache_root(self):
        return self.cache / preview._NAMESPACE

    def state(self):
        return json.loads((self.cache_root / preview._STATE).read_bytes())

    def test_default_ephemeral_no_persistent_writes_and_no_cache_directory(self):
        self.install(self.one)
        result = self.load(cache=False)
        self.assertEqual(result.status, "activated")
        self.assertEqual(result.catalog.revision, bundled_catalog().revision)
        self.assertFalse(self.cache.exists())
        self.assertEqual(set(p.name for p in self.source.iterdir()), {"food.db", "food-manifest.json"})
        with patch.dict(os.environ, {"TABETAI_NO_CACHE": "1"}):
            result = self.load()
        self.assertEqual(result.status, "activated")
        self.assertFalse(self.cache.exists())

    def test_exact_unchanged_cache_and_corruption_refetch(self):
        self.install(self.one)
        first = self.load()
        self.assertEqual(first.status, "activated")
        sha = first.catalog.db_sha256
        cached = self.cache_root / ("database-" + sha + ".db")
        self.assertEqual(cached.read_bytes(), self.one[1])
        self.assertEqual(cached.stat().st_mode & 0o777, 0o600)
        (self.source / "food.db").unlink()
        warm = self.load()
        self.assertEqual(warm.status, "not_modified")
        self.assertEqual(warm.catalog.db_sha256, sha)
        cached.write_bytes(b"corrupt")
        self.assertEqual(self.load().status, "unavailable")
        self.install(self.one)
        repaired = self.load()
        self.assertEqual(repaired.status, "activated")
        self.assertEqual(cached.read_bytes(), self.one[1])

    def test_replay_and_same_sequence_conflict_preserve_verified_fallback(self):
        self.install(self.one)
        self.assertEqual(self.load().status, "activated")
        self.install(self.two)
        self.assertEqual(self.load().catalog.sequence, 2)
        self.install(self.one)
        replay = self.load()
        self.assertEqual((replay.status, replay.reason, replay.catalog.sequence),
                         ("fallback", "sequence_replay", 2))
        conflicting = fixture(2, withdrawals=[sha256(self.one[1]).hexdigest()])
        self.install(conflicting)
        conflict = self.load()
        self.assertEqual((conflict.status, conflict.reason, conflict.catalog.sequence),
                         ("fallback", "same_sequence_conflict", 2))

    def test_higher_sequence_can_reactivate_exact_nonrevoked_older_database(self):
        self.install(self.one)
        first = self.load()
        self.assertEqual(first.catalog.artifact_sequence, 1)
        self.install(self.two)
        self.assertEqual(self.load().catalog.sequence, 2)
        manifest = parse_manifest(self.one[0])
        manifest["sequence"] = 3
        rollback = canonical_bytes(manifest), self.one[1]
        self.install(rollback)
        result = self.load()
        self.assertEqual(result.status, "activated")
        self.assertEqual((result.catalog.sequence, result.catalog.artifact_sequence), (3, 1))
        self.assertEqual(result.catalog.db_sha256, first.catalog.db_sha256)
        # Accept a new deny even though the exact replacement is absent.
        manifest2 = parse_manifest(self.two[0])
        manifest2["sequence"] = 4
        manifest2["withdrawals"] = sorted([first.catalog.db_sha256])
        self.install((canonical_bytes(manifest2), self.two[1]))
        self.assertEqual(self.load().status, "activated")
        manifest["sequence"] = 5
        self.install((canonical_bytes(manifest), self.one[1]))
        denied = self.load()
        self.assertEqual((denied.status, denied.reason), ("fallback", "database_withdrawn"))
        self.assertNotEqual(denied.catalog.db_sha256, first.catalog.db_sha256)
        self.assertIn(first.catalog.db_sha256, self.state()["withdrawals"])

    def test_future_build_sequence_and_bundled_rollback_are_rejected(self):
        manifest = parse_manifest(self.two[0])
        manifest["sequence"] = 1
        with self.assertRaisesRegex(CatalogError, "build sequence mismatch"):
            KnowledgeCatalog.from_bytes(canonical_bytes(manifest), self.two[1])
        raw = (PACKAGED / "food.db").read_bytes()
        bundled = parse_manifest((PACKAGED / "food-manifest.json").read_bytes())
        bundled["sequence"] += 1
        with self.assertRaisesRegex(CatalogError, "build sequence mismatch"):
            KnowledgeCatalog.from_bytes(canonical_bytes(bundled), raw, expected_channel="bundled")

    def test_accepted_withdrawal_even_if_replacement_missing(self):
        self.install(self.one)
        first = self.load()
        denied = first.catalog.db_sha256
        self.install(fixture(2, withdrawals=[denied]))
        (self.source / "food.db").unlink()
        result = self.load()
        self.assertIsNone(result.catalog)
        self.assertEqual(self.state()["sequence"], 2)
        self.assertIn(denied, self.state()["withdrawals"])
        with self.assertRaises(CatalogError):
            first.catalog.profile("ramen")  # already pinned but newly denied
        self.install(self.one)
        self.assertIsNone(self.load().catalog)

    def test_failed_replacement_keeps_prior_nonrevoked_pair(self):
        self.install(self.one)
        self.assertEqual(self.load().status, "activated")
        self.install(self.two)
        (self.source / "food.db").write_bytes(b"bad")
        result = self.load()
        self.assertEqual((result.status, result.reason, result.catalog.sequence),
                         ("fallback", "database_unavailable", 1))
        self.assertEqual(self.state()["sequence"], 2)

    def test_no_cache_reads_trust_ledger_not_cached_content_or_writes(self):
        self.install(self.one)
        first = self.load()
        denied = first.catalog.db_sha256
        self.install(fixture(2, withdrawals=[denied]))
        (self.source / "food.db").unlink()
        self.assertIsNone(self.load().catalog)
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.cache_root.iterdir()}
        self.install(self.one)
        with patch.dict(os.environ, {"TABETAI_NO_CACHE": "1"}):
            self.assertIsNone(self.load().catalog)
            self.install(self.three)
            current = self.load()
            self.assertEqual(current.status, "activated")
            self.assertEqual(current.catalog.sequence, 3)
        self.assertEqual(before, {p.name: (p.read_bytes(), p.stat().st_mtime_ns)
                                  for p in self.cache_root.iterdir()})

    def test_missing_or_corrupt_trust_state_does_not_reset(self):
        self.install(self.one)
        self.assertEqual(self.load().status, "activated")
        p = self.cache_root / preview._STATE
        original = p.read_bytes()
        p.write_bytes(b"{}")
        self.install(self.two)
        self.assertEqual(self.load().reason, "trust_state_corrupt")
        p.write_bytes(original)
        p.unlink()
        self.assertEqual(self.load().reason, "trust_state_missing")

    def test_bundled_channel_or_symlink_preview_rejected(self):
        (self.source / "food-manifest.json").write_bytes((PACKAGED / "food-manifest.json").read_bytes())
        (self.source / "food.db").write_bytes((PACKAGED / "food.db").read_bytes())
        self.assertEqual(self.load(cache=False).reason, "preview_channel_mismatch")
        self.install(self.one)
        target = self.root / "other.db"
        target.write_bytes(self.one[1])
        (self.source / "food.db").unlink()
        (self.source / "food.db").symlink_to(target)
        self.assertEqual(self.load(cache=False).reason, "unsafe_preview_path")
        self.assertEqual(target.read_bytes(), self.one[1])

    def test_trust_capacity_and_cache_lock_fail_closed(self):
        self.install(self.one)
        first = self.load()
        self.assertEqual(first.status, "activated")
        fd = os.open(self.cache_root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            preview.fcntl.flock(fd, preview.fcntl.LOCK_EX | preview.fcntl.LOCK_NB)
            with patch.object(preview, "_LOCK_WAIT", 0):
                self.assertEqual(self.load().reason, "cache_lock_timeout")
        finally:
            os.close(fd)
        # Enough room to update trust, but not another full artifact.
        size = sum(p.stat().st_size for p in self.cache_root.iterdir())
        self.install(fixture(2, withdrawals=[first.catalog.db_sha256]))
        with patch.object(preview, "MAX_CACHE_BYTES", size + 100000):
            failed = self.load()
        self.assertIsNone(failed.catalog)
        self.assertEqual(self.state()["sequence"], 2)
        self.assertIn(first.catalog.db_sha256, self.state()["withdrawals"])


if __name__ == "__main__":
    unittest.main()
