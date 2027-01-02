"""One immutable local-preview SQLite release, never a publication grant."""
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from food_db_compiler import DB_PATH, MANIFEST_PATH, WORKER_PATH, compile_database
from food_authoring_registry import load_authoring
from tabetai.knowledge.db_schema import canonical_bytes, parse_manifest, MAX_DB_BYTES, MAX_MANIFEST_BYTES, semantic_hash



class MarketReleaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        authored = load_authoring(ROOT).release
        cls.sequence = authored["sequence"] + 1
        clock = (datetime.fromisoformat(authored["built_at"].replace("Z", "+00:00")) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
        cls.outputs = compile_database(ROOT, channel="local_preview", sequence=cls.sequence, built_at=clock)
        cls.raw = cls.outputs[MANIFEST_PATH]
        cls.manifest = parse_manifest(cls.raw)

    def test_reproducible_local_preview_with_all_fourteen_market_origins(self):
        manifest = self.manifest
        self.assertEqual(manifest["channel"], "local_preview")
        self.assertEqual(manifest["sequence"], self.sequence)
        self.assertEqual(set(self.outputs), {DB_PATH, MANIFEST_PATH, WORKER_PATH})
        self.assertEqual(sha256(self.outputs[DB_PATH]).hexdigest(), manifest["db"]["sha256"])
        inputs = load_authoring(ROOT)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "food.db"
            path.write_bytes(self.outputs[DB_PATH])
            db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
            try:
                self.assertEqual(semantic_hash(db), manifest["db"]["semantic_sha256"])
                rows = {key: json.loads(config) for key, config in db.execute("SELECT id,config FROM market ORDER BY ordinal")}
                self.assertEqual(rows, inputs.core["markets"])
                self.assertEqual(list(rows), list(inputs.core["markets"]))
                profiles = {key: json.loads(payload) for key, payload in db.execute(
                    "SELECT entity.id,profile.payload FROM profile JOIN entity ON profile.entity_pk=entity.pk ORDER BY profile.ordinal")}
                self.assertEqual(profiles, inputs.profiles)
                self.assertEqual(list(profiles), list(inputs.profiles))
                self.assertTrue(all(set(config["picks"]) <= profiles.keys() for config in rows.values()))
                self.assertEqual(json.loads(db.execute("SELECT value FROM meta WHERE key='channel'").fetchone()[0]), "local_preview")
                self.assertEqual(json.loads(db.execute("SELECT value FROM meta WHERE key='sequence'").fetchone()[0]), self.sequence)
            finally:
                db.close()

    def test_strict_manifest_rejects_invalid_fields_and_wire_bytes(self):
        bad = (
            lambda m: m.update(schema_version=True),
            lambda m: m.update(channel="published"),
            lambda m: m.update(sequence=0),
            lambda m: m.update(sequence=2**53),
            lambda m: m.update(sequence=1.0),
            lambda m: m.update(revision=0),
            lambda m: m.update(built_at="2026-02-31T00:00:00Z"),
            lambda m: m.update(authoring_revision="approved"),
            lambda m: m.update(unknown="field"),
            lambda m: m["db"].update(size=MAX_DB_BYTES + 1),
            lambda m: m["db"].update(key="../../untrusted.db"),
            lambda m: m["db"].update(key="https://example.invalid/foo.db"),
            lambda m: m["db"].update(sha256="not-a-hash"),
            lambda m: m["db"].update(semantic_sha256="not-a-hash"),
            lambda m: m.update(withdrawals=["b"*64, "a"*64]),
            lambda m: m.update(withdrawals=["a"*64, "a"*64]),
            lambda m: m.update(withdrawals=[{"record": "claim"}]),
        )
        for mutate in bad:
            invalid = deepcopy(self.manifest)
            mutate(invalid)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                parse_manifest(canonical_bytes(invalid))
        for raw in (self.raw[:-1], self.raw + b"\n", b'{"a":1,"a":2}\n', b'{"a":NaN}\n',
                    b'{"a":"\\ud800"}\n', b"\xff", b" " * (MAX_MANIFEST_BYTES + 1)):
            with self.assertRaises(ValueError):
                parse_manifest(raw)
        # A withdrawal manifest remains interpretable even before a new DB
        # is available. Serving and activation verify bytes independently.
        m = deepcopy(self.manifest)
        m["withdrawals"] = [m["db"]["sha256"]]
        self.assertEqual(parse_manifest(canonical_bytes(m)), m)

    def test_compiler_rejects_implicit_public_or_backward_releases(self):
        for kwargs in ({"channel": "published"}, {"channel": "local_preview", "sequence": 0},
                       {"channel": "local_preview", "sequence": "2"}, {"channel": "local_preview", "sequence": 2**53},
                       {"channel": "local_preview", "built_at": "2026-12-31T00:00:00Z"},
                       {"channel": "local_preview", "built_at": "2027-02-30T00:00:00Z"},
                       {"channel": "bundled", "sequence": self.sequence}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                compile_database(ROOT, **kwargs)


if __name__ == "__main__":
    unittest.main()
