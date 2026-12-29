"""Answers kept on disk: what is read back, and what is asked for again."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tabetai.providers.transport import disk_cache
from tabetai.providers.transport.disk_cache import DiskCache, replace_file


class DiskCacheTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        patcher = patch.dict(os.environ, {"TABETAI_CACHE_DIR": folder.name, "TABETAI_NO_CACHE": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_an_answer_is_read_back_until_it_expires(self):
        cache = DiskCache("pages")
        with patch.object(disk_cache.time, "time", return_value=1000.0):
            cache.write("https://demo.example/壽司", "第一行\nsecond", 60)
            self.assertEqual(cache.read("https://demo.example/壽司"), ("第一行\nsecond", 1060.0))
            self.assertIsNone(cache.read("https://demo.example/other"))
        with patch.object(disk_cache.time, "time", return_value=1060.0):
            self.assertIsNone(cache.read("https://demo.example/壽司"))

    def test_a_damaged_file_means_the_answer_is_asked_for_again(self):
        cache = DiskCache("pages")
        for damaged in (b"", b"soon\ntext", b"\xff\xfe"):
            replace_file(cache.path("k"), damaged)
            self.assertIsNone(cache.read("k"), damaged)
        cache.write("k", '{"cut": ', 60)
        self.assertIsNone(cache.read_json("k"))

    def test_the_switch_stops_reads_and_writes_unless_the_owner_decides(self):
        DiskCache("pages").write("k", "kept", 60)
        with patch.dict(os.environ, {"TABETAI_NO_CACHE": "1"}):
            self.assertIsNone(DiskCache("pages").read("k"))
            DiskCache("pages").write("new", "x", 60)
            self.assertEqual(DiskCache("pages", enabled=True).read("k")[0], "kept")
        self.assertIsNone(DiskCache("pages").read("new"))
        self.assertIsNone(DiskCache("pages", enabled=False).read("k"))

    def test_an_unwritable_place_is_no_reason_to_fail(self):
        blocked = Path(self.folder, "file")
        blocked.write_text("x")
        self.assertFalse(replace_file(blocked / "inside", b"x"))
        DiskCache(directory=blocked).write("k", "x", 60)
        self.assertIsNone(DiskCache(directory=blocked).read("k"))

    def test_a_replaced_file_leaves_no_temporary_one(self):
        self.assertTrue(replace_file(Path(self.folder, "a", "b"), b"1"))
        self.assertTrue(replace_file(Path(self.folder, "a", "b"), b"2"))
        self.assertEqual([p.read_bytes() for p in Path(self.folder, "a").iterdir()], [b"2"])


if __name__ == "__main__":
    unittest.main()
