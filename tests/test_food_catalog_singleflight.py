"""Concurrent first use shares one verified bundle, not SQL connections."""
from concurrent.futures import ThreadPoolExecutor
import threading
import unittest
from unittest.mock import patch

from tabetai.knowledge import catalog


class BundledCatalogueSingleFlightTest(unittest.TestCase):
    def setUp(self):
        catalog.bundled_catalog.cache_clear()
        self.addCleanup(catalog.bundled_catalog.cache_clear)

    def test_parallel_initialization_verifies_once_and_keeps_thread_connections(self):
        workers = 8
        ready = threading.Barrier(workers, timeout=10)
        queried = threading.Barrier(workers, timeout=10)
        reads = []
        real = catalog.read_release_file
        lock = threading.Lock()

        def counted(root, name, limit):
            raw, version = real(root, name, limit)
            with lock:
                reads.append(name)
            return raw, version

        def read(_):
            ready.wait()
            book = catalog.bundled_catalog()
            connection = book._connection()
            try:
                matches = book.lookup("ramen")
                queried.wait()  # prove all connection objects remain live
                return book, connection, matches
            finally:
                book.close()

        with patch.object(catalog, "read_release_file", new=counted):
            with ThreadPoolExecutor(max_workers=workers) as executor:
                results = list(executor.map(read, range(workers)))
            book = results[0][0]
            self.assertTrue(all(row[0] is book for row in results))
            self.assertEqual(len({id(row[1]) for row in results}), workers)
            self.assertTrue(all(row[2] == results[0][2] for row in results))
            self.assertTrue(any(ref["canonical_id"] == "ramen" for ref in results[0][2]))
            self.assertEqual(reads, [catalog.MANIFEST_FILENAME, catalog.DB_FILENAME])
            for _ in range(20):
                self.assertIs(catalog.bundled_catalog(), book)
            self.assertEqual(reads, [catalog.MANIFEST_FILENAME, catalog.DB_FILENAME])
            self.assertEqual(catalog.bundled_catalog.cache_info().misses, 1)
            self.assertEqual(catalog.bundled_catalog.cache_info().currsize, 1)
            catalog.bundled_catalog.cache_clear()
            self.assertEqual(catalog.bundled_catalog.cache_info().currsize, 0)
            replacement = catalog.bundled_catalog()
            self.assertIsNot(replacement, book)
            self.assertEqual(reads, [catalog.MANIFEST_FILENAME, catalog.DB_FILENAME]*2)

    def test_failed_verification_is_not_cached_and_next_call_retries(self):
        real = catalog.KnowledgeCatalog(catalog.ROOT)
        with patch.object(catalog, "KnowledgeCatalog", side_effect=[catalog.CatalogError("temporary missing file"), real]) as create:
            with self.assertRaisesRegex(catalog.CatalogError, "temporary missing file"):
                catalog.bundled_catalog()
            self.assertEqual(catalog.bundled_catalog.cache_info().currsize, 0)
            self.assertIs(catalog.bundled_catalog(), real)
            self.assertIs(catalog.bundled_catalog(), real)
            self.assertEqual(create.call_count, 2)


if __name__ == "__main__":
    unittest.main()
