"""Independent first pages may overlap. Continuations still belong to adapters."""
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch

from tabetai.providers.transport import paired


class PairedReads(TestCase):
    def test_overlap_without_swapping_results(self):
        barrier = Barrier(2, timeout=2)

        def read(label):
            barrier.wait()
            return label

        self.assertEqual(paired.detail_and_reviews(lambda: read("detail"), lambda: read("review")),
                         ("detail", "review"))

    def test_saturation_and_failures(self):
        with patch.object(paired, "_slots") as slots:
            slots.acquire.return_value = False
            calls = []
            paired.detail_and_reviews(lambda: calls.append(1), lambda: calls.append(2))
            self.assertEqual(calls, [1, 2])
            slots.release.assert_not_called()
            slots.acquire.return_value = True
            with self.assertRaises(ValueError):
                paired.detail_and_reviews(lambda: {}, lambda: int("bad"))
            slots.release.assert_called_once()
