"""A portable food bundle must be structurally valid and source-bound."""
from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "src")]
import build_skill_bundle as bundle
from tabetai.knowledge.catalog import KnowledgeCatalog
from tabetai.knowledge.db_schema import canonical_bytes, semantic_hash

KNOWLEDGE = Path("src/tabetai/knowledge")
WORKER = Path("infra/learn/food_db_projection.mjs")


class FoodBundleTrustTest(unittest.TestCase):
    def _artifact(self, root, raw, manifest):
        path = root / KNOWLEDGE
        path.mkdir(parents=True)
        (path / "food.db").write_bytes(raw)
        (path / "food-manifest.json").write_bytes(canonical_bytes(manifest))

    def test_matching_manifest_hash_does_not_allow_invalid_sqlite(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            raw = b"synthetic invalid SQLite payload"
            manifest = json.loads((ROOT / KNOWLEDGE / "food-manifest.json").read_bytes())
            manifest["db"].update(size=len(raw), sha256=sha256(raw).hexdigest())
            self._artifact(root, raw, manifest)
            output = root / "not-created"
            with patch.object(bundle, "ROOT", root):
                with self.assertRaisesRegex(ValueError, "invalid database header"):
                    bundle.build(output, host="muse")
            self.assertFalse(output.exists())

    def test_structurally_consistent_artifact_cannot_replace_authoritative_profile(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            copytree(ROOT / "editorial/food-authoring", root / "editorial/food-authoring")
            original_manifest = json.loads((ROOT / KNOWLEDGE / "food-manifest.json").read_bytes())
            manifest = json.loads(json.dumps(original_manifest))
            db = sqlite3.connect(":memory:")
            try:
                db.deserialize((ROOT / KNOWLEDGE / "food.db").read_bytes())
                pk, payload = db.execute(
                    "SELECT p.entity_pk,p.payload FROM profile p JOIN entity e ON p.entity_pk=e.pk "
                    "WHERE e.id='gamjatang'").fetchone()
                row = json.loads(payload)
                self.assertEqual(row.pop("check_scope"), "example_only")
                db.execute("UPDATE profile SET payload=? WHERE entity_pk=?",
                           (json.dumps(row, ensure_ascii=False, separators=(",", ":")), pk))
                digest = semantic_hash(db)
                db.execute("UPDATE meta SET value=? WHERE key='semantic_sha256'", (json.dumps(digest),))
                db.commit()
                raw = db.serialize()
            finally:
                db.close()
            manifest["db"].update(size=len(raw), sha256=sha256(raw).hexdigest(), semantic_sha256=digest)
            self._artifact(root, raw, manifest)
            worker = root / WORKER
            worker.parent.mkdir(parents=True)
            worker.write_bytes((ROOT / WORKER).read_bytes().replace(
                original_manifest["db"]["sha256"].encode(), manifest["db"]["sha256"].encode(), 1).replace(
                original_manifest["db"]["semantic_sha256"].encode(), digest.encode(), 1))
            # A byte snapshot is internally valid, but it is not an issued
            # installed catalogue and never has menu/dietary authority.
            with KnowledgeCatalog.from_bytes(canonical_bytes(manifest), raw, expected_channel="bundled") as catalog:
                self.assertFalse(catalog.trusted_dietary_policy)
                self.assertFalse(catalog.trusted_menu_labels)
                self.assertNotIn("check_scope", catalog.profile("gamjatang"))
            output = root / "not-created"
            with patch.object(bundle, "ROOT", root):
                with self.assertRaisesRegex(ValueError, "not current with canonical authoring"):
                    bundle.build(output, host="muse")
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
