"""Generated asset transactions only operate against owned temporary fixtures."""

from hashlib import sha256
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import food_asset_transaction as tx


@unittest.skipUnless(tx.fcntl is not None and hasattr(os, "O_NOFOLLOW"), "POSIX writer")
class AssetTransactionTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.checkout = Path(temp.name) / "selected"
        self.checkout.mkdir(mode=0o700)
        self.other = Path(temp.name) / "other"
        self.other.mkdir(mode=0o700)
        self.inputs = self.checkout / "authoring.json"
        self.inputs.write_bytes(b"authoring-original\n")
        self.original = {}
        for i, name in enumerate(tx.ASSET_PATHS):
            path = self.checkout / name
            path.parent.mkdir(parents=True, exist_ok=True)
            # The writer refuses group/other-writable parents; a permissive
            # umask (e.g. 0007) would otherwise make the fixture unsafe.
            for parent in path.parents:
                if parent == self.checkout:
                    break
                parent.chmod(0o700)
            body = b"SQLite format 3\x00" + bytes(range(256)) if name.endswith(".db") else f"old-{i}\n".encode()
            mode = 0o600 if i % 2 == 0 else 0o644
            path.write_bytes(body)
            path.chmod(mode)
            self.original[name] = (body, mode)

    def input_digest(self, checkout):
        self.assertEqual(checkout, self.checkout)
        return sha256(self.inputs.read_bytes()).hexdigest()

    def plan(self):
        return {name: body for name, (body, _) in self.original.items()}

    def write(self, planned=None, *, fence=None, expected=None, callback=None):
        return tx.write_assets(self.checkout, self.plan() if planned is None else planned,
                               expected_input_digest=self.input_digest(self.checkout) if expected is None else expected,
                               input_digest=self.input_digest if callback is None else callback,
                               expected_outputs=tx.snapshot_assets(self.checkout) if fence is None else fence)

    def assert_original(self, *, missing=()):
        for name, (body, mode) in self.original.items():
            path = self.checkout / name
            if name in missing:
                self.assertFalse(path.exists())
            else:
                self.assertEqual(path.read_bytes(), body, name)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode, name)

    def assert_clean(self):
        self.assertEqual(list(self.checkout.rglob(".food-assets-stage-*")), [])

    def test_unchanged_no_stage_or_replace_and_no_inode_churn(self):
        before = {name: (self.checkout / name).stat().st_ino for name in tx.ASSET_PATHS}
        with patch.object(tx, "_stage", side_effect=AssertionError("unexpected write")), \
                patch.object(tx, "_replace", side_effect=AssertionError("unexpected replacement")):
            self.assertEqual(self.write(), ())
        self.assertEqual(before, {name: (self.checkout / name).stat().st_ino for name in tx.ASSET_PATHS})
        self.assert_original()
        self.assert_clean()

    def test_selected_checkout_changed_bytes_modes_and_missing_file(self):
        a, b, c = tx.ASSET_PATHS[:3]
        lost = self.checkout / b
        lost.unlink()
        foreign = self.other / a
        foreign.parent.mkdir(parents=True)
        foreign.write_bytes(b"other checkout")
        unknown = self.checkout / "ordinary-user-file.txt"
        unknown.write_bytes(b"untouched")
        before_c = (self.checkout / c).stat().st_ino
        plan = self.plan()
        plan[a], plan[b] = b"new document", b"new missing output"
        self.assertEqual(self.write(plan), (a, b))
        self.assertEqual((self.checkout / a).read_bytes(), plan[a])
        self.assertEqual(stat.S_IMODE((self.checkout / a).stat().st_mode), self.original[a][1])
        self.assertEqual(lost.read_bytes(), plan[b])
        self.assertEqual(stat.S_IMODE(lost.stat().st_mode), 0o644)
        self.assertEqual((self.checkout / c).stat().st_ino, before_c)
        self.assertEqual(foreign.read_bytes(), b"other checkout")
        self.assertEqual(unknown.read_bytes(), b"untouched")
        self.assert_clean()

    def test_database_bytes_and_manifest_last_verification_boundary(self):
        worker, db, manifest = tx.ASSET_PATHS
        self.assertTrue(db.endswith("food.db"))
        self.assertTrue(manifest.endswith("food-manifest.json"))
        plan = {worker: b"new projection", db: b"SQLite format 3\x00" + bytes(reversed(range(256))),
                manifest: b"new exact hash manifest"}
        old_install = tx._install
        order = []

        def observed(entry, dev):
            order.append(entry.path)
            old_install(entry, dev)

        with patch.object(tx, "_install", side_effect=observed):
            self.assertEqual(self.write(plan), tuple(tx.ASSET_PATHS))
        self.assertEqual(order, [worker, db, manifest])
        self.assertEqual((self.checkout / db).read_bytes(), plan[db])
        self.assert_clean()

    def test_invalid_plan_path_set_and_payload_refused_before_writes(self):
        fence = tx.snapshot_assets(self.checkout)
        for invalid in (dict(self.plan(), **{"../other/escape": b"x"}),
                         {name: body for name, body in self.plan().items() if name != tx.ASSET_PATHS[0]},
                         dict(self.plan(), **{tx.ASSET_PATHS[0]: "not bytes"}),
                         dict(self.plan(), **{tx.ASSET_PATHS[0]: b""})):
            with self.subTest(invalid=list(invalid)[:2]), self.assertRaises(tx.AssetTransactionError):
                self.write(invalid, fence=fence)
        with self.assertRaises(tx.AssetTransactionError):
            self.write(fence={})
        self.assert_original()
        self.assert_clean()

    def test_symlink_output_does_not_follow_or_replace(self):
        key = tx.ASSET_PATHS[0]
        path = self.checkout / key
        target = self.other / "private.txt"
        target.write_bytes(b"private")
        fence = tx.snapshot_assets(self.checkout)
        path.unlink()
        path.symlink_to(target)
        with self.assertRaises(tx.AssetTransactionError):
            tx.snapshot_assets(self.checkout)
        with self.assertRaises(tx.AssetTransactionError):
            self.write(fence=fence)
        self.assertTrue(path.is_symlink())
        self.assertEqual(target.read_bytes(), b"private")
        self.assert_clean()

    def test_broken_symlink_and_hardlink_refused(self):
        key = tx.ASSET_PATHS[0]
        path = self.checkout / key
        fence = tx.snapshot_assets(self.checkout)
        path.unlink()
        path.symlink_to(self.other / "not-present")
        with self.assertRaises(tx.AssetTransactionError):
            self.write(fence=fence)
        path.unlink()
        target = self.other / "other-file"
        target.write_bytes(b"protected")
        os.link(target, path)
        with self.assertRaises(tx.AssetTransactionError):
            tx.snapshot_assets(self.checkout)
        with self.assertRaises(tx.AssetTransactionError):
            self.write(fence=fence)
        self.assertEqual(target.read_bytes(), b"protected")
        self.assertEqual(target.stat().st_nlink, 2)

    def test_symlink_parent_and_checkout_rejected(self):
        key = tx.ASSET_PATHS[0]
        parent = (self.checkout / key).parent
        moved = self.checkout / "original-parent"
        fence = tx.snapshot_assets(self.checkout)
        parent.rename(moved)
        foreign = self.other / "foreign-parent"
        foreign.mkdir()
        target = foreign / (self.checkout / key).name
        target.write_bytes(b"other directory")
        parent.symlink_to(foreign, target_is_directory=True)
        with self.assertRaises(tx.AssetTransactionError):
            self.write(fence=fence)
        self.assertEqual(target.read_bytes(), b"other directory")
        alias = self.other / "checkout-link"
        alias.symlink_to(self.checkout, target_is_directory=True)
        with self.assertRaises(tx.AssetTransactionError):
            tx.snapshot_assets(alias)

    def test_group_writable_parent_refused(self):
        parent = (self.checkout / tx.ASSET_PATHS[0]).parent
        parent.chmod(0o770)
        with self.assertRaisesRegex(tx.AssetTransactionError, "Unsafe generated-asset parent"):
            tx.snapshot_assets(self.checkout)

    def test_authoring_input_divergence_before_and_after_staging(self):
        expected = self.input_digest(self.checkout)
        changed = self.plan()
        changed[tx.ASSET_PATHS[0]] = b"new"
        self.inputs.write_bytes(b"editing")
        with self.assertRaisesRegex(tx.AssetTransactionError, "Authoring inputs changed"):
            self.write(changed, expected=expected)
        self.inputs.write_bytes(b"authoring-original\n")
        expected = self.input_digest(self.checkout)
        calls = 0

        def diverge(root):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.inputs.write_bytes(b"later concurrent edit")
            return self.input_digest(root)

        with self.assertRaisesRegex(tx.AssetTransactionError, "Authoring inputs changed"):
            self.write(changed, expected=expected, callback=diverge)
        self.assert_original()
        self.assertEqual(self.inputs.read_bytes(), b"later concurrent edit")
        self.assert_clean()

    def test_output_divergence_before_or_during_staging(self):
        key, other = tx.ASSET_PATHS[:2]
        fence = tx.snapshot_assets(self.checkout)
        plan = self.plan()
        plan[key] = b"new derived"
        (self.checkout / other).write_bytes(b"external")
        with self.assertRaisesRegex(tx.AssetTransactionError, "Generated asset changed"):
            self.write(plan, fence=fence)
        self.assertEqual((self.checkout / other).read_bytes(), b"external")
        (self.checkout / other).write_bytes(self.original[other][0])
        calls = 0

        def change_after_stage(root):
            nonlocal calls
            calls += 1
            if calls == 2:
                (self.checkout / other).write_bytes(b"external during stage")
            return self.input_digest(root)

        with self.assertRaisesRegex(tx.AssetTransactionError, "Generated asset changed"):
            self.write(plan, callback=change_after_stage)
        self.assertEqual((self.checkout / key).read_bytes(), self.original[key][0])
        self.assertEqual((self.checkout / other).read_bytes(), b"external during stage")
        self.assert_clean()

    def test_replacement_failure_restores_bytes_modes_and_missing_output(self):
        a, b, c = tx.ASSET_PATHS[:3]
        (self.checkout / b).unlink()
        plan = self.plan()
        for key in (a, b, c):
            plan[key] = b"replacement " + key.encode()
        original_replace = tx._replace
        calls = 0

        def fail_second_existing(parent, stage, name):
            nonlocal calls
            calls += 1
            if calls == 2:  # existing a, new b (link), existing c then fail
                raise OSError("synthetic replace failure")
            return original_replace(parent, stage, name)

        with patch.object(tx, "_replace", side_effect=fail_second_existing):
            with self.assertRaises(tx.AssetTransactionError):
                self.write(plan)
        self.assert_original(missing=(b,))
        self.assert_clean()

    def test_failure_after_actual_install_and_mode_restores_original(self):
        plan = self.plan()
        first = tx.ASSET_PATHS[0]
        plan[first] = b"new"
        original_install = tx._install

        def fail_after_install(entry, dev):
            original_install(entry, dev)
            raise OSError("synthetic post-install fsync failure")

        with patch.object(tx, "_install", side_effect=fail_after_install):
            with self.assertRaises(tx.AssetTransactionError):
                self.write(plan)
        self.assert_original()
        self.assert_clean()

    def test_late_external_replacement_is_never_overwritten_by_rollback(self):
        key = tx.ASSET_PATHS[0]
        plan = self.plan()
        plan[key] = b"new"
        orig = tx._install

        def external(entry, dev):
            orig(entry, dev)
            (self.checkout / entry.path).write_bytes(b"noncooperating editor")

        with patch.object(tx, "_install", side_effect=external):
            with self.assertRaisesRegex(tx.AssetTransactionError, "rollback incomplete"):
                self.write(plan)
        self.assertEqual((self.checkout / key).read_bytes(), b"noncooperating editor")
        self.assertTrue(list(self.checkout.rglob(".food-assets-stage-*")),
                        "Retain owned prior recovery bytes on a blocked rollback")

    def test_missing_output_link_failure_removes_only_unchanged_own_link(self):
        key = tx.ASSET_PATHS[0]
        path = self.checkout / key
        path.unlink()
        plan = self.plan()
        plan[key] = b"new"
        real_unlink = os.unlink
        failed = False

        def fail_stage_unlink(name, *args, **kwargs):
            nonlocal failed
            if not failed and str(name).startswith(".food-assets-stage-"):
                failed = True
                raise OSError("synthetic interrupted link cleanup")
            return real_unlink(name, *args, **kwargs)

        with patch.object(tx.os, "unlink", side_effect=fail_stage_unlink):
            with self.assertRaises(tx.AssetTransactionError):
                self.write(plan)
        self.assert_original(missing=(key,))
        self.assert_clean()

    def test_missing_output_rollback_never_removes_changed_second_link(self):
        key = tx.ASSET_PATHS[0]
        path = self.checkout / key
        path.unlink()
        plan = self.plan()
        plan[key] = b"new"
        real_unlink = os.unlink
        failed = False

        def fail_stage_unlink(name, *args, **kwargs):
            nonlocal failed
            if not failed and str(name).startswith(".food-assets-stage-"):
                failed = True
                path.write_bytes(b"external modification of newly linked output")
                raise OSError("synthetic interrupted link cleanup")
            return real_unlink(name, *args, **kwargs)

        with patch.object(tx.os, "unlink", side_effect=fail_stage_unlink):
            with self.assertRaisesRegex(tx.AssetTransactionError, "rollback incomplete"):
                self.write(plan)
        self.assertEqual(path.read_bytes(), b"external modification of newly linked output")

    def test_input_changed_after_full_install_rolls_back(self):
        a, b = tx.ASSET_PATHS[:2]
        plan = self.plan()
        plan[a], plan[b] = b"one", b"two"
        expected = self.input_digest(self.checkout)
        calls = 0

        def diverge_at_commit(root):
            nonlocal calls
            calls += 1
            if calls == 3:
                self.inputs.write_bytes(b"changed at final fence")
            return self.input_digest(root)

        with self.assertRaisesRegex(tx.AssetTransactionError, "Authoring inputs changed"):
            self.write(plan, callback=diverge_at_commit, expected=expected)
        self.assert_original()
        self.assert_clean()

    def test_lock_contention_and_input_fence_no_output_writes(self):
        fence = tx.snapshot_assets(self.checkout)
        plan = self.plan()
        plan[tx.ASSET_PATHS[0]] = b"new"
        fd = os.open(self.checkout, os.O_RDONLY | os.O_DIRECTORY)
        try:
            tx.fcntl.flock(fd, tx.fcntl.LOCK_EX | tx.fcntl.LOCK_NB)
            with patch.object(tx, "_LOCK_WAIT_S", 0), self.assertRaisesRegex(tx.AssetTransactionError, "lock timed out"):
                self.write(plan, fence=fence)
        finally:
            os.close(fd)
        self.assert_original()
        self.assert_clean()

    def test_private_staging_and_owner_mode(self):
        a = tx.ASSET_PATHS[1]  # 0644 output
        plan = self.plan()
        plan[a] = b"new"
        old_stage = tx._stage
        modes = []

        def check_stage(parent, body, mode, dev):
            staged = old_stage(parent, body, mode, dev)
            modes.append(stat.S_IMODE(os.stat(staged.name, dir_fd=parent,
                                              follow_symlinks=False).st_mode))
            return staged

        with patch.object(tx, "_stage", side_effect=check_stage):
            self.assertEqual(self.write(plan), (a,))
        self.assertEqual(modes, [0o600, 0o600])
        self.assertEqual(stat.S_IMODE((self.checkout / a).stat().st_mode), 0o644)
        self.assert_clean()


if __name__ == "__main__":
    unittest.main()
